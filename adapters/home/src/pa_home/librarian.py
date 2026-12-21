"""The librarian on the home instance: a run over the data root, or a replay into a fresh wiki,
wired to its home adapters.

A run's wiki and its git directory live in the data root. A replay's live in its target
directory (`ReplayTarget`), beside its run log, and it replays either
the data root's L0 or a corpus ingested into a throwaway data root. A dreaming run reviews the
data root's wiki (`dream`), or a copy of a replay target, of a cut's wiki, or of a wiki no
librarian built, laid out as a replay's target is (`dream_copy`). Each run (each replay) renders
the librarian project as committed (the project its librarian version names) into a temporary
directory, the sessions' working directory, and runs the sessions with the configured command.

With a sandbox configured (the librarian's VM), each run (each replay) is wrapped in it:

- `<sandbox> start <l0> <project> <wiki>` is given the host's paths, before any session. It
  makes them visible where the sessions run (in the VM: L0 and the project read-only, the wiki
  writable, and nothing else) and prints, as a JSON object with the keys `l0`, `project` and
  `wiki`, where the sessions see them. The project is rendered for those paths after it starts,
  into the directory it was given.
- `<sandbox> kill` kills every session process in it, when a session runs out of time: killing
  the command that started a session there doesn't reach it, and it must be dead before the run
  discards what it wrote.
- `<sandbox> stop` takes it down afterwards, whatever happened, even after a failed start.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

from pa_core.atomic import write_atomically
from pa_core.catalog import open_catalog
from pa_core.errors import PaError
from pa_core.ingest import ingest, is_hidden
from pa_core.librarian import dreaming
from pa_core.librarian.dream_copy import (
    DreamCopyError,
    replayed_source,
    run_copy_dreaming,
    stated_source,
)
from pa_core.librarian.dreaming import (
    CandidateCounts,
    DreamingOutcome,
    last_dreaming_at,
    run_dreaming,
)
from pa_core.librarian.lookups import asked_questions, waiting_count
from pa_core.librarian.replay import BATCH_DAYS, ReplayOutcome, ReplayTarget, replay_librarian
from pa_core.librarian.research_log import NO_FACTS, ExternalFacts
from pa_core.librarian.run import (
    Librarian,
    RunOutcome,
    WikiSeedError,
    last_cursor,
    run_librarian,
    seed_wiki,
)
from pa_core.librarian.session import (
    LibrarianRunError,
    Phase,
    SessionPaths,
    SessionResult,
)
from pa_core.librarian.version import librarian_version
from pa_core.librarian.wiki import open_proposals
from pa_core.owner import Owner
from pa_core.status import DreamingRun, LibrarianRun, read_status, write_status
from pa_home.agent import wall_clock
from pa_home.capture import failure_reason
from pa_home.claude_session import ClaudeSessionRunner
from pa_home.config import DataRoot, LibrarianConfig
from pa_home.cut import Cut
from pa_home.filesystem_l0 import FilesystemL0
from pa_home.git_wiki import GitWikiRepository
from pa_home.librarian_project import (
    LIBRARIAN_PROJECT,
    project_files,
    render_librarian_project,
)
from pa_home.research_log import FilesystemResearchLog


class ReplayTargetError(PaError):
    """A replay target that is neither fresh nor, when resuming, a replay's."""


class LibrarianSandboxError(PaError):
    """The sandbox the librarian's sessions run in could not be set up or taken down."""


