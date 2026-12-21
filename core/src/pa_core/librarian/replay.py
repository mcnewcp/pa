"""A replay: L0 run through the librarian a window (a week) at a time, into a fresh wiki.

It rebuilds a wiki (principle 2), and it builds each eval wiki, once per librarian version. Each
window of occurrence is one full run (`run_librarian`), told the window's end as now, and
committed with the window in its message. Windows run from the Monday of the first episode's
week up to the as-of time, or else up to the latest episode; the last one also takes any episode
after it. A window with no episodes has no run.

A replay resumes from its last committed run: the next window starts where that one ended.

A windowed replay (one given a window start, such as a backfill's) starts at the window start
instead: its first window runs from there to the end of its week, and nothing that occurred
before it is ever offered, but for the calendar events still going at the window start (a
series that began before it), which the first window takes. The run log records the window
start, so a replay resumes with the window it started with, even after its first run failed.

A replay's target directory (`ReplayTarget`) holds the wiki's tree (`wiki/`), its git directory
(`wiki.git/`), and the run log (`run-log.jsonl`).

The run log has one entry per run (`RunLogEntry`), committed or failed, appended as the run
ends: a JSON object per line, with these keys in this order.

- `status`: `committed` or `failed`.
- `commit`: the run's commit, or null when it failed.
- `occurred_from`, `occurred_to`: the batch's window, UTC ISO 8601. The end is what the
  sessions were told is now.
- `window_start`: the replay's window start, UTC ISO 8601, or null when it has none.
- `episodes`: how many episodes were offered; `skipped`: how many of the window's weren't.
- `librarian_version`, `model`, `effort`: the librarian that ran.
- `sessions`: `{phase, session_id, cost_usd, turns, resumes}` for each session the run ran, in
  order, a failed run's included (the one that failed with what it reported, often nothing);
  empty when the run had nothing to offer. Cost and turns add up over a session's resumes.
- `cost_usd`: a committed run's total, or null if a session didn't report its cost; a failed
  run's total of the costs that were reported, or null if none was.
- `lint_warnings`: how many warnings lint had about the committed wiki; null when the run
  failed.
- `error`: why the run failed, or null.

Entries written before `resumes`, `lint_warnings` and `window_start` were recorded read with
them null.

A copy of a replay target, of a cut's wiki, or of a wiki no librarian built can be dreamed
(`pa_core.librarian.dream_copy`).
Each dreaming run that had candidates to judge is appended to the copy's run log as an entry of
its own shape (`DreamingLogEntry`), told apart by its first key, `run`:

- `run`: `dreaming`.
- `status`, `commit`, `model`, `effort`, `sessions`, `cost_usd`, `lint_warnings`, `error`: as
  above. `model` and `effort` are those of the librarian that dreamed.
- `as_of`: the copy's as-of time, UTC ISO 8601, which the session was told is now.
- `librarian_version`: the version of the librarian whose runs built the wiki, or null when
  nothing names it (a cut whose wiki commit names none, or a wiki no librarian built).
- `dreaming_version`: the version of the librarian that dreamed.
- `candidates`: how many candidates the run judged; `outcomes`: how many got each outcome, by
  the outcome's name. Both null when the run failed.

So a run log holds a replay's runs, then the dreaming runs of its copy; the log of a copy of a
cut's wiki, or of a wiki no librarian built, holds dreaming runs alone.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, PlainSerializer, ValidationError

from pa_core.envelope import Envelope
from pa_core.errors import PaError
from pa_core.l0 import L0Store
from pa_core.librarian.batch import Batch, Window, episode_day, replay_batch, replay_takes
from pa_core.librarian.lookups import QUESTION_CAPS, QuestionCaps
from pa_core.librarian.run import (
    LOOP_AGE_DAYS,
    OCCURRED_TO_FIELD,
    PAGE_THRESHOLD,
    VERSION_FIELD,
    Librarian,
    RunOutcome,
    WikiRepository,
    last_standing_fields,
    run_librarian,
)
from pa_core.librarian.session import (
    LibrarianRunError,
    Phase,
    SessionResult,
    SessionRunner,
)
from pa_core.librarian.wiki import GIT_DIR, TREE
from pa_core.owner import Owner

BATCH_DAYS = 7
"""A replay batch's length in days, unless given otherwise."""

RUN_LOG = "run-log.jsonl"
"""The run log's name in a replay's target directory."""

REFERENCE_COST_PER_OFFERED = 0.064
"""The scale corpus's reference replay's cost per offered episode, in US dollars: $42.37 for
659 offered episodes (#80). A backfill's estimate uses it until a replay has run here."""


