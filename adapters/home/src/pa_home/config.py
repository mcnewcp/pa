"""Instance configuration for the home PA, read from the environment."""

from __future__ import annotations

import os
import shlex
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pa_core.action_items import THRESHOLDS, Thresholds
from pa_core.envelope import Source
from pa_core.errors import PaError
from pa_core.librarian.dreaming import DREAMING_SETTINGS, DreamingSettings, ProposalCaps
from pa_core.librarian.lookups import QUESTION_CAPS, QUESTIONS_PER_NIGHT, REUSE_DAYS, QuestionCaps
from pa_core.librarian.wiki import GIT_DIR as WIKI_GIT_DIR
from pa_core.librarian.wiki import TREE as WIKI_TREE
from pa_core.owner import Owner

DATA_DIR_VAR = "PA_DATA_DIR"
# Where a diagnosis's checked findings are released for a development session to read: outside
# the repository and outside the data root.
RELEASED_DIR_VAR = "PA_RELEASED_DIR"
DEFAULT_RELEASED_DIR = "~/.local/share/pa-released"
OWNER_NAME_VAR = "PA_OWNER_NAME"
OWNER_EMAILS_VAR = "PA_OWNER_EMAILS"
OWNER_OTHER_NAMES_VAR = "PA_OWNER_OTHER_NAMES"
TIME_ZONE_VAR = "PA_TIME_ZONE"
# The librarian: its model and effort, the caps on each session, the sandbox its sessions run
# in, and the command that runs `claude` there.
LIBRARIAN_MODEL_VAR = "PA_LIBRARIAN_MODEL"
LIBRARIAN_EFFORT_VAR = "PA_LIBRARIAN_EFFORT"
LIBRARIAN_MAX_TURNS_VAR = "PA_LIBRARIAN_MAX_TURNS"
LIBRARIAN_TIMEOUT_VAR = "PA_LIBRARIAN_TIMEOUT_SECONDS"
LIBRARIAN_COMMAND_VAR = "PA_LIBRARIAN_COMMAND"
LIBRARIAN_SANDBOX_VAR = "PA_LIBRARIAN_SANDBOX"
LIBRARIAN_PAGE_THRESHOLD_VAR = "PA_LIBRARIAN_PAGE_THRESHOLD"
LIBRARIAN_LOOP_AGE_VAR = "PA_LIBRARIAN_LOOP_AGE_DAYS"
LIBRARIAN_STALE_LATER_DAYS_VAR = "PA_LIBRARIAN_STALE_LATER_DAYS"
LIBRARIAN_QUIET_DAYS_VAR = "PA_LIBRARIAN_QUIET_DAYS"
# Dreaming's candidates: the most a run is offered.
LIBRARIAN_CANDIDATE_CAP_VAR = "PA_LIBRARIAN_CANDIDATE_CAP"
# Dreaming's external facts to check again: how old one is before a near date flags it, how near
# that date is, and how old one is before it is flagged whatever its page holds.
LIBRARIAN_FACT_RECHECK_DAYS_VAR = "PA_LIBRARIAN_FACT_RECHECK_DAYS"
LIBRARIAN_FACT_NEAR_DAYS_VAR = "PA_LIBRARIAN_FACT_NEAR_DAYS"
LIBRARIAN_FACT_OLD_DAYS_VAR = "PA_LIBRARIAN_FACT_OLD_DAYS"
# Dreaming's proposals: the most a run may add, and the most that may be open at once.
LIBRARIAN_NEW_PROPOSALS_VAR = "PA_LIBRARIAN_NEW_PROPOSALS"
LIBRARIAN_OPEN_PROPOSALS_VAR = "PA_LIBRARIAN_OPEN_PROPOSALS"
# Lookups: the most questions a run may ask, and the most that may wait in the wiki at once.
LIBRARIAN_NEW_QUESTIONS_VAR = "PA_LIBRARIAN_NEW_QUESTIONS"
LIBRARIAN_WAITING_QUESTIONS_VAR = "PA_LIBRARIAN_WAITING_QUESTIONS"
# Dreaming in the nightly job: how many days apart its runs are, and 0 for never.
LIBRARIAN_DREAMING_INTERVAL_VAR = "PA_LIBRARIAN_DREAMING_INTERVAL_DAYS"
# The diagnostician: its model and effort, and the caps on each of its sessions.
DIAGNOSTICIAN_MODEL_VAR = "PA_DIAGNOSTICIAN_MODEL"
DIAGNOSTICIAN_EFFORT_VAR = "PA_DIAGNOSTICIAN_EFFORT"
DIAGNOSTICIAN_MAX_TURNS_VAR = "PA_DIAGNOSTICIAN_MAX_TURNS"
DIAGNOSTICIAN_TIMEOUT_VAR = "PA_DIAGNOSTICIAN_TIMEOUT_SECONDS"
# The research step: how many questions it sends a night (0 for none), the research worker's
# model and effort, the caps on each of its sessions, the sandbox its sessions run in (the
# worker's VM), and the command that runs `claude` there.
RESEARCH_QUESTIONS_VAR = "PA_RESEARCH_QUESTIONS_PER_NIGHT"
RESEARCH_MODEL_VAR = "PA_RESEARCH_MODEL"
RESEARCH_EFFORT_VAR = "PA_RESEARCH_EFFORT"
RESEARCH_MAX_TURNS_VAR = "PA_RESEARCH_MAX_TURNS"
RESEARCH_TIMEOUT_VAR = "PA_RESEARCH_TIMEOUT_SECONDS"
RESEARCH_COMMAND_VAR = "PA_RESEARCH_COMMAND"
RESEARCH_SANDBOX_VAR = "PA_RESEARCH_SANDBOX"
RESEARCH_REUSE_VAR = "PA_RESEARCH_REUSE_DAYS"
# Backup is configured with restic's own variables, so an off-box repository's credentials
# (also restic's own variables) need no translation.
BACKUP_REPOSITORY_VARS = ("RESTIC_REPOSITORY", "RESTIC_REPOSITORY_FILE")
BACKUP_PASSWORD_VARS = ("RESTIC_PASSWORD", "RESTIC_PASSWORD_FILE", "RESTIC_PASSWORD_COMMAND")
# Capture: the vault copy the headless Sync client keeps and its daily-notes folder, and how
# often each source's watermark is expected to move (`PA_<SOURCE>_CADENCE_MINUTES`).
VAULT_DIR_VAR = "PA_VAULT_DIR"
VAULT_DAILY_NOTES_VAR = "PA_VAULT_DAILY_NOTES"
# The wiki view: the one folder of the vault copy the host publishes the wiki into, relative to
# the vault, such as Wiki. Unset, there is no view and nothing is published.
VAULT_VIEW_VAR = "PA_VAULT_VIEW"
# The action items page of the view: where its near-term and mid-term groups end, and how far
# back its closed section goes, each in days from the day of the publish (7, 60 and 7 unless
# set).
ACTION_ITEMS_NEAR_VAR = "PA_ACTION_ITEMS_NEAR_DAYS"
ACTION_ITEMS_MID_VAR = "PA_ACTION_ITEMS_MID_DAYS"
ACTION_ITEMS_CLOSED_VAR = "PA_ACTION_ITEMS_CLOSED_DAYS"
# Gmail: the OAuth token `pa gmail auth` saves (Gmail is captured when it's set), and the OAuth
# client from the owner's Cloud project that the consent needs. Both live in the owner's
# configuration directory, readable only by them.
GMAIL_TOKEN_VAR = "PA_GMAIL_TOKEN"
GMAIL_CLIENT_VAR = "PA_GMAIL_CLIENT"
DEFAULT_CADENCE = timedelta(minutes=15)
"""A capture cycle runs every 15 minutes, so each source's watermark moves that often."""
COLLECTED_SOURCES = (Source.GMAIL, Source.ICLOUD_CALENDAR, Source.OBSIDIAN, Source.ACTION_ITEMS)
"""The sources a collector captures. Chat is captured by the assistant's hook instead. The
action items page is collected when a view is named: it is a page of the view."""
# iCloud Calendar over CalDAV: the Apple ID, the file holding its app-specific password, and
# the calendars to capture, by display name (iCloud Calendar is captured when they're set).
ICLOUD_USERNAME_VAR = "PA_ICLOUD_USERNAME"
ICLOUD_CALENDARS_VAR = "PA_ICLOUD_CALENDARS"
ICLOUD_PASSWORD_FILE_VAR = "PA_ICLOUD_PASSWORD_FILE"
DEFAULT_ICLOUD_PASSWORD_FILE = "~/.config/pa/icloud-app-password"


