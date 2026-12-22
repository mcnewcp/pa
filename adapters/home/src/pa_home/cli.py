"""The `pa` command."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

from pa_core.catalog import open_catalog, rebuild_catalog
from pa_core.envelope import Source
from pa_core.errors import PaError
from pa_core.ingest import ingest
from pa_core.inspection import FORMATS, format_for, inspect_structure
from pa_core.librarian.replay import BATCH_DAYS, RUN_LOG, ReplayError
from pa_core.librarian.research_log import ResearchLogError
from pa_core.librarian.run import (
    RunOutcome,
)
from pa_core.librarian.session import (
    LibrarianRunError,
)
from pa_core.renormalize import renormalize
from pa_core.status import CheckOffCounts, DreamingRun, Failure, Status, read_status
from pa_home import librarian, research, research_log
from pa_home.agent_project import render_agent_project
from pa_home.backfill_estimate import estimate_backfill, estimate_lines
from pa_home.backup import back_up
from pa_home.capture import CycleOutcome, capture_cycle
from pa_home.capture import failure_reason as job_failure_reason
from pa_home.collectors import Collector
from pa_home.collectors.calendar import BackfillCount, CalendarCollector, count_for_backfill
from pa_home.collectors.calendar_server import CalDavServer, CalendarServer
from pa_home.collectors.check_off import CheckOffCollector
from pa_home.collectors.gmail import GmailClient, GmailCollector, count_by_category
from pa_home.collectors.vault import VaultCollector
from pa_home.config import (
    DREAMING_INTERVAL_DAYS,
    GMAIL_CLIENT_VAR,
    GMAIL_TOKEN_VAR,
    LIBRARIAN_DREAMING_INTERVAL_VAR,
    RESEARCH_QUESTIONS_VAR,
    VAULT_VIEW_VAR,
    CaptureConfig,
    ConfigError,
    DataRoot,
    load_capture_config,
    load_data_root,
    load_gmail_config,
    load_icloud_calendars,
    load_icloud_credentials,
    load_librarian_config,
    load_owner,
    load_research_config,
    load_time_zone,
    require_outside_repository,
)
from pa_home.cut import load_cut, take_cut
from pa_home.filesystem_l0 import FilesystemL0
from pa_home.gmail_api import DEFAULT_AUTH_PORT, GoogleGmailClient, authorize
from pa_home.librarian_project import render_librarian_project
from pa_home.lock import LockHeld, data_root_lock, skipped
from pa_home.nightly import nightly_job
from pa_home.research_project import render_research_project
from pa_home.view import PublishOutcome, publish_view


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pa", description="Personal assistant.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "ingest",
        help="Turn raw payloads in the inbox into episodes in L0. Skips if another job holds "
        "the data root's lock.",
    )
    inspect = commands.add_parser(
        "inspect",
        help="Print the structure of a payload, an envelope, or a quarantine record, never its "
        "content: names, kinds, counts, and sizes.",
    )
    inspect.add_argument("paths", type=Path, nargs="+", metavar="PATH", help="A file to inspect.")
    inspect.add_argument(
        "--as",
        dest="fmt",
        choices=FORMATS,
        help="Read each file as this format, whatever its suffix (.eml, .ics, .md, .json, "
        ".checkoff).",
    )
    capture = commands.add_parser(
        "capture",
        help="Run a capture cycle: collect each configured source into the inbox, ingest, "
        "publish each source's watermark once its payloads have landed, and publish the wiki "
        f"view when one is named ({VAULT_VIEW_VAR}). Skips if another job holds the data "
        "root's lock.",
    )
    capture_kind = capture.add_mutually_exclusive_group()
    capture_kind.add_argument(
        "--backfill",
        type=datetime.fromisoformat,
        metavar="WINDOW_START",
        help="Backfill instead: capture each source's history from WINDOW_START on (ISO 8601; "
        "the owner's time zone if it has no offset), such as two months back. Collections then "
        "carry on from the backfill. Ends with the counts and estimate backfill-estimate "
        "prints.",
    )
    capture_kind.add_argument(
        "--reconcile",
        action="store_true",
        help="Reconcile instead of collecting, where a source can (iCloud Calendar): compare "
        "everything it holds against what was captured, so a change or deletion a collection "
        "missed still lands. The nightly job's cycle.",
    )
    backfill_estimate = commands.add_parser(
        "backfill-estimate",
        help="Count the episodes in L0 since WINDOW_START, per source and Gmail category, and "
        "estimate what replaying them costs: the episodes a replay would offer, at the last "
        "replay's cost per offered episode (else the scale corpus's). Prints numbers only.",
    )
    backfill_estimate.add_argument(
        "--window-start",
        type=datetime.fromisoformat,
        required=True,
        help="ISO 8601; the owner's time zone if it has no offset.",
    )
    gmail = commands.add_parser("gmail", help="Set up and check Gmail's capture.")
    gmail_commands = gmail.add_subparsers(dest="gmail_command", required=True)
    gmail_auth = gmail_commands.add_parser(
        "auth",
        help="Ask for your consent to read Gmail (read-only) in a browser, and save the token "
        f"at {GMAIL_TOKEN_VAR}, readable only by you. Also how to re-auth a dead token. On a "
        "headless machine, forward the port over SSH first.",
    )
    gmail_auth.add_argument(
        "--port",
        type=int,
        default=DEFAULT_AUTH_PORT,
        help=f"The local port the consent redirects to (default {DEFAULT_AUTH_PORT}).",
    )
    gmail_dry_run = gmail_commands.add_parser(
        "dry-run",
        help="Count the messages a backfill from WINDOW_START would capture, by category, from "
        "their labels alone, without fetching any message. Prints counts only.",
    )
    gmail_dry_run.add_argument(
        "--window-start",
        type=datetime.fromisoformat,
        required=True,
        help="ISO 8601; the owner's time zone if it has no offset.",
    )
    calendar = commands.add_parser("calendar", help="Set up and check iCloud Calendar's capture.")
    calendar_commands = calendar.add_subparsers(dest="calendar_command", required=True)
    calendar_commands.add_parser(
        "calendars",
        help="Name the calendars the iCloud account serves, with what they hold, marking those "
        "PA_ICLOUD_CALENDARS captures.",
    )
    calendar_dry_run = calendar_commands.add_parser(
        "dry-run",
        help="Count, per configured calendar, the resources a backfill from WINDOW_START would "
        "take. Every resource is read; nothing but counts is printed.",
    )
    calendar_dry_run.add_argument(
        "--window-start",
        type=datetime.fromisoformat,
        required=True,
        help="ISO 8601; the owner's time zone if it has no offset.",
    )
    commands.add_parser(
        "nightly",
        help="Run the nightly job under the data root's lock: a capture cycle with "
        "reconciliation, then the librarian run, then a dreaming run when one is due "
        f"(every {LIBRARIAN_DREAMING_INTERVAL_VAR} days, {DREAMING_INTERVAL_DAYS} unless set; "
        "0 for never), then the research step (up to "
        f"{RESEARCH_QUESTIONS_VAR} questions sent, 0 for none, whatever the librarian run "
        "did), then the "
        "backup, each recorded in the status, publishing the wiki view after each step that "
        "changes the wiki. A step that fails doesn't stop the next. Skips if another job holds "
        "the lock.",
    )
    commands.add_parser(
        "status",
        help="Print how current the PA is: each source's watermark, cadence, and failures, and "
        "the last ingest, librarian run, dreaming run, research step, and backup, with how "
        "many proposals are open, how many questions wait and whether lookups are off, and "
        "when the wiki view was last published. Prints no content.",
    )
    view = commands.add_parser("view", help="Manage the wiki view in the owner's vault.")
    view_commands = view.add_subparsers(dest="view_command", required=True)
    view_commands.add_parser(
        "publish",
        help=f"Publish the wiki into the view's folder of the vault copy ({VAULT_VIEW_VAR}) "
        "once, as every capture cycle does, and record it in the status. Prints counts only. "
        "Skips if another job holds the data root's lock.",
    )
    commands.add_parser(
        "cut",
        help="Cut the store now, for real-data evals: every episode captured by now, the wiki "
        "at its last commit, and the status file, under the data root's cuts/. Refused while "
        "another job holds the data root's lock.",
    )
    catalog = commands.add_parser("catalog", help="Manage the catalog of episodes in L0.")
    catalog_commands = catalog.add_subparsers(dest="catalog_command", required=True)
    catalog_commands.add_parser("rebuild", help="Delete the catalog and rebuild it from L0.")
    commands.add_parser(
        "backup",
        help="Back up L0, the wiki's git directory, the private eval directory, and the "
        "private diagnoses directory to the configured restic repository, and record the "
        "outcome in the status. Skips if another run holds the data root's lock.",
    )
    commands.add_parser(
        "renormalize", help="Rebuild every envelope in L0 from its raw payload, then the catalog."
    )
    agent_project = commands.add_parser(
        "agent-project", help="Manage the agent project the assistant runs in."
    )
    agent_project_commands = agent_project.add_subparsers(
        dest="agent_project_command", required=True
    )
    render = agent_project_commands.add_parser(
        "render",
        help="Write a copy of the agent project filled in with the owner and instance paths.",
    )
    render.add_argument("target", type=Path, help="New or empty directory to render into.")
    render.add_argument(
        "--l0", type=Path, required=True, help="The L0 directory the assistant reads."
    )
    render.add_argument(
        "--scratch",
        type=Path,
        required=True,
        help="The only directory the assistant may write to.",
    )
    render.add_argument(
        "--wiki", type=Path, help="The wiki the assistant reads beside L0 (default: none)."
    )
    render.add_argument(
        "--status",
        type=Path,
        help="The status file that says how current L0 and the wiki are, in a read-only "
        "directory of its own (default: none).",
    )
    librarian_project = commands.add_parser(
        "librarian-project", help="Manage the librarian project the librarian's sessions run in."
    )
    librarian_project_commands = librarian_project.add_subparsers(
        dest="librarian_project_command", required=True
    )
    render_librarian = librarian_project_commands.add_parser(
        "render",
        help="Write a copy of the librarian project filled in with the owner and the paths "
        "the sessions see L0 and the wiki at, such as for a read-only mount in the "
        "librarian's VM.",
    )
    render_librarian.add_argument(
        "target", type=Path, help="New or empty directory to render into."
    )
    render_librarian.add_argument(
        "--l0",
        type=PurePosixPath,
        required=True,
        help="Where the sessions see L0 (an absolute path, as the session sees it).",
    )
    render_librarian.add_argument(
        "--wiki",
        type=PurePosixPath,
        required=True,
        help="Where the sessions see the wiki (an absolute path, as the session sees it).",
    )
    research_project = commands.add_parser(
        "research-project",
        help="Manage the research worker's project, which the worker's sessions run in.",
    )
    research_project_commands = research_project.add_subparsers(
        dest="research_project_command", required=True
    )
    render_research = research_project_commands.add_parser(
        "render",
        help="Write a copy of the research worker's project, the same for either instance, "
        "such as for a read-only share into the worker's VM.",
    )
    render_research.add_argument("target", type=Path, help="New or empty directory to render into.")
    librarian_parser = commands.add_parser("librarian", help="Keep the wiki over L0.")
    librarian_commands = librarian_parser.add_subparsers(dest="librarian_command", required=True)
    librarian_commands.add_parser(
        "run",
        help="Observe the episodes captured since the last run into the wiki, and fold them "
        "into pages.",
    )
    dream = librarian_commands.add_parser(
        "dream",
        help="Review the whole wiki once: judge the candidate problems the host flags, fix "
        "what L0 settles, and commit. With TARGET, review a copy instead of the data root's "
        "wiki, at the copy's as-of time.",
    )
    dream.add_argument(
        "target",
        type=Path,
        nargs="?",
        help="A copy to dream instead of the data root's wiki: a directory holding a copy of "
        f"a replay target's wiki/ and {RUN_LOG} (an eval wiki), with --corpus, or a copy of a "
        "cut's wiki as wiki/, with --cut. Its git directory (wiki.git/) is made beside it "
        f"and kept, and the run is appended to its {RUN_LOG}.",
    )
    dream.add_argument(
        "--count",
        action="store_true",
        help="Run nothing: count what a run over the data root's wiki would find now. Prints "
        "counts only: the candidates flagged, by kind; how many a run would be offered, how "
        "many are held back, and how many are over the cap; and the unengaged people and "
        "organization pages with no open loop.",
    )
    dream.add_argument(
        "--cut",
        type=Path,
        metavar="DIR",
        help="With TARGET, a copy of this cut's wiki (`pa cut`): dream it over the cut's L0, "
        "at the cut's as-of time. The copy holds the owner's data, so it is refused inside "
        "the repository: keep it under the data root.",
    )
    dream.add_argument(
        "--corpus",
        type=Path,
        action="append",
        default=[],
        metavar="DIR",
        help="With TARGET, a copy of a replay target: the raw payloads it was replayed over "
        "(one directory per source, as in the inbox), ingested into a throwaway data root. "
        "Repeat for a corpus in several directories. The copy's as-of time is the end of the "
        "replay's last run.",
    )
    replay = librarian_commands.add_parser(
        "replay",
        help="Rebuild a wiki in a new directory by replaying L0 through the librarian, a batch "
        "of days at a time.",
    )
    replay.add_argument(
        "target",
        type=Path,
        help="New or empty directory for the wiki (wiki/), its git directory (wiki.git/), and "
        f"the run log ({RUN_LOG}).",
    )
    replay.add_argument(
        "--corpus",
        type=Path,
        action="append",
        default=[],
        metavar="DIR",
        help="Replay these raw payloads (one directory per source, as in the inbox), ingested "
        "into a throwaway data root, instead of the data root's L0. Repeat for a corpus in "
        "several directories.",
    )
    replay.add_argument(
        "--as-of",
        type=datetime.fromisoformat,
        help="Replay up to this time (ISO 8601; the owner's time zone if it has no offset); the "
        "last batch takes what occurs after it. Else up to now for the data root, or up to the "
        "latest episode for a corpus, which is captured at this time.",
    )
    replay.add_argument(
        "--window-start",
        type=datetime.fromisoformat,
        help="Start the replay at this time (ISO 8601; the owner's time zone if it has no "
        "offset), such as a backfill's window start: the first batch is its week, and nothing "
        "that occurred before it is offered but calendar events still going at it, such as a "
        "series. Else the replay starts at the first episode.",
    )
    replay.add_argument(
        "--batch-days",
        type=int,
        default=BATCH_DAYS,
        help=f"How many days each batch covers (default {BATCH_DAYS}).",
    )
    replay.add_argument(
        "--resume",
        action="store_true",
        help="Carry on with the replay in TARGET from its last committed batch.",
    )
    seed = librarian_commands.add_parser(
        "seed",
        help="Start the data root's fresh wiki as a copy of an eval wiki replayed over the "
        "same episodes (such as after reseeding the data root with that corpus), so the next "
        "run takes only what's captured after.",
    )
    seed.add_argument(
        "eval_wiki",
        type=Path,
        metavar="EVAL_WIKI",
        help="The eval wiki: a directory holding the replay's wiki/ (and its run log), such as "
        "evals/wikis/scale/<librarian version>.",
    )
    seed.add_argument(
        "--captured-through",
        type=datetime.fromisoformat,
        help="Count the episodes captured up to this time (ISO 8601; the owner's time zone if "
        "it has no offset) as in the wiki, else all of L0: the reseed's capture time.",
    )
    research_parser = commands.add_parser(
        "research", help="Ask the web the wiki's waiting questions, and record what it found."
    )
    research_commands = research_parser.add_subparsers(dest="research_command", required=True)
    research_commands.add_parser(
        "run",
        help="Send the questions waiting on the wiki's pages to the research worker, oldest "
        f"first, up to the night's cap ({RESEARCH_QUESTIONS_VAR}, 0 for none), each in a "
        "fresh session told the question and today's date alone; keep every lookup in the "
        "research log; and record each answer on its page as a fact line, in one commit; "
        "then record the step in the status and publish the wiki view, when one is named. "
        "Prints counts only. Refused while another job holds the data root's lock.",
    )
    research_commands.add_parser(
        "log",
        help="Print the research log: every lookup in the order it was sent, with its "
        "question, searches, outcome, answer, sources, and cost. It prints real content, so "
        "it is the owner's command, never a development session's.",
    )
    args = parser.parse_args(argv)

    try:
        if args.command == "agent-project":
            _render_agent_project(
                args.target, l0=args.l0, scratch=args.scratch, wiki=args.wiki, status=args.status
            )
            return 0
        if args.command == "librarian-project":
            _render_librarian_project(args.target, l0=args.l0, wiki=args.wiki)
            return 0
        if args.command == "research-project":
            target = args.target.expanduser().resolve()
            render_research_project(target)
            print(f"rendered the research worker's project into {target}")
            return 0
        if args.command == "inspect":
            return _inspect(args.paths, args.fmt)
        if args.command == "librarian" and args.librarian_command == "replay":
            _replay(
                args.target,
                args.corpus,
                args.as_of,
                args.batch_days,
                window_start=args.window_start,
                resume=args.resume,
            )
            return 0
        if (
            args.command == "librarian"
            and args.librarian_command == "dream"
            and (args.target or args.corpus or args.cut)
        ):
            if args.count:
                raise PaError(
                    "--count counts the data root's wiki: give it without a TARGET, --corpus, "
                    "or --cut"
                )
            # Before the data root is loaded: a copy over a corpus needs none.
            _dream_copy(args.target, args.corpus, args.cut)
            return 0
        if args.command == "gmail" and args.gmail_command == "auth":
            _gmail_auth(args.port)
            return 0
        if args.command == "gmail":
            _gmail_dry_run(args.window_start)
            return 0
        if args.command == "calendar" and args.calendar_command == "calendars":
            _calendars()
            return 0
        if args.command == "calendar":
            return _calendar_dry_run(args.window_start)
        data_root = load_data_root()
        if args.command == "ingest":
            try:
                with data_root_lock(data_root):
                    _ingest(data_root)
            except LockHeld:
                print(skipped("ingest"))
        elif args.command == "capture":
            return _capture(data_root, args.backfill, reconcile=args.reconcile)
        elif args.command == "nightly":
            return _nightly(data_root)
        elif args.command == "backfill-estimate":
            _print_backfill_estimate(data_root, args.window_start)
        elif args.command == "status":
            _print_status(data_root)
        elif args.command == "view":
            return _publish_view(data_root)
        elif args.command == "cut":
            _cut(data_root)
        elif args.command == "catalog":
            with data_root_lock(data_root):
                _rebuild_catalog(data_root)
        elif args.command == "backup":
            _backup(data_root)
        elif args.command == "renormalize":
            with data_root_lock(data_root):
                _renormalize(data_root)
        elif args.command == "librarian" and args.librarian_command == "seed":
            with data_root_lock(data_root):
                _seed(data_root, args.eval_wiki, args.captured_through)
        elif args.command == "librarian" and args.librarian_command == "dream":
            if args.count:
                _count_candidates(data_root)
            else:
                _dream(data_root)
        elif args.command == "research" and args.research_command == "log":
            _print_research_log(data_root)
        elif args.command == "research":
            _research(data_root)
        elif args.command == "librarian":
            _run_librarian(data_root)
    except PaError as error:
        print(f"pa: {error}", file=sys.stderr)
        # What failed after it, such as the research worker's sandbox failing to stop: a note,
        # printed like the error, holds no content either.
        for note in getattr(error, "__notes__", ()):
            print(f"pa: {note}", file=sys.stderr)
        return 1
    return 0


def _ingest(data_root: DataRoot) -> None:
    owner, time_zone = load_owner(), load_time_zone()
    data_root.inbox.mkdir(parents=True, exist_ok=True)
    store = FilesystemL0(data_root.l0)
    with open_catalog(data_root.catalog, store) as catalog:
        summary = ingest(data_root.inbox, store, catalog, owner, time_zone=time_zone)
    left = f", left {len(summary.left)}" if summary.left else ""
    print(
        f"ingested {summary.ingested}, unchanged {summary.unchanged}, "
        f"quarantined {summary.quarantined}{left}"
    )
    if summary.left:
        for reason in summary.left:
            print(f"pa: {reason}", file=sys.stderr)
        raise PaError(f"left {len(summary.left)} in the inbox: this user can't remove them")


def _inspect(paths: list[Path], fmt: str | None) -> int:
    """Print each file's structure. A file's path is never printed: a glob may have named it,
    and a name in the store can be content."""
    status = 0
    for number, path in enumerate(paths, start=1):
        if number > 1:
            print()
        if len(paths) > 1:
            print(f"file {number} of {len(paths)}")
        try:
            raw = path.read_bytes()
        except OSError as error:
            print(f"pa: file {number} can't be read ({error.strerror})", file=sys.stderr)
            status = 1
            continue
        print(inspect_structure(raw, fmt or format_for(path.suffix)), end="")
    return status


def open_gmail(token: Path) -> GmailClient:
    """The owner's Gmail account, read through the token at `token`."""
    return GoogleGmailClient(token)


