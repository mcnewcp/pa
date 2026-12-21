"""One dreaming run: the candidates, one session, its checks, and one commit (spec #140).

Dreaming is the librarian's review of the whole wiki. The host flags the candidates
(`pa_core.librarian.candidates`), and one session, the dreaming phase, judges each against L0
and gives it one outcome: applied (L0 settles it, so the session fixed the pages), proposed (it
needs the owner's knowledge, so the session added a proposal to `proposals.md`, or one already
asks), or dismissed. The session reports the outcomes as JSON in its final message.

The run sits beside the librarian run (`pa_core.librarian.run`) and holds the wiki to the same
bar, with the same parts: the session and its resume loop, lint after the session, the host's
deterministic steps (removing merged and retired pages, filing the proposals, rewriting links
to aliases, regenerating `index.md`), and one commit, or the wiki back at its last commit if
anything fails. It differs in what it asks and what it records:

- its prompt carries the candidates, the open proposals, where the answered ones are, and
  the retired slugs;
- the session may change only pages, the own-tasks file (`own-tasks.md`, which an applied
  outcome names as it names a page), and `proposals.md`, and there only add proposals: each one
  named by a proposed outcome, numbered above every id either proposals file holds, and
  within the caps on a run's new proposals and on how many are open at once. The host's
  checks weigh both files together (`read_proposals`): every proposal the session found is
  still there, in one file or the other, exactly as it was;
- the session may never change the answered page, `proposals-answered.md`, which the host
  alone writes: one that did is resumed to put it back, and its run fails if it doesn't;
- the session's own lint is the run's: `proposals.md` holds only open proposals, so a
  session that leaves an answered line there, or a section heading, is resumed to take it
  out. Only a librarian run's consolidation, which resolves proposals, may leave an answered
  line for the host to file;
- the session may retire a page, by emptying it and naming its slug in an applied outcome: the
  host removes the page and lists the slug in `retired.md`, which only the host writes
  (`pa_core.librarian.retirement`). A page that an open loop on any page names as a party
  is never retired, by the wiki as last committed and by the wiki as the session left it:
  the loop is closed first, as its line stands, or the page stays;
- the session may merge a page into another only to settle a duplicate candidate that names
  both. Those are the two ways a dreaming run takes a page out of the wiki: an emptied page
  that is neither fails lint, and a merge under any other candidate resumes the session to
  take it back;
- the session may close a loop another party owes the owner only on an episode that party
  is in, or on one of the owner's own notes, exchanges, or check-offs (`_closure_problems`,
  #175; a check-off is the owner's own word, spec #183). Any
  other closure resumes the session to write the loop back open: a closed loop is never a
  candidate again, so one closed on an episode that only implies the thing was done would
  stand unseen;
- the session may never propose an undated loop, nor dismiss one for lack of room, which says
  it would have: when a loop is due isn't asked of the owner in a proposal. And an undated
  loop it reports as applied is placed in time: its line has an estimate or a date now, or is
  closed (`_placement_problems`, #202). Anything else resumes the session;
- the session may ask a lookup's question, ask one again, or reword one, as consolidation may,
  within the room its prompt states (`lookups.cap_problems`), and only on a page of a
  candidate it settles, named in that candidate's applied outcome: a question line new
  anywhere else fails the run (`_asked_elsewhere`). It never writes or rewords a fact line
  (`session.written_fact_findings`). An applied `fact-recheck` candidate asks its fact's
  question again, in the same words and on the line under the fact, or removes the fact; an
  applied `needs-lookup` candidate takes its marked question off its page, as it stood
  (`_lookup_problems`). Anything else resumes the session;
- it is held to what it changed. A lint error the last commit already had (a rule tightened
  since, or a seeded wiki) neither resumes its session nor fails the run: dreaming has rules
  for its candidates and none for such an error, so it is committed again as it was, for
  the next librarian run, whose consolidation is handed it;
- its commit carries the librarian's cursor and version forward from the last commit, so the
  next librarian run and a cut still find them there, and records the candidates and outcomes.

The host files the proposals (`pa_core.librarian.wiki.file_proposals`) at the same two points
as a librarian run does: once at the start, before the candidates are flagged, so that a wiki
in the old layout, with its answered proposals still in `proposals.md`, is in the new one
before the session reads it; and again after the session, before the final lint, as every
run does before it commits. Both are part of the run's one commit, and a run with no
candidates still commits nothing: what it filed is put back.

The commit message is the run's whole record (the wiki's git history is dreaming's memory):
a summary line, then each candidate with its outcome under `Candidates:`, then the fields.
The next run reads those lines back (`dreaming_history`) from the dreaming commits that still
stand, so that what was dismissed or proposed isn't judged again every week, and reverting a
dreaming commit also reverts what it remembered.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pa_core.l0 import L0Store
from pa_core.librarian.candidates import (
    CANDIDATE_CAP,
    ORDER,
    Candidate,
    DreamingHistory,
    Identity,
    OutcomeName,
    PastOutcome,
    PastRun,
    candidates,
    open_loop_holders,
    unengaged_without_loops,
)
from pa_core.librarian.index import write_index
from pa_core.librarian.kinds import CandidateKind
from pa_core.librarian.links import rewrite_alias_links
from pa_core.librarian.lint import (
    FACT_NEAR_DAYS,
    FACT_OLD_DAYS,
    FACT_RECHECK_DAYS,
    QUIET_DAYS,
    STALE_LATER_DAYS,
    Finding,
    LintReport,
    Thresholds,
    lint,
)
from pa_core.librarian.lookups import (
    QUESTION_CAPS,
    QuestionCaps,
    asked_questions,
    cap_problems,
    waiting_questions,
)
from pa_core.librarian.metadata import L0Metadata
from pa_core.librarian.research_log import NO_FACTS, ExternalFacts
from pa_core.librarian.retirement import update_retired
from pa_core.librarian.run import (
    CURSOR_FIELD,
    DREAMING_AT_FIELD,
    LOOP_AGE_DAYS,
    PAGE_THRESHOLD,
    VERSION_FIELD,
    Librarian,
    WikiRepository,
    last_run_fields,
    question_room,
    standing_runs,
)
from pa_core.librarian.session import (
    Committed,
    LibrarianRunError,
    Linter,
    Phase,
    Refused,
    SessionPaths,
    SessionResult,
    SessionRunner,
    answered_page_findings,
    as_json,
    changed_paths,
    commit_fields,
    fields_paragraph,
    findings_text,
    in_pages,
    open_proposals_section,
    placed_facts,
    remove_merged_pages,
    run_reporting_session,
    session_fields,
    tree_state,
    utc,
    written_fact_findings,
)
from pa_core.librarian.wiki import (
    ANSWERED_PROPOSALS,
    EXTERNAL_FACTS,
    INDEX,
    OPEN_LOOPS,
    ORGANIZATION,
    OWN_TASKS,
    OWNER,
    PAGE_FOLDERS,
    PROPOSALS,
    PROPOSALS_FILES,
    RETIRED,
    ROOT_FILES,
    Loop,
    Page,
    Proposal,
    Question,
    WikiLoop,
    citations,
    file_proposals,
    pages,
    parse_loop,
    parse_question,
    read_loops,
    read_proposals,
    read_retired,
    slugify,
)
from pa_core.owner import Owner


class _Outcome(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate: str
    """The id of the candidate it judges."""


class Applied(_Outcome):
    """L0 settled the candidate, so the session fixed the wiki."""

    outcome: Literal["applied"]
    pages: tuple[str, ...]
    """Every page it changed for this candidate, relative to the wiki; a page merged away or
    retired included."""
    retired: tuple[str, ...] = ()
    """The slugs of the pages it retired (`pa_core.librarian.retirement`): each one a page
    the session emptied, for the host to remove and list in `retired.md`."""


class Proposed(_Outcome):
    """L0 can't settle the candidate and the owner's knowledge would, so the session asks: it
    names a proposal that is open in `proposals.md`.

    With no candidate it is the run's template suggestion: an extra outcome, at most one a
    run, naming a proposal the run added that no candidate's outcome names.
    """

    candidate: str | None = None
    outcome: Literal["proposed"]
    proposal: str
    """The proposal's id, such as `P12`. Several candidates may be gathered into one."""