def run(
    data_root: DataRoot,
    *,
    owner: Owner,
    time_zone: ZoneInfo,
    config: LibrarianConfig,
    project: Path = LIBRARIAN_PROJECT,
    now: Callable[[], datetime] = wall_clock,
) -> RunOutcome:
    """Runs the librarian over the episodes captured since the last run, telling it `now`'s
    time as "now". `project` is the librarian project's source, run as committed
    (`project_files`).

    Whatever happens, the run is recorded in the status: the time the wiki is current through
    (its cursor's capture time) and the run's outcome, a failure's reason without content. The
    caller holds the data root's lock, so the status holds still.
    """
    started = now()
    repository = GitWikiRepository.open(data_root.wiki, data_root.wiki_git)
    try:
        files = project_files(project)
        with _runner(data_root.l0, data_root.wiki, owner, config, files) as runner:
            outcome = run_librarian(
                store=FilesystemL0(data_root.l0),
                owner=owner,
                time_zone=time_zone,
                repository=repository,
                runner=runner,
                librarian=_librarian(config, files),
                now=started.astimezone(time_zone),
                page_threshold=config.page_threshold,
                loop_age_days=config.loop_age_days,
                question_caps=config.question_caps,
                facts=external_facts(data_root),
            )
    except Exception as error:
        sessions = error.sessions if isinstance(error, LibrarianRunError) else ()
        failed = LibrarianRun(
            at=started, succeeded=False, reason=run_failure_reason(error), cost_usd=_cost(sessions)
        )
        _record(data_root, repository, now, failed)
        _keep_error(data_root.run_errors / RUN_ERROR, error, started)
        raise
    took = outcome.batch is not None
    succeeded = LibrarianRun(
        at=started,
        succeeded=True,
        cost_usd=_cost(outcome.sessions),
        warnings=len(outcome.warnings) if took else None,
        check_offs_unplaced=outcome.check_offs_unplaced if took else None,
    )
    _record(data_root, repository, now, succeeded)
    return outcome


def dream(
    data_root: DataRoot,
    *,
    owner: Owner,
    time_zone: ZoneInfo,
    config: LibrarianConfig,
    project: Path = LIBRARIAN_PROJECT,
    now: Callable[[], datetime] = wall_clock,
) -> DreamingOutcome:
    """Runs dreaming once over the data root's wiki, telling its session `now`'s time as
    "now": the librarian's review of the whole wiki, as one commit of its own. `project` is the
    librarian project's source, run as committed (`project_files`), in the sandbox a nightly
    run's sessions run in, with the same model, effort, turn limit, and timeout.

    Whatever happens, the run is recorded in the status as the last dreaming run, in counts
    and a failure's reason without content, beside the librarian run's own record. A run that
    found nothing to judge is recorded too: the review happened. The caller holds the data
    root's lock, as for `run`.
    """
    started = now()
    repository = GitWikiRepository.open(data_root.wiki, data_root.wiki_git)
    try:
        files = project_files(project)
        with _runner(data_root.l0, data_root.wiki, owner, config, files) as runner:
            outcome = run_dreaming(
                store=FilesystemL0(data_root.l0),
                owner=owner,
                repository=repository,
                runner=runner,
                librarian=_librarian(config, files),
                now=started.astimezone(time_zone),
                settings=config.dreaming,
                facts=external_facts(data_root),
                question_caps=config.question_caps,
            )
    except Exception as error:
        sessions = error.sessions if isinstance(error, LibrarianRunError) else ()
        failed = DreamingRun(
            at=started, succeeded=False, reason=run_failure_reason(error), cost_usd=_cost(sessions)
        )
        _record(data_root, repository, now, failed)
        _keep_error(data_root.run_errors / DREAMING_ERROR, error, started)
        raise
    succeeded = DreamingRun(
        at=started,
        succeeded=True,
        cost_usd=_cost(outcome.sessions),
        candidates=len(outcome.candidates),
        outcomes=outcome.counts,
        held_back=outcome.held_back,
        left_over=outcome.left_over,
    )
    _record(data_root, repository, now, succeeded)
    return outcome


def external_facts(data_root: DataRoot) -> ExternalFacts:
    """What the data root's research log says each fact line in its wiki is: what lint holds
    the wiki's fact lines to."""
    return ExternalFacts.of(FilesystemResearchLog(data_root.research_log).records())


def count_candidates(
    data_root: DataRoot,
    *,
    owner: Owner,
    time_zone: ZoneInfo,
    config: LibrarianConfig,
    now: Callable[[], datetime] = wall_clock,
) -> CandidateCounts:
    """Counts what a dreaming run at `now` would find in the data root's wiki, as `dream`
    would flag it, without running a session, committing, or recording anything. The caller
    holds the data root's lock, so no run is part way through the wiki."""
    return dreaming.count_candidates(
        store=FilesystemL0(data_root.l0),
        owner=owner,
        repository=GitWikiRepository.open(data_root.wiki, data_root.wiki_git),
        now=now().astimezone(time_zone),
        settings=config.dreaming,
        facts=external_facts(data_root),
    )