def open_icloud() -> CalendarServer:
    """The owner's iCloud account, with the Apple ID and app-specific password configured."""
    credentials = load_icloud_credentials()
    return CalDavServer(credentials.username, credentials.password)


def build_collectors(
    config: CaptureConfig, time_zone: ZoneInfo, data_root: DataRoot
) -> list[Collector]:
    """A collector for each source `config` configures. The owner's check-offs are collected
    when a view is named, from its action items page, whose items `data_root` records."""
    collectors: list[Collector] = []
    if config.gmail_token is not None:
        collectors.append(GmailCollector(open_gmail(config.gmail_token)))
    if config.icloud_calendars:
        # Opened by name at each pass, so a missing credential fails the calendar alone.
        collectors.append(
            CalendarCollector(lambda: open_icloud(), config.icloud_calendars, time_zone)
        )
    if config.vault is not None:
        collectors.append(VaultCollector(config.vault.path, config.vault.daily_notes, time_zone))
    if config.view is not None:
        collectors.append(
            CheckOffCollector(config.view.folder, data_root.published_items, time_zone)
        )
    return collectors


def _capture(
    data_root: DataRoot, window_start: datetime | None = None, *, reconcile: bool = False
) -> int:
    owner, time_zone, config = load_owner(), load_time_zone(), load_capture_config()
    outcome = capture_cycle(
        data_root,
        collectors=build_collectors(config, time_zone, data_root),
        owner=owner,
        cadences=config.cadences,
        time_zone=time_zone,
        window_start=None if window_start is None else _in_time_zone(window_start, time_zone),
        reconcile=reconcile,
        view=config.view,
    )
    if outcome.skipped:
        print(skipped("capture"))
        return 0
    _report_cycle(outcome, time_zone, "capture")
    if window_start is not None and outcome.ingested is not None:
        _print_backfill_estimate(data_root, window_start)
    return 1 if outcome.failed else 0