class Dismissed(_Outcome):
    """The candidate isn't a problem; nothing changed for it."""

    outcome: Literal["dismissed"]
    no_room: bool = False
    """Whether it was set aside only because the run had no proposal left to give it: the
    session would have proposed it. The host doesn't remember such a dismissal, so the next
    run is offered the candidate again (`pa_core.librarian.candidates`)."""


type Outcome = Annotated[Applied | Proposed | Dismissed, Field(discriminator="outcome")]
"""What a dreaming session did about one candidate."""


class Outcomes(BaseModel):
    """What a dreaming session's final message carries: one outcome per candidate."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    outcomes: tuple[Outcome, ...]


@dataclass(frozen=True)
class DreamingOutcome:
    """What a dreaming run did: nothing (no candidates), or judge them and commit."""

    candidates: tuple[Candidate, ...] = ()
    """The candidates the run offered its session."""
    outcomes: tuple[Outcome, ...] = ()
    """The session's outcome for each candidate, in the candidates' order."""
    suggestion: Proposed | None = None
    """The run's template suggestion, if it made one: the extra outcome with no candidate."""
    commit: str | None = None
    sessions: tuple[tuple[Phase, SessionResult], ...] = ()
    """The run's one session, as a librarian run lists its own."""
    warnings: tuple[Finding, ...] = ()
    """Lint's warnings about the wiki as committed."""
    held_back: int = 0
    """How many candidates the wiki had that the run wasn't offered, because its history
    holds them back (`pa_core.librarian.candidates`). A run with no candidates and some held
    back had nothing to judge, in a wiki that still has what an earlier run flagged."""
    left_over: int = 0
    """How many more it had that the run wasn't offered because of the cap on a run's
    candidates: they wait for the next run."""

    @property
    def counts(self) -> dict[str, int]:
        """How many candidates got each outcome, by the outcome's name, in `OUTCOMES`' order:
        what the commit message, the status, and the run log record of a run."""
        given = Counter(outcome.outcome for outcome in self.outcomes)
        return {str(name): given[name] for name in OUTCOMES}


DREAMING_VERSION_FIELD = "Dreaming-Version"
"""The dreaming commit's field holding the version of the librarian that dreamed, beside the
carried `Librarian-Version`: the librarian whose runs built the wiki."""
CANDIDATES_FIELD = "Dreaming-Candidates"
OUTCOMES = tuple(OutcomeName)
"""Every outcome a candidate can get, in the order the commit message counts them (each as
`Dreaming-<Outcome>`). The session's outcomes (`Applied`, `Proposed`, `Dismissed`) name
theirs by the same values."""
SUGGESTION_FIELD = "Dreaming-Template-Suggestion"
"""The dreaming commit's field holding the id of the proposal that is the run's template
suggestion, when it made one."""
CANDIDATES_HEADING = "Candidates:"
"""What opens the commit message's paragraph listing each candidate with its outcome."""


@dataclass(frozen=True)
class ProposalCaps:
    """How much dreaming may ask of the owner, so that the list stays answerable."""

    new: int = 5
    """The most proposals one run may add."""
    open: int = 15
    """The most proposals that may be open at once: a run adds none past it."""

    def room(self, open_now: int) -> int:
        """How many proposals a run may add when `open_now` are open already."""
        return max(0, min(self.new, self.open - open_now))


PROPOSAL_CAPS = ProposalCaps()
"""The caps on a run's proposals, unless configured otherwise: 5 new, and 15 open."""


@dataclass(frozen=True)
class DreamingSettings:
    """What a dreaming run goes by, unless configured otherwise: what its candidates are
    measured against, how many it is offered, and how much it may ask of the owner."""

    page_threshold: int = PAGE_THRESHOLD
    """The distinct days a slug is linked on before it should have a page, as a librarian
    run's lint has it."""
    loop_age_days: int = LOOP_AGE_DAYS
    """How long a loop may stay open before it's flagged, as a librarian run's lint has it."""
    stale_later_days: int = STALE_LATER_DAYS
    quiet_days: int = QUIET_DAYS
    fact_recheck_days: int = FACT_RECHECK_DAYS
    fact_near_days: int = FACT_NEAR_DAYS
    fact_old_days: int = FACT_OLD_DAYS
    """These five are as `Thresholds` describes them."""
    candidate_cap: int = CANDIDATE_CAP
    """The most candidates a run is offered; the rest wait for the next run."""
    proposal_caps: ProposalCaps = PROPOSAL_CAPS
    """The most proposals a run may add, and the most that may be open at once."""

    def thresholds(self, today: date) -> Thresholds:
        """What the candidates of a run told the day is `today` are measured against."""
        return Thresholds(
            today,
            self.page_threshold,
            self.loop_age_days,
            stale_later_days=self.stale_later_days,
            quiet_days=self.quiet_days,
            fact_recheck_days=self.fact_recheck_days,
            fact_near_days=self.fact_near_days,
            fact_old_days=self.fact_old_days,
        )


DREAMING_SETTINGS = DreamingSettings()
"""What a dreaming run goes by, unless configured otherwise."""


def run_dreaming(
    *,
    store: L0Store,
    owner: Owner,
    repository: WikiRepository,
    runner: SessionRunner,
    librarian: Librarian,
    now: datetime,
    settings: DreamingSettings = DREAMING_SETTINGS,
    facts: ExternalFacts = NO_FACTS,
    question_caps: QuestionCaps = QUESTION_CAPS,
) -> DreamingOutcome:
    """Runs dreaming once over the wiki as last committed, and commits what it changed.

    `now` is what the session is told the current time is, and what the candidates are
    measured against, by `settings`. `facts` are the research log's answers, which lint holds
    the wiki's fact lines to, and which give each fact's question. The session may ask
    questions within `question_caps`, as consolidation may. With no candidates it does
    nothing. Raises
    LibrarianRunError when the run fails, after restoring the wiki.
    """
    tree = repository.tree
    sessions: list[tuple[Phase, SessionResult]] = []
    try:
        # Whatever an interrupted run left behind goes before this one starts.
        repository.discard()
        # A wiki in the old layout is in the new one before its candidates are flagged, and
        # before lint or the session reads it.
        file_proposals(tree)
        thresholds = settings.thresholds(now.date())
        l0 = L0Metadata.of(store.envelopes())
        offer = candidates(
            tree,
            l0=l0,
            owner=owner,
            thresholds=thresholds,
            history=dreaming_history(repository, now),
            cap=settings.candidate_cap,
            facts=facts,
        )
        offered, waiting = offer.offered, len(offer.held_back)
        if not offered:
            # A run with nothing to judge commits nothing: the wiki stays as last committed,
            # the old layout included, for the next run that has something to commit.
            repository.discard()
            return DreamingOutcome(held_back=waiting)
        linter = partial(lint, l0=l0, owner=owner, thresholds=thresholds, facts=facts)
        committed = Committed(linter(tree).errors)
        result, outcomes, suggestion = _dream(
            offered,
            tree,
            runner,
            now,
            linter,
            committed,
            settings.proposal_caps,
            question_caps,
            l0,
            owner,
        )
        sessions.append((Phase.DREAMING, result))
        # Filed again before the last lint, as every run is. The session's own lint let no
        # answered line and no section heading stand, so this moves nothing of the session's.
        file_proposals(tree)
        rewrite_alias_links(tree)
        write_index(tree)
        report = linter(tree)
        # An error the last commit already had isn't this run's: it is committed again as it
        # was, for the next librarian run.
        caused = [error for error in report.errors if not committed.had(error)]
        if caused:
            raise LibrarianRunError(
                f"the wiki has {len(caused)} lint errors:\n" + findings_text(caused)
            )
        carried = last_run_fields(repository)
        judged = DreamingOutcome(
            candidates=offered,
            outcomes=outcomes,
            suggestion=suggestion,
            sessions=tuple(sessions),
            warnings=report.warnings,
            held_back=waiting,
            left_over=len(offer.left_over),
        )
        commit = repository.commit(dreaming_commit_message(judged, carried, librarian, now))
    except LibrarianRunError as error:
        repository.discard()
        raise LibrarianRunError(
            f"{error}\nThe dreaming run was discarded: the wiki is as last committed.",
            sessions=[*sessions, *error.sessions],
        ) from error
    except BaseException:
        repository.discard()
        raise
    return replace(judged, commit=commit)