def cadence_var(source: Source) -> str:
    """The variable that sets `source`'s expected cadence, in minutes."""
    return f"PA_{source.upper()}_CADENCE_MINUTES"


class ConfigError(PaError):
    """Instance configuration that is missing or unsafe."""


@dataclass(frozen=True)
class DataRoot:
    """The one directory all PA data lives under."""

    path: Path

    @property
    def inbox(self) -> Path:
        return self.path / "inbox"

    @property
    def l0(self) -> Path:
        return self.path / "l0"

    @property
    def catalog(self) -> Path:
        return self.path / "catalog" / "catalog.sqlite"

    @property
    def wiki(self) -> Path:
        """L1: the librarian's wiki."""
        return self.path / WIKI_TREE

    @property
    def wiki_git(self) -> Path:
        """The wiki's git directory, beside the wiki and never inside it."""
        return self.path / WIKI_GIT_DIR

    @property
    def evals(self) -> Path:
        """The private eval directory: real-data eval sets, runs, drafts, and verdicts, which
        never go in the repository."""
        return self.path / "evals"

    @property
    def diagnoses(self) -> Path:
        """The private diagnoses directory: one directory per diagnosis, holding its referral,
        the session's output (a private analysis and the findings as it left them), and the
        session's record. It quotes real content, so no command prints any of it. The backup
        takes it whole (`pa_home.backup`)."""
        return self.path / "diagnoses"

    @property
    def research_log(self) -> Path:
        """The research log: one record per lookup the host sent to the web, with what came
        back (`pa_home.research_log`). It is real content, and shared with no VM."""
        return self.path / "research-log"

    @property
    def run_errors(self) -> Path:
        """Where the whole error of the last failed librarian run, and of the last failed
        dreaming run, is kept for the owner (`pa_home.librarian`): it quotes pages, so no
        command prints it."""
        return self.path / "run-errors"

    @property
    def replays(self) -> Path:
        """Where replays build their wikis (`pa librarian replay`), each beside its run log."""
        return self.path / "replays"

    @property
    def state(self) -> Path:
        """Collector state and pending watermarks: the capture cycle's own records, outside L0."""
        return self.path / "state"

    @property
    def published_items(self) -> Path:
        """The published-items record: each id on the action items page as last published,
        with the reference of its loop (`pa_core.action_items`). The view publisher writes it,
        and the check-off collector reads a ticked line through it."""
        return self.state / "view" / "published-items.json"

    @property
    def status(self) -> Path:
        """The status file, in a directory of its own so it can be shared read-only."""
        return self.path / "status" / "status.json"

    @property
    def lock(self) -> Path:
        """The one lock on the data root, held by a capture cycle and every other job."""
        return self.path / "pa.lock"


