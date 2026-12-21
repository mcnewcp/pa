"""The nightly job: one process holding the data root's lock throughout, which runs

1. a capture cycle with reconciliation, so the night's run sees what was captured up to it,
   deletions a sync report missed included;
2. the librarian run, over everything captured since its cursor;
3. a dreaming run, the librarian's review of the whole wiki, on the nights it is due
   (`pa_home.librarian.dreaming_due`): weekly unless configured otherwise;
4. the research step (`pa_home.research`), which sends the questions waiting on the wiki's
   pages as committed to the research worker, up to the night's cap, and records the answers:
   whatever the librarian run did, and on every night the cap is above 0 (at 0 it sends
   nothing and records nothing, but the status says lookups are off);
5. the backup, which then holds the night's wiki and research log.

When a wiki view is named, the wiki is published into it (`pa_home.view`) at the end of the
capture cycle, as every cycle does, again after the librarian step, again after the dreaming
step on a night that has one, and again after the research step, so the view is never more
than a run behind.

It records first when the assistant's own Claude login ends, as nightly.sh found it in the
assistant's VM, so the owner hears in time to log in again. The status says the job is
running, from its start until it ends, so neither `pa status` nor
the assistant calls a source stale while the job holds the capture cycles back. Each step
records its outcome in the status, and a step that fails doesn't stop the next: the
backup runs whatever the librarian did, a research step that fails (a search outage, the
worker's VM down) costs no backup, and a publish that fails stops nothing. There are two
exceptions. One closes the gap the lock is for: when the cycle's ingest failed, its payloads
wait in the inbox with their capture times, and a run now would move its cursor past them, so
the run is held back (and recorded as failed) until a cycle has landed them. The other is
dreaming, which reviews the wiki the night's run left: it runs only on a night whose librarian
run succeeded, and one that fails is tried again the next night.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from pa_core.envelope import Source
from pa_core.librarian.dreaming import DreamingOutcome
from pa_core.librarian.research import ResearchOutcome
from pa_core.librarian.run import RunOutcome
from pa_core.owner import Owner
from pa_core.status import AssistantLogin, NightlyStatus, read_status, write_status
from pa_home import librarian, research
from pa_home.agent import wall_clock
from pa_home.backup import back_up, backup_failure_reason
from pa_home.capture import CycleOutcome, failure_reason, run_capture_cycle
from pa_home.collectors import Collector
from pa_home.config import (
    ConfigError,
    DataRoot,
    ViewConfig,
    load_librarian_config,
    load_research_config,
)
from pa_home.lock import LockHeld, data_root_lock
from pa_home.view import PublishOutcome, publish_view

LOGIN_VAR = "PA_ASSISTANT_LOGIN_EXPIRES"
"""When the assistant's login ends (ISO 8601), or `none` when it's logged out: nightly.sh reads
it in the assistant's VM."""

HELD_BACK = (
    "held back: the capture cycle before it failed to ingest, and the run would pass over "
    "what's waiting in the inbox"
)


@dataclass
class NightlyOutcome:
    """What the nightly job did, step by step, in counts and reasons, never content."""

    skipped: bool = False
    """Whether it found the data root's lock held, and so did nothing."""
    capture: CycleOutcome | None = None
    capture_failure: str | None = None
    """Why the capture cycle stopped part way, if it did (its own failures are in `capture`)."""
    librarian: RunOutcome | None = None
    librarian_failure: str | None = None
    dreaming: DreamingOutcome | None = None
    """What the night's dreaming run did. None on a night that had none: dreaming is off, or
    isn't due yet, or the librarian run didn't succeed."""
    dreaming_failure: str | None = None
    view_after_librarian: PublishOutcome | None = None
    """What publishing the wiki view after the librarian step did; None when no view is named.
    The cycle's own publish is in `capture`."""
    view_after_dreaming: PublishOutcome | None = None
    """What publishing it after the dreaming step did; None on a night without a dreaming run,
    and when no view is named."""
    research: ResearchOutcome | None = None
    """What the night's research step did. None when it failed. A lookup that failed is a
    count of the step's, tried again the next night, and fails no step."""
    research_failure: str | None = None
    view_after_research: PublishOutcome | None = None
    """What publishing it after the research step did; None when no view is named."""
    snapshot: str | None = None
    """The backup's snapshot id."""
    backup_failure: str | None = None

    @property
    def failed(self) -> bool:
        return (
            (self.capture is not None and self.capture.failed)
            or self.capture_failure is not None
            or self.librarian_failure is not None
            or self.dreaming_failure is not None
            or self.research_failure is not None
            or any(
                publish is not None and publish.failure is not None
                for publish in (
                    self.view_after_librarian,
                    self.view_after_dreaming,
                    self.view_after_research,
                )
            )
            or self.backup_failure is not None
        )


def nightly_job(
    data_root: DataRoot,
    *,
    collectors: Sequence[Collector],
    owner: Owner,
    cadences: Mapping[Source, timedelta],
    time_zone: ZoneInfo,
    view: ViewConfig | None = None,
    environ: Mapping[str, str] = os.environ,
    now: Callable[[], datetime] = wall_clock,
) -> NightlyOutcome:
    """Run the night's capture cycle, librarian run, dreaming run (when it is due), research
    step, and backup under the data root's lock, or skip them all if another job holds it,
    publishing the wiki into `view`, when there is one, as each step changes it. The librarian,
    with how often it dreams, the research step, and the backup are configured from
    `environ`."""
    try:
        with data_root_lock(data_root):
            _mark_running(data_root, now(), now)
            try:
                return _night(data_root, collectors, owner, cadences, time_zone, view, environ, now)
            finally:
                _mark_running(data_root, None, now)
    except LockHeld:
        return NightlyOutcome(skipped=True)


