"""The research worker's interface: a question and a day in, an answer or a failure with its
cost out (spec #184, ADR-0012).

The research worker is a headless session whose only tool is web search, in a VM that holds
nothing of the store. Core defines what it is asked and what it gives back; an instance's
adapter runs it (the home adapter's is `pa_home.research_worker`), and the research step
(`pa_core.librarian.research`) asks it each question that may leave.

The worker is told the question and the day, and nothing else. It gives back what its session
reported, as it reported it, and what the session did on the way: every search that reached the
search provider, and what each returned. Whether the answer counts is never the worker's to say
(`pa_core.librarian.lookups`): the host reads the answer's form and holds it to the searches
that ran.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class WorkerSearch:
    """One search the worker's session made that wasn't denied: what the search provider saw,
    and what came back."""

    query: str
    """The query as the session wrote it: the session's own words, not the question."""
    allowed_domains: tuple[str, ...] = ()
    """The domains the session told the search to keep to, when it gave any."""
    links: tuple[str, ...] = ()
    """The address of each result the search returned, exactly as returned."""
    ran: bool = True
    """Whether the search came back without an error."""


@dataclass(frozen=True)
class WorkerReply:
    """What a session that ran to its end gave back."""

    reported: object
    """The answer as the session reported it, in the answer's schema or not: None when it
    reported none."""
    searches: tuple[WorkerSearch, ...] = ()
    """Every search it made that wasn't denied, in order."""
    web_search_requests: int | None = None
    """The searches it was billed for, when it reports them."""
    cost_usd: float | None = None
    cost_basis: str | None = None
    """What `cost_usd` is counted at, such as `list` (list prices, not a subscription's
    charge), when it says."""


@dataclass(frozen=True)
class WorkerFailure:
    """A session that gave nothing back: it couldn't start, failed, or ran out of time."""

    reason: str
    """Why, in words that hold nothing the session saw or said."""
    cost_usd: float | None = None
    cost_basis: str | None = None


class ResearchWorker(Protocol):
    """Asks the web one public question, in a fresh session that keeps nothing afterwards."""

    def ready(self) -> None:
        """Makes the worker ready to take questions, such as starting the VM its sessions run
        in: the step calls it once, before it writes its first question's record, and only
        when it has a question to send. Raises when the worker can't be made ready, and the
        step then fails with no record written, so the log never says a question left that
        didn't."""
        ...

    def ask(self, question: str, day: date) -> WorkerReply | WorkerFailure:
        """`question`, as it is sent, on `day`, the owner's today: the session is told those
        two and nothing else."""
        ...
