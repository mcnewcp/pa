"""What a librarian run and a dreaming run share (`pa_core.librarian.run`,
`pa_core.librarian.dreaming`): a session, and what the host does around one.

- **The session port**: `SessionRunner`, which an adapter implements to run the librarian's
  sessions wherever they're fenced, with a session's `Phase`, `SessionPaths`, and
  `SessionResult`.
- **The session loop**: `run_session` runs a phase's session, tidies the wiki, checks the
  session's bounds, lints, and resumes the session with what it left, at most `MAX_RESUMES`
  times. A run that can't go on raises `LibrarianRunError`.
- **Tree states**: `tree_state` and `changed_paths`, which a phase's bounds are checked with.
- **The run's date**: `misdated`, the pages a session dated another day than the run's.
- **The host's tidying**: `merged_pages`, the pages a session merged away, and
  `remove_merged_pages`.
- **The open proposals** as a section of a prompt: `open_proposals_section`, which each
  phase ends with what it may do about them.
- **The answered page**: `answered_page_findings`, what a session that changed it is told.
- **External facts**: `placed_facts` and `written_fact_findings`, what a session that wrote
  a fact line is told: the host alone writes one.
- **The commit message's fields**: the `Field: value` paragraph that ends a run's commit
  message, which `commit_fields` reads back, and the figures written into it.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Protocol

from pa_core.errors import PaError
from pa_core.librarian.lint import Finding, LintReport
from pa_core.librarian.lookups import AskedQuestion, QuestionCaps, asked_questions, cap_problems
from pa_core.librarian.wiki import (
    ANSWERED_PROPOSALS,
    EXTERNAL_FACTS,
    OWN_TASKS,
    PAGE_FOLDERS,
    PROPOSALS,
    Page,
    Proposal,
    folder_files,
    is_page_name,
    pages,
    parse_fact,
    slugify,
)


class Phase(StrEnum):
    """A run's sessions, in the order they run."""

    OBSERVATION = "observation"
    """Writes one observation per relevant episode into the day log for its day."""
    CONSOLIDATION = "consolidation"
    """Folds the run's new observations into pages, creating those that have come up enough."""
    DREAMING = "dreaming"
    """A dreaming run's one session (`pa_core.librarian.dreaming`): judges the candidates the
    host flagged over the whole wiki."""


@dataclass(frozen=True)
class SessionPaths:
    """Where a session sees L0 and the wiki, which may differ from the host's paths."""

    l0: PurePosixPath
    wiki: PurePosixPath


@dataclass(frozen=True)
class SessionResult:
    """How a session ended, and what it cost, as the session reports it."""

    ok: bool
    """Whether it finished without an error or a timeout."""
    session_id: str | None = None
    """The id to resume it by, if it reported one."""
    cost_usd: float | None = None
    turns: int | None = None
    error: str | None = None
    """What went wrong, when it didn't finish."""
    resumes: int = 0
    """How many times the run resumed it to fix what it left."""
    final_message: str | None = None
    """The last thing it said, which is where a dreaming session reports its outcomes. Over a
    session's attempts, its last attempt's."""


class SessionRunner(Protocol):
    """Runs the librarian's sessions in the librarian project, with only the file tools."""

    @property
    def paths(self) -> SessionPaths:
        """Where the sessions see L0 and the wiki."""
        ...

    def start(self, phase: Phase, prompt: str, *, now: datetime) -> SessionResult:
        """Runs a new session for `phase` on `prompt`, telling it `now` is the current time."""
        ...

    def resume(self, session_id: str, prompt: str, *, now: datetime) -> SessionResult:
        """Continues session `session_id` with the follow-up `prompt`."""
        ...


class LibrarianRunError(PaError):
    """A run that failed; the wiki was left as last committed."""

    def __init__(
        self, message: str, *, sessions: Sequence[tuple[Phase, SessionResult]] = ()
    ) -> None:
        super().__init__(message)
        self.sessions = tuple(sessions)
        """The sessions the run ran before it failed, in order, the one that failed included
        (with what it reported up to then)."""


type Linter = Callable[[Path], LintReport]
"""Lints the wiki at a path, for this run."""


@dataclass(frozen=True)
class Committed:
    """The lint errors the wiki had as last committed, before this run changed anything. A
    librarian run hands consolidation those in the pages, and fails while any is left; a
    dreaming run leaves them all as they are (`had`)."""

    errors: Sequence[Finding]

    def had(self, finding: Finding) -> bool:
        """Whether the last commit already had `finding` (`finding_key`): this run didn't
        cause it."""
        return finding_key(finding) in {finding_key(e) for e in self.errors}

    def blame(self, errors: Sequence[Finding]) -> str:
        """What a failure over `errors` adds: that the last commit already had them all, when
        it did."""
        if errors and all(self.had(e) for e in errors):
            return (
                ", all of them already in the wiki's last commit (this run didn't cause them; "
                "a rule may have been tightened since, or the wiki was seeded with them)"
            )
        return ""