def _print_backfill_estimate(data_root: DataRoot, window_start: datetime) -> None:
    time_zone = load_time_zone()
    estimate = estimate_backfill(data_root, _in_time_zone(window_start, time_zone))
    for line in estimate_lines(estimate, time_zone):
        print(line)


def _report_cycle(outcome: CycleOutcome, time_zone: ZoneInfo, name: str) -> None:
    """Print what a capture cycle did, as `name`: counts and reasons, never content."""
    for source, count in outcome.collected.items():
        print(f"{name}: {source}: collected {count}")
    if outcome.ignored_lines:
        lines = "line" if outcome.ignored_lines == 1 else "lines"
        print(
            f"{name}: {Source.ACTION_ITEMS}: ignored {outcome.ignored_lines} {lines} of the "
            "action items page"
        )
    for source, reason in outcome.failures.items():
        print(f"pa: {name}: {source}: collection failed: {reason}", file=sys.stderr)
    if outcome.ingested is not None:
        summary = outcome.ingested
        print(
            f"{name}: ingested {summary.ingested}, unchanged {summary.unchanged}, "
            f"quarantined {summary.quarantined}"
            + (f", left {len(summary.left)}" if summary.left else "")
        )
        for reason in summary.left:
            print(f"pa: {name}: {reason}", file=sys.stderr)
    if outcome.ingest_failure is not None:
        print(f"pa: {name}: ingest failed: {outcome.ingest_failure}", file=sys.stderr)
    for source, watermark in outcome.published.items():
        print(f"{name}: {source}: watermark {_moment(watermark, time_zone)}")
    if outcome.view is not None:
        _report_publish(outcome.view, f"{name}: view")