def dreaming_due(
    data_root: DataRoot,
    *,
    time_zone: ZoneInfo,
    config: LibrarianConfig,
    now: Callable[[], datetime] = wall_clock,
) -> bool:
    """Whether the nightly job should dream at `now`: dreaming is on (an interval of 0 turns
    it off), and the wiki's last review is at least `config.dreaming_interval_days` old, or it
    has had none.

    The last review is the last dreaming run whose commit still stands (`last_dreaming_at`),
    by hand or by the job. A run that found nothing to judge commits nothing, so it is known
    by the status's record of it alone, and counts too: the candidates it weighed are the same
    ones the next night, and a review that judged nothing is still that week's review. A failed
    run counts for nothing, so the next night tries again, and neither does a reverted one, so
    its candidates are judged again the next night.

    The interval is in days of `time_zone`'s calendar, the owner's, so a night that starts a
    few minutes earlier than last week's is still a week later.
    """
    if config.dreaming_interval_days == 0:
        return False
    repository = GitWikiRepository.open(data_root.wiki, data_root.wiki_git)
    reviews = [last_dreaming_at(repository)]
    recorded = read_status(data_root.status).wiki.last_dreaming
    if recorded is not None and recorded.succeeded and recorded.candidates == 0:
        reviews.append(recorded.at)
    last = max((review for review in reviews if review is not None), default=None)
    if last is None:
        return True
    today = now().astimezone(time_zone).date()
    return (today - last.astimezone(time_zone).date()).days >= config.dreaming_interval_days


def outcome_counts(counts: Mapping[str, int]) -> str:
    """A dreaming run's count per outcome, as a run's report and `pa status` both show it."""
    return ", ".join(f"{count} {outcome}" for outcome, count in counts.items())


def dreaming_report(outcome: DreamingOutcome) -> str:
    """What a dreaming run did, as the command that ran it prints it after its own name:
    counts, never content."""
    if outcome.commit is None and outcome.held_back:
        return f"nothing to judge; every candidate is held back ({outcome.held_back})"
    if outcome.commit is None:
        return "no candidates in the wiki"
    left_over = f"; {outcome.left_over} over the cap" if outcome.left_over else ""
    return (
        f"judged {len(outcome.candidates)} candidates ({outcome_counts(outcome.counts)}); "
        f"committed {outcome.commit[:8]}; {len(outcome.warnings)} lint warnings{left_over}"
    )


def dream_copy(
    target: Path,
    *,
    corpus: Sequence[Path] = (),
    cut: Cut | None = None,
    as_of: datetime | None = None,
    owner: Owner,
    time_zone: ZoneInfo,
    config: LibrarianConfig,
    project: Path = LIBRARIAN_PROJECT,
) -> DreamingOutcome:
    """Runs dreaming once over the copy in `target`, at the copy's as-of time, which its
    session is told is now, and appends the run to the copy's run log.

    `target` is laid out as a replay's target is (`ReplayTarget`), and its `wiki/` is a copy
    of one of three things:

    - a replay target's wiki, with its run log beside it, replayed over `corpus`: directories
      of raw payloads, ingested into a throwaway data root as a replay ingests them. Its as-of
      time is the end of the replay's last run.
    - `cut`'s wiki. It is dreamed over the cut's L0, at the cut's as-of time, with its fact
      lines held to the cut's research log, and gets a run log with its first run. The copy
      takes the cut's L0 and log by reference: neither is copied beside it.
    - a wiki no librarian built, over `corpus`. It is dreamed over the corpus, ingested the
      same way, as of `as_of`, the time given for it, and gets a run log with its first run
      too. Nothing here tells such a copy from any other wiki: the caller answers for what
      `target` holds.

    The copy's git directory is made beside it on its first run and kept, so a later run
    finds the earlier ones. The run is `dream`'s otherwise: the same project, sandbox, model,
    and thresholds.
    """
    layout = ReplayTarget(target)
    if not layout.tree.is_dir():
        raise DreamCopyError(
            f"{target} has no {layout.tree.name}/: it isn't a copy of a replay target, of a "
            "cut's wiki, or of a wiki no librarian built"
        )
    if as_of is not None:
        if cut is not None or not corpus:
            raise DreamCopyError(
                f"{target} is dreamed as of a time given for it only as a copy of a wiki no "
                "librarian built, over a corpus: give the corpus, and no cut, whose as-of time "
                "is its own"
            )
        source = stated_source(layout.run_log, as_of=as_of)
    elif cut is not None:
        if cut.manifest.wiki is None:
            raise DreamCopyError(f"the cut {cut.name} holds no wiki, so {target} isn't its copy")
        source = stated_source(
            layout.run_log,
            as_of=cut.as_of,
            librarian_version=cut.manifest.wiki.librarian_version,
            cursor=cut.manifest.wiki.cursor,
        )
    elif not layout.run_log.is_file():
        raise DreamCopyError(
            f"{target} has no {layout.run_log.name}: it isn't a copy of a replay target, "
            "whose run log says which librarian built the wiki, and as of when"
        )
    else:
        source = replayed_source(layout.run_log)
    facts = cut.facts() if cut else NO_FACTS
    with nullcontext(cut.l0) if cut else _l0(None, corpus, owner, time_zone, source.as_of) as l0:
        repository = GitWikiRepository.open(layout.tree, layout.git_dir)
        files = project_files(project)
        with _runner(l0, layout.tree, owner, config, files) as runner:
            return run_copy_dreaming(
                store=FilesystemL0(l0),
                owner=owner,
                time_zone=time_zone,
                repository=repository,
                runner=runner,
                librarian=_librarian(config, files),
                run_log=layout.run_log,
                source=source,
                settings=config.dreaming,
                facts=facts,
                question_caps=config.question_caps,
            )