def _mark_running(data_root: DataRoot, since: datetime | None, now: Callable[[], datetime]) -> None:
    """Record in the status that the nightly job is running since `since`, or (None) isn't."""
    try:
        status = read_status(data_root.status)
        nightly = NightlyStatus(running_since=since)
        write_status(data_root.status, status.model_copy(update={"nightly": nightly}), at=now())
    except Exception:
        # A status that can't be read or written fails the steps that record in it, which
        # say why; the night carries on without the mark.
        pass


def _night(
    data_root: DataRoot,
    collectors: Sequence[Collector],
    owner: Owner,
    cadences: Mapping[Source, timedelta],
    time_zone: ZoneInfo,
    view: ViewConfig | None,
    environ: Mapping[str, str],
    now: Callable[[], datetime],
) -> NightlyOutcome:
    outcome = NightlyOutcome()
    _record_login(data_root, environ.get(LOGIN_VAR), now)
    try:
        outcome.capture = run_capture_cycle(
            data_root,
            collectors=collectors,
            owner=owner,
            cadences=cadences,
            time_zone=time_zone,
            now=now,
            reconcile=True,
            view=view,
        )
    except Exception as error:
        outcome.capture_failure = failure_reason(error)

    config = None
    try:
        if outcome.capture is None or outcome.capture.ingest_failure is not None:
            _not_run(outcome, data_root, HELD_BACK, now)
        else:
            try:
                config = load_librarian_config(environ)
            except ConfigError as error:
                _not_run(outcome, data_root, str(error), now)
            else:
                outcome.librarian = librarian.run(
                    data_root, owner=owner, time_zone=time_zone, config=config, now=now
                )
    except Exception as error:
        # librarian.run recorded it; a reason given already stands.
        outcome.librarian_failure = outcome.librarian_failure or librarian.run_failure_reason(error)
    # Whatever the run did: one that failed changed nothing, and the publish then writes nothing.
    outcome.view_after_librarian = _publish(data_root, view, time_zone, now)

    # Dreaming reviews the wiki the night's run left, so it waits for a night whose run
    # succeeded: one that failed or was held back left a wiki that is behind.
    if config is not None and outcome.librarian is not None:
        try:
            if librarian.dreaming_due(data_root, time_zone=time_zone, config=config, now=now):
                outcome.dreaming = librarian.dream(
                    data_root, owner=owner, time_zone=time_zone, config=config, now=now
                )
        except Exception as error:
            # librarian.dream recorded it. Nothing counts a failed run toward the interval, so
            # the next night tries again.
            outcome.dreaming_failure = librarian.run_failure_reason(error)
        if outcome.dreaming is not None or outcome.dreaming_failure is not None:
            outcome.view_after_dreaming = _publish(data_root, view, time_zone, now)

    # The step reads the wiki as committed, so it runs whatever the librarian run did. Its own
    # configuration and the librarian's, for lint's thresholds, are read here: a run held back
    # never read the librarian's.
    try:
        try:
            librarian_config = load_librarian_config(environ)
            research_config = load_research_config(environ)
        except ConfigError as error:
            outcome.research_failure = str(error)
            research.record_step_not_made(data_root, str(error), now=now)
        else:
            outcome.research = research.run(
                data_root,
                owner=owner,
                time_zone=time_zone,
                librarian=librarian_config,
                config=research_config,
                now=now,
            )
    except Exception as error:
        # research.run recorded it; a reason given already stands.
        outcome.research_failure = outcome.research_failure or research.failure_reason(error)
    outcome.view_after_research = _publish(data_root, view, time_zone, now)

    try:
        outcome.snapshot = back_up(data_root, environ=environ, now=now)
    except Exception as error:
        outcome.backup_failure = backup_failure_reason(error)
    return outcome


def _publish(
    data_root: DataRoot, view: ViewConfig | None, time_zone: ZoneInfo, now: Callable[[], datetime]
) -> PublishOutcome | None:
    """Publish the wiki into `view`, if there is one. `publish_view` records a publish that
    failed; one it couldn't record is reported here, and the night carries on."""
    if view is None:
        return None
    try:
        return publish_view(data_root, view, time_zone=time_zone, now=now)
    except Exception as error:
        return PublishOutcome(failure=failure_reason(error))


def _record_login(data_root: DataRoot, given: str | None, now: Callable[[], datetime]) -> None:
    """Record when the assistant's login ends, as `given` (`LOGIN_VAR`). Without a time given,
    or one with no offset, the VM didn't say: what was recorded stands."""
    try:
        expires = None if given == "none" else datetime.fromisoformat(given or "")
    except ValueError:
        return
    if expires is not None and expires.utcoffset() is None:
        return
    try:
        status = read_status(data_root.status)
        login = AssistantLogin(checked_at=now(), expires_at=expires)
        write_status(
            data_root.status, status.model_copy(update={"assistant_login": login}), at=now()
        )
    except Exception:
        # As for the running mark: the steps after it say why the status can't be written.
        pass


def _not_run(
    outcome: NightlyOutcome, data_root: DataRoot, reason: str, now: Callable[[], datetime]
) -> None:
    outcome.librarian_failure = reason
    librarian.record_run_not_made(data_root, reason, now=now)