def finding_key(finding: Finding) -> tuple[str, str]:
    """What makes a finding the same one from lint to lint: its file and what it says. Not
    its line: a finding is the same one when lines above it were added."""
    return finding.path, finding.message


def in_pages(finding: Finding) -> bool:
    """Whether `finding` is about a page, or about the own-tasks file, which a session writes
    as it writes a page: what consolidation and dreaming can put right."""
    return finding.path.partition("/")[0] in PAGE_FOLDERS or finding.path == OWN_TASKS


def findings_text(findings: Sequence[Finding]) -> str:
    """`findings` as a run's error lists them, one to a line."""
    return "\n".join(f"  {finding}" for finding in findings)


MAX_RESUMES = 2
"""How many times a session that leaves lint errors is resumed to fix them."""


def run_session(
    phase: Phase,
    prompt: str,
    require_bounds: Callable[[], None],
    judged: Callable[[Finding], bool],
    tree: Path,
    runner: SessionRunner,
    now: datetime,
    linter: Linter,
    committed: Committed,
    *,
    tidy: Callable[[], object] = lambda: None,
) -> SessionResult:
    """Runs `phase`'s session on `prompt`, then `tidy`s the wiki, checks its bounds, and lints
    it. A session that leaves lint errors it can fix (those `judged` picks) is resumed with
    them, up to MAX_RESUMES times; the rest are left to the next phase, or to the run's last
    lint. Returns the session's result, its cost and turns added up over its attempts.
    """
    result, _ = run_reporting_session(
        phase,
        prompt,
        require_bounds,
        judged,
        tree,
        runner,
        now,
        linter,
        committed,
        tidy=tidy,
        act_on_report=lambda _: None,
    )
    return result


@dataclass(frozen=True)
class Refused:
    """What the host can't accept of what a session's final message reported."""

    problems: Sequence[str]
    """Each thing wrong with it, as the session is told when it's resumed."""


def run_reporting_session[Accepted](
    phase: Phase,
    prompt: str,
    require_bounds: Callable[[], None],
    judged: Callable[[Finding], bool],
    tree: Path,
    runner: SessionRunner,
    now: datetime,
    linter: Linter,
    committed: Committed,
    *,
    act_on_report: Callable[[SessionResult], Accepted | Refused],
    tidy: Callable[[], object] = lambda: None,
    reminder: str = "",
) -> tuple[SessionResult, Accepted]:
    """Runs the session of a `phase` that must report something in its final message
    (dreaming's outcomes), as `run_session` runs any, and returns its result with what the
    host accepted of its last report.

    After each attempt's bounds hold, `act_on_report` reads the attempt's report and does the
    host's part of what it says, which may change the wiki (dreaming undoes what it did for
    the attempt before, then removes the pages this one merged away and those an outcome
    retires), before lint sees it. It returns what it accepted, or `Refused` with
    what's wrong, or raises when the attempt can't be put right. What is refused resumes the
    session, as lint errors do and within the same limit. Every resume's prompt ends with
    `reminder`.

    A page the session dated another day than the run's (`misdated`) resumes it too, in any
    phase.
    """
    dated = updated_dates(tree)
    attempts = [runner.start(phase, prompt, now=now)]
    try:
        while True:
            result = attempts[-1]
            if not result.ok:
                raise LibrarianRunError(f"the {phase} session failed: {result.error}")
            tidy()
            require_bounds()
            accepted = act_on_report(result)
            problems = accepted.problems if isinstance(accepted, Refused) else ()
            errors = [e for e in linter(tree).errors if judged(e)]
            errors += misdated(tree, dated, now.date())
            if not isinstance(accepted, Refused) and not errors:
                return _combined(attempts), accepted
            if len(attempts) > MAX_RESUMES or attempts[0].session_id is None:
                resumed = f" after {len(attempts) - 1} resumes" if len(attempts) > 1 else ""
                left = []
                if problems:
                    left.append(
                        f"the {phase} session's final message can't be accepted{resumed}:\n"
                        + "\n".join(f"  {problem}" for problem in problems)
                    )
                if errors:
                    left.append(
                        f"the {phase} session left {len(errors)} lint errors{resumed}"
                        f"{committed.blame(errors)}:\n" + findings_text(errors)
                    )
                raise LibrarianRunError("\n".join(left))
            attempts.append(
                runner.resume(
                    attempts[0].session_id,
                    fix_prompt(phase, errors, problems) + reminder,
                    now=now,
                )
            )
    except LibrarianRunError as error:
        # The run log records a failed session too, with what it reported.
        raise LibrarianRunError(str(error), sessions=[(phase, _combined(attempts))]) from error


