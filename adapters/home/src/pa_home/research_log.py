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
