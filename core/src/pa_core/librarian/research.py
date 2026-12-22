"""The research step: the wiki's waiting questions sent to the web, and the answers recorded on
their pages as external facts, in one commit of the host's own (spec #184, ADR-0012).

The step sits beside the dreaming run (`pa_core.librarian.dreaming`) and reuses its parts: the
wiki as last committed, lint, one commit that carries the librarian's cursor and version
forward, and the wiki back at its last commit if anything fails. No librarian session runs in
it. What to send and what recording does are the Lookups module's rules
(`pa_core.librarian.lookups`). In order:

1. Read the question lines on the wiki's pages as last committed.
2. Settle what the research log already settles: an answer or a no answer within the reuse
   window, so that a question is never sent twice within it, and a lookup that failed on its
   third night. Hold each other question to the question's form again, and pick the ones to
   send tonight, asked earliest first, up to the night's cap (`lookups.questions_to_send`). A
   cap of 0 sends nothing and records nothing.
3. Make the worker ready (`worker.ResearchWorker.ready`), when there is a question to send,
   and send each in a fresh worker session, told the question and the day and nothing else.
   A worker that can't be made ready fails the step before any record is written. A
   question's record goes into the research log as sent before its session starts, and with
   its outcome after it (`lookups.judged`): whether an answer was found is
   the host's to say, never the worker's. An outcome the log can't take is written as a
   failure instead, so no record the step goes on from stands as sent. An answer out of form
   is asked for once more, in a session and a record of its own (`lookups.asks_again`); a
   second fails the lookup for the night.
4. Record what the log now settles (`lookups.settled`, `lookups.recording`): each answered
   question's lines become its fact line, written from the log alone, dropping the older fact
   lines of the same question; each question with no answer is marked so. A page's `updated`
   date stays as it was.
5. Lint, held to the log as it now stands, and commit when anything changed. A lint error this
   step caused discards the recording; the log keeps the answers, and the next night records
   them from it without sending again.

The recording commit is marked by its `Research-At` field, so a librarian run's cursor and
version are never read from it (`run.last_run_fields`), and holds counts and ids alone.

A step stopped mid-session leaves its record as sent, which counts as that night's failure:
the next night sends the question again, under a new id, and a step that stops there every
night settles it as no answer on the third. One stopped after an outcome was logged and before
the commit leaves the outcome in the log, and the next night records it without a session.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial

from pa_core.l0 import L0Store
from pa_core.librarian.lint import Thresholds, lint
from pa_core.librarian.lookups import (
    REUSE_DAYS,
    NoAnswer,
    Recording,
    Settled,
    asked_questions,
    asks_again,
    judged,
    questions_to_send,
    recording,
    settled,
)
from pa_core.librarian.metadata import L0Metadata
from pa_core.librarian.research_log import ExternalFacts, Lookup, Outcome, ResearchLog
from pa_core.librarian.run import (
    CURSOR_FIELD,
    RESEARCH_AT_FIELD,
    VERSION_FIELD,
    WikiRepository,
    last_run_fields,
)
from pa_core.librarian.session import (
    Committed,
    LibrarianRunError,
    fields_paragraph,
    findings_text,
    utc,
)
from pa_core.librarian.worker import ResearchWorker
from pa_core.owner import Owner

SENT_FIELD = "Research-Sent"
"""The recording commit's field holding how many lookups the step sent."""
RECORDED_FIELD = "Research-Recorded"
"""The recording commit's field holding the ids of the lookups whose fact lines it wrote,
tonight's and those the research log settled; left out when it wrote none."""


