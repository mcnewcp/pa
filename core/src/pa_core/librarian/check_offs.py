"""Check-offs in a librarian run: which loop each one names, what the sessions are told, and
the host's check that a ticked one closed its loop (spec #183).

A check-off is the owner's mark on one item of the action items page: an episode that names its
loop by reference (`pa_core.action_items.LoopReference`) and holds whether the item is ticked
and the owner's note. A run's batch offers each in its latest version (`pa_core.selection`).

- **Resolving.** Before the sessions, the host finds each check-off's loop in the wiki as last
  committed (`offered_check_offs`): the loop whose reference is the check-off's, or else the one
  loop it has grown into by gaining citations since (`LoopReference.found_in`). A loop reworded
  or moved by a merge since the owner's device last showed the page has another reference, so
  a check-off with no such match is given the loops sharing its citations: those that cite an
  episode the reference names. Citations are what a loop keeps through both.
- **What the sessions are given** (`check_offs_prompt`): each check-off with the loop the host
  found for it, by its page and its line as written, or with the loops sharing its citations,
  for the session to place it among. Observation is given them to say what the owner marked,
  and consolidation to apply them.
- **The host's check** (`closure_findings`), after consolidation: every ticked check-off whose
  loop the host found open has that loop closed, citing the check-off, on the check-off's day.
  What it finds resumes the session as a lint error does, and fails the run if it is still
  there after the last resume: a tick is never left to the session's discretion.
- **Unplaced** (`unplaced`): the check-offs a run leaves unapplied, which its commit and the
  status count, so none is silently dropped.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pa_core.action_items import CheckOff, LoopReference
from pa_core.envelope import Kind
from pa_core.errors import PaError
from pa_core.l0 import L0Store
from pa_core.librarian.batch import Batch
from pa_core.librarian.lint import Finding
from pa_core.librarian.session import Phase, as_json
from pa_core.librarian.wiki import OPEN_LOOPS, OWN_TASKS, WikiLoop, pages, parse_loop, root_lines
from pa_core.normalizers.check_off import read_check_off


@dataclass(frozen=True)
class LoopLine:
    """A loop of the wiki with its line as written."""

    found: WikiLoop
    line: str

    @property
    def reference(self) -> LoopReference:
        return LoopReference.of(self.found)

    def to_json(self) -> dict[str, object]:
        """The loop as a session is given it: where it is, and its line."""
        return {"page": self.found.path, "line": self.line}


@dataclass(frozen=True)
class OfferedCheckOff:
    """A check-off of a run's batch, with the loop the host found for it."""

    episode_id: str
    day: date
    """The day the owner's mark was read, in the owner's time zone: the day a loop it closes is
    closed on."""
    check_off: CheckOff
    loop: LoopLine | None
    """The loop it names, when the wiki holds one with its reference, or one alone that its
    reference grew into."""
    sharing: tuple[LoopLine, ...] = ()
    """With no such loop, the loops sharing its citations, open and closed: those that cite an
    episode its reference names."""

    @property
    def cited(self) -> str:
        return f"[ep:{self.episode_id}]"

    @property
    def closes(self) -> LoopLine | None:
        """The loop the session must close for it: the one it names, when the owner ticked the
        item and the host found the loop open."""
        named = self.loop
        return named if self.check_off.ticked and named and named.found.loop.is_open else None

    def to_json(self) -> dict[str, object]:
        """The check-off as a session is given it."""
        listed: dict[str, object] = {
            "episode": self.episode_id,
            "day": self.day.isoformat(),
            "ticked": self.check_off.ticked,
        }
        if self.check_off.note:
            listed["note"] = self.check_off.note
        listed["loop"] = self.loop.to_json() if self.loop else None
        if self.loop is None:
            listed["sharing_citations"] = [line.to_json() for line in self.sharing]
        return listed


def loop_lines(tree: Path) -> list[LoopLine]:
    """Every well-formed loop line in the wiki at `tree`, open and closed, as written: in
    `pa_core.librarian.wiki.read_loops`' order."""
    found: list[LoopLine] = []
    for page in pages(tree):
        section = page.section(OPEN_LOOPS)
        found += _loops(page.path, [line for _, line in section.lines] if section else [])
    return [*found, *_loops(OWN_TASKS, root_lines(tree, OWN_TASKS) or [])]


def _loops(path: str, lines: Sequence[str]) -> list[LoopLine]:
    return [
        LoopLine(WikiLoop(path, loop), line)
        for line in lines
        if (loop := parse_loop(line)) is not None
    ]


def offered_check_offs(batch: Batch, store: L0Store, tree: Path) -> tuple[OfferedCheckOff, ...]:
    """The check-offs `batch` offers, in its order, each with the loop it names in the wiki at
    `tree`. Each is read from its raw payload in `store`, where nothing of the owner's note
    reads as part of the reference."""
    lines = loop_lines(tree)
    offered: list[OfferedCheckOff] = []
    for episode in batch.episodes:
        if episode.kind is not Kind.CHECK_OFF:
            continue
        check_off = _read(episode.episode_id, store)
        named = check_off.reference.found_in(line.reference for line in lines)
        # An open line first: a wiki holding the loop both closed and open still owes the tick.
        exact = sorted(
            (line for line in lines if named is not None and line.reference == named),
            key=lambda line: not line.found.loop.is_open,
        )
        opened_by = set(check_off.reference.episodes)
        sharing = [line for line in lines if opened_by.intersection(line.found.loop.citations)]
        offered.append(
            OfferedCheckOff(
                episode.episode_id,
                episode.day,
                check_off,
                loop=exact[0] if exact else None,
                sharing=() if exact else tuple(sharing),
            )
        )
    return tuple(offered)