def _publish_view(data_root: DataRoot) -> int:
    view, time_zone = load_capture_config().view, load_time_zone()
    if view is None:
        raise ConfigError(
            f"no view is named: set {VAULT_VIEW_VAR} to the view's folder, relative to the vault"
        )
    try:
        with data_root_lock(data_root):
            publish = publish_view(
                data_root, view, time_zone=time_zone, now=lambda: datetime.now(UTC)
            )
    except LockHeld:
        print(skipped("view publish"))
        return 0
    _report_publish(publish, "view publish")
    return 1 if publish.failure is not None else 0


def _report_publish(publish: PublishOutcome, name: str) -> None:
    """Print what publishing the wiki view did, as `name`: counts and a reason, never
    content."""
    if publish.failure is not None:
        print(f"pa: {name}: publish failed: {publish.failure}", file=sys.stderr)
    else:
        print(f"{name}: wrote {publish.written}, removed {publish.removed}")


def _nightly(data_root: DataRoot) -> int:
    owner, time_zone, config = load_owner(), load_time_zone(), load_capture_config()
    outcome = nightly_job(
        data_root,
        collectors=build_collectors(config, time_zone, data_root),
        owner=owner,
        cadences=config.cadences,
        time_zone=time_zone,
        view=config.view,
    )
    if outcome.skipped:
        print(skipped("nightly"))
        return 0
    if outcome.capture is not None:
        _report_cycle(outcome.capture, time_zone, "nightly: capture")
    if outcome.capture_failure is not None:
        print(f"pa: nightly: capture failed: {outcome.capture_failure}", file=sys.stderr)
    if outcome.librarian is not None:
        _report_run(outcome.librarian, "nightly: librarian")
    if outcome.librarian_failure is not None:
        print(f"pa: nightly: librarian: {outcome.librarian_failure}", file=sys.stderr)
    if outcome.view_after_librarian is not None:
        _report_publish(outcome.view_after_librarian, "nightly: librarian: view")
    if outcome.dreaming is not None:
        print(f"nightly: dreaming: {librarian.dreaming_report(outcome.dreaming)}")
    if outcome.dreaming_failure is not None:
        print(f"pa: nightly: dreaming: {outcome.dreaming_failure}", file=sys.stderr)
    if outcome.view_after_dreaming is not None:
        _report_publish(outcome.view_after_dreaming, "nightly: dreaming: view")
    if outcome.research is not None:
        # As the step recorded itself.
        run = read_status(data_root.status).research.last_run
        if run is not None:
            print(f"nightly: research: {research.report(run)}")
    if outcome.research_failure is not None:
        print(f"pa: nightly: research: {outcome.research_failure}", file=sys.stderr)
    if outcome.view_after_research is not None:
        _report_publish(outcome.view_after_research, "nightly: research: view")
    if outcome.snapshot is not None:
        print(f"nightly: backup: took snapshot {outcome.snapshot[:8]}")
    if outcome.backup_failure is not None:
        print(f"pa: nightly: backup failed: {outcome.backup_failure}", file=sys.stderr)
    return 1 if outcome.failed else 0