@dataclass(frozen=True)
class CandidateCounts:
    """What a dreaming run over a wiki would find, in counts alone: nothing here names a
    page, a slug, or what a candidate is about."""

    flagged: Mapping[str, int]
    """How many candidates are flagged of each kind that has any, in the order the kinds are
    offered in, whether or not a run would be offered them."""
    offered: int
    """How many of them a run now would be offered."""
    held_back: int
    """How many dreaming's memory holds back."""
    left_over: int
    """How many a run now would leave over the cap."""
    cap: int
    unengaged_without_loops: Mapping[str, int]
    """How many pages the owner never engaged with have nothing owed over them, by page type
    (`pa_core.librarian.candidates.unengaged_without_loops`)."""


def count_candidates(
    *,
    store: L0Store,
    owner: Owner,
    repository: WikiRepository,
    now: datetime,
    settings: DreamingSettings = DREAMING_SETTINGS,
    facts: ExternalFacts = NO_FACTS,
) -> CandidateCounts:
    """Counts what a dreaming run told that `now` is the time would find in the wiki as it
    is, by the `settings`, the research log's `facts`, and the memory `run_dreaming` goes by.
    It runs no session and
    changes nothing: the counts are what a session that may not read the wiki can report of
    it, before a run and after."""
    thresholds = settings.thresholds(now.date())
    l0 = L0Metadata.of(store.envelopes())
    offer = candidates(
        repository.tree,
        l0=l0,
        owner=owner,
        thresholds=thresholds,
        history=dreaming_history(repository, now),
        cap=settings.candidate_cap,
        facts=facts,
    )
    flagged = Counter(str(candidate.kind) for candidate in offer.flagged)
    return CandidateCounts(
        flagged={str(kind): flagged[kind] for row in ORDER for kind in row if flagged[kind]},
        offered=len(offer.offered),
        held_back=len(offer.held_back),
        left_over=len(offer.left_over),
        cap=settings.candidate_cap,
        unengaged_without_loops=unengaged_without_loops(repository.tree, l0=l0, owner=owner),
    )


def _dream(
    offered: Sequence[Candidate],
    tree: Path,
    runner: SessionRunner,
    now: datetime,
    linter: Linter,
    committed: Committed,
    caps: ProposalCaps,
    question_caps: QuestionCaps,
    l0: L0Metadata,
    owner: Owner,
) -> tuple[SessionResult, tuple[Outcome, ...], Proposed | None]:
    """Runs the dreaming session over `offered`, and returns its result, its outcomes, in the
    candidates' order, and its template suggestion, if it made one. The loops it closes are
    held to `l0`, for `owner` (`_closure_problems`), and the questions it asks to
    `question_caps` (`lookups.cap_problems`)."""
    before = tree_state(tree)
    asked = asked_questions(tree)
    was = pages(tree)
    facts_were = placed_facts(tree)
    loops_were = read_loops(tree)
    as_found = read_proposals(tree)
    retirements = _Retirements(tree, before, now.date())
    merges = _Merges(tree, before)

    def require_bounds() -> None:
        after = tree_state(tree)
        # A change to the answered page is no change out of bounds: the session is resumed
        # to put it back (`lint_with_answered_page`).
        outside = [
            path
            for path in changed_paths(before, after)
            if path.partition("/")[0] not in PAGE_FOLDERS and path not in ROOT_FILES
        ]
        if retirements.changed_by_session(after):
            outside = sorted([*outside, RETIRED])
        if outside:
            raise LibrarianRunError(
                f"the dreaming session changed {', '.join(outside)}, outside the pages; "
                f"dreaming may change only pages, in {', '.join(f'{f}/' for f in PAGE_FOLDERS)}, "
                f"{OWN_TASKS}, and {PROPOSALS}"
            )

    def carry_out(attempt: SessionResult) -> tuple[Outcome, ...] | Refused:
        """Carries out the merges an attempt left and the retirements its outcomes report, in
        place of those of the attempt before it, and returns the outcomes, or what's wrong
        with them and with the proposals the attempt left."""
        # Everything the host did for the attempt before is undone before anything of this
        # one is looked for: a page removed as retired is an emptied file again, or a merge
        # of it would go unseen. So every attempt is checked as the first is, the wiki as
        # last committed against the wiki as the session left it.
        retirements.undo()
        merges.remove()
        left = read_proposals(tree)
        problems = _proposal_problems(as_found, left, caps)
        try:
            outcomes = _reported(attempt.final_message)
        except InvalidOutcomesError as error:
            return Refused((*error.problems, *problems))
        problems += retirements.carry_out(outcomes)
        problems += _closure_problems(was, pages(tree), l0, owner)
        # The bounds held, so everything changed in a folder is a page; a page merged away or
        # retired is gone by now, and gone is changed. The own-tasks file is claimed as a page
        # is: it changes only to settle a candidate.
        changed = [
            path
            for path in changed_paths(before, tree_state(tree))
            if "/" in path or path == OWN_TASKS
        ]
        try:
            check_outcomes(
                outcomes,
                offered,
                changed,
                merged=merges.merged,
                open_ids=[proposal.id for proposal in left if proposal.is_open],
                added=[proposal.id for proposal in _added(as_found, left)],
            )
        except InvalidOutcomesError as error:
            return Refused((*error.problems, *problems))
        problems += _room_problems(outcomes, as_found, left, caps)
        problems += _placement_problems(outcomes, offered, loops_were, read_loops(tree))
        problems += _lookup_problems(outcomes, offered, was, pages(tree), now.date())
        applied = [o for o in outcomes if isinstance(o, Applied)]
        claimed = {page for o in applied for page in o.pages}
        # A retired page left out of `pages` is a problem to resume for, above; it is claimed.
        claimed |= {f"{f}/{slug}.md" for o in applied for slug in o.retired for f in PAGE_FOLDERS}
        unclaimed = [path for path in changed if path not in claimed]
        if unclaimed:
            raise LibrarianRunError(
                f"the dreaming session changed {', '.join(unclaimed)}, which no outcome claims; "
                "dreaming may change a page only to settle a candidate, and its applied "
                "outcome names it"
            )
        strays = _asked_elsewhere(applied, offered, was, pages(tree))
        if strays:
            raise LibrarianRunError(
                f"the dreaming session changed the questions on {', '.join(strays)}, which no "
                "candidate it applied is about; dreaming asks or rewords a question only on a "
                "page of a candidate it settles, and that candidate's applied outcome names it"
            )
        return Refused(problems) if problems else outcomes

    def its_own(finding: Finding) -> bool:
        """Dreaming may change only pages and the proposals, so it's judged only on the errors
        in them, and of those only on the ones its run caused. An error the last commit
        already had is the next librarian run's: consolidation has a rule for it, and
        dreaming has rules only for its candidates."""
        mine = in_pages(finding) or finding.path in PROPOSALS_FILES
        return mine and not committed.had(finding)

    def lint_with_answered_page(tree: Path) -> LintReport:
        """The run's lint of the wiki, and the host's checks of the answered page, which the
        session may not change, of the fact lines, which it may not write, and of the questions
        it asked against the caps, as findings of the same kind: the session is resumed to put
        them right."""
        found = linter(tree)
        changed = answered_page_findings(before, tree_state(tree), instead=ONLY_ADDS)
        written = written_fact_findings(facts_were, pages(tree))
        capped = [
            Finding(past.path, problem, past.line)
            for past, problem in cap_problems(asked, asked_questions(tree), question_caps)
        ]
        return replace(found, errors=(*found.errors, *changed, *written, *capped))

    result, outcomes = run_reporting_session(
        Phase.DREAMING,
        dreaming_prompt(
            offered,
            runner.paths,
            room=question_room(len(waiting_questions(asked)), question_caps),
        )
        + "\n"
        + proposals_prompt(as_found, caps, runner.paths)
        + "\n"
        + retired_prompt(read_retired(tree), runner.paths),
        require_bounds,
        its_own,
        tree,
        runner,
        now,
        lint_with_answered_page,
        committed,
        act_on_report=carry_out,
        reminder=OUTCOMES_REMINDER,
    )
    judged = {outcome.candidate: outcome for outcome in outcomes}
    suggestion = judged.get(None)
    return (
        result,
        tuple(judged[candidate.id] for candidate in offered),
        suggestion if isinstance(suggestion, Proposed) else None,
    )


