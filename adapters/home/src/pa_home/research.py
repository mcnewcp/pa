"""The research step over the data root's wiki, in the home instance (spec #184,
`pa_core.librarian.research`).

It runs over the live wiki only: the data root's, with the data root's research log. Nothing
that replays, dreams a copy, or runs an eval reaches it, so no lookup is made over anything
but the wiki the owner's PA keeps.

Whatever happens, the step is recorded in the status as its last run (`pa_core.status.
ResearchRun`), in counts, a cost and a failure's reason without content, with how many
questions wait on the wiki's pages as last committed.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from zoneinfo import ZoneInfo

from pa_core.atomic import write_atomically
from pa_core.librarian.lookups import asked_questions, waiting_count
from pa_core.librarian.research import ResearchOutcome, run_research
from pa_core.librarian.research_log import Lookup, Outcome, ResearchLogError
from pa_core.librarian.session import LibrarianRunError
from pa_core.owner import Owner
from pa_core.status import Failure, ResearchRun, read_status, write_status
from pa_home.agent import wall_clock
from pa_home.capture import failure_reason as job_failure_reason
from pa_home.config import (
    RESEARCH_COMMAND_VAR,
    RESEARCH_QUESTIONS_VAR,
    RESEARCH_SANDBOX_VAR,
    ConfigError,
    DataRoot,
    LibrarianConfig,
    ResearchConfig,
)
from pa_home.filesystem_l0 import FilesystemL0
from pa_home.git_wiki import GitWikiRepository
from pa_home.lock import LockHeld
from pa_home.research_log import FilesystemResearchLog
from pa_home.research_worker import ResearchSandboxError, research_worker

RESEARCH_ERROR = "research-run.txt"
"""The file, in the data root's `run_errors`, holding the last failed recording's error: it
quotes pages and lint findings, so no command prints it."""


def run(
    data_root: DataRoot,
    *,
    owner: Owner,
    time_zone: ZoneInfo,
    librarian: LibrarianConfig,
    config: ResearchConfig,
    now: Callable[[], datetime] = wall_clock,
) -> ResearchOutcome:
    """Runs the research step once over the data root's wiki, telling it `now`'s time as now:
    at most `config.questions_per_night` questions sent, each in a worker session run as
    `config` says, every lookup kept in the data root's research log, and the answers recorded
    on their pages in one commit. Lint goes by the `librarian`'s thresholds. The caller holds
    the data root's lock.

    Refused as configuration, before anything is read, when the step would send a question and
    no command reaches the worker's VM (`ResearchConfig.command`). With the worker's sandbox,
    the step runs its sessions there, started before the first and stopped after the last
    (`pa_home.research_worker.research_worker`). A recording that fails lint is discarded, and
    its whole error kept under the data root (`RESEARCH_ERROR`) before it is raised again.
    Whatever happens, the step is recorded in the status, a failed one with `failure_reason`.
    """
    started = now()
    log = FilesystemResearchLog(data_root.research_log)
    try:
        outcome = _step(data_root, owner, time_zone, librarian, config, log, started)
    except Exception as error:
        cost, sessions = _spent(log, started)
        failed = ResearchRun(
            at=started,
            succeeded=False,
            reason=failure_reason(error),
            questions_per_night=config.questions_per_night,
            sessions=sessions,
            cost_usd=cost,
        )
        _record(data_root, now, failed)
        if isinstance(error, LibrarianRunError):
            _keep_error(data_root, error, started)
        raise
    counts = outcome.question_counts
    succeeded = ResearchRun(
        at=started,
        succeeded=True,
        questions_per_night=config.questions_per_night,
        sent=len(outcome.questions),
        sessions=len(outcome.lookups),
        answered=counts[Outcome.ANSWERED],
        no_answer=counts[Outcome.NO_ANSWER],
        failed=counts[Outcome.FAILED],
        waiting=outcome.waiting,
        refused=outcome.refused,
        from_log=outcome.from_log,
        facts=outcome.facts,
        cost_usd=_cost(outcome.lookups),
    )
    _record(data_root, now, succeeded)
    return outcome


def _step(
    data_root: DataRoot,
    owner: Owner,
    time_zone: ZoneInfo,
    librarian: LibrarianConfig,
    config: ResearchConfig,
    log: FilesystemResearchLog,
    started: datetime,
) -> ResearchOutcome:
    if config.questions_per_night > 0 and config.command is None:
        raise ConfigError(
            f"Neither {RESEARCH_SANDBOX_VAR} nor {RESEARCH_COMMAND_VAR} is set: the research "
            "worker runs only in its VM, whose managed settings leave it web search alone, "
            f"never as `claude` on the host. Set {RESEARCH_SANDBOX_VAR} to its sandbox "
            f"(research-sandbox.sh), or set {RESEARCH_QUESTIONS_VAR} to 0 to send nothing."
        )
    repository = GitWikiRepository.open(data_root.wiki, data_root.wiki_git)
    today = started.astimezone(time_zone)
    # With the cap at 0 there may be no command, and the worker is never asked.
    with research_worker(config) as worker:
        return run_research(
            store=FilesystemL0(data_root.l0),
            owner=owner,
            repository=repository,
            worker=worker,
            log=log,
            now=today,
            cap=config.questions_per_night,
            reuse_days=config.reuse_days,
            thresholds=librarian.dreaming.thresholds(today.date()),
        )


def report(run: ResearchRun) -> str:
    """A research step's record, as a command prints it: counts, a cost and a reason, never a
    question, an answer, or a source."""
    cost = "" if run.cost_usd is None else f", cost ${run.cost_usd:.4f}"
    if not run.succeeded:
        return f"failed ({run.reason}){cost}"
    if run.questions_per_night == 0:
        return f"lookups are off ({RESEARCH_QUESTIONS_VAR} is 0), nothing sent"
    from_log = f"; {run.from_log} settled from the log" if run.from_log else ""
    refused = f"; {run.refused} out of form, never sent" if run.refused else ""
    return (
        f"sent {run.sent} questions ({run.answered} answered, {run.no_answer} no answer, "
        f"{run.failed} failed) in {run.sessions} sessions{cost}; {run.waiting} waiting past "
        f"the cap; {run.facts} fact lines recorded{from_log}{refused}"
    )


def record_step_not_made(
    data_root: DataRoot, reason: str, *, now: Callable[[], datetime] = wall_clock
) -> None:
    """Records in the status a research step that failed before it started, such as one whose
    configuration couldn't be read, with `reason`, which must hold no content."""
    at = now()
    _record(data_root, now, ResearchRun(at=at, succeeded=False, reason=reason))


