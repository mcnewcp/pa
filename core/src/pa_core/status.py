"""The status model: how current the PA is, in one file the assistant can read.

The status file holds each source's watermark and expected cadence, the last attempt and
failure of every job, how many payloads each source has had quarantined, how many items
the action items page lists, how many of the owner's check-offs wait for the librarian, and
the last research step in counts, with how many questions wait on the wiki's pages.
It never holds content: a failure is recorded as a reason written without subjects, names,
addresses, or bodies. Each job updates its own part and writes the whole file atomically,
under the data root's lock, so a reader always sees one whole status.

The assistant judges staleness itself, against its own "now", by the rule `Status.stale`
keeps: a source is stale when its watermark is more than twice its cadence behind (a cycle's
slack), except while the nightly job runs, since it holds the capture cycles back (for at most
`NIGHTLY_BOUND`; one running longer has stopped). A status file that stopped updating can't
claim to be fresh, since every watermark in it falls behind.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from pydantic import AwareDatetime, BaseModel, ConfigDict

from pa_core.atomic import write_atomically
from pa_core.envelope import Source

STATUS_VERSION = 1
STALE_AFTER_CADENCES = 2
"""A source is stale once its watermark is more than this many cadences behind now."""
NIGHTLY_BOUND = timedelta(hours=5)
"""How long the nightly job may run before it stops holding staleness off: an hour for each of
a night's three sessions (the librarian run's two and a dreaming run's one, each at the
librarian's default timeout), an hour for the research step, and an hour for the capture cycle
and the backup. The research step takes at most its cap times the worker's session timeout,
twice over when every answer is asked for once more: 25 minutes, or 50, at the defaults (5
questions, 5 minutes). A night that resumes sessions near their timeouts, or sends more
questions in longer sessions, can still outlast it, and is then called stale while it runs,
which is true of its sources and worth the owner's hearing."""
LOGIN_WARNING = timedelta(days=7)
"""How long before the assistant's login ends that the owner is told to log in again."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Failure(_Model):
    """A failed attempt: when, and why, as a reason without content."""

    at: AwareDatetime
    reason: str


class SourceStatus(_Model):
    """How current one source is in L0."""

    watermark: AwareDatetime | None = None
    """The time through which the source is known to be fully captured into L0: the start of
    its last successful collection whose payloads have all landed. None until the first."""
    cadence: timedelta
    """How often the watermark is expected to move. More than twice this behind, it's stale."""
    last_attempt: AwareDatetime | None = None
    """When its collector last started a collection, whether it succeeded or not."""
    last_failure: Failure | None = None
    """Its collector's most recent failure, kept after later successes."""
    quarantined: int = 0
    """How many of its payloads ingest has quarantined, ever. They don't hold the watermark
    back."""


class JobStatus(_Model):
    """A job's last success and last failure."""

    last_success: AwareDatetime | None = None
    last_failure: Failure | None = None


class LibrarianRun(_Model):
    """The outcome of the librarian's last run."""

    at: AwareDatetime
    succeeded: bool
    reason: str | None = None
    """Why it failed, without content."""
    cost_usd: float | None = None
    warnings: int | None = None
    """How many lint warnings the run left."""
    check_offs_unplaced: int | None = None
    """How many check-offs of the run's batch it left unapplied: the owner's marks on the
    action items page that it found no loop for, or could place among none of the loops
    sharing their citations. None for a failed run, and for one that had nothing new."""


class DreamingRun(_Model):
    """The outcome of the last dreaming run, the librarian's review of the whole wiki, by the
    nightly job or by hand: counts and a reason, never a page, a proposal, or what a
    candidate was about."""

    at: AwareDatetime
    succeeded: bool
    reason: str | None = None
    """Why it failed, without content."""
    cost_usd: float | None = None
    candidates: int | None = None
    """How many candidate problems the run judged: 0 when it found nothing to judge, and so
    ran no session and made no commit. None for a failed run."""
    outcomes: dict[str, int] = {}
    """How many of those candidates got each outcome (`applied`, `proposed`, `dismissed`).
    Empty for a failed run."""
    held_back: int | None = None
    """How many candidates the wiki had that the run didn't offer, because an earlier run
    dismissed them or a proposal about them is still open. None for a failed run."""
    left_over: int | None = None
    """How many more the run didn't offer because of the cap on a run's candidates: they wait
    for the next run. None for a failed run, and in a record written before it was kept."""