class _Merges:
    """The host's side of the merges a dreaming session makes: removing each page merged away
    (`pa_core.librarian.session.merged_pages`), and keeping which they were, for the outcomes
    to be checked against (`check_outcomes`).

    Like a retirement, a merge the host carried out for one attempt is undone before the
    next: a page it removed is an emptied file again. So what is committed follows from the
    wiki as the session left it, and a session resumed to take a merge back finds its page
    where it emptied it. Left emptied with its name off the other page's aliases, it fails
    lint, as any emptied file does.

    The retirements of the attempt before are undone first (`_Retirements.undo`), since a
    merged page is looked for among the files: a page the host removed as retired, whose
    name a resumed session then gives another page as an alias, is merged away all the same.
    """

    def __init__(self, tree: Path, before: Mapping[str, tuple[str, ...]]) -> None:
        """Over the wiki at `tree`, whose state as last committed is `before` (`tree_state`)."""
        self._tree, self._before = tree, before
        self._removed: list[Path] = []
        """The emptied pages the host removed for the last attempt."""
        self.merged: Mapping[str, tuple[str, ...]] = {}
        """The pages the last attempt merged away that the wiki had as last committed, each
        with the pages it was merged into, by their paths."""

    def remove(self) -> None:
        """Removes the pages the session's last attempt merged away, after putting back those
        removed for the attempt before it, unless the session has written them again."""
        _put_back(self._removed)
        found = remove_merged_pages(self._tree)
        self._removed = [self._tree / path for path in found]
        self.merged = {path: into for path, into in found.items() if path in self._before}


def _put_back(removed: Sequence[Path]) -> None:
    """Makes each emptied page the host `removed` for a session's last attempt an emptied
    file again, unless the session has written it back."""
    for file in removed:
        if not file.exists():
            file.write_bytes(b"")


class _Retirements:
    """The host's side of the retirements a dreaming session reports
    (`pa_core.librarian.retirement`): removing each retired page, and keeping `retired.md`.

    The session's file tools can't remove a file, so it retires a page as it merges one away,
    by writing it with nothing in it, and an applied outcome names its slug as retired. Only
    an emptied page whose slug an outcome names goes; any other emptied file stays for lint
    to fail, as after a merge.

    The host does this after each of the session's attempts, before lint, so that lint sees
    the wiki as it would be committed: a link to a slug the run retires is good at once. Each
    attempt first undoes what was done for the one before, so what is committed follows from
    the wiki as the session left it and the outcomes of its last message, and from nothing an
    earlier message said.
    """

    def __init__(self, tree: Path, before: Mapping[str, tuple[str, ...]], today: date) -> None:
        """Over the wiki at `tree`, whose state as last committed is `before` (`tree_state`),
        for a run told the day is `today`."""
        self._tree, self._before, self._today = tree, before, today
        self._was = pages(tree)
        """The pages as last committed."""
        is_file = before.get(RETIRED, ("",))[0] == "file"
        self._listed = (tree / RETIRED).read_bytes() if is_file else None
        """`retired.md` as last committed, when it was a file."""
        self._left = before.get(RETIRED)
        """`retired.md`'s state as the host last left it."""
        self._removed: list[Path] = []
        """The emptied pages the host removed for the last attempt."""

    def changed_by_session(self, after: Mapping[str, tuple[str, ...]]) -> bool:
        """Whether `retired.md` in `after`, the wiki's state as an attempt left it, isn't as the
        host left it: the file is the host's, and no session may write it."""
        return after.get(RETIRED) != self._left

    def undo(self) -> None:
        """Puts the wiki back as the session left it: each page removed for the last attempt
        is an emptied file again, unless the session has written it back, and `retired.md`
        is as last committed."""
        _put_back(self._removed)
        self._removed.clear()
        if self._listed is not None:
            (self._tree / RETIRED).write_bytes(self._listed)
        elif RETIRED not in self._before:
            (self._tree / RETIRED).unlink(missing_ok=True)
        self._left = self._before.get(RETIRED)

    def carry_out(self, reported: Sequence[Outcome]) -> list[str]:
        """Removes the pages the `reported` outcomes retire, brings `retired.md` up to date
        with them, and returns what's wrong with the retirements the host can't carry out.

        A retirement can't be carried out when its slug had no page as last committed, when
        the page still has content, when the page held an open loop that no page holds now,
        open or closed, and when an open loop names the slug as a party: one on any page as
        the session left the wiki, or one on any page as last committed that no page now
        holds closed as its line stood. A loop is never dropped with its page, though it may
        move to the page it belongs on; and a loop's party is never retired, wherever the
        loop is, nor made retirable by rewriting the loop, since a loop keeps its parties
        until an episode closes it. The page of such a retirement stays as the session left
        it. A retired page its outcome doesn't name among its `pages` goes, and is a problem
        too.
        """
        problems: list[str] = []
        retiring: list[str] = []
        left = pages(self._tree)
        loops = [loop for page in left for loop in page.loops]
        carried = [set(loop.citations) for loop in loops]
        closed = [replace(loop, closed=None) for loop in loops if not loop.is_open]
        owed = open_loop_holders(left)
        for outcome in reported:
            if not isinstance(outcome, Applied):
                continue
            for slug in outcome.retired:
                found = self._retire(slug, carried, owed.get(slug, ()), closed)
                if isinstance(found, str):
                    problems.append(f"{outcome.candidate} retires `{slug}`, {found}")
                    continue
                retiring.append(slug)
                for path in found:
                    if path not in outcome.pages:
                        problems.append(
                            f"{outcome.candidate} retires `{slug}`, but doesn't name {path} "
                            "among its `pages`: an applied outcome names every page changed "
                            "for it, a retired one included"
                        )
        update_retired(self._tree, today=self._today, retiring=retiring)
        self._left = tree_state(self._tree).get(RETIRED)
        return problems

    def _retire(
        self, slug: str, carried: Sequence[set[str]], owed: Sequence[str], closed: Sequence[Loop]
    ) -> list[str] | str:
        """Removes the emptied pages of `slug`, and returns their paths; or, when the
        retirement can't be carried out, why not. `carried` is the opening citations of each
        loop the wiki's pages hold now, `owed` the pages now holding an open loop that names
        `slug` as a party, and `closed` each loop they now hold closed, as it was while
        open."""
        paths = [path for folder in PAGE_FOLDERS if (path := f"{folder}/{slug}.md") in self._before]
        if not paths:
            return (
                "which had no page when this run started: `retired` lists the slug of each "
                "page you emptied to retire it"
            )
        emptied = [path for path in paths if not _has_content(self._tree / path)]
        if not emptied:
            return (
                f"but {paths[0]} still has content: retire a page by writing it with no "
                "content at all, and the host removes it"
            )
        for page in self._was:
            for line, _ in _open_loops(page) if page.path in emptied else ():
                if not any(set(citations(line)) <= held for held in carried):
                    return (
                        f"but {page.path} held an open loop that is now on no page: `{line}`. "
                        "A page with an open loop is never retired: write the page back as it "
                        "was and propose or dismiss the candidate, or move the loop to the "
                        "page it belongs on"
                    )
        if owed:
            return (
                f"but an open loop on {', '.join(dict.fromkeys(owed))} names it as a party. A "
                f"loop's party is never retired: write {emptied[0]} back as it was and propose "
                "or dismiss the candidate"
            )
        for page in self._was:
            for line, loop in _open_loops(page):
                if slug in (loop.owed_by, loop.owed_to) and loop not in closed:
                    return (
                        f"but an open loop on {page.path} named it as a party when this run "
                        f"started, and no page holds that loop closed now: `{line}`. A loop's "
                        "party is never retired, and a loop keeps its parties: write the loop "
                        f"back as it was, and {emptied[0]} too, and propose or dismiss the "
                        "candidate"
                    )
        for path in emptied:
            file = self._tree / path
            if file.is_file():
                file.unlink()
                self._removed.append(file)
        return emptied


def _has_content(file: Path) -> bool:
    return file.is_file() and bool(file.read_bytes().strip())


def _open_loops(page: Page) -> list[tuple[str, Loop]]:
    """`page`'s open loops, each with its line as written."""
    return [(line, loop) for line, loop in _loop_lines(page) if loop.is_open]


def _loop_lines(page: Page) -> list[tuple[str, Loop]]:
    """`page`'s loops, open and closed, each with its line as written."""
    section = page.section(OPEN_LOOPS)
    return [
        (line, loop)
        for _, line in (section.lines if section else ())
        if (loop := parse_loop(line)) is not None
    ]


