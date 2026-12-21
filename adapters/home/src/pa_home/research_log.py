"""The research log on the local filesystem: one file per lookup, `W<number>.json`, under the
data root (spec #184).

Each record is written atomically, whole or not at all. A new record takes the log's next id
and no other, so ids run in order and none is given twice. The last id given is kept beside the
records, in `last-id`, written before its record: a record that goes missing never frees its id
for another lookup, since a fact line may still cite it. A record is written again only to
give a sent lookup its outcome, keeping the question and the time it was sent; once it has its
outcome it is never changed.

The log is real content: it holds every question as sent and every answer and source as they
came back. Nothing prints it but the owner's own command.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import tzinfo
from pathlib import Path

from pydantic import ValidationError

from pa_core.atomic import write_atomically
from pa_core.librarian.research_log import Lookup, Outcome, ResearchLogError, lookup_id
from pa_core.librarian.wiki import LOOKUP_ID

LAST_ID = "last-id"
"""The file beside the records that holds the last id the log gave, `W<number>`."""


class FilesystemResearchLog:
    """The research log as files under `root`, which needn't exist until the first write."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def records(self) -> tuple[Lookup, ...]:
        """Every record in the log, in the order their ids were given."""
        return tuple(sorted(map(_read, self._files()), key=lambda lookup: lookup.number))

    def next_id(self) -> str:
        """The id the next new record takes: one past the last given, whether or not its
        record is still here."""
        numbers = [int(path.stem[1:]) for path in self._files()]
        return lookup_id(max([*numbers, self._last_given()], default=0) + 1)

    def write(self, lookup: Lookup) -> None:
        """Writes `lookup`: a new record, with the log's next id, or a sent one's outcome.

        Raises ResearchLogError for anything else: a new record with another id, or a record
        that already has its outcome, or one whose question or time sent would change.
        """
        lookup = Lookup.model_validate(lookup.model_dump())
        path = self.root / f"{lookup.id}.json"
        new = not path.exists()
        if not new:
            stored = _read(path)
            if stored.outcome is not Outcome.SENT:
                raise ResearchLogError(
                    f"{lookup.id} has its outcome ({stored.outcome}), and a record is never "
                    "changed once it has one"
                )
            if (stored.question, stored.sent_at) != (lookup.question, lookup.sent_at):
                raise ResearchLogError(
                    f"{lookup.id} keeps the question and the time it was sent with; only its "
                    "outcome is written"
                )
        elif lookup.id != (expected := self.next_id()):
            raise ResearchLogError(
                f"a new record takes the next id, {expected}, not {lookup.id}: an id is given "
                "in order, and never twice"
            )
        # Real content: the owner's alone, as the data root's diagnoses are.
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if new:
            # Before the record, so no record stands whose id the log might give again.
            write_atomically(self.root / LAST_ID, f"{lookup.id}\n".encode(), mode=0o600)
        write_atomically(path, (lookup.model_dump_json(indent=2) + "\n").encode(), mode=0o600)

    def _last_given(self) -> int:
        """The number of the last id the log gave; 0 before the first."""
        path = self.root / LAST_ID
        if not path.is_file():
            return 0
        given = path.read_text(encoding="ascii", errors="replace").strip()
        if not LOOKUP_ID.fullmatch(given):
            raise ResearchLogError(f"the research log's {LAST_ID} holds no id")
        return int(given[1:])

    def _files(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        return [
            path
            for path in self.root.iterdir()
            if path.suffix == ".json" and LOOKUP_ID.fullmatch(path.stem) and path.is_file()
        ]


def _read(path: Path) -> Lookup:
    """The record in the file at `path`, which is named for its id."""
    try:
        lookup = Lookup.model_validate_json(path.read_bytes())
    except ValidationError as error:
        # Where the record is wrong, never what it holds: the log is real content.
        where = ", ".join(
            ".".join(map(str, problem["loc"])) or "the record"
            for problem in error.errors(include_input=False)
        )
        raise ResearchLogError(f"the research log's {path.name} can't be read: {where}") from None
    if lookup.id != path.stem:
        raise ResearchLogError(f"the research log's {path.name} holds the record of {lookup.id}")
    return lookup


def printed(records: Sequence[Lookup], *, time_zone: tzinfo) -> str:
    """The research log as `pa research log` prints it for the owner, in the order its ids
    were given: each record's id, when it was sent in `time_zone`, its outcome, the question,
    each search, the answer and its sources or why it failed, and its cost, then a line of
    counts. It prints real content, so it is the owner's alone. What came from the web is
    printed with every character a terminal could act on written as its escape
    (`_printable`), so a title can't move the cursor, clear the screen, or reorder a line."""
    if not records:
        return "the research log is empty\n"
    blocks = ["\n".join(_record(lookup, time_zone)) + "\n" for lookup in records]
    outcomes = Counter(lookup.outcome for lookup in records)
    counts = ", ".join(f"{outcomes[o]} {o}" for o in Outcome if outcomes[o])
    costs = [lookup.cost_usd for lookup in records if lookup.cost_usd is not None]
    cost = f"; {_dollars(sum(costs), _basis(records))}" if costs else ""
    total = f"{len(records)} lookup{'' if len(records) == 1 else 's'}: {counts}{cost}\n"
    return "\n".join([*blocks, total])


def _record(lookup: Lookup, time_zone: tzinfo) -> list[str]:
    sent = lookup.sent_at.astimezone(time_zone).strftime("%Y-%m-%d %H:%M")
    lines = [f"{lookup.id} · sent {sent} · {lookup.outcome}"]
    lines.append(f"  question: {_printable(lookup.question)}")
    for search in lookup.searches:
        domains = ", ".join(map(_printable, search.allowed_domains))
        only = f" · only {domains}" if domains else ""
        lines.append(f"  searched: {_printable(search.query)}{only}")
    if lookup.answer is not None and lookup.retrieved is not None:
        retrieved = lookup.retrieved.isoformat()
        lines.append(f"  answer: {_printable(lookup.answer)} · retrieved {retrieved}")
    for source in lookup.sources:
        lines.append(f"  source: {_printable(source.title)} · {_printable(source.url)}")
    if lookup.failure is not None:
        lines.append(f"  why: {_printable(lookup.failure)}")
    if lookup.outcome is Outcome.SENT:
        lines.append("  nothing came back: the step stopped before its outcome was written")
    if lookup.cost_usd is not None:
        searches = lookup.web_search_requests
        billed = f", {searches} search{'' if searches == 1 else 'es'} billed" if searches else ""
        lines.append(f"  cost: {_dollars(lookup.cost_usd, lookup.cost_basis)}{billed}")
    return lines


def _dollars(cost: float, basis: str | None) -> str:
    return f"${cost:.4f}" + (f" at {_printable(basis)} prices" if basis else "")


def _basis(records: Sequence[Lookup]) -> str | None:
    """What every cost in `records` is counted at, when they agree."""
    bases = {lookup.cost_basis for lookup in records if lookup.cost_usd is not None}
    return bases.pop() if len(bases) == 1 else None


def _printable(text: str) -> str:
    """`text` with each character that isn't printable (a control, format or line-breaking
    character, an odd space, a surrogate, or a code point with no meaning) written as its
    escape, as Python writes it: `\\x1b`, `\\u202e`, `\\n`."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)