class WikiStatus(_Model):
    current_through: AwareDatetime | None = None
    """The librarian's cursor after its last committed run: episodes captured after this
    aren't in the wiki yet, so they're only in L0."""
    last_run: LibrarianRun | None = None
    last_dreaming: DreamingRun | None = None
    """None until dreaming first runs."""
    open_proposals: int | None = None
    """How many proposals are open in the wiki as last committed: what the librarian is
    waiting on the owner for. None until a run first counts them."""
    questions_waiting: int | None = None
    """How many questions wait on the wiki's pages as last committed: each question once,
    however many pages ask it, neither answered yet nor marked `no answer`. None until a run
    or a research step first counts them."""


class ResearchRun(_Model):
    """The outcome of the last research step, by the nightly job or by hand: counts, a cost
    and a reason, never a question, an answer, or a source.

    A question is counted once however many pages ask it, and by where the night left it: an
    answer asked for once more is one question sent in two sessions."""

    at: AwareDatetime
    succeeded: bool
    reason: str | None = None
    """Why it failed, without content."""
    questions_per_night: int | None = None
    """The cap it ran with: the most questions it may send. 0 means lookups are off, and the
    step sent nothing and recorded nothing. None when its configuration couldn't be read."""
    sent: int | None = None
    """How many questions it sent to the research worker. None for a failed step."""
    sessions: int | None = None
    """How many worker sessions it ran: more than `sent` when an answer out of form was asked
    for once more. Counted from the research log for a failed step too; None when it can't
    be."""
    answered: int | None = None
    """How many of the questions sent got an answer, recorded as fact lines. None for a failed
    step."""
    no_answer: int | None = None
    """How many were settled as having no answer: the worker searched and found none, or the
    lookup failed on its third night. Their lines are marked so. None for a failed step."""
    failed: int | None = None
    """How many failed tonight and are sent again the next night. None for a failed step."""
    waiting: int | None = None
    """How many questions in form it left waiting past the cap, for a later night. None for a
    failed step."""
    refused: int | None = None
    """How many questions it found out of form, which never leave as they stand. None for a
    failed step."""
    from_log: int | None = None
    """How many questions the research log settled with no session: an outcome within the
    reuse window, or a lookup on its third failed night. None for a failed step."""
    facts: int | None = None
    """How many fact lines it recorded on the wiki's pages, from tonight's answers and the
    log's. None for a failed step."""
    cost_usd: float | None = None
    """What its worker sessions cost together, as they reported it: list price, not a charge
    to the subscription. A session that reported none, such as one that ran out of time, adds
    nothing. None when no session reported a cost."""


class ResearchStatus(_Model):
    """The research step: its last run, and its last failure."""

    last_run: ResearchRun | None = None
    """None until the step first runs."""
    last_failure: Failure | None = None
    """The most recent failed step, kept after later successes."""


class ActionItemCounts(_Model):
    """How many open items the action items page lists: counts, never an item."""

    near_term: int = 0
    """The items overdue or due within the near-term boundary."""
    mid_term: int = 0
    long_term: int = 0
    unsure: int = 0
    """The items with no due date: neither a given date nor an estimate."""
    overdue: int = 0
    """How many of the near-term items are past the day they were given as due. An item is
    never overdue by an estimate."""
    given: int = 0
    """The items with a given due date, in whichever group. With `estimated` and `unsure` it
    counts every open item once."""
    estimated: int = 0
    """The items with an estimated due date and no given one, in whichever group."""


