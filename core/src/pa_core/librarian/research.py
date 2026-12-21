"""The research step: the wiki's waiting questions sent to the web, and the answers recorded on
their pages as external facts, in one commit of the host's own (spec #184, ADR-0012).

The step sits beside the dreaming run (`pa_core.librarian.dreaming`) and reuses its parts: the
wiki as last committed, lint, one commit that carries the librarian's cursor and version
forward, and the wiki back at its last commit if anything fails. No librarian session runs in
it. In order:

1. Read the question lines on the wiki's pages as last committed.
2. Hold each question to the question's form again, and pick the ones to send tonight, asked
   earliest first, up to the night's cap (`lookups.questions_to_send`). A cap of 0 sends
   nothing and records nothing.
3. Send each in a fresh worker session (`worker.ResearchWorker`), told the question and the
   day and nothing else. Its record goes into the research log as sent before the session
   starts, and with its outcome after it (`lookups.judged`): whether an answer was found is
   the host's to say, never the worker's.
4. Record: each answered question's line becomes its fact line, written from the log alone
   (`lookups.recorded_pages`). A page's `updated` date stays as it was.
5. Lint, held to the log as it now stands, and commit when anything changed. A lint error this
   step caused discards the recording; the log keeps the answers.

The recording commit is marked by its `Research-At` field, so a librarian run's cursor and
version are never read from it (`run.last_run_fields`), and holds counts and ids alone.

A question that found no answer, an answer that was refused, and a worker that failed are each
logged as the night's outcome, and their question lines stay as they are.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial

from pa_core.l0 import L0Store
from pa_core.librarian.lint import Thresholds, lint
from pa_core.librarian.lookups import asked_questions, judged, questions_to_send, recorded_pages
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
"""The recording commit's field holding the ids of the lookups whose fact lines it wrote."""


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
    commit: str | None = None
    """The recording commit, or None when nothing on a page changed."""

    @property
    def counts(self) -> dict[str, int]:
        """How many of the lookups sent came to each outcome, every outcome named."""
        counted = Counter(str(lookup.outcome) for lookup in self.lookups)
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
) -> ResearchOutcome:
    """Runs the research step once over the wiki as last committed: sends at most `cap` of its
    waiting questions to `worker`, keeps each lookup in `log`, and commits the answered ones'
    fact lines.

    `now` is the time the step is told it is, in the owner's time zone: its day is the day the
    worker is told, and the day an answer is retrieved on. `thresholds` are lint's, as the
    librarian's runs go by. Raises LibrarianRunError when the recording fails lint, after
    restoring the wiki; the log keeps what came back.
    """
    if cap < 1:
        # Off: nothing leaves and nothing is recorded, and the wiki is only read.
        off = questions_to_send(asked_questions(repository.tree), 0)
        return ResearchOutcome(waiting=len(off.waiting), refused=len(off.refused))
    try:
        # Whatever an interrupted run left behind goes before this one reads the wiki.
        repository.discard()
        tree = repository.tree
        sending = questions_to_send(asked_questions(tree), cap)
        lookups: list[Lookup] = []
        for question in sending.send:
            sent = Lookup(
                id=log.next_id(),
                question=question,
                sent_at=now.astimezone(UTC),
                outcome=Outcome.SENT,
            )
            # The record stands before the question leaves: whatever happens next, it says so.
            log.write(sent)
            reply = worker.ask(question, now.date())
            lookup = judged(sent, reply, retrieved=now.date())
            log.write(lookup)
            lookups.append(lookup)
        answered = [lookup for lookup in lookups if lookup.outcome is Outcome.ANSWERED]
        linter = partial(
            lint,
            l0=L0Metadata.of(store.envelopes()),
            owner=owner,
            thresholds=thresholds,
            facts=ExternalFacts.of(log.records()),
        )
        committed = Committed(linter(tree).errors)
        edited = recorded_pages(tree, answered)
        before = {path: (tree / path).read_text(encoding="utf-8") for path in edited}
        for path, text in edited.items():
            (tree / path).write_text(text, encoding="utf-8")
        facts = _written(before, edited)
        commit = None
        if edited:
            report = linter(tree)
            caused = [error for error in report.errors if not committed.had(error)]
            if caused:
                raise LibrarianRunError(
                    f"the recording has {len(caused)} lint errors:\n" + findings_text(caused)
                )
            carried = last_run_fields(repository)
            commit = repository.commit(recording_message(lookups, answered, facts, carried, now))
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
        facts=facts,
        commit=commit,
    )


def _written(before: Mapping[str, str], after: Mapping[str, str]) -> int:
    """How many lines the recording changed: each a question line become its fact line."""
    return sum(
        sum(
            old != new
            for old, new in zip(before[path].splitlines(), text.splitlines(), strict=True)
        )
        for path, text in after.items()
    )


def recording_message(
    lookups: Sequence[Lookup],
    answered: Sequence[Lookup],
    facts: int,
    carried: Mapping[str, str],
    now: datetime,
) -> str:
    """The recording commit's message: a summary line, then one `Field: value` line per fact,
    in the last paragraph, where `commit_fields` reads them.

    `carried` is the fields of the last librarian run that stands (`last_run_fields`): its
    cursor and librarian version are carried forward as they are, when it has them. The rest
    are counts and ids, so the wiki's history holds no question and no answer but the pages'.
    """
    counted = Counter(lookup.outcome for lookup in lookups)
    fields: list[tuple[str, object]] = [
        *((key, carried[key]) for key in (CURSOR_FIELD, VERSION_FIELD) if key in carried),
        (RESEARCH_AT_FIELD, utc(now)),
        (SENT_FIELD, len(lookups)),
        ("Research-Answered", counted[Outcome.ANSWERED]),
        ("Research-No-Answer", counted[Outcome.NO_ANSWER]),
        ("Research-Failed", counted[Outcome.FAILED]),
        ("Research-Facts", facts),
        (RECORDED_FIELD, ", ".join(lookup.id for lookup in answered)),
    ]
    summary = f"research step: {facts} fact lines recorded from {len(answered)} lookups"
    return f"{summary}\n\n{fields_paragraph(fields)}\n"