def _closure_problems(
    was: Sequence[Page], left: Sequence[Page], l0: L0Metadata, owner: Owner
) -> list[str]:
    """What's wrong with the loops a dreaming session closed, between the pages as last
    committed (`was`) and as it left them (`left`): each closure of a loop another party owes
    `owner` that cites no episode showing the thing was done, by `l0`.

    The host can't read an episode, so it holds a closure to what the metadata can show:
    that the party owing the thing is among a closing episode's participants, by the emails
    or domains its page lists, or that the episode is one of the owner's own notes,
    exchanges, or check-offs, where the owner says what happened. One such episode among those
    cited is enough. Any other can only imply the thing was done (a date set, a plan made, a
    later step), and a closed loop is never a candidate again, so nothing would revisit it. A
    closure that is right is refused too when the host can't tell the party is in it (a
    carrier's notice, a reply from an address the page doesn't list, a party with no page):
    its loop stays open, which is the safe side.

    Only the closures the run made are held to this (`_closures_made`): one the wiki
    already had is a librarian run's, which an episode from anyone may settle. A loop the
    owner owes, or one between two other parties, isn't held to it either.
    """
    owners_word = l0.owners_own_word(owner)
    problems: list[str] = []
    for path, line, loop in _closures_made(was, left):
        if loop.closed is None or loop.owed_by == OWNER or loop.owed_to != OWNER:
            continue
        parties = _pages_of(loop.owed_by, was, left)
        if any(
            episode in owners_word
            or _takes_part(parties, l0.participants.get(episode, frozenset()))
            for episode in loop.closed.citations
        ):
            continue
        cited = " ".join(f"[ep:{episode}]" for episode in loop.closed.citations)
        problems.append(
            f"{path} closes a loop [[{loop.owed_by}]] owes the owner, citing {cited}, but a "
            "loop another party owes is closed only by an episode that has "
            f"[[{loop.owed_by}]] among its participants, by the emails or domains its page "
            "lists, or that is the owner's own note, chat, or check-off. An episode that "
            "follows from the act (a date set, a plan made, a later step) doesn't show the "
            "thing was done. "
            f"Write the loop back open, as `{_reopened(line)}`, and dismiss or propose its "
            "candidate"
        )
    return problems


def _closures_made(was: Sequence[Page], left: Sequence[Page]) -> list[tuple[str, str, Loop]]:
    """The closed loops a dreaming session made, between the pages as last committed (`was`)
    and as it left them (`left`), each with its page's path and its line as written.

    A closed loop that stands exactly as the wiki had it, on whatever page, isn't the run's.
    Of the others, a loop the wiki held open with the same line is one the run closed. The
    rest may be closures the wiki had that the session reworded or dated again: as many as
    the wiki had of the loops the same episodes opened that no longer stand as they did.
    Any more are the run's own: a loop it reworded as it closed it, or one it added closed.
    """
    before = [loop for page in was for loop in page.loops]
    stood = Counter(loop for loop in before if not loop.is_open)
    were_open = {loop for loop in before if loop.is_open}
    edited = Counter(frozenset(loop.citations) for loop in before if not loop.is_open)
    made: list[tuple[str, str, Loop]] = []
    unsure: dict[frozenset[str], list[tuple[str, str, Loop]]] = defaultdict(list)
    for page in left:
        for line, loop in _loop_lines(page):
            if loop.is_open:
                continue
            opened_by = frozenset(loop.citations)
            if stood[loop] > 0:
                stood[loop] -= 1
                edited[opened_by] -= 1
            elif replace(loop, closed=None) in were_open:
                made.append((page.path, line, loop))
            else:
                unsure[opened_by].append((page.path, line, loop))
    for opened_by, found in unsure.items():
        made += found[max(edited[opened_by], 0) :]
    return made


def _pages_of(slug: str, was: Sequence[Page], left: Sequence[Page]) -> list[Page]:
    """The pages of the party a loop links as `slug`: the page of that slug as the session
    left it, any page it left that has the slug as an alias (which took the name in a merge,
    before the host rewrites the link), and the page of that slug as last committed (which
    the run may have retired or merged away)."""
    return [
        *(page for page in left if page.slug == slug or slug in map(slugify, page.aliases)),
        *(page for page in was if page.slug == slug),
    ]


def _takes_part(parties: Sequence[Page], participants: Collection[str]) -> bool:
    """Whether one of the `parties`' pages lists one of `participants`, an episode's
    addresses: a person's by its `emails`, an organization's by its `domains`, whose
    subdomains are its own too (`identity.py`). A party with no page, or whose pages list
    nothing, is in no episode the host can tell."""
    domains = {address.rpartition("@")[2] for address in participants}
    for page in parties:
        listed = {identifier.strip().lower() for identifier in page.identifiers}
        if page.page_type is ORGANIZATION:
            if any(d == own or d.endswith(f".{own}") for d in domains for own in listed):
                return True
        elif not listed.isdisjoint(participants):
            return True
    return False


def _reopened(line: str) -> str:
    """A closed loop's `line` as it would stand open: unchecked, without its closure."""
    return line.replace("- [x]", "- [ ]", 1).rpartition(" · closed ")[0]


ONLY_ADDS = (
    f"A dreaming run only adds proposals, as lines of `{PROPOSALS}`, and reads the answered "
    "page to ask nothing twice"
)
"""What dreaming does about the proposals, in place of writing the answered page."""


def _added(as_found: Sequence[Proposal], left: Sequence[Proposal]) -> list[Proposal]:
    """The proposals in `left`, both files as a session left them, that weren't in
    `as_found`, both files as the session found them, the host having filed them first
    (`read_proposals`): each one whose id is new, and each one given the id of a proposal
    that still stands as it was, in either file. The second is an id given out again, which
    `_proposal_problems` refuses."""
    was = {proposal.id: proposal for proposal in as_found}
    stands = {name for name, proposal in was.items() if proposal in left}
    return [
        proposal
        for proposal in left
        if proposal.id not in was or (proposal.id in stands and proposal != was[proposal.id])
    ]


def _proposal_problems(
    as_found: Sequence[Proposal], left: Sequence[Proposal], caps: ProposalCaps
) -> list[str]:
    """What's wrong with how a dreaming session changed the proposals, from `as_found` (as
    the session found them) to `left` (as it left them), whatever its outcomes say. Each is
    the proposals of both files together (`read_proposals`): a proposal is in one of them, or
    it is gone.

    A dreaming run only adds proposals: every proposal that was there is there still, in one
    file or the other, exactly as it was. What it adds is numbered above every id either file
    holds, so an id is never reused, and stays within `caps`.
    """
    problems: list[str] = []
    now: dict[str, list[Proposal]] = defaultdict(list)
    for proposal in left:
        now[proposal.id].append(proposal)
    for was in as_found:
        if was not in now.get(was.id, ()):
            problems.append(
                f"{was.id} was {'changed' if was.id in now else 'removed'}: a dreaming run only "
                f"adds proposals. Put its line back as it was: `{was.line}`"
            )
    highest = max((proposal.number for proposal in as_found), default=0)
    added = _added(as_found, left)
    for proposal in added:
        if proposal.number <= highest:
            problems.append(
                f"{proposal.id} is new, but ids up to P{highest} have been given out: an id is "
                f"never reused, so number new proposals from P{highest + 1}"
            )
    if len(added) > caps.new:
        problems.append(
            f"this run adds {len(added)} proposals, more than the {caps.new} a run may add: "
            f"keep the {caps.new} most useful to the owner, and dismiss the other candidates, "
            'each with `"no_room": true`'
        )
    still_open = sum(proposal.is_open for proposal in left)
    if added and still_open > caps.open:
        were_open = sum(proposal.is_open for proposal in as_found)
        problems.append(
            f"{still_open} proposals would be open, more than the {caps.open} that may be open "
            f"at once: {were_open} were open already, so add at most "
            f"{max(0, caps.open - were_open)}, and dismiss the other candidates, each with "
            '`"no_room": true`'
        )
    return problems


def _room_problems(
    outcomes: Sequence[Outcome],
    as_found: Sequence[Proposal],
    left: Sequence[Proposal],
    caps: ProposalCaps,
) -> list[str]:
    """What's wrong with the candidates a session dismissed for lack of room (`no_room`),
    given the proposals as the session found them (`as_found`) and as it left them (`left`):
    there is none while the run may still add a proposal within `caps`. Such a dismissal
    isn't remembered, so it must be what it says."""
    were_open = sum(proposal.is_open for proposal in as_found)
    room = caps.room(were_open) - len(_added(as_found, left))
    if room <= 0:
        return []
    return [
        f"{outcome.candidate} is dismissed for lack of room, but this run may still add {room} "
        "proposals: propose it, or dismiss it without `no_room` if it isn't worth asking"
        for outcome in outcomes
        if isinstance(outcome, Dismissed) and outcome.no_room
    ]