class ViewStatus(_Model):
    """The wiki view: the folder of the owner's vault the host publishes the wiki into."""

    last_published: AwareDatetime | None = None
    """When a publish last succeeded, whether or not it had anything to write. None until the
    first, and while no view is named."""
    last_failure: Failure | None = None
    """The most recent failed publish, kept after later successes. A failed publish leaves the
    view as it was, and the next capture cycle tries again."""
    action_items: ActionItemCounts | None = None
    """The open items on the action items page as last published. None until a publish first
    counts them."""


class CheckOffCounts(_Model):
    """The owner's check-offs on the action items page: counts, never a mark or an item."""

    waiting: int | None = None
    """How many items held a check-off waiting for the librarian at the last publish: one
    captured since the time the wiki is current through. None until a publish first counts
    them."""
    ignored: int | None = None
    """How many lines of the page the check-off collector's last collection ignored: a tick on
    a line whose id the host never published, a line typed on the page, text under no item.
    The publish that follows puts the page back, so it counts what the owner's devices left
    since the last cycle. None until the collector first runs."""


class NightlyStatus(_Model):
    running_since: AwareDatetime | None = None
    """When the nightly job now running started, or None when none is. While it runs it holds
    the data root's lock, so capture cycles skip and watermarks wait."""


class AssistantLogin(_Model):
    """When the assistant's own Claude login ends, as the nightly job last found it."""

    checked_at: AwareDatetime
    expires_at: AwareDatetime | None = None
    """When its refresh token stops working, so the login ends and the owner can't reach the
    assistant until they log in again; refreshing the access token doesn't move it. None when
    the assistant was found logged out."""


class Status(_Model):
    version: int = STATUS_VERSION
    updated_at: AwareDatetime | None = None
    sources: dict[Source, SourceStatus] = {}
    """Each collected source's status, saved under its name (`gmail`, `obsidian`, ...)."""
    ingest: JobStatus = JobStatus()
    wiki: WikiStatus = WikiStatus()
    research: ResearchStatus = ResearchStatus()
    view: ViewStatus = ViewStatus()
    check_offs: CheckOffCounts = CheckOffCounts()
    backup: JobStatus = JobStatus()
    nightly: NightlyStatus = NightlyStatus()
    assistant_login: AssistantLogin | None = None
    """None until the nightly job first checks it."""

    def nightly_running(self, *, now: datetime) -> bool:
        """Whether the nightly job is running, and has run no longer than `NIGHTLY_BOUND`."""
        since = self.nightly.running_since
        return since is not None and now - since <= NIGHTLY_BOUND

    def login_ending(self, *, now: datetime) -> bool:
        """Whether the assistant was found logged out, or its login ends within
        `LOGIN_WARNING` of `now`. Never checked, nothing is known to end."""
        login = self.assistant_login
        if login is None:
            return False
        return login.expires_at is None or login.expires_at - now <= LOGIN_WARNING

    def stale(self, source: Source, *, now: datetime) -> bool:
        """Whether `source` is stale at `now`: never collected, or its watermark more than
        `STALE_AFTER_CADENCES` cadences behind while no nightly job is running."""
        found = self.sources.get(source)
        if found is None or found.watermark is None:
            return True
        behind = now - found.watermark
        return behind > STALE_AFTER_CADENCES * found.cadence and not self.nightly_running(now=now)


def read_status(path: Path) -> Status:
    """The status file at `path`, or an empty status if none has been written yet."""
    if not path.exists():
        return Status()
    return Status.model_validate_json(path.read_bytes())


def write_status(path: Path, status: Status, *, at: datetime) -> None:
    """Replace the status file at `path` with `status`, stamped as updated `at`, in one step.

    The file is readable by everyone, so it can be shared read-only into the assistant's VM.
    """
    stamped = status.model_copy(update={"updated_at": at})
    write_atomically(path, (stamped.model_dump_json(indent=2) + "\n").encode(), mode=0o644)
