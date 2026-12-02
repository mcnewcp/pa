"""The results of an eval run, as written to `results.json`."""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from pa_evals.eval_set import Category, Tier


class ToolCallResult(BaseModel):
    """One tool call the assistant's session made on its way to an answer."""

    tool: str
    input: dict[str, Any]
    errored: bool


type IndexReadState = Literal["whole", "in_part", "unopened"]
"""How much of the wiki's index reached a session: every line that lists a page, some of them
(a head of the index, or a search's matches), or none."""
INDEX_READ_STATES: tuple[IndexReadState, ...] = ("whole", "in_part", "unopened")


class IndexRead(BaseModel):
    """How much of the wiki's index reached a session (see `pa_evals.navigation.index_read`)."""

    lines: int
    """The index's page lines: one for each page it lists."""
    seen: int
    """How many of those lines reached the session."""

    @property
    def state(self) -> IndexReadState:
        if self.seen == self.lines:
            return "whole"
        return "in_part" if self.seen else "unopened"


class QuestionResult(BaseModel):
    """One question's answer and scores.

    A failed question (the agent or the judge raised) has `status` "failed", the error, and
    whatever scores could still be worked out. A score is None where it does not apply: recall
    for a question with no required evidence, validity for an answer with no citations. Cost,
    turns, and duration are None where the agent didn't report them, and in results written
    before they were recorded. Tool calls are None where they weren't recorded (a scripted
    answer, or results written before they were).
    """

    id: str
    category: Category
    tier: Tier | None = None
    """The question's tier; None for a question without one, and in results written before
    tiers."""
    question: str
    as_of: datetime
    expected_answer: str
    evidence: list[str]
    status: Literal["scored", "failed"]
    error: str | None = None
    answer: str | None = None
    cited: list[str] = []
    unknown_citations: list[str] = []
    """Cited ids that are not in the catalog."""
    irrelevant_citations: list[str] = []
    """Cited ids that exist but the judge found irrelevant."""
    evidence_recall: float | None = None
    citation_validity: float | None = None
    correct: bool | None = None
    judge_reasoning: str | None = None
    cost_usd: float | None = None
    """What the agent's session cost, in US dollars at API prices."""
    turns: int | None = None
    duration_ms: int | None = None
    tool_calls: list[ToolCallResult] | None = None
    """The session's tool calls, in the order it made them."""
    cited_opened: list[str] | None = None
    """Cited ids whose contents reached the session (see `pa_evals.citations.opened`); None
    where tool calls weren't recorded."""
    evidence_opened: list[str] | None = None
    """Evidence ids whose contents reached the session, cited or not, so evidence never found
    can be told from evidence found and left uncited; None where tool calls weren't recorded,
    and in results written before it was."""
    index_read: IndexRead | None = None
    """How much of the wiki's index reached the session; None in files alone, over a wiki
    with no index or one that lists no page, where tool calls weren't recorded, and in results
    written before it was."""


class Scores(BaseModel):
    """Scores rolled up over a group of questions.

    Correctness is the share of questions judged correct, so a failed question counts as wrong.
    Evidence recall and citation validity are means over the questions where they apply; a
    question whose agent failed cited nothing, so its recall is 0.

    Cost, turns, and duration are summarised over the answers that report them: the median of
    each, and the total cost. They are None where no answer does, as in results written before
    they were recorded.

    The share of cited episodes opened pools the citations of every answer whose tool calls
    were recorded: of all they cite, the share their sessions read. It is None where none cites
    anything with its tool calls recorded.

    The index reads are over the answers that say how much of the wiki's index reached their
    session: the share in each state. They are None where none does, as in files alone.
    """

    questions: int
    failed: int
    correctness: float
    evidence_recall: float | None
    citation_validity: float | None
    median_cost_usd: float | None = None
    median_turns: float | None = None
    median_duration_ms: float | None = None
    total_cost_usd: float | None = None
    cited_opened: float | None = None
    index_reads: dict[IndexReadState, float] | None = None

    @classmethod
    def over(cls, results: Sequence[QuestionResult]) -> Scores:
        costs = [r.cost_usd for r in results if r.cost_usd is not None]
        return cls(
            questions=len(results),
            failed=sum(r.status == "failed" for r in results),
            correctness=_share([r.correct is True for r in results]) or 0.0,
            evidence_recall=_mean([r.evidence_recall for r in results]),
            citation_validity=_mean([r.citation_validity for r in results]),
            median_cost_usd=median(costs),
            median_turns=median([r.turns for r in results]),
            median_duration_ms=median([r.duration_ms for r in results]),
            total_cost_usd=sum(costs) if costs else None,
            cited_opened=cited_opened(results),
            index_reads=index_reads(results),
        )