def is_live_store(path: Path) -> bool:
    """Whether the directory `path` is laid out as a data root in use is: it holds what a cut
    of one, and a copy of a cut's wiki, never do. That is an inbox, the lock, the catalog, the
    capture cycle's state, or a store with its wiki's git directory beside it. A link counts
    as what it is named for."""
    root = DataRoot(path)
    only_live = (root.inbox, root.lock, root.catalog.parent, root.state)
    return any(part.exists(follow_symlinks=False) for part in only_live) or (
        root.l0.exists(follow_symlinks=False) and root.wiki_git.exists(follow_symlinks=False)
    )


DEFAULT_SESSION_MODEL = "claude-opus-5-5"
"""The model the librarian's and the diagnostician's sessions run on, unless configured."""
DREAMING_INTERVAL_DAYS = 7
"""How many days apart the nightly job's dreaming runs are, unless configured otherwise."""


@dataclass(frozen=True)
class LibrarianConfig:
    """How the librarian's sessions run."""

    model: str = DEFAULT_SESSION_MODEL
    effort: str = "medium"
    max_turns: int = 200
    """The most turns one session may take."""
    timeout_seconds: float = 3600
    """The longest one session may run."""
    command: tuple[str, ...] = ("claude",)
    """What runs `claude` for a session: the CLI itself, or a command that reaches its VM."""
    sandbox: tuple[str, ...] | None = None
    """The command that sets up the sandbox the sessions run in, such as the librarian's VM, for
    a run or a replay, and takes it down afterwards (`pa_home.librarian`). None runs the
    sessions on the host."""
    dreaming: DreamingSettings = DREAMING_SETTINGS
    """What a dreaming run goes by: the thresholds its candidates are measured against, the
    cap on them, and the caps on its proposals. A librarian run's lint goes by the first two
    of its thresholds (`page_threshold`, `loop_age_days`)."""
    question_caps: QuestionCaps = QUESTION_CAPS
    """The most questions a run may ask of the web, and the most that may wait in the wiki at
    once (`pa_core.librarian.lookups`)."""
    dreaming_interval_days: int = DREAMING_INTERVAL_DAYS
    """How many days apart the nightly job's dreaming runs are; 0 turns the step off. A run by
    hand (`pa librarian dream`) doesn't ask."""

    @property
    def page_threshold(self) -> int:
        """The distinct days a slug must be linked on in the day logs before it gets a page."""
        return self.dreaming.page_threshold

    @property
    def loop_age_days(self) -> int:
        """How long a loop may stay open before lint warns about it."""
        return self.dreaming.loop_age_days