def _gmail_auth(port: int) -> None:
    config = load_gmail_config()
    if config.client is None:
        raise ConfigError(
            f"{GMAIL_CLIENT_VAR} is not set: set it to the OAuth client (a Desktop app client's "
            "JSON) downloaded from your Cloud project, such as ~/.config/pa/gmail-client.json."
        )
    authorize(config.client, config.token, port=port)
    print("gmail: consent given; the token is saved, readable only by you")


def _gmail_dry_run(window_start: datetime) -> None:
    time_zone = load_time_zone()
    start = _in_time_zone(window_start, time_zone)
    counts = count_by_category(open_gmail(load_gmail_config().token), start, datetime.now(UTC))
    by_category = ", ".join(f"{category} {count}" for category, count in counts.items())
    print(
        f"gmail: {counts.total()} messages since {start.astimezone(time_zone).date()}: "
        f"{by_category}"
    )


def _calendars() -> None:
    configured = set(load_icloud_calendars(required=False))
    for collection in open_icloud().collections():
        name = collection.name or "(no name)"
        holds = "/".join(collection.components) or "unknown components"
        captured = ", captured" if collection.name in configured else ""
        print(f"calendar: {name} ({holds}){captured}")


def _calendar_dry_run(window_start: datetime) -> int:
    time_zone = load_time_zone()
    calendars = load_icloud_calendars()
    start = _in_time_zone(window_start, time_zone)
    day = start.astimezone(time_zone).date()
    counts = count_for_backfill(open_icloud(), calendars, start)
    status, resources, taken = 0, 0, 0
    for name, count in counts.items():
        if not isinstance(count, BackfillCount):
            print(f"pa: calendar: {name}: {count}", file=sys.stderr)
            status = 1
            continue
        print(
            f"calendar: {name}: {count.resources} resources: {count.in_window} with an "
            f"occurrence since {day}, {count.before} before, {count.unreadable} unreadable"
        )
        resources += count.resources
        taken += count.in_window + count.unreadable
    print(f"calendar: a backfill from {day} takes {taken} of {resources} resources")
    return status


def _in_time_zone(moment: datetime, time_zone: ZoneInfo) -> datetime:
    """`moment`, taken in `time_zone` when it has no offset of its own."""
    if moment.utcoffset() is None:
        return moment.replace(tzinfo=time_zone)
    return moment