def record_run_not_made(
    data_root: DataRoot, reason: str, *, now: Callable[[], datetime] = wall_clock
) -> None:
    """Records in the status a run that failed before it started, such as one the nightly job
    held back or one with no configuration, with `reason`, which must hold no content."""
    at = now()
    repository = GitWikiRepository.open(data_root.wiki, data_root.wiki_git)
    _record(data_root, repository, now, LibrarianRun(at=at, succeeded=False, reason=reason))


def _record(
    data_root: DataRoot,
    repository: GitWikiRepository,
    now: Callable[[], datetime],
    run: LibrarianRun | DreamingRun,
) -> None:
    """Writes into the status's part for the wiki the `run` that just ended (a librarian run
    as its `last_run`, a dreaming run as its `last_dreaming`), with what the wiki as last
    committed says: the time it is current through, how many proposals are open, and how many
    questions wait. Everything
    else there stands, so a librarian run keeps the last dreaming run's record, and a dreaming
    run the librarian run's."""
    cursor = last_cursor(repository)
    status = read_status(data_root.status)
    wiki = status.wiki.model_copy(
        update={
            "current_through": None if cursor is None else cursor.captured_at,
            "open_proposals": len(open_proposals(repository.tree)),
            "questions_waiting": waiting_count(asked_questions(repository.tree)),
            "last_run" if isinstance(run, LibrarianRun) else "last_dreaming": run,
        }
    )
    write_status(data_root.status, status.model_copy(update={"wiki": wiki}), at=now())


def _cost(sessions: Sequence[tuple[Phase, SessionResult]]) -> float | None:
    """What the sessions cost together: None if any didn't report its cost."""
    costs = [result.cost_usd for _, result in sessions]
    if any(cost is None for cost in costs):
        return None
    return sum(cost for cost in costs if cost is not None)


RUN_ERROR = "librarian-run.txt"
"""The file, in the data root's `run_errors`, holding the last failed librarian run's error."""
DREAMING_ERROR = "dreaming-run.txt"
"""The same for the last failed dreaming run."""


def _keep_error(file: Path, error: Exception, at: datetime) -> None:
    """Keeps a failed run's whole `error` in `file`, readable by the owner alone, in place of
    the last one kept there. A run's error quotes pages, lint findings, and what the session
    said, so it is the owner's to read, under the data root: a command prints only where the
    run failed (`run_failure_reason`). Any other error quotes none, and is printed whole."""
    if not isinstance(error, LibrarianRunError):
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(file, f"{at.isoformat()}\n{error}\n".encode(), mode=0o600)


def run_failure_reason(error: Exception) -> str:
    """Why a run failed, without content: a run's error quotes pages, paths, and what the
    session said, so it's named by where it failed alone."""
    if isinstance(error, LibrarianRunError):
        if error.sessions:
            phase, _ = error.sessions[-1]
            return f"the run failed in its {phase} session and was discarded"
        return "the run failed and was discarded"
    if isinstance(error, LibrarianSandboxError):
        return "the librarian's sandbox could not be set up or taken down"
    return failure_reason(error)