def updated_dates(tree: Path) -> dict[str, date | None]:
    """The `updated` date of every page in the wiki at `tree`, by its path."""
    return {page.path: page.updated for page in pages(tree)}


def misdated(tree: Path, before: dict[str, date | None], today: date) -> list[Finding]:
    """The pages in the wiki at `tree` that a session dated another day than `today`, the
    date its run was told: each page whose `updated` isn't what `before` holds for it
    (`updated_dates`, read before the session).

    A session is told the run's date in its system prompt alone, beside the machine's own in
    its environment, and now and then writes the machine's. That is the wrong day wherever a
    run is told another: a replay, a copy's dreaming run, a fixture's. So a page the session
    redated must say `today`. A page it made is held only to not being dated after `today`,
    which is how the machine's date reads in a replay or a copy's run.
    """
    findings: list[Finding] = []
    for page in pages(tree):
        was, updated = before.get(page.path), page.updated
        if updated is None or updated in (was, today):
            continue
        if page.path in before or updated > today:
            findings.append(
                Finding(
                    page.path,
                    f"`updated` was set to {updated.isoformat()}, and this run's date is "
                    f"{today.isoformat()}: a page changed in this run is dated the run's date",
                )
            )
    return findings


def _combined(attempts: Sequence[SessionResult]) -> SessionResult:
    """One session's result over its attempts: what it cost and the turns it took, in all."""
    costs = [a.cost_usd for a in attempts if a.cost_usd is not None]
    turns = [a.turns for a in attempts if a.turns is not None]
    return replace(
        attempts[0],
        cost_usd=sum(costs) if costs else None,
        turns=sum(turns) if turns else None,
        resumes=len(attempts) - 1,
        final_message=attempts[-1].final_message,
    )


def fix_prompt(phase: Phase, errors: Sequence[Finding], problems: Sequence[str]) -> str:
    """What a session is told when it's resumed: the `problems` with what its final message
    reported, if any, then the lint `errors` it left, if any."""
    parts = [f"Phase: {phase}\n"]
    if problems:
        listed = "\n".join(f"- {problem}" for problem in problems)
        parts.append(
            "The host can't accept what your final message reported, and the run can't be "
            "committed until it can. Put each of these right, following CLAUDE.md and staying "
            f"within this phase's bounds:\n\n{listed}\n"
        )
    if errors:
        findings = "\n".join(f"- {finding}" for finding in errors)
        parts.append(
            f"Lint found {len(errors)} errors in the wiki after your work, and the run can't be "
            "committed until they are fixed. Fix each one, following CLAUDE.md and staying "
            "within this phase's bounds; change nothing else. Each finding is `<path>[:<line>]: "
            "<problem>`, with paths relative to the wiki.\n\n"
            f"{findings}\n"
        )
    return "\n".join(parts)


type TreeState = dict[str, tuple[str, ...]]


def tree_state(tree: Path) -> TreeState:
    """Every file, link, and directory under `tree`, without following links."""
    state: TreeState = {}
    for parent, directories, files in os.walk(tree):
        for name in directories + files:
            path = Path(parent) / name
            key = path.relative_to(tree).as_posix()
            if path.is_symlink():
                state[key] = ("link", str(path.readlink()))
            elif path.is_dir():
                state[key] = ("directory",)
            elif path.is_file():
                state[key] = ("file", hashlib.sha256(path.read_bytes()).hexdigest())
            else:
                state[key] = ("other",)
    return state


def changed_paths(before: TreeState, after: TreeState) -> list[str]:
    """The paths added, removed, or changed between two states of a tree."""
    return sorted(
        path for path in before.keys() | after.keys() if before.get(path) != after.get(path)
    )


def answered_page_findings(before: TreeState, after: TreeState, *, instead: str) -> list[Finding]:
    """What's wrong with what a session did to the answered page, `proposals-answered.md`,
    between two states of the wiki (`tree_state`), as findings of the kind lint reports, for
    a phase to add to its session's lint: one if the session changed the page at all, and
    none otherwise.

    The host alone writes that page (`pa_core.librarian.wiki.file_proposals`), so history
    stays what the owner answered. A session that changed it is told this, and resumed to put
    it back; a run whose session doesn't is failed. `instead` is what the session's phase
    does about a proposal in place of writing the page, in the phase's own words.
    """
    if before.get(ANSWERED_PROPOSALS) == after.get(ANSWERED_PROPOSALS):
        return []
    return [
        Finding(
            ANSWERED_PROPOSALS,
            "this session changed the answered page, which the host alone writes: put "
            f"`{ANSWERED_PROPOSALS}` back exactly as it was. {instead}",
        )
    ]


