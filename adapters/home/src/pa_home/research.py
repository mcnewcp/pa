"""The research step over the data root's wiki, in the home instance (spec #184,
`pa_core.librarian.research`).

It runs over the live wiki only: the data root's, with the data root's research log. Nothing
that replays, dreams a copy, or runs an eval reaches it, so no lookup is made over anything
but the wiki the owner's PA keeps.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from pa_core.atomic import write_atomically
from pa_core.librarian.research import ResearchOutcome, run_research
from pa_core.librarian.session import LibrarianRunError
from pa_core.owner import Owner
from pa_home.agent import wall_clock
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
from pa_home.research_log import FilesystemResearchLog
from pa_home.research_worker import research_worker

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
    """
    if config.questions_per_night > 0 and config.command is None:
        raise ConfigError(
            f"Neither {RESEARCH_SANDBOX_VAR} nor {RESEARCH_COMMAND_VAR} is set: the research "
            "worker runs only in its VM, whose managed settings leave it web search alone, "
            f"never as `claude` on the host. Set {RESEARCH_SANDBOX_VAR} to its sandbox "
            f"(research-sandbox.sh), or set {RESEARCH_QUESTIONS_VAR} to 0 to send nothing."
        )
    started = now()
    repository = GitWikiRepository.open(data_root.wiki, data_root.wiki_git)
    today = started.astimezone(time_zone)
    try:
        # With the cap at 0 there may be no command, and the worker is never asked.
        with research_worker(config) as worker:
            return run_research(
                store=FilesystemL0(data_root.l0),
                owner=owner,
                repository=repository,
                worker=worker,
                log=FilesystemResearchLog(data_root.research_log),
                now=today,
                cap=config.questions_per_night,
                reuse_days=config.reuse_days,
                thresholds=librarian.dreaming.thresholds(today.date()),
            )
    except LibrarianRunError as error:
        kept = data_root.run_errors / RESEARCH_ERROR
        kept.parent.mkdir(parents=True, exist_ok=True)
        # Its notes say what failed after it, such as the worker's sandbox failing to stop.
        whole = "\n".join([str(error), *getattr(error, "__notes__", ())])
        write_atomically(kept, f"{started.isoformat()}\n{whole}\n".encode(), mode=0o600)
        raise