@dataclass(frozen=True)
class ResearchOutcome:
    """What a research step did: the lookups it sent, and the rest in counts and an id."""

    lookups: tuple[Lookup, ...] = ()
    """The lookups the step sent, each with its outcome, in the order sent: real content, as
    the research log is. What a command prints of them is their `counts`."""
    waiting: int = 0
    """The questions in form left waiting past the night's cap."""
    refused: int = 0
    """The questions out of form, which never left."""
    facts: int = 0
    """The fact lines the step wrote."""
    marked: int = 0
    """The question lines the step marked `no answer`."""
    dropped: int = 0
    """The older fact lines of questions answered again, and second lines of one question on
    one page, that the step dropped."""
    from_log: int = 0
    """The questions the research log settled with no session: an outcome within the reuse
    window, or a lookup on its third failed night, as of the step's start."""
    commit: str | None = None
    """The recording commit, or None when nothing on a page changed."""
    questions: Mapping[str, Outcome] = field(default_factory=dict)
    """Each question sent, once however many sessions asked it, in the order sent, with where
    the night left it: answered, no answer (the worker found none, or the lookup failed on its
    third night and its lines are marked), or failed (sent again the next night). Real
    content: what a command prints of them is their `question_counts`."""

    @property
    def counts(self) -> dict[str, int]:
        """How many of the lookups sent came to each outcome, every outcome named."""
        return _by_outcome(lookup.outcome for lookup in self.lookups)

    @property
    def question_counts(self) -> dict[str, int]:
        """How many of the questions sent the night left at each outcome, every outcome
        named."""
        return _by_outcome(self.questions.values())


def _by_outcome(outcomes: Iterable[Outcome]) -> dict[str, int]:
    """How many of `outcomes` are each outcome a sent lookup can come to, every one named."""
    counted = Counter(outcomes)
    return {str(outcome): counted[outcome] for outcome in Outcome if outcome != Outcome.SENT}


def run_research(
    *,
    store: L0Store,
    owner: Owner,
    repository: WikiRepository,
    worker: ResearchWorker,
    log: ResearchLog,
    now: datetime,
    cap: int,
    thresholds: Thresholds,
    reuse_days: int = REUSE_DAYS,
) -> ResearchOutcome:
    """Runs the research step once over the wiki as last committed: sends at most `cap` of its
    waiting questions to `worker`, keeps each lookup in `log`, and commits what the log settles
    on their pages.

    `now` is the time the step is told it is, in the owner's time zone: its day is the day the
    worker is told, and the day an answer is retrieved on. `reuse_days` is how long an outcome
    in the log stands for its question. `thresholds` are lint's, as the librarian's runs go by.
    Raises LibrarianRunError when the recording fails lint, after restoring the wiki; the log
    keeps what came back.
    """
    if cap < 1:
        # Off: nothing leaves and nothing is recorded, and the wiki is only read.
        off = questions_to_send(asked_questions(repository.tree), 0)
        return ResearchOutcome(waiting=len(off.waiting), refused=len(off.refused))
    try:
        # Whatever an interrupted run left behind goes before this one reads the wiki.
        repository.discard()
        tree = repository.tree
        asked = asked_questions(tree)
        sending = questions_to_send(
            asked, cap, records=log.records(), now=now, reuse_days=reuse_days
        )
        lookups: list[Lookup] = []
        if sending.send:
            # Before the first record: a worker that can't take a question leaves none.
            worker.ready()
        for question in sending.send:
            for _ in range(2):
                sent = Lookup(
                    id=log.next_id(),
                    question=question,
                    sent_at=now.astimezone(UTC),
                    outcome=Outcome.SENT,
                )
                # The record stands before the question leaves: whatever happens next, it
                # says so.
                log.write(sent)
                reply = worker.ask(question, now.date())
                lookup = _logged(log, sent, judged(sent, reply, retrieved=now.date()))
                lookups.append(lookup)
                if not asks_again(reply):
                    break
        records = log.records()
        recordable = {*sending.send, *(outcome.question for outcome in sending.settled)}
        outcomes: list[Settled] = [
            outcome
            for question, outcome in settled(asked, records, now, reuse_days=reuse_days).items()
            if question in recordable
        ]
        linter = partial(
            lint,
            l0=L0Metadata.of(store.envelopes()),
            owner=owner,
            thresholds=thresholds,
            facts=ExternalFacts.of(records),
        )
        committed = Committed(linter(tree).errors)
        recorded = recording(tree, outcomes, records)
        for path, text in recorded.pages.items():
            (tree / path).write_text(text, encoding="utf-8")
        commit = None
        if recorded.pages:
            report = linter(tree)
            caused = [error for error in report.errors if not committed.had(error)]
            if caused:
                raise LibrarianRunError(
                    f"the recording has {len(caused)} lint errors:\n" + findings_text(caused)
                )
            carried = last_run_fields(repository)
            answered = [o for o in outcomes if isinstance(o, Lookup)]
            commit = repository.commit(recording_message(lookups, answered, recorded, carried, now))
        by_question = {outcome.question: outcome for outcome in outcomes}
        questions = {question: _night(by_question.get(question)) for question in sending.send}
    except LibrarianRunError as error:
        repository.discard()
        raise LibrarianRunError(
            f"{error}\nThe recording was discarded: the wiki is as last committed, and the "
            "research log keeps what came back."
        ) from error
    except BaseException:
        repository.discard()
        raise
    return ResearchOutcome(
        lookups=tuple(lookups),
        waiting=len(sending.waiting),
        refused=len(sending.refused),
        facts=recorded.facts,
        marked=recorded.no_answers,
        dropped=recorded.dropped,
        from_log=len(sending.settled),
        commit=commit,
        questions=questions,
    )