def replay(
    target: Path,
    *,
    data_root: DataRoot | None = None,
    corpus: Sequence[Path] = (),
    owner: Owner,
    time_zone: ZoneInfo,
    config: LibrarianConfig,
    batch_days: int = BATCH_DAYS,
    as_of: datetime | None = None,
    window_start: datetime | None = None,
    resume: bool = False,
    project: Path = LIBRARIAN_PROJECT,
    now: Callable[[], datetime] = wall_clock,
    progress: Callable[[RunOutcome], None] = lambda _: None,
) -> ReplayOutcome:
    """Replays L0 through the librarian into a fresh wiki in `target`, a batch at a time.

    L0 is the `data_root`'s, or `corpus` (directories of raw payloads, one directory per source
    as in the inbox) ingested into a throwaway data root, captured at `as_of` (else `now`'s
    time). With a `window_start`, the first batch is the window start's week, and nothing that
    occurred before it is offered but the calendar events still going at it, such as a series.
    `target` must be new or empty, unless `resume`, when it
    must hold a replay to carry on from its last committed run.
    """
    layout = ReplayTarget(target)
    if resume and not layout.git_dir.is_dir():
        raise ReplayTargetError(f"{target} holds no replay to resume")
    if not resume and target.exists() and any(target.iterdir()):
        raise ReplayTargetError(
            f"{target} isn't empty; a replay runs into a fresh wiki (or give --resume to carry "
            "on with the replay in it)"
        )
    with _l0(data_root, corpus, owner, time_zone, as_of or now()) as l0:
        repository = GitWikiRepository.open(layout.tree, layout.git_dir)
        files = project_files(project)
        with _runner(l0, layout.tree, owner, config, files) as runner:
            return replay_librarian(
                store=FilesystemL0(l0),
                owner=owner,
                time_zone=time_zone,
                repository=repository,
                runner=runner,
                librarian=_librarian(config, files),
                run_log=layout.run_log,
                batch_days=batch_days,
                as_of=as_of,
                window_start=window_start,
                page_threshold=config.page_threshold,
                loop_age_days=config.loop_age_days,
                question_caps=config.question_caps,
                progress=progress,
            )


def seed(
    data_root: DataRoot,
    eval_wiki: Path,
    *,
    owner: Owner,
    captured_through: datetime | None = None,
    now: Callable[[], datetime] = wall_clock,
) -> str:
    """Seeds the data root's fresh wiki from `eval_wiki` (a replay's target, or an eval wiki
    kept in the evals tree: its `wiki/` and run log), replayed over the same episodes as the
    data root's L0, such as the scale corpus the data root was reseeded with. The commit's
    cursor takes every episode captured up to `captured_through` (all of L0 without it: seed
    right after the reseed). Returns the commit."""
    source = ReplayTarget(eval_wiki).tree
    if not source.is_dir():
        raise WikiSeedError(f"{eval_wiki} has no wiki/: it isn't an eval wiki")
    return seed_wiki(
        store=FilesystemL0(data_root.l0),
        owner=owner,
        repository=GitWikiRepository.open(data_root.wiki, data_root.wiki_git),
        source=source,
        now=now(),
        captured_through=captured_through,
    )


@contextmanager
def _l0(
    data_root: DataRoot | None,
    corpus: Sequence[Path],
    owner: Owner,
    time_zone: ZoneInfo,
    captured_at: datetime,
) -> Iterator[Path]:
    """The data root's L0, or the corpus ingested into a throwaway one."""
    if not corpus:
        if data_root is None:
            raise ReplayTargetError("a replay needs a data root or a corpus")
        yield data_root.l0
        return
    with tempfile.TemporaryDirectory(prefix="pa-replay-") as directory:
        throwaway = DataRoot(Path(directory))
        _copy_into_inbox(corpus, throwaway.inbox)
        store = FilesystemL0(throwaway.l0)
        with open_catalog(throwaway.catalog, store) as catalog:
            ingest(
                throwaway.inbox, store, catalog, owner, time_zone=time_zone, now=lambda: captured_at
            )
        yield throwaway.l0