type PlacedFacts = dict[str, Counter[str]]
"""The lookups each page's fact lines cite, by the page's path, as many times as it cites each."""


def placed_facts(tree: Path) -> PlacedFacts:
    """Where the fact lines of the wiki at `tree` stand: for each page, the lookups its fact
    lines cite."""
    return {page.path: Counter(lookup for _, lookup in _facts(page)) for page in pages(tree)}


@dataclass(frozen=True)
class LookupsBefore:
    """The wiki's lookups as a session found them, for `lookup_findings` after it: its
    question lines and where its fact lines stand."""

    asked: list[AskedQuestion]
    facts: PlacedFacts

    @classmethod
    def of(cls, tree: Path) -> LookupsBefore:
        return cls(asked=asked_questions(tree), facts=placed_facts(tree))


def lookup_findings(before: LookupsBefore, tree: Path, caps: QuestionCaps) -> list[Finding]:
    """The host's checks of a session's lookups, from the wiki as it found them (`before`) to
    the wiki at `tree` as it left them, as findings of the kind lint reports, for a phase to
    add to its session's lint: each question it asked past its room (`lookups.cap_problems`,
    reported at the first past it), and each fact line it wrote (`written_fact_findings`)."""
    capped = [
        Finding(past.path, problem, past.line)
        for past, problem in cap_problems(before.asked, asked_questions(tree), caps)
    ]
    return [*capped, *written_fact_findings(before.facts, pages(tree))]


def _facts(page: Page) -> list[tuple[int, str]]:
    """The fact lines of `page`, each as its line number and the lookup it cites."""
    section = page.section(EXTERNAL_FACTS)
    lines = section.lines if section else ()
    return [(number, fact.lookup) for number, line in lines if (fact := parse_fact(line))]


def written_fact_findings(before: PlacedFacts, after: Sequence[Page]) -> list[Finding]:
    """The fact lines a session wrote, between `before` (`placed_facts`, read before the
    session) and the wiki's pages as it left them, `after` (`wiki.pages`), as findings of the
    kind lint reports, for a phase to add to its session's lint.

    The host alone writes a fact line, from the research log (lint holds each one's words and
    date to the log). A session may remove one, and carry one with its page: to the page's new
    path when it moves the page to another folder, or to the page it merges the page into,
    which takes the merged page's name as an alias. One lookup may stand on two pages, since
    the host records a question asked on both on both, so where a line stood is the check, not
    its id.

    Each fact line after the session stands for one that stood before, one to one: at the same
    path; or at a path that is no longer a page, by this page's slug (the page moved); or at a
    path that is no longer a page, by a slug this page takes as an alias, no page holding that
    slug any more (the page was merged into this one). A page that is still there keeps its
    lines to itself, and the pages that claim one gone page share its lines. A line that
    stands for none the session wrote: a copy, or a line moved to a page its own page wasn't
    moved or merged into. Where lines could stand for one another more ways than one, the
    pages earlier in the wiki are matched first, so the later ones are told.
    """
    paths = {page.path for page in after}
    slugs = {page.slug for page in after}
    gone = [path for path in before if path not in paths]

    def sources(page: Page) -> list[str]:
        """The paths whose fact lines `page` may hold."""
        names = {slugify(alias) for alias in page.aliases} - slugs
        return [page.path] * (page.path in before) + [
            path
            for path in gone
            if (slug := PurePosixPath(path).stem) == page.slug or slug in names
        ]

    held = {
        (path, lookup): count
        for path, lookups in before.items()
        for lookup, count in lookups.items()
    }
    taken: dict[tuple[str, str], list[int]] = {}
    """By a before line's path and lookup, the after lines (their indices in `lines`) that
    stand for its copies."""
    lines = [(page, number, lookup) for page in after for number, lookup in _facts(page)]
    claims = [sources(page) for page, _, _ in lines]

    def match(index: int, seen: set[str]) -> bool:
        """Whether line `index` can stand for a before line, freeing one another line holds
        if that line can stand for another instead (an augmenting path)."""
        lookup = lines[index][2]
        for path in claims[index]:
            key = (path, lookup)
            if path in seen or key not in held:
                continue
            seen.add(path)
            holders = taken.setdefault(key, [])
            if len(holders) < held[key]:
                holders.append(index)
                return True
            for position, other in enumerate(holders):
                if match(other, seen):
                    holders[position] = index
                    return True
        return False

    return [
        Finding(
            page.path,
            f"a fact line this session wrote, citing {lookup}: the host alone writes a fact "
            "line, from the research log, on the page whose question it answers. A session "
            "may remove one, and carries one to another page only when it moves its page to "
            "another folder or merges its page into that one. Remove this line, or put it back "
            "where it stood",
            number,
        )
        for index, (page, number, lookup) in enumerate(lines)
        if not match(index, set())
    ]