def failure_reason(error: Exception) -> str:
    """Why a research step failed, without content: a failed recording's error quotes pages
    and lint findings, so it is named by where it failed alone, and only the errors whose
    messages hold no content by construction are given as they are."""
    if isinstance(error, LibrarianRunError):
        return "the recording failed and was discarded; the research log keeps what came back"
    if isinstance(error, ResearchSandboxError):
        return "the research worker's sandbox could not be set up or taken down"
    if isinstance(error, ConfigError | LockHeld | ResearchLogError):
        # Content-free by construction: configuration names variables and paths, the lock
        # says it is held, and the research log names a record's id, file and field. Any other
        # error (git's, for one, which quotes what it said about a page) is named by its type.
        return str(error)
    return job_failure_reason(error)


def _record(data_root: DataRoot, now: Callable[[], datetime], run: ResearchRun) -> None:
    """Writes `run` into the status as the research step's last run, a failed one as its last
    failure too, with how many questions wait on the wiki's pages as last committed. Everything
    else there stands."""
    status = read_status(data_root.status)
    research = status.research.model_copy(update={"last_run": run})
    if not run.succeeded:
        failure = Failure(at=run.at, reason=run.reason or "the research step failed")
        research = research.model_copy(update={"last_failure": failure})
    update: dict[str, object] = {"research": research}
    if (waiting := _waiting(data_root)) is not None:
        update["wiki"] = status.wiki.model_copy(update={"questions_waiting": waiting})
    write_status(data_root.status, status.model_copy(update=update), at=now())


def _waiting(data_root: DataRoot) -> int | None:
    """How many questions wait on the wiki's pages as last committed; None when there is no
    wiki yet, or it can't be read, so a failed step's own reason stands."""
    if not data_root.wiki_git.exists():
        return None
    try:
        repository = GitWikiRepository.open(data_root.wiki, data_root.wiki_git)
        return waiting_count(asked_questions(repository.tree))
    except Exception:
        return None


def _cost(lookups: Sequence[Lookup]) -> float | None:
    """What `lookups`' sessions reported they cost together; None when none reported a cost."""
    costs = [lookup.cost_usd for lookup in lookups if lookup.cost_usd is not None]
    return sum(costs) if costs else None


def _spent(log: FilesystemResearchLog, started: datetime) -> tuple[float | None, int | None]:
    """What a failed step that started at `started` spent, as its records in the log say: its
    sessions' cost, and how many it ran. None for both when the log can't be read."""
    try:
        mine = [lookup for lookup in log.records() if lookup.sent_at == started]
    except Exception:
        return None, None
    return _cost(mine), len(mine)


def _keep_error(data_root: DataRoot, error: LibrarianRunError, started: datetime) -> None:
    kept = data_root.run_errors / RESEARCH_ERROR
    kept.parent.mkdir(parents=True, exist_ok=True)
    # Its notes say what failed after it, such as the worker's sandbox failing to stop.
    whole = "\n".join([str(error), *getattr(error, "__notes__", ())])
    write_atomically(kept, f"{started.isoformat()}\n{whole}\n".encode(), mode=0o600)