def _print_status(data_root: DataRoot) -> None:
    time_zone = load_time_zone()
    if not data_root.status.exists():
        print("status: nothing recorded yet")
        return
    status = read_status(data_root.status)
    now = datetime.now(UTC)

    def moment(value: datetime | None) -> str:
        return "never" if value is None else _moment(value, time_zone)

    def failure(value: Failure | None) -> str:
        return "none" if value is None else f"{moment(value.at)} ({value.reason})"

    print(f"status: updated {moment(status.updated_at)}")
    if status.nightly.running_since is not None:
        print(f"nightly: running since {moment(status.nightly.running_since)}")
    for name, source in sorted(status.sources.items()):
        print(
            f"{name}: watermark {moment(source.watermark)}"
            f"{' (stale)' if status.stale(name, now=now) else ''}, "
            f"expected every {source.cadence.total_seconds() / 60:g} min; "
            f"last attempt {moment(source.last_attempt)}; "
            f"last failure {failure(source.last_failure)}; "
            f"quarantined {source.quarantined}"
            f"{_check_off_counts(status.check_offs) if name == Source.ACTION_ITEMS else ''}"
        )
    print(
        f"ingest: last success {moment(status.ingest.last_success)}; "
        f"last failure {failure(status.ingest.last_failure)}"
    )
    run = status.wiki.last_run
    if run is None:
        last_run = "never"
    else:
        cost = "" if run.cost_usd is None else f", cost ${run.cost_usd:.2f}"
        warnings = "" if run.warnings is None else f", {run.warnings} lint warnings"
        unplaced = run.check_offs_unplaced
        marks = "" if unplaced is None else f", {unplaced} check-offs unplaced"
        outcome = "succeeded" if run.succeeded else f"failed ({run.reason})"
        last_run = f"{moment(run.at)} {outcome}{cost}{warnings}{marks}"
    print(f"wiki: current through {moment(status.wiki.current_through)}; last run {last_run}")
    dreamed = status.wiki.last_dreaming
    print(f"dreaming: last run {'never' if dreamed is None else _dreamed(dreamed, moment)}")
    waiting = status.wiki.open_proposals
    print(f"proposals: {'not counted yet' if waiting is None else f'{waiting} open'}")
    looked_up = status.research.last_run
    if looked_up is None:
        last_step = "never"
    else:
        outcome = research.report(looked_up)
        done = f"succeeded, {outcome}" if looked_up.succeeded else outcome
        last_step = f"{moment(looked_up.at)} {done}"
    print(f"research: last run {last_step}; last failure {failure(status.research.last_failure)}")
    print(f"lookups: {_lookups(status)}")
    print(
        f"view: last published {moment(status.view.last_published)}; "
        f"last failure {failure(status.view.last_failure)}"
    )
    items = status.view.action_items
    if items is None:
        print("action items: not published yet")
    else:
        print(
            f"action items: near term {items.near_term} ({items.overdue} overdue), "
            f"mid term {items.mid_term}, long term {items.long_term}, unsure {items.unsure}"
        )
        print(
            f"due dates: given {items.given}, estimated {items.estimated}, neither {items.unsure}"
        )
    print(
        f"backup: last success {moment(status.backup.last_success)}; "
        f"last failure {failure(status.backup.last_failure)}"
    )
    login = status.assistant_login
    if login is None:
        print("assistant login: not checked yet")
    else:
        ends = "logged out" if login.expires_at is None else f"ends {moment(login.expires_at)}"
        again = "; log in again (deploy/home/README.md, Remote Control)"
        print(
            f"assistant login: {ends} (checked {moment(login.checked_at)})"
            f"{again if status.login_ending(now=now) else ''}"
        )


def _lookups(status: Status) -> str:
    """What `pa status` says of lookups: whether they are off, as the last research step ran,
    and how many questions wait on the wiki's pages."""
    waiting = status.wiki.questions_waiting
    run = status.research.last_run
    cap = None if run is None else run.questions_per_night
    if waiting is None and cap is None:
        return "not counted yet"
    counted = "questions not counted yet" if waiting is None else f"{waiting} questions waiting"
    if cap is None:
        return counted
    if cap == 0:
        return f"off ({RESEARCH_QUESTIONS_VAR} is 0); {counted}"
    return f"up to {cap} questions a night; {counted}"


def _check_off_counts(counts: CheckOffCounts) -> str:
    """What `pa status` adds to the line of the action items page's source: how many
    check-offs wait for the librarian, and how many lines its collector last ignored."""
    waiting = (
        "" if counts.waiting is None else f"; check-offs waiting for the librarian {counts.waiting}"
    )
    ignored = "" if counts.ignored is None else f"; lines ignored {counts.ignored}"
    return waiting + ignored


def _dreamed(run: DreamingRun, moment: Callable[[datetime], str]) -> str:
    """The status's last dreaming run, as `pa status` shows it: counts and a reason."""
    cost = "" if run.cost_usd is None else f", cost ${run.cost_usd:.2f}"
    if not run.succeeded:
        return f"{moment(run.at)} failed ({run.reason}){cost}"
    held_back = f", {run.held_back} held back" if run.held_back else ""
    if not run.candidates:
        return f"{moment(run.at)} succeeded, nothing to judge{held_back}"
    counts = librarian.outcome_counts(run.outcomes)
    left_over = f", {run.left_over} over the cap" if run.left_over else ""
    return (
        f"{moment(run.at)} succeeded{cost}, judged {run.candidates} candidates ({counts})"
        f"{held_back}{left_over}"
    )


def _moment(value: datetime, time_zone: ZoneInfo) -> str:
    return value.astimezone(time_zone).strftime("%Y-%m-%d %H:%M %Z")


def _cut(data_root: DataRoot) -> None:
    with data_root_lock(data_root):
        cut = take_cut(data_root, now=datetime.now(UTC))
    wiki = "no wiki" if cut.manifest.wiki is None else f"wiki at {cut.manifest.wiki.commit[:12]}"
    status = "status file" if cut.manifest.status else "no status file"
    print(f"cut: {cut.path}")
    print(f"cut: {cut.manifest.episodes} episodes, {wiki}, {status}")