def _placement_problems(
    outcomes: Sequence[Outcome],
    offered: Sequence[Candidate],
    were: Sequence[WikiLoop],
    left: Sequence[WikiLoop],
) -> list[str]:
    """What's wrong with the undated loops a session reports as applied, among the candidates
    it was `offered`, given the wiki's loops as last committed (`were`) and as it left them
    (`left`): each one it left with neither a due date nor an estimate, or took out.

    An applied `loop-undated` candidate is a loop placed in time: it has an estimate now, or
    a date an episode gave, or it is closed, which `_closure_problems` holds to its own rule.
    A loop is told by the episodes its line cites, and several may cite the same ones (two
    things asked in one email), so they are counted: of the loops citing a candidate's
    episodes, as many more are placed as its candidates are applied. A citation the session
    added to the line (the owner's chat giving a horizon) leaves it the same loop.
    """
    undated = {c.id: c for c in offered if c.kind is CandidateKind.LOOP_UNDATED}
    reported: dict[frozenset[str], list[Candidate]] = defaultdict(list)
    for outcome in outcomes:
        if isinstance(outcome, Applied) and outcome.candidate in undated:
            candidate = undated[outcome.candidate]
            reported[frozenset(candidate.episodes)].append(candidate)
    problems: list[str] = []
    for episodes, about in reported.items():
        unplaced = len(about) - (_placed(left, episodes) - _placed(were, episodes))
        if unplaced <= 0:
            continue
        held = ", ".join(dict.fromkeys(candidate.path for candidate in about))
        cited = " ".join(f"[ep:{episode}]" for episode in about[0].episodes)
        if len(about) == 1:
            said = f"{about[0].id} is applied, but the loop it is about, which {held} held "
            said += f"citing {cited}, still has"
        else:
            said = f"{' and '.join(candidate.id for candidate in about)} are applied, but of the "
            said += f"{len(about)} loops they are about, which {held} held citing {cited}, "
            said += f"{unplaced} still {'has' if unplaced == 1 else 'have'}"
        problems.append(
            f"{said} neither a due date nor an estimate, or is on no page now. An applied "
            f"`{CandidateKind.LOOP_UNDATED}` candidate leaves its loop where it was, with an "
            "estimate, written `· due ~YYYY-MM-DD` after the day it opened, or with a date an "
            "episode gives, written `· due YYYY-MM-DD`. Write it, or put the loop back as it "
            "was and dismiss the candidate"
        )
    return problems


def _lookup_problems(
    outcomes: Sequence[Outcome],
    offered: Sequence[Candidate],
    was: Sequence[Page],
    left: Sequence[Page],
    today: date,
) -> list[str]:
    """What's wrong with the lookups' candidates a session reports as applied, among those it
    was `offered`, given the pages as last committed (`was`) and as it left them (`left`), on
    a run told the day is `today`.

    An applied `fact-recheck` candidate asks its fact's question again: its fact line stands
    as it was, and the line under it is a question line asking the candidate's question in
    the same words, asked `today`, which the research step answers that night, replacing the
    fact only with a new answer. Or it removed the fact line, as for an old fact that no
    longer matters. An applied `needs-lookup` candidate takes its marked line off its page:
    reworded, which asks anew, removed, or removed with its answer written elsewhere on the
    page from an episode. Its question asked again in the same words, unmarked, is no
    rewording: it found nothing as it stands.
    """
    by_id = {candidate.id: candidate for candidate in offered}
    lines_were = {page.path: _external(page) for page in was}
    lines_left = {page.path: _external(page) for page in left}
    problems: list[str] = []
    for outcome in outcomes:
        if not isinstance(outcome, Applied):
            continue
        candidate = by_id.get(outcome.candidate)
        if candidate is None or candidate.question is None or candidate.line is None:
            continue
        stood = _line_at(lines_were.get(candidate.path, ()), candidate.line)
        if stood is None:
            continue
        if candidate.kind is CandidateKind.FACT_RECHECK:
            again = Question(candidate.question, today, ("<id>",))
            holding = [
                lines for lines in lines_left.values() if any(line == stood for _, line in lines)
            ]
            if not holding or any(_asks_under(lines, stood, again) for lines in holding):
                continue
            problems.append(
                f"{candidate.id} is applied, but {candidate.path} doesn't ask again under its "
                f"fact line: `{again.line}`, on the line under `{stood}`, in the same words, "
                "asked today, citing the episodes that make the date matter. An applied "
                f"`{CandidateKind.FACT_RECHECK}` candidate leaves the fact line as it is and "
                "asks its question again under it, or removes the fact line. Write it, or "
                "put the page back as it was and dismiss the candidate"
            )
        elif candidate.kind is CandidateKind.NEEDS_LOOKUP:
            lines = [line for _, line in lines_left.get(candidate.path, ())]
            waiting = {
                question.question
                for line in lines
                if (question := parse_question(line)) and question.no_answer is None
            }
            if stood not in lines and candidate.question not in waiting:
                continue
            problems.append(
                f"{candidate.id} is applied, but {candidate.path} still asks "
                f"`{candidate.question}` as it did, which found nothing as it stands. An "
                f"applied `{CandidateKind.NEEDS_LOOKUP}` candidate rewords the question, "
                "asked today, removes its line, or removes it and writes the answer an "
                "episode now gives where it belongs on the page. Do one, or put the line back "
                "as it was and dismiss the candidate"
            )
    return problems


def _asked_elsewhere(
    applied: Sequence[Applied],
    offered: Sequence[Candidate],
    was: Sequence[Page],
    left: Sequence[Page],
) -> list[str]:
    """The pages, as a session `left` them, holding a question line the wiki held on no page
    as last committed (`was`), each one that isn't a page of a candidate it was `offered`
    whose `applied` outcome names it: a question asked, asked again, or reworded where no
    candidate it settled is about. A line carried unchanged to another page, as a merge or a
    retirement's fold carries it, is none."""
    by_id = {candidate.id: candidate for candidate in offered}
    judged = {
        path
        for outcome in applied
        if (candidate := by_id.get(outcome.candidate)) is not None
        for path in candidate.pages
        if path in outcome.pages
    }
    stood = {line for page in was for _, line in _external(page) if parse_question(line)}
    return [
        page.path
        for page in left
        if page.path not in judged
        and any(parse_question(line) and line not in stood for _, line in _external(page))
    ]


def _external(page: Page) -> list[tuple[int, str]]:
    """The non-blank lines of `page`'s External facts section, each with its number on the
    page, in order."""
    section = page.section(EXTERNAL_FACTS)
    return list(section.lines) if section else []


def _line_at(lines: Sequence[tuple[int, str]], number: int) -> str | None:
    """The line numbered `number` among `lines`, if one is."""
    return next((line for at, line in lines if at == number), None)


def _asks_under(lines: Sequence[tuple[int, str]], fact: str, again: Question) -> bool:
    """Whether a line of `lines` that is `fact` has under it, as the section's next line, a
    question line asking `again`'s question on its day, unmarked, whatever it cites."""
    for (_, above), (_, below) in pairwise(lines):
        question = parse_question(below)
        if above == fact and question and replace(question, citations=again.citations) == again:
            return True
    return False


def _placed(loops: Sequence[WikiLoop], episodes: Collection[str]) -> int:
    """How many of `loops` that cite all of `episodes` as opening them are placed in time:
    closed, or with a due date or an estimate."""
    return sum(
        1
        for held in loops
        if set(episodes) <= set(held.loop.citations)
        and (not held.loop.is_open or held.loop.placed_by is not None)
    )


OUTCOMES_REMINDER = (
    "\nThen end your reply with the outcomes again, complete and as CLAUDE.md describes them: "
    "one for every candidate, each applied one naming every page you have changed for it in "
    "this session. The host reads only the outcomes in your last message.\n"
)
"""What ends every prompt that resumes a dreaming session, whatever it was resumed for."""


class InvalidOutcomesError(Exception):
    """A dreaming session's final message without outcomes the host can accept."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = tuple(problems)
        """Each thing wrong with them, as the session is told when it's resumed."""