def _night(settled: Settled | None) -> Outcome:
    """Where the night left a question it sent, given what the log now settles for it."""
    if settled is None:
        return Outcome.FAILED
    return Outcome.NO_ANSWER if isinstance(settled, NoAnswer) else Outcome.ANSWERED


UNWRITTEN = "its outcome couldn't be written to the research log"
"""Why a lookup failed whose outcome the log couldn't take."""


def _logged(log: ResearchLog, sent: Lookup, lookup: Lookup) -> Lookup:
    """`lookup`, the outcome of `sent`, as written to `log`. When the log can't take it, the
    lookup is written as failed, saying why in no words of its own and keeping only what it
    cost, so that no record is left as sent by a step that went on: a record left as sent is
    a step that stopped."""
    try:
        log.write(lookup)
    except Exception:
        lookup = sent.model_copy(
            update={
                "outcome": Outcome.FAILED,
                "failure": UNWRITTEN,
                "web_search_requests": lookup.web_search_requests,
                "cost_usd": lookup.cost_usd,
                "cost_basis": lookup.cost_basis,
            }
        )
        log.write(lookup)
    return lookup


def recording_message(
    lookups: Sequence[Lookup],
    answered: Sequence[Lookup],
    recorded: Recording,
    carried: Mapping[str, str],
    now: datetime,
) -> str:
    """The recording commit's message: a summary line, then one `Field: value` line per fact,
    in the last paragraph, where `commit_fields` reads them.

    `lookups` are the night's sessions, and `answered` the answered lookups whose fact lines
    `recorded` wrote, tonight's and the log's. `carried` is the fields of the last librarian
    run that stands (`last_run_fields`): its cursor and librarian version are carried forward
    as they are, when it has them. The rest are counts and ids, so the wiki's history holds no
    question and no answer but the pages'.
    """
    counted = Counter(lookup.outcome for lookup in lookups)
    fields: list[tuple[str, object]] = [
        *((key, carried[key]) for key in (CURSOR_FIELD, VERSION_FIELD) if key in carried),
        (RESEARCH_AT_FIELD, utc(now)),
        (SENT_FIELD, len(lookups)),
        ("Research-Answered", counted[Outcome.ANSWERED]),
        ("Research-No-Answer", counted[Outcome.NO_ANSWER]),
        ("Research-Failed", counted[Outcome.FAILED]),
        ("Research-Facts", recorded.facts),
        ("Research-Marked", recorded.no_answers),
        ("Research-Dropped", recorded.dropped),
    ]
    if answered:
        fields.append((RECORDED_FIELD, ", ".join(lookup.id for lookup in answered)))
    summary = (
        f"research step: {recorded.facts} fact lines recorded from {len(answered)} lookups, "
        f"{recorded.no_answers} questions marked no answer"
    )
    return f"{summary}\n\n{fields_paragraph(fields)}\n"
