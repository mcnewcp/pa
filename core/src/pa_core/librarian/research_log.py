"""The research log: every lookup the host sent to the web, with what came back (spec #184,
ADR-0012).

A record is one lookup: one question as it left the devbox, when, and its outcome. An answered
one holds the answer, the day it was retrieved, and its sources, which stay in the log and are
never written into the wiki. Every record also holds what its session searched (the queries
the search provider saw, which are the session's own and not the question), the searches
billed, and its cost. Each record has an id of its own, `W<number>`, given in order and never
again, so `[web:W12]` always names one retrieval.

A record is written whole, first as sent and then with its outcome, and never changed once it
has one. The home adapter's store keeps it so (`pa_home.research_log`).

Lint holds the wiki's fact lines to the log through `ExternalFacts`, what the log's answered
records say a fact line is, as it holds citations to L0 through `L0Metadata`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Protocol, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, model_validator

from pa_core.errors import PaError
from pa_core.librarian.wiki import LOOKUP_ID, Fact


class ResearchLogError(PaError):
    """A record the research log can't take, or can't read."""


class Outcome(StrEnum):
    """Where a lookup stands."""

    SENT = "sent"
    """The question has left, and nothing has come back yet."""
    ANSWERED = "answered"
    """An answer came back in form, with its sources."""
    NO_ANSWER = "no answer"
    """The worker found nothing it could answer with."""
    FAILED = "failed"
    """The lookup didn't come back usable: an error, a timeout, or an answer out of form."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Source(_Model):
    """A page an answer rests on, as the search returned it: text a stranger chose, kept in
    the log alone."""

    title: str
    url: str


class Search(_Model):
    """One search the worker's session made: what the search provider saw."""

    query: str
    """The query as the session wrote it, which may hold the session's guess at the answer."""
    allowed_domains: tuple[str, ...] = ()
    """The domains the session told the search to keep to, when it gave any."""


class Lookup(_Model):
    """One record of the research log: one lookup, from its question to what came back."""

    id: str
    """`W<number>`, given in order and never again."""
    question: str
    """The question as it was sent."""
    sent_at: AwareDatetime
    """When it was sent."""
    outcome: Outcome
    answer: str | None = None
    """What came back, exactly as validated, when it was answered."""
    retrieved: date | None = None
    """The day it was answered, in the owner's time zone: the date its fact line gives."""
    sources: tuple[Source, ...] = ()
    """What the answer rests on."""
    searches: tuple[Search, ...] = ()
    """Every search the session made, in order."""
    web_search_requests: int | None = None
    """The searches billed, as the session's usage counted them."""
    cost_usd: float | None = None
    cost_basis: str | None = None
    """What `cost_usd` is counted at, as the session reported it, such as `list` (list
    prices, not what a subscription is charged)."""
    failure: str | None = None
    """Why a failed lookup failed, in words that hold no content."""

    @model_validator(mode="after")
    def _answered_exactly_when_answered(self) -> Self:
        if not LOOKUP_ID.fullmatch(self.id):
            raise ValueError(f"a lookup's id is W<number>, not {self.id!r}")
        answered = self.outcome is Outcome.ANSWERED
        if answered and (not self.answer or self.retrieved is None):
            raise ValueError("an answered lookup holds its answer and the day it was retrieved")
        if not answered and (self.answer is not None or self.retrieved is not None):
            raise ValueError(f"a lookup that is {self.outcome} holds no answer and no day")
        return self

    @property
    def number(self) -> int:
        """Its place in the log: 12 for `W12`."""
        return int(self.id[1:])

    @property
    def fact(self) -> Fact | None:
        """The fact line the host writes from this lookup, when it was answered: its answer
        without a closing full stop, the day it was retrieved, and its id."""
        if self.answer is None or self.retrieved is None:
            return None
        return Fact(self.answer.strip().removesuffix("."), self.retrieved, self.id)


def lookup_id(number: int) -> str:
    """The id of the `number`th lookup."""
    return f"W{number}"


@dataclass(frozen=True)
class ExternalFacts:
    """What lint holds the wiki's fact lines to: the fact line of each answered lookup in the
    research log, by its id, and the question each was sent as, which dreaming asks again in
    the same words. Empty when there is no log, so a wiki with a fact line fails lint wherever
    its log isn't given."""

    facts: Mapping[str, Fact] = field(default_factory=dict)
    questions: Mapping[str, str] = field(default_factory=dict)
    """The question each answered lookup was sent as, by its id."""

    @classmethod
    def of(cls, lookups: Iterable[Lookup]) -> ExternalFacts:
        answered = [(lookup, fact) for lookup in lookups if (fact := lookup.fact) is not None]
        return cls(
            {lookup.id: fact for lookup, fact in answered},
            {lookup.id: lookup.question for lookup, _ in answered},
        )

    def get(self, lookup: str) -> Fact | None:
        """The fact line the log gives `lookup`, or None when it holds no answer by that id."""
        return self.facts.get(lookup)

    def question(self, lookup: str) -> str | None:
        """The question `lookup` was sent as, or None when the log holds no answer by that
        id."""
        return self.questions.get(lookup)


class ResearchLog(Protocol):
    """The research log as an adapter keeps it: every record, and each written whole."""

    def records(self) -> tuple[Lookup, ...]:
        """Every record in the log, in the order their ids were given."""
        ...

    def next_id(self) -> str:
        """The id the next new record takes: one no record has had."""
        ...

    def write(self, lookup: Lookup) -> None:
        """Writes `lookup`: a new record, with the log's next id, or a sent one's outcome.
        Raises ResearchLogError for anything else."""
        ...


NO_FACTS = ExternalFacts()
"""No log at all: a replay's, a seed's, or an eval's."""