def merged_pages(tree: Path) -> dict[str, tuple[str, ...]]:
    """The pages a session merged away in the wiki at `tree`, each with the pages it was merged
    into, by their paths. A session's file tools can't remove a file, so it deletes a page
    merged into another by writing it with nothing in it, and the page it was merged into
    takes its name as an alias: a merged page is an emptied one whose slug is now an alias of
    a page that's still there."""
    took: dict[str, list[str]] = {}
    for page in pages(tree):
        for slug in dict.fromkeys(slugify(alias) for alias in page.aliases):
            took.setdefault(slug, []).append(page.path)
    return {
        f"{folder}/{entry.name}": tuple(took[entry.stem])
        for folder in PAGE_FOLDERS
        for entry in folder_files(tree, folder)
        if is_page_name(entry.name) and entry.stem in took and not entry.read_bytes().strip()
    }


def remove_merged_pages(tree: Path) -> dict[str, tuple[str, ...]]:
    """Removes the pages a session merged away (`merged_pages`), and returns them as it found
    them.

    Any other emptied file stays for lint to fail (an empty page no merge explains, a
    dotfile, a `CLAUDE.md`), so the session is resumed to fix it, or the run is discarded.
    A dreaming run holds a merge to more (`pa_core.librarian.dreaming`): there a page is
    merged away only to settle a duplicate candidate.
    """
    merged = merged_pages(tree)
    for path in merged:
        (tree / path).unlink()
    return merged


def as_json(value: object) -> str:
    """`value` as the JSON a prompt lists it in."""
    return json.dumps(value, indent=2, ensure_ascii=False)


PROPOSALS_HEADING = "## Open proposals"
"""The heading the open proposals are listed under, in a consolidation prompt and in a
dreaming one."""


def open_proposals_section(open_now: Sequence[Proposal], paths: SessionPaths, then: str) -> str:
    """The open proposals as a section of a session's prompt, under `PROPOSALS_HEADING`: what
    they are, `then` what this phase may do about them, and `open_now` as a JSON block."""
    return (
        f"{PROPOSALS_HEADING}\n\n"
        "What the librarian has asked the owner, and the owner hasn't answered yet: the open "
        f"proposals in `{paths.wiki / PROPOSALS}`, each listed below with the `episodes` it "
        f"cites. {then}\n\n"
        f"```json\n{as_json([proposal.to_json() for proposal in open_now])}\n```\n"
    )


def commit_fields(message: str) -> dict[str, str]:
    """The `Field: value` lines of a commit message's last paragraph."""
    fields: dict[str, str] = {}
    for line in message.strip().split("\n\n")[-1].splitlines():
        key, separator, value = line.partition(": ")
        if separator and key and " " not in key:
            fields[key] = value.strip()
    return fields


def session_fields(sessions: Sequence[tuple[Phase, SessionResult]]) -> list[tuple[str, object]]:
    """The fields a commit message records of each of a run's `sessions`, in order: its cost,
    its turns, its id, and how many times it was resumed, each under its phase's name."""
    fields: list[tuple[str, object]] = []
    for phase, result in sessions:
        name = phase.value.capitalize()
        fields += [
            (f"{name}-Cost-USD", figure(result.cost_usd)),
            (f"{name}-Turns", figure(result.turns)),
            (f"{name}-Session", result.session_id or "unknown"),
            (f"{name}-Resumes", result.resumes),
        ]
    return fields


def fields_paragraph(fields: Iterable[tuple[str, object]]) -> str:
    """`fields` as the last paragraph of a commit message, one `Field: value` line each: what
    `commit_fields` reads back."""
    return "\n".join(f"{key}: {value}" for key, value in fields)


def utc(moment: datetime) -> str:
    """`moment` as a commit message's field holds a time: UTC, ISO 8601."""
    return moment.astimezone(UTC).isoformat()


def figure(value: float | None) -> str:
    """A cost or a count as a commit message's field holds it; `unknown` when the session
    didn't report it."""
    return "unknown" if value is None else f"{value:g}"