@dataclass(frozen=True)
class DiagnosticianConfig:
    """How a diagnostician's session runs (`pa_evals.diagnosis`)."""

    model: str = DEFAULT_SESSION_MODEL
    effort: str = "high"
    max_turns: int = 200
    """The most turns the session may take, each time it is started or resumed."""
    timeout_seconds: float = 3600
    """The longest the session may run, each time it is started or resumed."""


RESEARCH_MODEL = "claude-haiku-5-5"
"""The model the research worker's sessions run on, unless configured: it searched before 9 of
10 answers in the spike, at under a quarter of Sonnet's cost (#216)."""


@dataclass(frozen=True)
class ResearchConfig:
    """How the research step runs: how much it sends, and how the worker's sessions run."""

    questions_per_night: int = QUESTIONS_PER_NIGHT
    """The most questions the step sends a night; 0 sends none and records nothing. The
    deployment sets it."""
    model: str = RESEARCH_MODEL
    effort: str | None = None
    """The worker's effort; None runs it at the CLI's default, as the spike did."""
    max_turns: int = 8
    """The most turns one session may take: a search, the answer, and the end take 3."""
    timeout_seconds: float = 300
    """The longest one session may run."""
    command: tuple[str, ...] | None = None
    """What runs `claude` for a worker's session: a command that reaches the worker's VM,
    whose managed settings leave it web search alone. None runs no session at all: on the host,
    a session would have whatever tools the host's settings give it."""
    sandbox: tuple[str, ...] | None = None
    """The sandbox the worker's sessions run in, the worker's VM (research-sandbox.sh): started
    before the step's first question and stopped after its last
    (`pa_home.research_worker.research_worker`). None when there is none."""
    reuse_days: int = REUSE_DAYS
    """How many days an outcome in the research log stands for its question: within them the
    question is never sent again, and the log's outcome is recorded (`pa_core.librarian.lookups`).
    """


@dataclass(frozen=True)
class VaultConfig:
    """The vault copy, which the PA only reads, and the folder its daily notes are in."""

    path: Path
    daily_notes: str
    """The daily-notes folder, relative to the vault, such as `Daily`."""


@dataclass(frozen=True)
class ViewConfig:
    """The wiki view: the one folder of the vault copy the PA writes (`pa_home.view`)."""

    vault: Path
    """The vault copy."""
    path: str
    """The view's folder, relative to the vault, such as `Wiki`."""
    thresholds: Thresholds = THRESHOLDS
    """Where the groups of the view's action items page end, and how far back its closed
    section goes."""

    @property
    def folder(self) -> Path:
        """The view's folder, in the vault copy."""
        return self.vault / self.path


@dataclass(frozen=True)
class CaptureConfig:
    """What the capture cycle collects, how often each source is expected to move, and where it
    publishes the wiki view."""

    vault: VaultConfig | None
    """The vault copy, or None when the vault isn't captured."""
    cadences: Mapping[Source, timedelta]
    """Each collected source's expected cadence."""
    view: ViewConfig | None = None
    """The wiki view, or None when no view is named: nothing is published."""
    gmail_token: Path | None = None
    """Gmail's OAuth token, or None when Gmail isn't captured."""
    icloud_calendars: tuple[str, ...] = ()
    """The iCloud calendars to capture, by display name; none when iCloud isn't captured."""


@dataclass(frozen=True)
class GmailConfig:
    """Where Gmail's OAuth client and token are."""

    token: Path
    client: Path | None
    """The OAuth client (a Desktop app client's JSON), needed only to ask for consent."""


@dataclass(frozen=True)
class ICloudCredentials:
    """The Apple ID and its app-specific password, which CalDAV accepts in place of the Apple ID
    password. Neither is ever printed."""

    username: str = field(repr=False)
    password: str = field(repr=False)