def _read(episode_id: str, store: L0Store) -> CheckOff:
    envelope = store.get(episode_id)
    raw = store.get_raw(envelope.raw_ref) if envelope else None
    if raw is None:
        raise PaError(f"{episode_id}'s raw payload is missing from L0")
    return read_check_off(raw)


CHECK_OFFS_HEADING = "## Check-offs"


def check_offs_prompt(offered: Sequence[OfferedCheckOff], phase: Phase) -> str:
    """The batch's check-offs as a section of a session's prompt, under `CHECK_OFFS_HEADING`:
    what they are, what `phase` (observation or consolidation) does with them, and `offered`
    as a JSON block."""
    then = {
        Phase.OBSERVATION: (
            "Observe each as CLAUDE.md's Observation section says for a check-off: one "
            "observation in the day log of its `day`."
        ),
        Phase.CONSOLIDATION: (
            "Apply each as CLAUDE.md's Check-offs section describes. After your session the "
            "host checks that the `loop` of every ticked check-off is closed, citing the "
            "check-off, on its `day`, and resumes you otherwise."
        ),
    }[phase]
    return (
        f"{CHECK_OFFS_HEADING}\n\n"
        "The owner's check-offs among this run's new episodes: the marks the owner made on the "
        "action items page, each on the item of one loop. Each is listed with its `episode`, "
        "its `day`, whether the owner `ticked` the item, the owner's `note` if they left one, "
        "and the loop it names, as the host found it in the wiki before this run. `loop` is "
        "that loop, by its `page` and its `line` as written, when the wiki holds it as the "
        "owner's device showed it, or with citations added since. When it has changed "
        "otherwise (reworded, or moved by a merge), "
        "`loop` is null and `sharing_citations` lists the loops that cite an episode the "
        "marked loop cited, open and closed. When that list is empty too, the host found no "
        "loop for it. A `note` is the owner's own word, as an owner turn in a chat is. "
        f"{then}\n\n"
        f"```json\n{as_json([check_off.to_json() for check_off in offered])}\n```\n"
    )


def closure_findings(offered: Sequence[OfferedCheckOff], tree: Path) -> list[Finding]:
    """What's wrong with how a consolidation session left the loops `offered` name, in the wiki
    at `tree`, as findings of the kind lint reports: the session is resumed to fix each.

    - A ticked check-off whose loop the host found open (`OfferedCheckOff.closes`) has that
      loop closed, citing it. The loop is held by what it cites, not by where it stands, so a
      session that also moved it (a merge the same batch asked for) isn't asked for a line that
      is gone: no loop with the check-off's exact reference is still open, and a loop sharing an
      opening citation with it is closed citing the check-off.
    - A loop closed citing a check-off of this batch, whichever it is, is closed on the
      check-off's day: the day the owner made the mark, never the day of the run.
    """
    left = loop_lines(tree)
    findings: list[Finding] = []
    for check_off in offered:
        closed_on_it = [
            line
            for line in left
            if (closure := line.found.loop.closed) and check_off.episode_id in closure.citations
        ]
        named = check_off.closes
        if named is not None:
            still_open = any(
                line.reference == named.reference and line.found.loop.is_open for line in left
            )
            opened_by = set(named.found.loop.citations)
            placed = [
                line for line in closed_on_it if opened_by.intersection(line.found.loop.citations)
            ]
            if still_open or not placed:
                findings.append(
                    Finding(
                        named.found.path,
                        f"the owner ticked this loop's item, in the check-off {check_off.cited}, "
                        "and the loop isn't closed citing it: close it where it stands, as "
                        f"`{_closed(named.line, check_off)}`, and bring the page's Current "
                        "state and summary in line",
                    )
                )
                continue
        findings += [
            Finding(
                line.found.path,
                f"a loop closed on the check-off {check_off.cited} is closed on the day the "
                f"owner made the mark, {check_off.day.isoformat()}: its line ends "
                f"`· closed {check_off.day.isoformat()} {check_off.cited}`",
            )
            for line in closed_on_it
            if (closure := line.found.loop.closed) and closure.day != check_off.day
        ]
    return findings


def unplaced(offered: Sequence[OfferedCheckOff], tree: Path) -> int:
    """How many of `offered` the run left unapplied, in the wiki at `tree` as it is about to be
    committed. A check-off is unplaced when:

    - the host found no loop for it, exact or sharing its citations: there was nothing to
      apply it to; or
    - the owner ticked it, its loop had changed, and of the loops sharing its citations at
      least one was open, but the session closed none citing it.

    One whose loop the host found exactly is never unplaced: ticked, its loop was already
    closed or the host's check held (`closure_findings`). Nor is one whose loops sharing its
    citations were all closed already, or an unticked one with loops to place its note among:
    whether a note changed anything is the session's reading, which the host can't check.
    """
    left = loop_lines(tree)
    count = 0
    for check_off in offered:
        if check_off.loop is not None:
            continue
        if not check_off.sharing:
            count += 1
        elif check_off.check_off.ticked and any(
            line.found.loop.is_open for line in check_off.sharing
        ):
            opened_by = set(check_off.check_off.reference.episodes)
            count += not any(
                (closure := line.found.loop.closed)
                and check_off.episode_id in closure.citations
                and opened_by.intersection(line.found.loop.citations)
                for line in left
            )
    return count


def _closed(line: str, check_off: OfferedCheckOff) -> str:
    """An open loop's `line` as it stands closed on `check_off`."""
    checked = line.replace("- [ ]", "- [x]", 1)
    return f"{checked} · closed {check_off.day.isoformat()} {check_off.cited}"