def _rebuild_catalog(data_root: DataRoot) -> None:
    count = rebuild_catalog(data_root.catalog, FilesystemL0(data_root.l0))
    print(f"catalog rebuilt: {count} episodes")


def _backup(data_root: DataRoot) -> None:
    try:
        with data_root_lock(data_root):
            snapshot_id = back_up(data_root)
    except LockHeld:
        print(skipped("backup"))
        return
    print(f"backup: took snapshot {snapshot_id[:8]}")


def _renormalize(data_root: DataRoot) -> None:
    store = FilesystemL0(data_root.l0)
    count = renormalize(store, load_owner(), time_zone=load_time_zone())
    # The catalog indexes the old envelopes until it is rebuilt from the new ones.
    rebuild_catalog(data_root.catalog, store)
    print(f"renormalized {count} episodes; catalog rebuilt")


def _run_librarian(data_root: DataRoot) -> None:
    owner, time_zone, config = load_owner(), load_time_zone(), load_librarian_config()
    try:
        with data_root_lock(data_root):
            outcome = librarian.run(data_root, owner=owner, time_zone=time_zone, config=config)
    except LockHeld:
        print(skipped("librarian"))
        return
    except LibrarianRunError as error:
        raise _failed_run(error, data_root.run_errors / librarian.RUN_ERROR) from None
    _report_run(outcome, "librarian")


def _failed_run(error: LibrarianRunError, kept: Path) -> PaError:
    """What a failed run over the data root prints: where it failed, and that its error is in
    `kept`. The error quotes pages and lint findings, which no command prints (CLAUDE.md, Real
    content): `pa_home.librarian` keeps it under the data root, for the owner."""
    return PaError(f"{librarian.run_failure_reason(error)}; its error is in {kept}")


def _report_run(outcome: RunOutcome, name: str) -> None:
    """Print what a librarian run did, as `name`: counts, never content."""
    if outcome.batch is None or outcome.commit is None:
        print(f"{name}: no new episodes since the last run")
        return
    batch = outcome.batch
    print(
        f"{name}: offered {len(batch.episodes)} of {batch.captured} new episodes; "
        f"committed {outcome.commit[:8]}; {len(outcome.warnings)} lint warnings"
    )


def _dream(data_root: DataRoot) -> None:
    owner, time_zone, config = load_owner(), load_time_zone(), load_librarian_config()
    try:
        with data_root_lock(data_root):
            outcome = librarian.dream(data_root, owner=owner, time_zone=time_zone, config=config)
    except LockHeld:
        print(skipped("librarian dream"))
        return
    except LibrarianRunError as error:
        raise _failed_run(error, data_root.run_errors / librarian.DREAMING_ERROR) from None
    print(f"librarian dream: {librarian.dreaming_report(outcome)}")


def _print_research_log(data_root: DataRoot) -> None:
    """Print the research log for the owner: real content, the owner's alone. A log the system
    can't read is an error like the store's own, said by the system's description alone."""
    try:
        records = research_log.FilesystemResearchLog(data_root.research_log).records()
    except OSError as error:
        raise ResearchLogError(
            f"the research log can't be read ({job_failure_reason(error)})"
        ) from None
    print(research_log.printed(records, time_zone=load_time_zone()), end="")


def _research(data_root: DataRoot) -> None:
    """Run the research step over the data root's wiki, and print what it did: counts and
    ids, never a question, an answer, or a source. Refused, not skipped, while another job
    holds the lock: a lookup by hand is asked for now. The view is published after the step,
    however it went, as the nightly job publishes it."""
    owner, time_zone = load_owner(), load_time_zone()
    librarian_config, config = load_librarian_config(), load_research_config()
    view = load_capture_config().view
    publish = None
    try:
        with data_root_lock(data_root):
            try:
                outcome = research.run(
                    data_root,
                    owner=owner,
                    time_zone=time_zone,
                    librarian=librarian_config,
                    config=config,
                )
            finally:
                if view is not None:
                    # A failed publish is recorded and returned, never raised.
                    publish = publish_view(
                        data_root, view, time_zone=time_zone, now=lambda: datetime.now(UTC)
                    )
    except LibrarianRunError as error:
        _report_research_publish(publish)
        failed = _failed_run(error, data_root.run_errors / research.RESEARCH_ERROR)
        # The run's error quotes content, but its notes don't (pa_home.research_worker).
        for note in getattr(error, "__notes__", ()):
            failed.add_note(note)
        raise failed from None
    except BaseException:
        _report_research_publish(publish)
        raise
    refused = f"; {outcome.refused} out of form, never sent" if outcome.refused else ""
    if config.questions_per_night == 0:
        print(
            f"research: lookups are off ({RESEARCH_QUESTIONS_VAR} is 0); "
            f"{outcome.waiting} questions waiting{refused}"
        )
    else:
        counts = ", ".join(f"{count} {name}" for name, count in outcome.counts.items())
        committed = (
            "nothing to commit" if outcome.commit is None else f"committed {outcome.commit[:8]}"
        )
        print(
            f"research: sent {len(outcome.lookups)} ({counts}); {outcome.waiting} "
            f"waiting{refused}; {outcome.from_log} settled from the log; {outcome.facts} fact "
            f"lines recorded, {outcome.marked} marked no answer; {committed}"
        )
    _report_research_publish(publish)


def _report_research_publish(publish: PublishOutcome | None) -> None:
    if publish is not None:
        _report_publish(publish, "research run: view")


def _count_candidates(data_root: DataRoot) -> None:
    """Print what a dreaming run over the data root's wiki would find now: counts, never
    content."""
    owner, time_zone, config = load_owner(), load_time_zone(), load_librarian_config()
    name = "librarian dream"
    try:
        with data_root_lock(data_root):
            counts = librarian.count_candidates(
                data_root, owner=owner, time_zone=time_zone, config=config
            )
    except LockHeld:
        print(skipped(name))
        return
    kinds = ", ".join(f"{count} {kind}" for kind, count in counts.flagged.items())
    print(
        f"{name}: {sum(counts.flagged.values())} candidates flagged{f' ({kinds})' if kinds else ''}"
    )
    print(
        f"{name}: a run now would be offered {counts.offered}, with {counts.held_back} held "
        f"back and {counts.left_over} over the cap of {counts.cap}"
    )
    people, organizations = counts.unengaged_without_loops.values()
    print(
        f"{name}: {people + organizations} unengaged pages with no open loop ({people} people, "
        f"{organizations} organizations)"
    )