def load_icloud_credentials(environ: Mapping[str, str] = os.environ) -> ICloudCredentials:
    """The iCloud credential: the Apple ID, and the app-specific password from a file only the
    owner can read (by default in the owner's configuration directory)."""
    username = environ.get(ICLOUD_USERNAME_VAR, "").strip()
    if not username:
        raise ConfigError(f"{ICLOUD_USERNAME_VAR} is not set: set it to the owner's Apple ID.")
    configured = environ.get(ICLOUD_PASSWORD_FILE_VAR, "").strip()
    path = Path(configured or DEFAULT_ICLOUD_PASSWORD_FILE).expanduser()
    try:
        mode = path.stat().st_mode
        password = path.read_text().strip()
    except FileNotFoundError:
        raise ConfigError(
            f"There's no app-specific password at {path}. Create one for the Apple ID at "
            f"account.apple.com and save it there with mode 600, or point "
            f"{ICLOUD_PASSWORD_FILE_VAR} at the file that holds it."
        ) from None
    except OSError as error:
        raise ConfigError(
            f"The app-specific password at {path} can't be read: {error.strerror}"
        ) from None
    if mode & 0o077:
        raise ConfigError(
            f"The app-specific password at {path} is readable by others (mode "
            f"{mode & 0o777:o}): make it readable only by the owner (chmod 600)."
        )
    if not password:
        raise ConfigError(f"The app-specific password file {path} is empty.")
    return ICloudCredentials(username=username, password=password)


def load_data_root(environ: Mapping[str, str] = os.environ) -> DataRoot:
    """The configured data root; refuses one that is unset or inside the repository."""
    value = environ.get(DATA_DIR_VAR, "").strip()
    if not value:
        raise ConfigError(
            f"{DATA_DIR_VAR} is not set. Point it at a directory outside the repository, "
            "for example ~/.local/share/pa-dev/."
        )
    path = Path(value).expanduser().resolve()
    require_outside_repository(
        path, DATA_DIR_VAR, "PA data must live outside it so it can never be committed."
    )
    return DataRoot(path)


def require_outside_repository(path: Path, name: str, reason: str) -> None:
    """Refuses a resolved `path` inside the repository, naming it as `name` and saying why."""
    # The repository holding this code, and the one the command runs in (they differ when
    # the package is installed rather than run from the workspace).
    for start in (Path(__file__), Path.cwd()):
        repository = _repository_root(start)
        if repository is not None and path.is_relative_to(repository):
            raise ConfigError(f"{name} ({path}) is inside the repository ({repository}). {reason}")


def load_released_directory(data_root: DataRoot, environ: Mapping[str, str] = os.environ) -> Path:
    """The configured released directory, where a diagnosis's checked findings go, one
    directory per diagnosis, for a development session to read.

    It is outside the repository, so nothing in it is committed by accident, and outside the
    data root, which a development session never reads: refuses one inside either, or one that
    holds the data root.
    """
    value = environ.get(RELEASED_DIR_VAR, "").strip() or DEFAULT_RELEASED_DIR
    path = Path(value).expanduser().resolve()
    require_outside_repository(
        path,
        RELEASED_DIR_VAR,
        "Released findings name opaque ids, which stay out of the repository.",
    )
    root = data_root.path.resolve()
    if path.is_relative_to(root) or root.is_relative_to(path):
        raise ConfigError(
            f"{RELEASED_DIR_VAR} ({path}) and the data root ({root}) must be apart: a "
            "development session reads released findings, and never the data root."
        )
    return path


def load_owner(environ: Mapping[str, str] = os.environ) -> Owner:
    """The configured owner; refuses to go on without a display name and an email address.

    Email addresses and other names are comma-separated. The first address is how the owner
    appears as a participant.
    """
    name = environ.get(OWNER_NAME_VAR, "").strip()
    email_addresses = _comma_separated(environ, OWNER_EMAILS_VAR)
    missing = [
        var
        for var, value in ((OWNER_NAME_VAR, name), (OWNER_EMAILS_VAR, email_addresses))
        if not value
    ]
    if missing:
        raise ConfigError(
            f"Owner configuration is missing: set {' and '.join(missing)}. "
            f"{OWNER_NAME_VAR} is the owner's display name and {OWNER_EMAILS_VAR} their "
            f"comma-separated email addresses ({OWNER_OTHER_NAMES_VAR} is optional)."
        )
    return Owner(
        name=name,
        email_addresses=email_addresses,
        other_names=_comma_separated(environ, OWNER_OTHER_NAMES_VAR),
    )


def load_time_zone(environ: Mapping[str, str] = os.environ) -> ZoneInfo:
    """The owner's time zone, which decides each episode's day in the wiki, and the day a
    daily note spans in L0."""
    name = environ.get(TIME_ZONE_VAR, "").strip()
    if not name:
        raise ConfigError(
            f"The owner's time zone is missing: set {TIME_ZONE_VAR} to an IANA time zone, "
            "such as America/Chicago."
        )
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ConfigError(
            f"{TIME_ZONE_VAR} is not a known IANA time zone, such as America/Chicago: {name!r}"
        ) from error