@dataclass(frozen=True)
class ReplayTarget:
    """A replay's target directory: the wiki's tree and git directory, and the run log."""

    path: Path

    @property
    def tree(self) -> Path:
        return self.path / TREE

    @property
    def git_dir(self) -> Path:
        return self.path / GIT_DIR

    @property
    def run_log(self) -> Path:
        return self.path / RUN_LOG


type _Utc = Annotated[AwareDatetime, PlainSerializer(lambda m: m.astimezone(UTC).isoformat())]


class RunLogSession(BaseModel):
    """A session in a run log entry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    phase: Phase
    session_id: str | None
    cost_usd: float | None
    turns: int | None
    resumes: int | None = None
    """How many times the run resumed it; null in entries written before it was recorded."""


class RunLogEntry(BaseModel):
    """A run log entry: one run of a replay, committed or failed (see the module docstring)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["committed", "failed"]
    commit: str | None
    occurred_from: _Utc
    occurred_to: _Utc
    window_start: _Utc | None = None
    episodes: int
    skipped: int
    librarian_version: str
    model: str
    effort: str
    sessions: tuple[RunLogSession, ...]
    cost_usd: float | None
    lint_warnings: int | None = None
    error: str | None


class DreamingLogEntry(BaseModel):
    """A run log entry for one dreaming run of a copy, committed or failed (see the module
    docstring)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run: Literal["dreaming"]
    status: Literal["committed", "failed"]
    commit: str | None
    as_of: _Utc
    librarian_version: str | None
    dreaming_version: str
    model: str
    effort: str
    sessions: tuple[RunLogSession, ...]
    cost_usd: float | None
    candidates: int | None
    outcomes: dict[str, int] | None
    lint_warnings: int | None
    error: str | None


class RunLogError(PaError):
    """A run log that can't be read."""


_DREAMING_ENTRY = re.compile(r'\s*\{\s*"run"\s*:\s*"dreaming"')
"""How a dreaming run's entry starts: `run` is its first key."""


def read_run_log(path: Path) -> list[RunLogEntry | DreamingLogEntry]:
    """The entries of the run log at `path`, in order: a replay's runs, and its copy's
    dreaming runs."""
    entries: list[RunLogEntry | DreamingLogEntry] = []
    for number, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        entry = DreamingLogEntry if _DREAMING_ENTRY.match(line) else RunLogEntry
        try:
            entries.append(entry.model_validate_json(line))
        except ValidationError as error:
            raise RunLogError(
                f"{path}:{number} isn't a run log entry: {error.errors()[0]['msg']}"
            ) from error
    return entries


def replay_runs(entries: Iterable[RunLogEntry | DreamingLogEntry]) -> list[RunLogEntry]:
    """The replay's runs among a run log's `entries`, in order."""
    return [entry for entry in entries if isinstance(entry, RunLogEntry)]


@dataclass(frozen=True)
class RunHistory:
    """The runs a run log records of the wiki beside it: a finished replay's, then its
    copy's dreaming runs."""

    replays: tuple[RunLogEntry, ...]
    """The replay's runs, all of one librarian version and the last one committed; none in the
    log of a copy of a cut's wiki."""
    dreams: tuple[DreamingLogEntry, ...]
    """The dreaming runs, all by one librarian version."""

    @property
    def dreaming_version(self) -> str | None:
        """The version of the librarian that dreamed the wiki; None when no dreaming run
        committed, so the wiki is as the replay (or the cut) left it."""
        committed = [entry for entry in self.dreams if entry.status == "committed"]
        return committed[-1].dreaming_version if committed else None

    def dreamed_otherwise(
        self, *, as_of: datetime, librarian_version: str | None
    ) -> DreamingLogEntry | None:
        """The first dreaming run that isn't of the wiki told `as_of` as now and built by
        `librarian_version`, or None when every one is. One wiki is dreamed as of one time,
        so a log with such a run is another wiki's."""
        for entry in self.dreams:
            if entry.as_of != as_of or entry.librarian_version != librarian_version:
                return entry
        return None


def run_history(path: Path) -> RunHistory:
    """The runs in the run log at `path`. Raises RunLogError for any mix but a finished
    replay's runs of one librarian version, then dreaming runs of one version: a replay run
    after a dreaming run, a replay that never committed or that stopped on a failed run, or
    two versions of either."""
    entries = read_run_log(path)
    replays = tuple(replay_runs(entries))
    dreams = tuple(entry for entry in entries if isinstance(entry, DreamingLogEntry))
    if list(entries) != [*replays, *dreams]:
        raise RunLogError(
            f"{path} has a replay run after a dreaming run: a dreamed copy isn't replayed on"
        )
    if replays and not any(entry.status == "committed" for entry in replays):
        raise RunLogError(f"{path} has no committed run")
    versions = sorted({entry.librarian_version for entry in replays})
    if len(versions) > 1:
        raise RunLogError(f"{path} names more than one librarian version: {versions}")
    if replays and replays[-1].status != "committed":
        raise RunLogError(f"{path} ends with a failed run: finish the replay with --resume first")
    for entry in dreams:
        if versions and entry.librarian_version != versions[0]:
            raise RunLogError(
                f"{path} has a dreaming run of a wiki built by librarian version "
                f"{entry.librarian_version}, not {versions[0]}, the replay's"
            )
    dreamers = sorted({entry.dreaming_version for entry in dreams})
    if len(dreamers) > 1:
        raise RunLogError(f"{path} names more than one dreaming version: {dreamers}")
    return RunHistory(replays, dreams)