def _dream_copy(target: Path | None, corpus: list[Path], cut: Path | None) -> None:
    """Dream the copy in `target`, of a replay target replayed over `corpus` or of the wiki
    of the cut in `cut`: no data root is loaded, and none is locked."""
    if target is None:
        option = "--corpus" if corpus else "--cut"
        raise PaError(
            f"{option} goes with a TARGET, the copy to dream: without one, pa librarian dream "
            "reviews the data root's wiki"
        )
    if bool(corpus) == (cut is not None):
        raise PaError(
            "a copy is dreamed over the L0 its wiki was built over: give --corpus DIR or "
            "--cut DIR with TARGET, one or the other"
        )
    owner, time_zone, config = load_owner(), load_time_zone(), load_librarian_config()
    target = target.expanduser().resolve()
    taken = None
    if cut is not None:
        reason = (
            "A cut and a copy of its wiki hold the owner's data, so they must live outside "
            "the repository: keep the copy under the data root."
        )
        require_outside_repository(target, "The copy of the cut's wiki", reason)
        cut = cut.expanduser().resolve()
        require_outside_repository(cut, "--cut", reason)
        taken = load_cut(cut)
    try:
        outcome = librarian.dream_copy(
            target,
            corpus=[directory.expanduser().resolve() for directory in corpus],
            cut=taken,
            owner=owner,
            time_zone=time_zone,
            config=config,
        )
    except LibrarianRunError as error:
        if taken is None:
            raise
        # A failed run's error quotes pages, and a cut's copy is the owner's data, dreamed by
        # a session that reads counts and exit codes only: it says where the run failed, and
        # the error stays in the copy's run log, under the data root.
        raise PaError(
            f"{librarian.run_failure_reason(error)}; its error is in {target / RUN_LOG}"
        ) from None
    print(f"librarian dream: {librarian.dreaming_report(outcome)}")


def _seed(data_root: DataRoot, eval_wiki: Path, captured_through: datetime | None) -> None:
    if captured_through is not None and captured_through.utcoffset() is None:
        captured_through = captured_through.replace(tzinfo=load_time_zone())
    commit = librarian.seed(
        data_root,
        eval_wiki.expanduser().resolve(),
        owner=load_owner(),
        captured_through=captured_through,
    )
    print(f"librarian: seeded the wiki from {eval_wiki}; committed {commit[:8]}")


def _replay(
    target: Path,
    corpus: list[Path],
    as_of: datetime | None,
    batch_days: int,
    *,
    window_start: datetime | None,
    resume: bool,
) -> None:
    owner, time_zone = load_owner(), load_time_zone()
    target = target.expanduser().resolve()
    data_root = None
    if not corpus:
        data_root = load_data_root()
        require_outside_repository(
            target,
            "The replay target",
            "A wiki replayed from the data root holds the owner's data, so it must live "
            "outside the repository.",
        )
    if as_of is not None and as_of.utcoffset() is None:
        as_of = as_of.replace(tzinfo=time_zone)
    if as_of is None and data_root is not None:
        # The data root holds what's ahead too (calendar events years out): a replay up to its
        # latest episode would tell sessions a future time as now, so it ends now (#99).
        as_of = datetime.now(time_zone)
    if window_start is not None and window_start.utcoffset() is None:
        window_start = window_start.replace(tzinfo=time_zone)

    def report(outcome: RunOutcome) -> None:
        batch = outcome.batch
        if batch is None or batch.window is None or outcome.commit is None:
            return
        print(
            f"librarian replay: {batch.window.start.astimezone(time_zone):%Y-%m-%d} to "
            f"{batch.window.end.astimezone(time_zone):%Y-%m-%d}: offered "
            f"{len(batch.episodes)} of {batch.captured} episodes; committed {outcome.commit[:8]}"
        )

    try:
        outcome = librarian.replay(
            target,
            data_root=data_root,
            corpus=[directory.expanduser().resolve() for directory in corpus],
            owner=owner,
            time_zone=time_zone,
            config=load_librarian_config(),
            batch_days=batch_days,
            as_of=as_of,
            window_start=window_start,
            resume=resume,
            progress=report,
        )
    except ReplayError:
        raise
    except LibrarianRunError as error:
        raise LibrarianRunError(
            f"{error}\nThe replay stopped; carry on from its last committed batch with --resume."
        ) from error
    print(f"librarian replay: committed {len(outcome.runs)} batches into {target}")


def _render_target(target: Path, project: str) -> Path:
    """`target`, resolved, once it's known to be outside the repository: a rendered project
    names the owner."""
    target = target.expanduser().resolve()
    require_outside_repository(
        target,
        "The render target",
        f"A rendered {project} names the owner, so it must live outside the repository.",
    )
    return target


def _render_agent_project(
    target: Path, *, l0: Path, scratch: Path, wiki: Path | None, status: Path | None
) -> None:
    owner = load_owner()
    target = _render_target(target, "agent project")
    render_agent_project(
        target,
        owner=owner,
        l0=l0.expanduser().resolve(),
        scratch=scratch.expanduser().resolve(),
        wiki=wiki.expanduser().resolve() if wiki else None,
        status=status.expanduser().resolve() if status else None,
    )
    print(f"rendered the agent project into {target}")


def _render_librarian_project(target: Path, *, l0: PurePosixPath, wiki: PurePosixPath) -> None:
    for name, path in (("--l0", l0), ("--wiki", wiki)):
        if not path.is_absolute():
            raise PaError(
                f"{name} must be an absolute path, as the librarian's session sees it (got {path})"
            )
    owner = load_owner()
    target = _render_target(target, "librarian project")
    render_librarian_project(target, owner=owner, l0=l0, wiki=wiki)
    print(f"rendered the librarian project into {target}")