def load_librarian_config(environ: Mapping[str, str] = os.environ) -> LibrarianConfig:
    """The librarian's configuration: Opus 5.5 at medium effort unless configured otherwise.

    With a sandbox, sessions run `claude` through it (`<sandbox> claude`) unless a command is
    configured too.
    """
    default = LibrarianConfig()
    unset = default.dreaming
    command = environ.get(LIBRARIAN_COMMAND_VAR, "").strip()
    sandbox = environ.get(LIBRARIAN_SANDBOX_VAR, "").strip()
    sandbox_command = tuple(shlex.split(sandbox)) if sandbox else None
    if command:
        session_command = tuple(shlex.split(command))
    elif sandbox_command:
        session_command = (*sandbox_command, "claude")
    else:
        session_command = default.command
    return LibrarianConfig(
        model=environ.get(LIBRARIAN_MODEL_VAR, "").strip() or default.model,
        effort=environ.get(LIBRARIAN_EFFORT_VAR, "").strip() or default.effort,
        max_turns=_positive_integer(environ, LIBRARIAN_MAX_TURNS_VAR, default.max_turns),
        timeout_seconds=_positive(environ, LIBRARIAN_TIMEOUT_VAR, default.timeout_seconds),
        command=session_command,
        sandbox=sandbox_command,
        dreaming=DreamingSettings(
            page_threshold=_positive_integer(
                environ, LIBRARIAN_PAGE_THRESHOLD_VAR, unset.page_threshold
            ),
            loop_age_days=_positive_integer(environ, LIBRARIAN_LOOP_AGE_VAR, unset.loop_age_days),
            stale_later_days=_positive_integer(
                environ, LIBRARIAN_STALE_LATER_DAYS_VAR, unset.stale_later_days
            ),
            quiet_days=_positive_integer(environ, LIBRARIAN_QUIET_DAYS_VAR, unset.quiet_days),
            fact_recheck_days=_positive_integer(
                environ, LIBRARIAN_FACT_RECHECK_DAYS_VAR, unset.fact_recheck_days
            ),
            fact_near_days=_positive_integer(
                environ, LIBRARIAN_FACT_NEAR_DAYS_VAR, unset.fact_near_days
            ),
            fact_old_days=_positive_integer(
                environ, LIBRARIAN_FACT_OLD_DAYS_VAR, unset.fact_old_days
            ),
            candidate_cap=_positive_integer(
                environ, LIBRARIAN_CANDIDATE_CAP_VAR, unset.candidate_cap
            ),
            proposal_caps=ProposalCaps(
                new=_positive_integer(
                    environ, LIBRARIAN_NEW_PROPOSALS_VAR, unset.proposal_caps.new
                ),
                open=_positive_integer(
                    environ, LIBRARIAN_OPEN_PROPOSALS_VAR, unset.proposal_caps.open
                ),
            ),
        ),
        question_caps=QuestionCaps(
            new=_positive_integer(environ, LIBRARIAN_NEW_QUESTIONS_VAR, default.question_caps.new),
            waiting=_positive_integer(
                environ, LIBRARIAN_WAITING_QUESTIONS_VAR, default.question_caps.waiting
            ),
        ),
        dreaming_interval_days=_whole_number(
            environ, LIBRARIAN_DREAMING_INTERVAL_VAR, default.dreaming_interval_days
        ),
    )


def load_diagnostician_config(environ: Mapping[str, str] = os.environ) -> DiagnosticianConfig:
    """The diagnostician's configuration: the librarian's model at high effort unless
    configured otherwise, so a hard question can be given a stronger session."""
    default = DiagnosticianConfig()
    return DiagnosticianConfig(
        model=environ.get(DIAGNOSTICIAN_MODEL_VAR, "").strip() or default.model,
        effort=environ.get(DIAGNOSTICIAN_EFFORT_VAR, "").strip() or default.effort,
        max_turns=_positive_integer(environ, DIAGNOSTICIAN_MAX_TURNS_VAR, default.max_turns),
        timeout_seconds=_positive(environ, DIAGNOSTICIAN_TIMEOUT_VAR, default.timeout_seconds),
    )