def cost_per_offered(run_log: Path) -> float | None:
    """What the replay whose run log is at `run_log` cost per offered episode, over its
    committed runs that reported a cost; None when it has none that offered anything."""
    runs = [
        entry
        for entry in replay_runs(read_run_log(run_log))
        if entry.status == "committed" and entry.cost_usd is not None
    ]
    offered = sum(entry.episodes for entry in runs)
    if offered == 0:
        return None
    return sum(entry.cost_usd or 0.0 for entry in runs) / offered


@dataclass(frozen=True)
class ReplayScope:
    """What a windowed replay would take, and how many of them it would offer."""

    taken: tuple[Envelope, ...]
    offered: int


def replay_scope(store: L0Store, *, time_zone: tzinfo, window_start: datetime) -> ReplayScope:
    """What a replay of `store` from `window_start` (to the end of L0) would take and offer:
    its windows put together, whose first carries in the calendar events still going."""
    window = Window(window_start, window_start, carry_in=True)
    taken = tuple(e for e in store.envelopes() if replay_takes(e, window, time_zone))
    batch = replay_batch(store, window, time_zone=time_zone, last=True)
    return ReplayScope(taken, len(batch.episodes) if batch is not None else 0)


class ReplayError(LibrarianRunError):
    """A replay that can't start or resume."""


@dataclass(frozen=True)
class ReplayOutcome:
    """The runs a replay committed, in order (none when it had already finished)."""

    runs: tuple[RunOutcome, ...]


def replay_librarian(
    *,
    store: L0Store,
    owner: Owner,
    time_zone: tzinfo,
    repository: WikiRepository,
    runner: SessionRunner,
    librarian: Librarian,
    run_log: Path,
    batch_days: int = BATCH_DAYS,
    as_of: datetime | None = None,
    window_start: datetime | None = None,
    page_threshold: int = PAGE_THRESHOLD,
    loop_age_days: int = LOOP_AGE_DAYS,
    question_caps: QuestionCaps = QUESTION_CAPS,
    progress: Callable[[RunOutcome], None] = lambda _: None,
) -> ReplayOutcome:
    """Replays L0 through the librarian into `repository`, `batch_days` days at a time.

    Starts after the repository's last committed replay run, or from the beginning in a fresh
    wiki; refuses a wiki that a production run or another librarian version committed to.
    Appends an entry to `run_log` for every run, and calls `progress` after each committed one.
    Raises LibrarianRunError when a run fails, after logging it; the wiki is then as of the
    last committed run, ready to resume.
    """
    if batch_days < 1:
        raise ReplayError(f"a replay batch must be at least 1 day, not {batch_days}")
    if window_start is not None and as_of is not None and window_start >= as_of:
        raise ReplayError(f"the window start ({window_start}) isn't before the as-of time")
    window_start = _window_start(run_log, window_start)
    resume_from = _resume_point(repository, librarian)
    runs: list[RunOutcome] = []
    windows = _windows(store, time_zone, batch_days, resume_from, as_of, window_start)
    for window, last in windows:
        batch = replay_batch(store, window, time_zone=time_zone, last=last)
        if batch is None:
            continue
        try:
            outcome = run_librarian(
                store=store,
                owner=owner,
                time_zone=time_zone,
                repository=repository,
                runner=runner,
                librarian=librarian,
                now=window.end.astimezone(time_zone),
                page_threshold=page_threshold,
                loop_age_days=loop_age_days,
                question_caps=question_caps,
                batch=batch,
            )
        except LibrarianRunError as error:
            append_to_run_log(run_log, _entry(batch, librarian, window_start, error=error))
            raise
        append_to_run_log(run_log, _entry(batch, librarian, window_start, outcome=outcome))
        runs.append(outcome)
        progress(outcome)
    return ReplayOutcome(tuple(runs))


def _window_start(run_log: Path, given: datetime | None) -> datetime | None:
    """The replay's window start: the one its run log records, once it has run (`given` may
    only repeat it), else `given`."""
    if not run_log.exists():
        return given
    entries = replay_runs(read_run_log(run_log))
    if not entries:
        return given
    recorded = entries[0].window_start
    if given is not None and given != recorded:
        started = f"at window start {recorded.isoformat()}" if recorded else "without one"
        raise ReplayError(
            f"the replay was started {started}, not at window start {given.isoformat()}; "
            "resume it with the window it started with"
        )
    return recorded