def _copy_into_inbox(corpus: Sequence[Path], inbox: Path) -> None:
    for directory in corpus:
        if not directory.is_dir():
            raise ReplayTargetError(f"corpus directory not found: {directory}")
        for payload in sorted(directory.rglob("*")):
            relative = payload.relative_to(directory)
            if payload.is_file() and not is_hidden(relative):
                (inbox / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(payload, inbox / relative)


def _librarian(config: LibrarianConfig, files: Mapping[str, bytes]) -> Librarian:
    """The librarian that runs the project made of `files`: the same files the sessions run."""
    return Librarian(
        version=librarian_version(files, model=config.model, effort=config.effort),
        model=config.model,
        effort=config.effort,
    )


@contextmanager
def _runner(
    l0: Path, wiki: Path, owner: Owner, config: LibrarianConfig, files: Mapping[str, bytes]
) -> Iterator[ClaudeSessionRunner]:
    """A session runner in the librarian project made of `files`, rendered for where the
    sessions see `l0` and `wiki`: in the sandbox, if one is configured, else on the host."""
    with tempfile.TemporaryDirectory(prefix="pa-librarian-") as directory:
        rendered = Path(directory) / "project"
        rendered.mkdir()
        with _sandbox(config.sandbox, l0=l0, project=rendered, wiki=wiki) as seen:
            paths = SessionPaths(l0=seen.l0, wiki=seen.wiki)
            render_librarian_project(
                rendered, owner=owner, l0=paths.l0, wiki=paths.wiki, files=files
            )
            yield ClaudeSessionRunner(
                command=config.command,
                project=rendered,
                session_project=seen.project,
                paths=paths,
                model=config.model,
                effort=config.effort,
                max_turns=config.max_turns,
                timeout_seconds=config.timeout_seconds,
                halt=_halt(config.sandbox),
            )


def _halt(sandbox: Sequence[str] | None) -> Callable[[], None]:
    """What kills a timed-out session where it runs: in the sandbox, `<sandbox> kill`. Without
    one, killing its command's processes killed it already."""
    if sandbox is None:
        return lambda: None

    def halt() -> None:
        _sandbox_command(sandbox, "kill")

    return halt


@dataclass(frozen=True)
class _Seen:
    """Where the sessions see L0, the librarian project, and the wiki."""

    l0: PurePosixPath
    project: PurePosixPath
    wiki: PurePosixPath


@contextmanager
def _sandbox(
    sandbox: Sequence[str] | None, *, l0: Path, project: Path, wiki: Path
) -> Iterator[_Seen]:
    """The sandbox set up for one run (or replay) and taken down after it, and where its
    sessions see `l0`, `project`, and `wiki`. Without a sandbox, they see the host's paths."""
    if sandbox is None:
        yield _Seen(l0=PurePosixPath(l0), project=PurePosixPath(project), wiki=PurePosixPath(wiki))
        return
    try:
        printed = _sandbox_command(sandbox, "start", str(l0), str(project), str(wiki))
        yield _seen(printed)
    finally:
        _sandbox_command(sandbox, "stop")


def _sandbox_command(sandbox: Sequence[str], *args: str) -> str:
    command = [*sandbox, *args]
    try:
        # Its progress goes to stderr, which is the owner's terminal; only its answer is read,
        # and it reads nothing.
        completed = subprocess.run(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, check=False
        )
    except OSError as error:
        raise LibrarianSandboxError(
            f"Could not run the librarian's sandbox {command[0]!r}: {error}"
        ) from error
    if completed.returncode != 0:
        raise LibrarianSandboxError(
            f"The librarian's sandbox failed to {args[0]} (exit {completed.returncode}): "
            f"{' '.join(command)}"
        )
    return completed.stdout


def _seen(printed: str) -> _Seen:
    """Where the sandbox says its sessions see the store, from what `start` printed."""
    try:
        value = json.loads(printed)
        seen = {key: PurePosixPath(value[key]) for key in ("l0", "project", "wiki")}
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise LibrarianSandboxError(
            "The librarian's sandbox didn't say where its sessions see the store (a JSON object "
            f"with l0, project and wiki): {printed.strip()!r}"
        ) from error
    if not all(path.is_absolute() for path in seen.values()):
        raise LibrarianSandboxError(
            f"The librarian's sandbox gave a relative path for the store: {printed.strip()!r}"
        )
    return _Seen(**seen)