def load_research_config(environ: Mapping[str, str] = os.environ) -> ResearchConfig:
    """The research step's configuration: 5 questions a night, each on Haiku 5.5 at its
    default effort, in at most 8 turns and 5 minutes, and a log's outcome used for 7 days,
    unless configured otherwise. No command runs the worker's sessions unless one is
    configured, or a sandbox: with a sandbox, sessions run `claude` through it
    (`<sandbox> claude`) unless a command is configured too.
    """
    default = ResearchConfig()
    command = environ.get(RESEARCH_COMMAND_VAR, "").strip()
    sandbox = environ.get(RESEARCH_SANDBOX_VAR, "").strip()
    sandbox_command = tuple(shlex.split(sandbox)) if sandbox else None
    if command:
        session_command: tuple[str, ...] | None = tuple(shlex.split(command))
    elif sandbox_command:
        session_command = (*sandbox_command, "claude")
    else:
        session_command = None
    return ResearchConfig(
        questions_per_night=_whole_number(
            environ, RESEARCH_QUESTIONS_VAR, default.questions_per_night
        ),
        model=environ.get(RESEARCH_MODEL_VAR, "").strip() or default.model,
        effort=environ.get(RESEARCH_EFFORT_VAR, "").strip() or default.effort,
        max_turns=_positive_integer(environ, RESEARCH_MAX_TURNS_VAR, default.max_turns),
        timeout_seconds=_positive(environ, RESEARCH_TIMEOUT_VAR, default.timeout_seconds),
        command=session_command,
        sandbox=sandbox_command,
        reuse_days=_positive_integer(environ, RESEARCH_REUSE_VAR, default.reuse_days),
    )