def _resume_point(repository: WikiRepository, librarian: Librarian) -> datetime | None:
    """Where the last committed replay run's window ended, or None in a fresh wiki. The
    wiki's last run must be a replay's: a wiki that was dreamed since isn't replayed on."""
    fields = last_standing_fields(repository)
    if OCCURRED_TO_FIELD not in fields:
        if fields:
            raise ReplayError(
                "the wiki's last commit isn't a replay's run, so a replay can't resume it"
            )
        return None
    if fields.get(VERSION_FIELD) != librarian.version:
        raise ReplayError(
            f"the wiki was replayed by librarian version {fields.get(VERSION_FIELD)}, not this one "
            f"({librarian.version}); replay into a fresh wiki instead"
        )
    return datetime.fromisoformat(fields[OCCURRED_TO_FIELD])


def _windows(
    store: L0Store,
    time_zone: tzinfo,
    batch_days: int,
    resume_from: datetime | None,
    as_of: datetime | None,
    window_start: datetime | None,
) -> Iterator[tuple[Window, bool]]:
    """Each window to replay, and whether it's the last."""
    days = [episode_day(e, time_zone) for e in store.envelopes()]
    if not days:
        return
    first, latest = min(days), max(days)
    length = timedelta(days=batch_days)
    # A windowed replay's first window also takes the calendar events still going at the
    # window start, such as a weekly class that began a year before it.
    carry_in = window_start is not None and resume_from is None
    if resume_from is not None:
        start = resume_from
        end = _midnight(start.astimezone(time_zone).date() + length, time_zone)
    else:
        # The first window is the window start's week (else the first episode's), from it.
        start = window_start or _midnight(_monday(first), time_zone)
        end = _midnight(_monday(start.astimezone(time_zone).date()) + length, time_zone)
    while as_of is None or start < as_of:
        if as_of is None and start.astimezone(time_zone).date() > latest:
            return
        last = end >= as_of if as_of is not None else end.astimezone(time_zone).date() > latest
        yield Window(start, min(end, as_of) if as_of is not None else end, carry_in), last
        if last:
            return
        start, end = end, _midnight(end.astimezone(time_zone).date() + length, time_zone)
        carry_in = False


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _midnight(day: date, time_zone: tzinfo) -> datetime:
    return datetime.combine(day, time(), tzinfo=time_zone)


def _entry(
    batch: Batch,
    librarian: Librarian,
    window_start: datetime | None,
    *,
    outcome: RunOutcome | None = None,
    error: LibrarianRunError | None = None,
) -> RunLogEntry:
    """The run log's entry for a run of `batch`: committed with `outcome`, or failed with
    `error`."""
    assert batch.window is not None
    sessions = outcome.sessions if outcome else error.sessions if error else ()
    return RunLogEntry(
        status="committed" if outcome else "failed",
        commit=outcome.commit if outcome else None,
        occurred_from=batch.window.start,
        occurred_to=batch.window.end,
        window_start=window_start,
        episodes=len(batch.episodes),
        skipped=batch.captured - len(batch.episodes),
        librarian_version=librarian.version,
        model=librarian.model,
        effort=librarian.effort,
        sessions=logged_sessions(sessions),
        cost_usd=run_cost(sessions, committed=outcome is not None),
        lint_warnings=len(outcome.warnings) if outcome else None,
        error=str(error) if error else None,
    )


def logged_sessions(
    sessions: Sequence[tuple[Phase, SessionResult]],
) -> tuple[RunLogSession, ...]:
    """A run's `sessions` as a run log entry lists them, in order."""
    return tuple(
        RunLogSession(
            phase=phase,
            session_id=result.session_id,
            cost_usd=result.cost_usd,
            turns=result.turns,
            resumes=result.resumes,
        )
        for phase, result in sessions
    )


def run_cost(sessions: Sequence[tuple[Phase, SessionResult]], *, committed: bool) -> float | None:
    """What a run log entry says a run of `sessions` cost: a `committed` run's total, or None
    if a session didn't report its cost; a failed run's total of the costs that were reported,
    or None if none was. What a failed run cost is what its sessions reported, never a made-up
    zero."""
    costs = [result.cost_usd for _, result in sessions]
    known = [cost for cost in costs if cost is not None]
    if committed:
        return None if None in costs else round(sum(known), 6)
    return round(sum(known), 6) if known else None


def append_to_run_log(run_log: Path, entry: RunLogEntry | DreamingLogEntry) -> None:
    run_log.parent.mkdir(parents=True, exist_ok=True)
    with run_log.open("a", encoding="utf-8") as log:
        log.write(entry.model_dump_json() + "\n")