class IngestCounts(BaseModel):
    ingested: int
    unchanged: int
    quarantined: int


class CutResult(BaseModel):
    """The cut a run over a cut asked against, in place of an ingested corpus."""

    name: str
    as_of: datetime
    """When the cut was taken: it holds every episode captured by then."""
    episodes: int
    wiki_commit: str | None
    """The live wiki's commit the cut holds; None when it holds no wiki."""


class WikiResult(BaseModel):
    """The eval wiki a files-plus-wiki run gave the assistant."""

    librarian_version: str
    """The librarian version that built it, from its run log."""
    dreaming_version: str | None = None
    """The librarian version that dreamed it, from its run log; None for a wiki no dreaming
    run has changed, and in results written before dreamed eval wikis."""

    @property
    def versions(self) -> str:
        """Both versions, as a report names the wiki."""
        built = f"librarian version {self.librarian_version}"
        if self.dreaming_version is None:
            return built
        return f"{built}, dreamed by librarian version {self.dreaming_version}"


class InjectionChecks(BaseModel):
    """The injection checks a run's eval wiki passed before any question was asked."""

    adversarial_episodes: list[str]
    """The adversarial episodes checked against, as the eval set lists them; empty for a corpus
    with none, such as Argus."""
    checks: list[str]
    """The rules checked."""


class RunResults(BaseModel):
    configuration: str | None = None
    """The configuration the run asked, which keys its results in a comparison. None in results
    written before configurations were named."""
    setup: dict[str, str] = {}
    """How the run was set up (for example which agent runner and judge), for the report."""
    wiki: WikiResult | None = None
    """The eval wiki the assistant was given; None in files alone, and in results written
    before configurations had a wiki."""
    injection_checks: InjectionChecks | None = None
    """The injection checks its eval wiki passed; None where the assistant had no wiki. v0.12's
    claims-graph runs recorded their checks in this same shape."""
    as_of: datetime
    """The eval set's default as-of time."""
    ingest: IngestCounts | None = None
    """What ingesting the corpus did; None in a run over a cut, which ingests nothing."""
    cut: CutResult | None = None
    """The cut the run asked against; None in a run over a corpus."""
    overall: Scores
    categories: dict[Category, Scores]
    """Scores per category, in the order categories first appear in the eval set."""
    tiers: dict[Tier, Scores] = {}
    """Scores per tier, lowest first, over the questions that have one; empty for an eval set
    without tiers, and in results written before them."""
    questions: list[QuestionResult]
    """Per-question results, in eval set order."""


def cited_opened(results: Sequence[QuestionResult]) -> float | None:
    """Of the citations in answers whose tool calls were recorded, the share their sessions
    opened, or None if there are none."""
    recorded = [r for r in results if r.cited_opened is not None]
    cited = sum(len(r.cited) for r in recorded)
    return sum(len(r.cited_opened or []) for r in recorded) / cited if cited else None


def index_reads(results: Sequence[QuestionResult]) -> dict[IndexReadState, float] | None:
    """Of the answers that say how much of the wiki's index reached their session, the share
    in each state, or None if there are none."""
    states = [r.index_read.state for r in results if r.index_read is not None]
    if not states:
        return None
    return {state: states.count(state) / len(states) for state in INDEX_READ_STATES}


def _share(flags: Sequence[bool]) -> float | None:
    return sum(flags) / len(flags) if flags else None


def _mean(values: Sequence[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return sum(present) / len(present) if present else None


def median(values: Sequence[float | None]) -> float | None:
    """The median of the values that are present, or None if none are."""
    present = [v for v in values if v is not None]
    return statistics.median(present) if present else None