_FENCED_JSON = re.compile(r"^```json[ \t]*\n(.*?)^```[ \t]*$", re.M | re.S)
_NO_OUTCOMES = (
    "your final message holds no outcomes: end it with a fenced `json` block holding "
    '`{"outcomes": [...]}`, one outcome for each candidate'
)


def _reported(message: str | None) -> tuple[Outcome, ...]:
    """The outcomes a dreaming session's final `message` carries, in its last fenced `json`
    block (or as the whole message), as reported: in the outcomes' shape, and checked against
    nothing else. Raises InvalidOutcomesError when it carries none, or they aren't in that
    shape."""
    text = (message or "").strip()
    blocks = _FENCED_JSON.findall(text)
    if not blocks and not text.startswith("{"):
        raise InvalidOutcomesError([_NO_OUTCOMES])
    try:
        return Outcomes.model_validate(json.loads(blocks[-1] if blocks else text)).outcomes
    except json.JSONDecodeError as error:
        raise InvalidOutcomesError(
            [f"your final message's outcomes aren't JSON: {error}"]
        ) from error
    except ValidationError as error:
        raise InvalidOutcomesError(
            [
                f"{'.'.join(str(part) for part in found['loc']) or 'the outcomes'}: {found['msg']}"
                for found in error.errors()
            ]
        ) from error


def check_outcomes(
    outcomes: Sequence[Outcome],
    offered: Sequence[Candidate],
    changed: Sequence[str],
    *,
    open_ids: Collection[str],
    added: Collection[str],
    merged: Mapping[str, Collection[str]],
) -> None:
    """Checks the `outcomes` a dreaming session reported (`_reported`) against the candidates
    it was `offered`, the paths it `changed`, relative to the wiki, the proposals in
    `proposals.md` as the session left it (the ids of the open ones, `open_ids`, and of those
    the session `added`), and the pages it `merged` away, each with the pages it was merged
    into.

    Raises InvalidOutcomesError unless every candidate has exactly one outcome, and none is
    for anything else but one template suggestion (a proposed outcome with no candidate); each
    applied outcome names pages, all of which changed; each proposed outcome names an open
    proposal, the suggestion one of its own that the session added; no undated loop is
    proposed, or dismissed for lack of room, since when a loop is due is never asked of the
    owner in a proposal; every proposal the
    session added is named; and every merged page is named by an applied outcome whose
    candidate is a duplicate naming it and a page it was merged into. Dreaming merges two
    pages only to settle the candidate that asks whether they are one.
    """
    problems: list[str] = []
    given = Counter(outcome.candidate for outcome in outcomes if outcome.candidate is not None)
    for candidate in offered:
        if given[candidate.id] == 0:
            problems.append(f"{candidate.id} has no outcome: every candidate gets exactly one")
        elif given[candidate.id] > 1:
            problems.append(
                f"{candidate.id} has {given[candidate.id]} outcomes: every candidate gets "
                "exactly one"
            )
    for name in sorted(given.keys() - {candidate.id for candidate in offered}):
        problems.append(f"{name} isn't one of this run's candidates")
    suggestions = [outcome for outcome in outcomes if outcome.candidate is None]
    if len(suggestions) > 1:
        problems.append(
            f"{len(suggestions)} outcomes have no candidate: a run makes at most one template "
            "suggestion, and every other outcome names its candidate"
        )
    named = {o.proposal for o in outcomes if isinstance(o, Proposed)}
    for name in added:
        if name not in named:
            problems.append(
                f"{name} is new in {PROPOSALS}, but no outcome names it: a proposal is added "
                "only for a proposed outcome, which names it"
            )
    for_candidates = {
        o.proposal for o in outcomes if isinstance(o, Proposed) and o.candidate is not None
    }
    undated = {c.id for c in offered if c.kind is CandidateKind.LOOP_UNDATED}
    for outcome in outcomes:
        if isinstance(outcome, Proposed) and outcome.candidate is None:
            if outcome.proposal not in added:
                problems.append(
                    f"the template suggestion names {outcome.proposal}, which isn't a proposal "
                    f"this run added to {PROPOSALS}"
                )
            elif outcome.proposal in for_candidates:
                problems.append(
                    f"the template suggestion names {outcome.proposal}, which a candidate's "
                    "outcome names too: a suggestion is a proposal of its own"
                )
        elif isinstance(outcome, Proposed) and outcome.proposal not in open_ids:
            problems.append(
                f"{outcome.candidate} names {outcome.proposal}, which isn't an open proposal in "
                f"{PROPOSALS}: a proposed outcome names the proposal you added for it, or "
                "the one that already asks, by its id"
            )
        if outcome.candidate in undated and (did := _asking(outcome)) is not None:
            problems.append(
                f"{outcome.candidate} is {did}, but a `{CandidateKind.LOOP_UNDATED}` candidate "
                "is never proposed: when a loop is due isn't asked of the owner in "
                f"{PROPOSALS}. Take out any proposal you added for it, and estimate it and "
                "report it applied, or dismiss it plainly and leave the loop undated"
            )
        if not isinstance(outcome, Applied):
            continue
        if not outcome.pages:
            problems.append(
                f"{outcome.candidate} is applied but names no page: an applied outcome names "
                "every page changed for it, and a candidate nothing changed for is dismissed"
            )
        for page in outcome.pages:
            if page not in changed:
                problems.append(
                    f"{outcome.candidate} names {page}, which this session didn't change: name "
                    "only pages you changed, by their paths relative to the wiki"
                )
    by_id = {candidate.id: candidate for candidate in offered}
    for path, into in merged.items():
        naming = [o for o in outcomes if isinstance(o, Applied) and path in o.pages]
        if any(
            (candidate := by_id.get(outcome.candidate)) is not None
            and candidate.kind is CandidateKind.DUPLICATE
            and path in candidate.pages
            and any(page in candidate.pages for page in into)
            for outcome in naming
        ):
            continue
        took = ", ".join(into)
        if naming:
            who = naming[0].candidate
            said = f"{who} merges {path} into {took}, but isn't a"
            then = f", and propose or dismiss {who}"
        else:
            said = (
                f"{path} was merged into {took} (it is emptied, and its name is among that "
                "page's aliases), under no"
            )
            then = ""
        problems.append(
            f"{said} `{CandidateKind.DUPLICATE}` candidate that names both pages: dreaming "
            f"merges two pages only to settle such a candidate. Write {path} back as it was, "
            f"take its name off {took}'s aliases{then}"
        )
    if problems:
        raise InvalidOutcomesError(problems)


def _asking(outcome: Outcome) -> str | None:
    """How `outcome` would have the owner asked about its candidate, if it would: it is
    proposed, or dismissed only for lack of room, which says it would have been."""
    if isinstance(outcome, Proposed):
        return "proposed"
    if isinstance(outcome, Dismissed) and outcome.no_room:
        return "dismissed for lack of room"
    return None


CANDIDATES_PROMPT_HEADING = "## Candidates"


def dreaming_prompt(offered: Sequence[Candidate], paths: SessionPaths, *, room: str) -> str:
    """What the dreaming session is asked: how many questions it may ask (`room`, a sentence
    of prose), and the candidates, as a JSON block under `CANDIDATES_PROMPT_HEADING`."""
    folders = [f"`{paths.wiki / folder}`" for folder in PAGE_FOLDERS]
    return (
        f"Phase: {Phase.DREAMING}\n\n"
        "Review the wiki, following CLAUDE.md's Dreaming section. The host has flagged the "
        f"{len(offered)} candidate problems below: judge each one against L0, and give each "
        "exactly one outcome. Read any page, any day log, and any episode you need, in "
        f"`{paths.wiki}` and `{paths.l0}`. Write only pages, in {', '.join(folders[:-1])}, and "
        f"{folders[-1]}, and `{paths.wiki / OWN_TASKS}`, and only to settle a candidate; and "
        f"`{paths.wiki / PROPOSALS}`, only to add a proposal, as the Open proposals section "
        "below says. Never change a day log, "
        f"and never write `{INDEX}`: the host generates it.\n\n"
        "End your final message with the outcomes, as CLAUDE.md describes them: the run can't "
        "be committed without one outcome for every candidate.\n\n"
        "A question you ask, ask again, or reword in other words goes on a page of a candidate "
        f"you settle, as CLAUDE.md's Dreaming section says. {room}\n\n"
        f"{CANDIDATES_PROMPT_HEADING}\n\n"
        "Each candidate has its `id`, its `kind`, the `pages` it is about (for an own task "
        f"that is on no page, `{OWN_TASKS}`), and the file "
        "(`path`, and `line` when it is on one) and `message` of what the host flagged, with "
        "paths relative to the wiki. A loop's candidate lists the `episodes` its line cites, "
        "since its line number moves as the page is edited; a slug without a page gives the "
        "`slug`; a daily note gives the `note`, the id of the episode of its latest version, "
        "and the `earlier_versions` that one supersedes, with its day's log as its `path` "
        "and no page.\n\n"
        f"```json\n{as_json([candidate.to_json() for candidate in offered])}\n```\n"
    )