def load_capture_config(environ: Mapping[str, str] = os.environ) -> CaptureConfig:
    """What the capture cycle collects: the vault when its copy is configured, which then needs
    its daily-notes folder too; Gmail when its token is; iCloud Calendar when its calendars
    are. Every source's cadence is 15 minutes unless configured."""
    vault = None
    vault_dir = environ.get(VAULT_DIR_VAR, "").strip()
    if vault_dir:
        daily_notes = environ.get(VAULT_DAILY_NOTES_VAR, "").strip().strip("/")
        if not daily_notes:
            raise ConfigError(
                f"{VAULT_DIR_VAR} is set but {VAULT_DAILY_NOTES_VAR} is not: set it to the "
                "vault's daily-notes folder, relative to the vault, such as Daily."
            )
        if any(part in ("", ".", "..") for part in daily_notes.split("/")):
            raise ConfigError(
                f"{VAULT_DAILY_NOTES_VAR} must be a folder inside the vault (got {daily_notes!r})."
            )
        vault = VaultConfig(path=Path(vault_dir).expanduser().resolve(), daily_notes=daily_notes)
    cadences = {
        source: timedelta(
            minutes=_positive_integer(
                environ, cadence_var(source), int(DEFAULT_CADENCE.total_seconds() // 60)
            )
        )
        for source in COLLECTED_SOURCES
    }
    gmail_token = _path(environ, GMAIL_TOKEN_VAR)
    return CaptureConfig(
        vault=vault,
        cadences=cadences,
        view=_view(environ, vault),
        gmail_token=gmail_token,
        icloud_calendars=load_icloud_calendars(environ, required=False),
    )


def _view(environ: Mapping[str, str], vault: VaultConfig | None) -> ViewConfig | None:
    """The wiki view `environ` names in the vault copy `vault`, or None when it names none.

    The host removes from the view's folder whatever the wiki doesn't have, so a folder that
    isn't the view's alone is refused, by the rules the units' grant of it goes by
    (deploy/home/lib.sh, vault_view). So is one that is the daily-notes folder, holds it, or is
    in it, since the wiki's day logs would be captured as the owner's daily notes: compared
    without case, as the filesystem of the owner's Mac compares them. And so is one whose name a
    link couldn't carry, since every published link names its file by the folder's path
    (`pa_home.view_text`). The folder's name is the owner's, and is never printed.
    """
    view = environ.get(VAULT_VIEW_VAR)
    if view is None:
        return None
    if vault is None:
        raise ConfigError(
            f"{VAULT_VIEW_VAR} is set but {VAULT_DIR_VAR} is not: the view is a folder of the "
            "vault copy."
        )
    parts = view.split("/")
    daily_notes = [part.casefold() for part in vault.daily_notes.split("/")]
    folded = [part.casefold() for part in parts]
    shared = min(len(folded), len(daily_notes))
    problems = (
        (not view, "is empty"),
        (view.startswith("/"), "is an absolute path"),
        (
            any(char in '"\\' or unicodedata.category(char) == "Cc" for char in view),
            "holds a quote, a backslash or a control character",
        ),
        (".." in parts, "climbs out of the vault"),
        ("" in parts or "." in parts, "isn't a folder's plain path"),
        (any(part.startswith(".") for part in parts), "is hidden, or in a hidden folder"),
        (
            folded[:shared] == daily_notes[:shared],
            "is the daily-notes folder, holds it, or is in it",
        ),
        (any(char in "#^|[]" for char in view), "holds a character a link can't (# ^ | [ ])"),
    )
    for found, problem in problems:
        if found:
            raise ConfigError(
                f"{VAULT_VIEW_VAR} {problem}: name a folder inside the vault, such as Wiki, or "
                "unset it for no view."
            )
    return ViewConfig(vault=vault.path, path=view, thresholds=_thresholds(environ))


def _thresholds(environ: Mapping[str, str]) -> Thresholds:
    """The thresholds of the action items page that `environ` sets, each a whole number of
    days. Mid term starts where near term ends, so its boundary is the later one."""
    near = _positive_integer(environ, ACTION_ITEMS_NEAR_VAR, THRESHOLDS.near_days)
    mid = _positive_integer(environ, ACTION_ITEMS_MID_VAR, THRESHOLDS.mid_days)
    if mid <= near:
        raise ConfigError(
            f"{ACTION_ITEMS_MID_VAR} must be more than {ACTION_ITEMS_NEAR_VAR} "
            f"(got {mid} and {near}): mid term is what is due after near term ends."
        )
    closed = _positive_integer(environ, ACTION_ITEMS_CLOSED_VAR, THRESHOLDS.closed_days)
    return Thresholds(near_days=near, mid_days=mid, closed_days=closed)


def load_icloud_calendars(
    environ: Mapping[str, str] = os.environ, *, required: bool = True
) -> tuple[str, ...]:
    """The iCloud calendars to capture, by their display names, comma-separated."""
    calendars = tuple(dict.fromkeys(_comma_separated(environ, ICLOUD_CALENDARS_VAR)))
    if required and not calendars:
        raise ConfigError(
            f"{ICLOUD_CALENDARS_VAR} is not set: set it to the calendars to capture, by the "
            "names the Calendar app shows, comma-separated, such as Home,Family Calendar."
        )
    return calendars


def load_gmail_config(environ: Mapping[str, str] = os.environ) -> GmailConfig:
    """Where Gmail's token is (it must be configured) and its OAuth client, if configured."""
    token = _path(environ, GMAIL_TOKEN_VAR)
    if token is None:
        raise ConfigError(
            f"{GMAIL_TOKEN_VAR} is not set: set it to where Gmail's OAuth token is kept, in "
            "your configuration directory, such as ~/.config/pa/gmail-token.json."
        )
    return GmailConfig(token=token, client=_path(environ, GMAIL_CLIENT_VAR))


def _path(environ: Mapping[str, str], var: str) -> Path | None:
    value = environ.get(var, "").strip()
    return Path(value).expanduser().resolve() if value else None


def require_backup_config(environ: Mapping[str, str] = os.environ) -> None:
    """Refuses to go on unless restic's repository and password are configured."""
    missing = [
        " or ".join(group)
        for group in (BACKUP_REPOSITORY_VARS, BACKUP_PASSWORD_VARS)
        if not any(environ.get(var, "").strip() for var in group)
    ]
    if missing:
        raise ConfigError(
            f"Backup configuration is missing: set {' and '.join(missing)}. "
            "These are restic's own variables: the repository to back up to and its password."
        )


def _positive(environ: Mapping[str, str], var: str, default: float) -> float:
    value = environ.get(var, "").strip()
    if not value:
        return default
    try:
        number = float(value)
    except ValueError:
        number = 0.0
    if not number > 0:
        raise ConfigError(f"{var} must be a positive number (got {value!r}).")
    return number


def _positive_integer(environ: Mapping[str, str], var: str, default: int) -> int:
    value = environ.get(var, "").strip()
    if not value:
        return default
    if not value.isdigit() or int(value) < 1:
        raise ConfigError(f"{var} must be a whole number of at least 1 (got {value!r}).")
    return int(value)


def _whole_number(environ: Mapping[str, str], var: str, default: int) -> int:
    """As `_positive_integer`, for a setting whose 0 means off."""
    value = environ.get(var, "").strip()
    if not value:
        return default
    if not value.isdigit():
        raise ConfigError(f"{var} must be a whole number, 0 or more (got {value!r}).")
    return int(value)


def _comma_separated(environ: Mapping[str, str], var: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in environ.get(var, "").split(",") if item.strip())


def _repository_root(start: Path) -> Path | None:
    """The git working tree containing `start`, if any."""
    start = start.resolve()
    for directory in (start, *start.parents):
        if (directory / ".git").exists():
            return directory
    return None