NO_ROOM_SAID = 'with `"no_room": true` in its outcome, so that the next run is offered it again'
"""How a prompt says to dismiss a candidate the run has no proposal left for."""


def proposals_prompt(as_found: Sequence[Proposal], caps: ProposalCaps, paths: SessionPaths) -> str:
    """The proposals as a section of the dreaming session's prompt, under
    `PROPOSALS_HEADING`: the open ones among `as_found` (the proposals of both files, as
    the session finds them) as a JSON block, where the answered ones are, how many the run
    may add within `caps`, and the id the first one takes: one past the highest in both
    files, so that a run after every proposal is answered doesn't start again at `P1`."""
    open_now = [proposal for proposal in as_found if proposal.is_open]
    room = caps.room(len(open_now))
    first = max((proposal.number for proposal in as_found), default=0) + 1
    if room:
        may = (
            f"You may add at most {room} in this run ({len(open_now)} are open, and at most "
            f"{caps.open} may be open at once): number them from P{first}, in the order you "
            "add them, since an id is never reused. Dismiss a candidate you would have proposed "
            f"past that {NO_ROOM_SAID}."
        )
    else:
        may = (
            f"You may add none in this run: {len(open_now)} are open already, and at most "
            f"{caps.open} may be open at once. Dismiss a candidate you would have proposed "
            f"{NO_ROOM_SAID}."
        )
    return open_proposals_section(
        open_now,
        paths,
        "A candidate that one of them already asks about gets a proposed outcome naming "
        "it; never ask the same thing twice. The proposals the owner has answered are in "
        f"`{paths.wiki / ANSWERED_PROPOSALS}`, once there are any. Look there before you ask: "
        "dismiss a candidate that would ask what one of them already holds, since a declined "
        "proposal stays there. Never write that file: it is the host's alone. For any other "
        f"candidate CLAUDE.md says to propose, add a line to `{paths.wiki / PROPOSALS}`, after "
        "the proposals it holds, creating the file as `wiki-schema.md` describes it if the "
        f"wiki has none. {may} Never change or remove a proposal that is already in the file.",
    )


RETIRED_PROMPT_HEADING = "## Retired slugs"


def retired_prompt(retired: Mapping[str, date], paths: SessionPaths) -> str:
    """The retired slugs as a section of the dreaming session's prompt, under
    `RETIRED_PROMPT_HEADING`: each of `retired` with the day it was retired, as a JSON block."""
    listed = [{"slug": slug, "retired": day.isoformat()} for slug, day in retired.items()]
    return (
        f"{RETIRED_PROMPT_HEADING}\n\n"
        "The slugs whose pages earlier dreaming runs retired, each with the day it was "
        f"retired: what `{paths.wiki / RETIRED}` lists. A link to one is good, and it has no "
        "page on purpose: don't create one unless a candidate is about its slug. To retire a "
        "page in this run, follow CLAUDE.md: empty the page, and name its slug in your "
        f"outcome. Never write `{RETIRED}` yourself: the host keeps it.\n\n"
        f"```json\n{as_json(listed)}\n```\n"
    )


def dreaming_commit_message(
    outcome: DreamingOutcome, carried: Mapping[str, str], librarian: Librarian, now: datetime
) -> str:
    """A dreaming run's commit message: a summary line, each candidate with its outcome as a
    list under `CANDIDATES_HEADING`, then one `Field: value` line per fact, in the last
    paragraph, where `commit_fields` reads them.

    `carried` is the fields of the last librarian run that stands (`last_run_fields`): its
    cursor and librarian version are carried forward as they are, when it has them.
    """
    counts = outcome.counts
    fields: list[tuple[str, object]] = [
        *((key, carried[key]) for key in (CURSOR_FIELD, VERSION_FIELD) if key in carried),
        (DREAMING_VERSION_FIELD, librarian.version),
        ("Model", librarian.model),
        ("Effort", librarian.effort),
        (DREAMING_AT_FIELD, utc(now)),
    ]
    fields += session_fields(outcome.sessions)
    fields.append((CANDIDATES_FIELD, len(outcome.candidates)))
    fields += [(f"Dreaming-{name.capitalize()}", count) for name, count in counts.items()]
    if outcome.suggestion is not None:
        fields.append((SUGGESTION_FIELD, outcome.suggestion.proposal))
    fields.append(("Lint-Warnings", len(outcome.warnings)))
    summary = f"dreaming run: {len(outcome.candidates)} candidates, " + ", ".join(
        f"{count} {name}" for name, count in counts.items()
    )
    listed = [
        _listed(candidate, judged)
        for candidate, judged in zip(outcome.candidates, outcome.outcomes, strict=True)
    ]
    paragraphs = [
        summary,
        CANDIDATES_HEADING + "\n" + "\n".join(listed),
        fields_paragraph(fields),
    ]
    return "\n\n".join(paragraphs) + "\n"


def _listed(candidate: Candidate, outcome: Outcome) -> str:
    """A candidate's line in the commit message: its id, kind, and subject, then its outcome,
    an applied one with the pages it changed, a proposed one with its proposal, and one
    dismissed for lack of room saying so."""
    did = outcome.outcome
    if isinstance(outcome, Applied):
        did += ": " + ", ".join(outcome.pages)
    elif isinstance(outcome, Proposed):
        did += ": " + outcome.proposal
    elif outcome.no_room:
        did += ": " + NO_ROOM
    return f"- {candidate.id} · {candidate.kind} · {candidate.subject} · {did}"


_LISTED = re.compile(
    r"^- c\d+ · (?P<kind>[^ ·]+) · (?P<subject>.+) · (?P<outcome>"
    + "|".join(OUTCOMES)
    + r")(?:: (?P<detail>.+))?$"
)
"""A candidate's line, as `_listed` writes it."""
NO_ROOM = "no room"
"""What follows `dismissed` in the line of a candidate dismissed only for lack of room."""


def last_dreaming_at(repository: WikiRepository) -> datetime | None:
    """The time the last dreaming run that still stands was told was now (its `Dreaming-At`),
    or None for a wiki no standing run has dreamed. A reverted run doesn't count, and neither
    does a run that found no candidates, which commits nothing."""
    for commit in standing_runs(repository):
        at = commit_fields(commit.message).get(DREAMING_AT_FIELD)
        if at is not None:
            return datetime.fromisoformat(at)
    return None


def dreaming_history(repository: WikiRepository, now: datetime) -> DreamingHistory:
    """What dreaming remembers of the wiki in `repository`, for a run told that `now` is the
    time: each earlier dreaming run, newest first, with how long ago it ran, what it decided
    about each of its candidates, and what has changed since, read back from the dreaming
    commits' messages. A run's age is measured from the time it was told, never from its
    commit's date.

    Only runs that still stand are remembered (`standing_runs`): reverting a dreaming commit
    forgets what it decided, and a wiki with no history has none.
    """
    runs: list[PastRun] = []
    for commit in standing_runs(repository):
        at = commit_fields(commit.message).get(DREAMING_AT_FIELD)
        if at is None:
            continue
        listed = (_LISTED.match(line) for line in commit.message.splitlines())
        runs.append(
            PastRun(
                age=now - datetime.fromisoformat(at),
                outcomes=tuple(
                    PastOutcome(
                        identity=Identity.parse(found["kind"], found["subject"]),
                        outcome=OutcomeName(found["outcome"]),
                        proposal=found["detail"]
                        if found["outcome"] == OutcomeName.PROPOSED
                        else None,
                        no_room=found["outcome"] == OutcomeName.DISMISSED
                        and found["detail"] == NO_ROOM,
                    )
                    for found in listed
                    if found
                ),
                changed=frozenset(repository.changed_since(commit.id)),
            )
        )
    return DreamingHistory(tuple(runs))
