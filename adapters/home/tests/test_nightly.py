"""The nightly job (`pa nightly`) and the one lock on the data root, over a temporary data root
and vault, with the librarian's stand-in `claude` (conftest.py) and a stand-in `restic`.

The nightly job holds the data root's lock throughout: a capture cycle with reconciliation, then
the librarian run, a dreaming run when one is due, the research step, then the backup. Tests
assert on what it leaves behind: L0, what the librarian's and the research worker's sessions
were offered, the wiki, the research log, what the backup was asked to snapshot, and the status
file.
"""

import json
import re
import shlex
import stat
import subprocess
import sys
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pa_core.envelope import Source
from pa_core.owner import Owner
from pa_core.status import AssistantLogin, Status, read_status, write_status
from pa_home.capture import capture_cycle
from pa_home.cli import main
from pa_home.collectors import SourceInbox
from pa_home.collectors.vault import VaultCollector
from pa_home.config import DataRoot, ViewConfig
from pa_home.git_wiki import GitWikiRepository
from pa_home.lock import data_root_lock
from pa_home.nightly import HELD_BACK, NightlyOutcome, nightly_job

CHICAGO = ZoneInfo("America/Chicago")
OWNER = Owner(name="Argus McNevans", email_addresses=("argus@example.com",))
CADENCES = {Source.OBSIDIAN: timedelta(minutes=15)}

# Records what it was asked to back up, the wiki's last commit and the research log's files as it
# found them, then reports a snapshot as `restic backup --json` does.
STAND_IN_RESTIC = """\
import json, os, subprocess, sys
head = subprocess.run(["git", "--git-dir=wiki.git", "rev-parse", "HEAD"],
                      capture_output=True, text=True).stdout.strip()
log_files = sorted(os.listdir("research-log")) if os.path.isdir("research-log") else None
with open(os.environ["RESTIC_LOG"], "a") as log:
    log.write(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd(), "wiki_head": head,
                          "research_log": log_files}) + "\\n")
print(json.dumps({"message_type": "summary", "snapshot_id": "5d3f0a9b" + "0" * 56}))
"""


@pytest.fixture
def data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stand_in_claude: Path) -> Path:
    root = tmp_path / "pa-data"
    monkeypatch.setenv("PA_DATA_DIR", str(root))
    monkeypatch.setenv("PA_OWNER_NAME", "Argus McNevans")
    monkeypatch.setenv("PA_OWNER_EMAILS", "argus@example.com")
    monkeypatch.setenv("PA_TIME_ZONE", "America/Chicago")
    monkeypatch.setenv("PA_LIBRARIAN_COMMAND", str(stand_in_claude))
    # The research worker's sessions are the stand-in's too (nightly.sh gives the sandbox).
    monkeypatch.setenv("PA_RESEARCH_COMMAND", str(stand_in_claude))
    for var in (
        "PA_LIBRARIAN_SANDBOX",
        "PA_RESEARCH_SANDBOX",
        "PA_RESEARCH_QUESTIONS_PER_NIGHT",
        "PA_RESEARCH_MODEL",
        "PA_RESEARCH_EFFORT",
        "PA_RESEARCH_MAX_TURNS",
        "PA_RESEARCH_TIMEOUT_SECONDS",
        "PA_RESEARCH_REUSE_DAYS",
        "PA_VAULT_VIEW",
        "PA_LIBRARIAN_DREAMING_INTERVAL_DAYS",
        "PA_GMAIL_TOKEN",
        "PA_ICLOUD_CALENDARS",
        "PA_ASSISTANT_LOGIN_EXPIRES",
    ):
        monkeypatch.delenv(var, raising=False)
    restic = tmp_path / "bin" / "restic"
    restic.parent.mkdir()
    restic.write_text(f"#!{sys.executable}\n{STAND_IN_RESTIC}")
    restic.chmod(restic.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{restic.parent}:/usr/bin:/bin")
    monkeypatch.setenv("RESTIC_LOG", str(tmp_path / "restic.jsonl"))
    monkeypatch.setenv("RESTIC_REPOSITORY", str(tmp_path / "repository"))
    password = tmp_path / "restic.password"
    password.write_text("correct horse battery staple\n")
    password.chmod(0o600)
    monkeypatch.setenv("RESTIC_PASSWORD_FILE", str(password))
    for var in ("RESTIC_PASSWORD", "RESTIC_PASSWORD_COMMAND", "RESTIC_REPOSITORY_FILE"):
        monkeypatch.delenv(var, raising=False)
    return root


@pytest.fixture
def vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "vault"
    (path / "Daily").mkdir(parents=True)
    monkeypatch.setenv("PA_VAULT_DIR", str(path))
    monkeypatch.setenv("PA_VAULT_DAILY_NOTES", "Daily")
    return path


def write_note(vault: Path, day: str, text: str) -> None:
    (vault / "Daily" / f"{day}.md").write_text(text)


def sessions(tmp_path: Path, phase: str = "observation") -> list[dict]:
    log = tmp_path / "sessions.jsonl"
    records = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return [record for record in records if record["phase"] == phase]


def offered_days(tmp_path: Path) -> list[list[str]]:
    """The days of the daily notes each observation session was offered, in order."""
    return [
        [episode["day"] for episode in session["episodes"] if episode["kind"] == "note"]
        for session in sessions(tmp_path)
    ]


def backups(tmp_path: Path) -> list[dict]:
    log = tmp_path / "restic.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def wiki_head(data_root: Path) -> str:
    return subprocess.run(
        ["git", f"--git-dir={data_root / 'wiki.git'}", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def test_the_nightly_job_captures_then_runs_the_librarian_then_backs_up_the_nights_wiki(
    data_root: Path, vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")

    assert main(["nightly"]) == 0

    # The note its cycle collected is offered by its run.
    assert offered_days(tmp_path) == [["2020-01-01"]]
    # The backup came after the run: it holds the night's wiki.
    [backup] = backups(tmp_path)
    assert backup["wiki_head"] == wiki_head(data_root)
    assert {"l0", "wiki.git"} <= set(backup["args"])
    status = read_status(data_root / "status" / "status.json")
    run, obsidian = status.wiki.last_run, status.sources[Source.OBSIDIAN]
    assert run is not None and run.succeeded
    assert obsidian.last_attempt is not None and status.backup.last_success is not None
    assert obsidian.last_attempt <= run.at <= status.backup.last_success
    out = capsys.readouterr().out
    assert "nightly: capture: obsidian: collected 1" in out
    assert "nightly: librarian: offered 1 of 1 new episodes" in out
    assert "nightly: backup: took snapshot 5d3f0a9b" in out


class StartsTheLibrarianMidCycle:
    """The vault's collector, and then, before the cycle's ingest, `pa librarian run` started
    beside it, as a timer or the owner might."""

    source = Source.OBSIDIAN

    def __init__(self, vault: Path) -> None:
        self._vault = VaultCollector(vault, "Daily", CHICAGO)
        self.librarian_exit: int | None = None

    def collect(self, inbox: SourceInbox, state: Path, *, now) -> None:
        self._vault.collect(inbox, state, now=now)
        self.librarian_exit = main(["librarian", "run"])

    def backfill(self, inbox: SourceInbox, state: Path, *, window_start, now) -> None:
        raise AssertionError("not a backfill")


HOTEL = (
    b"X-Gmail-Labels: Inbox\r\n"
    b"Message-ID: <wedding-0001@example.net>\r\n"
    b"Date: Mon, 5 Oct 2026 21:30:00 -0500\r\n"
    b"From: David Kim <dkim@example.net>\r\n"
    b"To: Argus McNevans <argus@example.com>\r\n"
    b"Subject: Hotel block\r\n"
    b"\r\n"
    b"The hotel block closes on Oct 9.\r\n"
)


def test_a_note_collected_before_a_run_is_offered_by_that_run(
    data_root: Path, vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    """The known gap: a note is stamped with the time it was collected, so a run that moved its
    cursor past that time (here to mail ingested since) before the note was ingested never
    offered it. A cycle holds the lock from collection through ingest, so a run can't start in
    between: it skips, and the next run offers the note."""
    (data_root / "inbox" / "gmail").mkdir(parents=True)
    (data_root / "inbox" / "gmail" / "hotel.eml").write_bytes(HOTEL)
    assert main(["ingest"]) == 0  # captured now, after the note below
    write_note(vault, "2026-10-05", "## Plans\nSwim on Saturdays.\n")
    collector = StartsTheLibrarianMidCycle(vault)
    capsys.readouterr()

    outcome = capture_cycle(
        DataRoot(data_root),
        collectors=[collector],
        owner=OWNER,
        cadences=CADENCES,
        time_zone=CHICAGO,
        now=lambda: datetime(2026, 10, 6, 1, 0, tzinfo=CHICAGO),
    )

    assert collector.librarian_exit == 0
    assert "librarian: skipped: another job holds the data root's lock" in capsys.readouterr().out
    assert sessions(tmp_path) == []
    assert outcome.ingested is not None and outcome.ingested.ingested == 1

    assert main(["librarian", "run"]) == 0

    [session] = sessions(tmp_path)
    assert sorted(episode["kind"] for episode in session["episodes"]) == ["email", "note"]


def test_pa_ingest_skips_while_another_run_holds_the_lock(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    (data_root / "inbox" / "gmail").mkdir(parents=True)
    (data_root / "inbox" / "gmail" / "hotel.eml").write_bytes(HOTEL)

    with data_root_lock(DataRoot(data_root)):
        assert main(["ingest"]) == 0

    assert capsys.readouterr().out == "ingest: skipped: another job holds the data root's lock\n"
    assert (data_root / "inbox" / "gmail" / "hotel.eml").exists()
    assert not (data_root / "l0").exists()


@pytest.mark.parametrize(
    "command", [["renormalize"], ["catalog", "rebuild"], ["librarian", "seed", "eval-wiki"]]
)
def test_what_rewrites_the_store_by_hand_is_refused_while_another_run_holds_the_lock(
    data_root: Path, command: list[str], capsys: pytest.CaptureFixture[str]
):
    (data_root / "l0").mkdir(parents=True)

    with data_root_lock(DataRoot(data_root)):
        assert main(command) == 1

    assert "another job holds the data root's lock" in capsys.readouterr().err
    assert not (data_root / "catalog").exists()
    assert not (data_root / "wiki.git").exists()


def status(data_root: Path):
    return read_status(data_root / "status" / "status.json")


def test_the_nightly_job_skips_while_another_run_holds_the_lock(
    data_root: Path, vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")

    with data_root_lock(DataRoot(data_root)):
        assert main(["nightly"]) == 0

    assert capsys.readouterr().out == "nightly: skipped: another job holds the data root's lock\n"
    assert not (data_root / "inbox").exists()
    assert sessions(tmp_path) == [] and backups(tmp_path) == []
    assert not (data_root / "status").exists()


class Calendar:
    """A collector that reconciles, recording which it was asked to do."""

    source = Source.ICLOUD_CALENDAR

    def __init__(self) -> None:
        self.asked: list[str] = []

    def collect(self, inbox: SourceInbox, state: Path, *, now) -> None:
        self.asked.append("collect")

    def reconcile(self, inbox: SourceInbox, state: Path, *, now) -> None:
        self.asked.append("reconcile")

    def backfill(self, inbox: SourceInbox, state: Path, *, window_start, now) -> None:
        self.asked.append("backfill")


def test_the_nightly_cycle_reconciles_what_can_be_reconciled(data_root: Path, vault: Path):
    calendar = Calendar()
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")

    outcome = nightly_job(
        DataRoot(data_root),
        collectors=[calendar, VaultCollector(vault, "Daily", CHICAGO)],
        owner=OWNER,
        cadences={**CADENCES, Source.ICLOUD_CALENDAR: timedelta(minutes=15)},
        time_zone=CHICAGO,
    )

    assert calendar.asked == ["reconcile"]
    assert outcome.capture is not None and outcome.capture.collected[Source.OBSIDIAN] == 1
    assert not outcome.failed


def test_a_failed_librarian_run_is_recorded_and_the_backup_still_runs(
    data_root: Path, vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")
    (tmp_path / "script.json").write_text(
        json.dumps({"observation": [{"fail": "API Error: overloaded"}]})
    )

    assert main(["nightly"]) == 1

    run = status(data_root).wiki.last_run
    assert run is not None and not run.succeeded
    assert run.reason == "the run failed in its observation session and was discarded"
    assert len(backups(tmp_path)) == 1
    assert status(data_root).backup.last_success is not None
    output = capsys.readouterr()
    assert (
        "pa: nightly: librarian: the run failed in its observation session and was discarded"
        in output.err
    )
    assert "nightly: backup: took snapshot 5d3f0a9b" in output.out
    assert "Swim" not in output.out + output.err + (data_root / "status/status.json").read_text()


def test_a_failed_ingest_holds_the_librarian_back_and_the_backup_still_runs(
    data_root: Path, vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    """What the cycle failed to ingest waits in the inbox with its capture time, which a run
    would move its cursor past."""
    (data_root / "inbox" / "gmail").mkdir(parents=True)
    (data_root / "inbox" / "gmail" / "hotel.eml").write_bytes(HOTEL)
    assert main(["ingest"]) == 0
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")
    catalog = data_root / "catalog" / "catalog.sqlite"
    catalog.unlink()
    catalog.mkdir()  # so the catalog can't open

    assert main(["nightly"]) == 1

    assert status(data_root).ingest.last_failure is not None
    run = status(data_root).wiki.last_run
    assert run is not None and not run.succeeded and run.reason == HELD_BACK
    assert sessions(tmp_path) == []
    assert len(backups(tmp_path)) == 1
    assert f"pa: nightly: librarian: {HELD_BACK}" in capsys.readouterr().err


def test_a_librarian_without_its_configuration_is_recorded_as_a_failed_run(
    data_root: Path, vault: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_LIBRARIAN_MAX_TURNS", "none")
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")

    assert main(["nightly"]) == 1

    run = status(data_root).wiki.last_run
    assert run is not None and not run.succeeded and "PA_LIBRARIAN_MAX_TURNS" in str(run.reason)
    assert len(backups(tmp_path)) == 1


def test_a_failed_backup_is_recorded_after_the_nights_run(
    data_root: Path,
    vault: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.delenv("RESTIC_REPOSITORY")
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")

    assert main(["nightly"]) == 1

    assert offered_days(tmp_path) == [["2020-01-01"]]
    failure = status(data_root).backup.last_failure
    assert failure is not None and "RESTIC_REPOSITORY" in failure.reason
    assert f"pa: nightly: backup failed: {failure.reason}" in capsys.readouterr().err


class SeesTheStatus:
    """A collector that reads the status file as the assistant would, mid-night."""

    source = Source.ICLOUD_CALENDAR

    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root
        self.running_since: datetime | None = None

    def collect(self, inbox: SourceInbox, state: Path, *, now) -> None:
        raise AssertionError("the nightly job reconciles")

    def reconcile(self, inbox: SourceInbox, state: Path, *, now) -> None:
        self.running_since = status(self.data_root).nightly.running_since

    def backfill(self, inbox: SourceInbox, state: Path, *, window_start, now) -> None:
        raise AssertionError("not a backfill")


def test_the_status_says_the_nightly_job_is_running_from_its_start_until_it_ends(
    data_root: Path, vault: Path
):
    started = datetime(2026, 10, 21, 3, 0, tzinfo=CHICAGO)
    calendar = SeesTheStatus(data_root)

    nightly_job(
        DataRoot(data_root),
        collectors=[calendar],
        owner=OWNER,
        cadences={Source.ICLOUD_CALENDAR: timedelta(minutes=15)},
        time_zone=CHICAGO,
        now=lambda: started,
    )

    assert calendar.running_since == started
    assert status(data_root).nightly.running_since is None


def test_the_nightly_job_records_when_the_assistants_login_ends(
    data_root: Path, vault: Path, monkeypatch: pytest.MonkeyPatch
):
    # nightly.sh reads it from the assistant's VM: the time its refresh token stops working.
    monkeypatch.setenv("PA_ASSISTANT_LOGIN_EXPIRES", "2026-12-06T17:53:00+00:00")
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")

    assert main(["nightly"]) == 0

    login = status(data_root).assistant_login
    assert login is not None
    assert login.expires_at == datetime(2026, 12, 6, 17, 53, tzinfo=UTC)


def test_the_nightly_job_records_a_logged_out_assistant(
    data_root: Path, vault: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_ASSISTANT_LOGIN_EXPIRES", "none")
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")

    assert main(["nightly"]) == 0

    login = status(data_root).assistant_login
    assert login is not None and login.expires_at is None


@pytest.mark.parametrize("given", [None, "next month"])
def test_a_night_that_cant_tell_when_the_login_ends_keeps_what_was_recorded(
    data_root: Path, vault: Path, monkeypatch: pytest.MonkeyPatch, given: str | None
):
    # The VM didn't answer (nothing given), or what came back isn't a time.
    if given is not None:
        monkeypatch.setenv("PA_ASSISTANT_LOGIN_EXPIRES", given)
    checked = datetime(2026, 11, 7, 9, 0, tzinfo=UTC)
    before = AssistantLogin(checked_at=checked, expires_at=checked + timedelta(days=29))
    write_status(DataRoot(data_root).status, Status(assistant_login=before), at=checked)
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")

    assert main(["nightly"]) == 0

    assert status(data_root).assistant_login == before


# The dreaming step: between the librarian run and the backup, on a night whose librarian run
# succeeded, once the last dreaming run is the interval old.

INTERVAL = "PA_LIBRARIAN_DREAMING_INTERVAL_DAYS"
DISMISSING = [{"outcomes": [{"candidate": "c01", "outcome": "dismissed"}]}]
"""What a dreaming session does to dismiss its one candidate."""


def kitchen_page(episode: str) -> str:
    """A page about the kitchen that nothing links to: an orphan, so a candidate."""
    updated = (datetime.now(CHICAGO).date() - timedelta(days=10)).isoformat()
    return (
        "---\ntype: topic\naliases: []\nstatus: active\nsummary: The kitchen remodel.\n"
        f"updated: {updated}\n---\n# Kitchen\n\n## Current state\n"
        f"Waiting on a quote [ep:{episode}].\n\n## Decisions\n\n## Open loops\n\n## Notes\n"
    )


def all_sessions(tmp_path: Path) -> list[dict]:
    log = tmp_path / "sessions.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def script(tmp_path: Path, **phases: list[dict]) -> None:
    (tmp_path / "script.json").write_text(json.dumps(phases))


@pytest.fixture
def orphan(data_root: Path, vault: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """A wiki a first night built, with dreaming off, to which a page that is a candidate has
    been added since. The dreaming interval is then the default. Returns the id of the episode
    the page cites."""
    monkeypatch.setenv(INTERVAL, "0")
    write_note(vault, "2020-01-01", "## Plans\nSwim on Saturdays.\n")
    assert main(["nightly"]) == 0
    [episode] = sessions(tmp_path)[0]["episodes"]
    repository = GitWikiRepository.open(data_root / "wiki", data_root / "wiki.git")
    (data_root / "wiki" / "topics").mkdir(exist_ok=True)
    (data_root / "wiki" / "topics" / "kitchen.md").write_text(kitchen_page(episode["id"]))
    repository.commit(repository.commits()[0].message)
    monkeypatch.delenv(INTERVAL)
    return episode["id"]


def head_message(data_root: Path) -> str:
    return subprocess.run(
        ["git", f"--git-dir={data_root / 'wiki.git'}", "log", "-1", "--format=%B"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_the_nightly_job_dreams_after_the_librarian_run_and_the_backup_holds_what_it_did(
    data_root: Path, vault: Path, tmp_path: Path, orphan: None, capsys: pytest.CaptureFixture[str]
):
    script(tmp_path, dreaming=DISMISSING)
    capsys.readouterr()

    assert main(["nightly"]) == 0

    [dreaming] = sessions(tmp_path, "dreaming")
    assert [candidate["kind"] for candidate in dreaming["candidates"]] == ["orphan"]
    # The backup came after the dreaming run: it holds its commit.
    assert head_message(data_root).startswith("dreaming run: 1 candidates")
    assert backups(tmp_path)[-1]["wiki_head"] == wiki_head(data_root)
    wiki, backup = status(data_root).wiki, status(data_root).backup
    assert wiki.last_run is not None and wiki.last_dreaming is not None
    assert wiki.last_dreaming.succeeded and wiki.last_dreaming.candidates == 1
    assert backup.last_success is not None
    assert wiki.last_run.at <= wiki.last_dreaming.at <= backup.last_success
    out = capsys.readouterr().out
    assert "nightly: dreaming: judged 1 candidates (0 applied, 0 proposed, 1 dismissed)" in out


FIRST_NIGHT = datetime.combine(
    datetime.now(CHICAGO).date() + timedelta(days=1), time(3, 10), CHICAGO
)
"""When the first night with dreaming on starts: after everything the `orphan` fixture did."""


def night(
    data_root: Path, vault: Path, at: datetime, *, view: Path | None = None
) -> NightlyOutcome:
    """The nightly job, started at `at`, publishing into `view`, a folder of the vault copy, if
    given."""
    return nightly_job(
        DataRoot(data_root),
        collectors=[VaultCollector(vault, "Daily", CHICAGO)],
        owner=OWNER,
        cadences=CADENCES,
        time_zone=CHICAGO,
        view=None if view is None else ViewConfig(vault=vault, path=view.name),
        now=lambda: at,
    )


def dreamed_at(data_root: Path) -> datetime | None:
    """When the status says dreaming last ran."""
    run = status(data_root).wiki.last_dreaming
    return None if run is None else run.at


def test_dreaming_is_due_once_the_last_dreaming_run_is_seven_days_old_by_the_calendar(
    data_root: Path, vault: Path, tmp_path: Path, orphan: None
):
    write_note(vault, "2020-01-02", "## Errands\nPicked up the bikes.\n")
    script(tmp_path, dreaming=DISMISSING)

    # The wiki has never been dreamed, so the first night dreams, after the night's run.
    night(data_root, vault, FIRST_NIGHT)
    phases = [session["phase"] for session in all_sessions(tmp_path)]
    assert phases[-3:] == ["observation", "consolidation", "dreaming"]
    assert dreamed_at(data_root) == FIRST_NIGHT

    # Six days on it isn't due, however late that night starts.
    outcome = night(data_root, vault, FIRST_NIGHT + timedelta(days=6, hours=20))
    assert outcome.dreaming is None and not outcome.failed
    assert dreamed_at(data_root) == FIRST_NIGHT

    # A week on it is, though the night starts a little earlier than the last one did.
    a_week_on = FIRST_NIGHT + timedelta(days=7) - timedelta(minutes=20)
    outcome = night(data_root, vault, a_week_on)
    assert outcome.dreaming is not None
    assert dreamed_at(data_root) == a_week_on


def test_the_interval_is_configurable_and_zero_turns_the_step_off(
    data_root: Path, vault: Path, tmp_path: Path, orphan: None, monkeypatch: pytest.MonkeyPatch
):
    script(tmp_path, dreaming=DISMISSING)
    monkeypatch.setenv(INTERVAL, "0")

    outcome = night(data_root, vault, FIRST_NIGHT)

    assert outcome.dreaming is None and not outcome.failed
    assert sessions(tmp_path, "dreaming") == [] and dreamed_at(data_root) is None

    monkeypatch.setenv(INTERVAL, "2")
    night(data_root, vault, FIRST_NIGHT + timedelta(days=1))
    night(data_root, vault, FIRST_NIGHT + timedelta(days=2))
    assert dreamed_at(data_root) == FIRST_NIGHT + timedelta(days=1)
    night(data_root, vault, FIRST_NIGHT + timedelta(days=3))
    assert dreamed_at(data_root) == FIRST_NIGHT + timedelta(days=3)


def test_a_night_whose_librarian_run_failed_doesnt_dream(
    data_root: Path, vault: Path, tmp_path: Path, orphan: None
):
    write_note(vault, "2020-01-02", "## Errands\nPicked up the bikes.\n")
    script(tmp_path, observation=[{"fail": "API Error: overloaded"}], dreaming=DISMISSING)

    outcome = night(data_root, vault, FIRST_NIGHT)

    assert outcome.librarian_failure is not None and outcome.dreaming is None
    assert outcome.dreaming_failure is None
    assert sessions(tmp_path, "dreaming") == [] and dreamed_at(data_root) is None
    assert outcome.snapshot is not None

    # It was only that night: the next one, whose run succeeds, dreams.
    script(tmp_path, dreaming=DISMISSING)
    night(data_root, vault, FIRST_NIGHT + timedelta(days=1))
    assert dreamed_at(data_root) == FIRST_NIGHT + timedelta(days=1)


def test_a_night_whose_librarian_run_was_held_back_doesnt_dream(
    data_root: Path, vault: Path, tmp_path: Path, orphan: None
):
    write_note(vault, "2020-01-02", "## Errands\nPicked up the bikes.\n")
    script(tmp_path, dreaming=DISMISSING)
    catalog = data_root / "catalog" / "catalog.sqlite"
    catalog.unlink()
    catalog.mkdir()  # so the catalog can't open, and the night's cycle fails to ingest

    outcome = night(data_root, vault, FIRST_NIGHT)

    assert outcome.librarian_failure == HELD_BACK and outcome.dreaming is None
    assert sessions(tmp_path, "dreaming") == [] and dreamed_at(data_root) is None
    assert outcome.snapshot is not None


def test_a_failed_dreaming_run_is_recorded_and_the_backup_still_runs(
    data_root: Path, vault: Path, tmp_path: Path, orphan: None, capsys: pytest.CaptureFixture[str]
):
    script(tmp_path, dreaming=[{"fail": "API Error: overloaded while reading [[kitchen]]"}])
    committed = wiki_head(data_root)
    capsys.readouterr()

    assert main(["nightly"]) == 1

    wiki = status(data_root).wiki
    assert wiki.last_run is not None and wiki.last_run.succeeded
    assert wiki.last_dreaming is not None and not wiki.last_dreaming.succeeded
    reason = "the run failed in its dreaming session and was discarded"
    assert wiki.last_dreaming.reason == reason
    # The backup ran, over the wiki as the night's librarian run left it.
    assert backups(tmp_path)[-1]["wiki_head"] == wiki_head(data_root) == committed
    assert status(data_root).backup.last_success is not None
    output = capsys.readouterr()
    assert f"pa: nightly: dreaming: {reason}" in output.err
    assert "nightly: backup: took snapshot 5d3f0a9b" in output.out
    recorded = (data_root / "status/status.json").read_text()
    for value in ("kitchen", "Kitchen", "overloaded", "Swim"):
        assert value not in output.out + output.err + recorded, value


def test_a_failed_dreaming_run_is_tried_again_the_next_night(
    data_root: Path, vault: Path, tmp_path: Path, orphan: None
):
    script(tmp_path, dreaming=[{"fail": "API Error: overloaded"}])
    outcome = night(data_root, vault, FIRST_NIGHT)
    assert outcome.dreaming_failure is not None and outcome.snapshot is not None

    script(tmp_path, dreaming=DISMISSING)
    outcome = night(data_root, vault, FIRST_NIGHT + timedelta(days=1))

    assert outcome.dreaming is not None and outcome.dreaming.commit is not None
    assert len(sessions(tmp_path, "dreaming")) == 2
    run = status(data_root).wiki.last_dreaming
    assert run is not None and run.succeeded and run.at == FIRST_NIGHT + timedelta(days=1)


def test_a_night_with_nothing_to_judge_is_recorded_and_counts_as_that_weeks_review(
    data_root: Path, vault: Path, tmp_path: Path, orphan: None
):
    script(tmp_path, dreaming=DISMISSING)
    night(data_root, vault, FIRST_NIGHT)
    dreaming_commit = wiki_head(data_root)

    # A week on, the one candidate is held back: no session and no commit, but a review.
    a_week_on = FIRST_NIGHT + timedelta(days=7)
    outcome = night(data_root, vault, a_week_on)
    assert outcome.dreaming is not None and outcome.dreaming.commit is None
    run = status(data_root).wiki.last_dreaming
    assert run is not None
    assert (run.at, run.succeeded, run.candidates, run.held_back) == (a_week_on, True, 0, 1)
    assert wiki_head(data_root) == dreaming_commit

    # So the next night doesn't weigh the same candidates again, though the last dreaming
    # commit is 8 days old; the night a week after the review does.
    assert night(data_root, vault, a_week_on + timedelta(days=1)).dreaming is None
    assert dreamed_at(data_root) == a_week_on
    assert night(data_root, vault, a_week_on + timedelta(days=7)).dreaming is not None
    assert len(sessions(tmp_path, "dreaming")) == 1


def test_a_reverted_dreaming_run_is_due_again_the_next_night(
    data_root: Path, vault: Path, tmp_path: Path, orphan: str
):
    on_hold = kitchen_page(orphan).replace("remodel.", "remodel, on hold.")
    fixing = [
        {"write": "topics/kitchen.md", "text": on_hold},
        {"outcomes": [{"candidate": "c01", "outcome": "applied", "pages": ["topics/kitchen.md"]}]},
    ]
    script(tmp_path, dreaming=fixing)
    night(data_root, vault, FIRST_NIGHT)
    assert head_message(data_root).startswith("dreaming run: 1 candidates, 1 applied")
    subprocess.run(
        [
            "git",
            f"--git-dir={data_root / 'wiki.git'}",
            f"--work-tree={data_root / 'wiki'}",
            "-c",
            "user.name=Argus McNevans",
            "-c",
            "user.email=argus@example.com",
            "revert",
            "--no-edit",
            "HEAD",
        ],
        capture_output=True,
        check=True,
    )

    outcome = night(data_root, vault, FIRST_NIGHT + timedelta(days=1))

    # The run no longer stands, so the wiki's last review is none: its candidate is judged
    # again.
    assert outcome.dreaming is not None and outcome.dreaming.commit is not None
    assert len(sessions(tmp_path, "dreaming")) == 2


# The wiki view: the night publishes the wiki into the view's folder of the vault copy at the
# end of its capture cycle, after its librarian step, and after its dreaming step.


def name_view(vault: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Name a folder of the vault copy as the view's, and make it, as install-schedules.sh
    does."""
    folder = vault / "Wiki"
    folder.mkdir()
    monkeypatch.setenv("PA_VAULT_VIEW", "Wiki")
    return folder


def files_in(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): path.read_text()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def wiki_files_in(view: Path) -> dict[str, str]:
    """The files of the view's folder that a publish takes from the wiki: all but the action
    items page and the lookups page, which the host generates there (#197, #227)."""
    generated = ("action-items.md", "lookups.md")
    return {name: text for name, text in files_in(view).items() if name not in generated}


def as_published(files: dict[str, str]) -> dict[str, str]:
    """`files` of the wiki these nights build, as the view's folder holds them: their links, to
    the kitchen's page and to a slug with none, carry the folder's path (#196)."""
    links = {"kitchen": "[[Wiki/topics/kitchen|kitchen]]", "someone": "[[Wiki/someone|someone]]"}
    for slug, link in links.items():
        files = {name: text.replace(f"[[{slug}]]", link) for name, text in files.items()}
    return files


WATCHER = """\
import json, os, sys
from pathlib import Path
view, log, claude = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
held = sorted(path.relative_to(view).as_posix() for path in view.rglob("*") if path.is_file())
with open(log, "a") as file:
    file.write(json.dumps(held) + "\\n")
os.execv(claude, [claude, *sys.argv[4:]])
"""
"""Records the files the view's folder holds, then becomes the stand-in `claude`."""


def watch_the_view(
    view: Path, tmp_path: Path, stand_in_claude: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Have each session's start record the files the view's folder holds then, as a line of
    the log this returns."""
    log, watcher = tmp_path / "view.jsonl", tmp_path / "watcher.py"
    watcher.write_text(WATCHER)
    command = [sys.executable, str(watcher), str(view), str(log), str(stand_in_claude)]
    monkeypatch.setenv("PA_LIBRARIAN_COMMAND", shlex.join(command))
    return log


def test_the_nightly_job_publishes_the_view_after_its_librarian_step_and_after_dreaming(
    data_root: Path,
    vault: Path,
    tmp_path: Path,
    orphan: str,
    stand_in_claude: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    view = name_view(vault, monkeypatch)
    seen = watch_the_view(view, tmp_path, stand_in_claude, monkeypatch)
    write_note(vault, "2020-01-02", "## Errands\nPicked up the bikes.\n")
    on_hold = kitchen_page(orphan).replace("remodel.", "remodel, on hold.")
    fixing = [
        {"write": "topics/kitchen.md", "text": on_hold},
        {"outcomes": [{"candidate": "c01", "outcome": "applied", "pages": ["topics/kitchen.md"]}]},
    ]
    script(tmp_path, dreaming=fixing)

    outcome = night(data_root, vault, FIRST_NIGHT, view=view)

    assert not outcome.failed
    phases = [session["phase"] for session in all_sessions(tmp_path)][-3:]
    assert phases == ["observation", "consolidation", "dreaming"]
    at_observation, _, at_dreaming = [json.loads(line) for line in seen.read_text().splitlines()]
    # The night's cycle published the wiki as the night before left it.
    assert "days/2020-01-01.md" in at_observation and "topics/kitchen.md" in at_observation
    assert "days/2020-01-02.md" not in at_observation
    # By the time dreaming started, the view held what the night's librarian run wrote.
    assert "days/2020-01-02.md" in at_dreaming
    # And at the end, what dreaming changed.
    assert wiki_files_in(view) == as_published(files_in(data_root / "wiki"))
    assert files_in(view)["topics/kitchen.md"] == on_hold
    assert status(data_root).view.last_published == FIRST_NIGHT
    assert status(data_root).view.last_failure is None


def test_a_night_without_a_dreaming_run_publishes_after_its_librarian_step(
    data_root: Path, vault: Path, orphan: str, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv(INTERVAL, "0")
    view = name_view(vault, monkeypatch)
    write_note(vault, "2020-01-02", "## Errands\nPicked up the bikes.\n")

    outcome = night(data_root, vault, FIRST_NIGHT, view=view)

    assert not outcome.failed and outcome.dreaming is None
    assert "days/2020-01-02.md" in files_in(view)
    assert wiki_files_in(view) == as_published(files_in(data_root / "wiki"))


def test_a_night_whose_publish_fails_records_it_and_still_runs_every_other_step(
    data_root: Path,
    vault: Path,
    tmp_path: Path,
    orphan: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    name_view(vault, monkeypatch).rmdir()
    write_note(vault, "2020-01-02", "## Errands\nPicked up the bikes.\n")
    script(tmp_path, dreaming=DISMISSING)
    capsys.readouterr()

    assert main(["nightly"]) == 1

    recorded = status(data_root)
    assert recorded.view.last_failure is not None and recorded.view.last_published is None
    assert recorded.view.last_failure.reason == "the view's folder isn't in the vault copy"
    assert recorded.wiki.last_run is not None and recorded.wiki.last_run.succeeded
    assert recorded.wiki.last_dreaming is not None and recorded.wiki.last_dreaming.succeeded
    assert backups(tmp_path)[-1]["wiki_head"] == wiki_head(data_root)
    output = capsys.readouterr()
    reason = "publish failed: the view's folder isn't in the vault copy"
    for step in ("capture", "librarian", "dreaming"):
        assert f"pa: nightly: {step}: view: {reason}" in output.err
    assert "nightly: backup: took snapshot 5d3f0a9b" in output.out


def test_the_nights_cycle_collects_a_check_off_and_its_librarian_run_is_offered_it(
    data_root: Path, vault: Path, tmp_path: Path, orphan: str, monkeypatch: pytest.MonkeyPatch
):
    # The kitchen's page holds a task of the owner's own, which the page lists as an item.
    monkeypatch.setenv(INTERVAL, "0")
    task = f"- [ ] me → me: order the tile · promised 2020-01-01 [ep:{orphan}]"
    kitchen = kitchen_page(orphan).replace("## Open loops\n", f"## Open loops\n{task}\n")
    repository = GitWikiRepository.open(data_root / "wiki", data_root / "wiki.git")
    (data_root / "wiki" / "topics" / "kitchen.md").write_text(kitchen)
    repository.commit(repository.commits()[0].message)
    view = name_view(vault, monkeypatch)
    assert main(["capture"]) == 0
    # On a device, the owner indents a note under the item and leaves its box.
    page = view / "action-items.md"
    [item] = [line for line in page.read_text().splitlines() if "Order the tile" in line]
    page.write_text(page.read_text().replace(item, f"{item}\n\t- pushed to the spring"))

    assert main(["nightly"]) == 0

    offered = [episode["kind"] for episode in sessions(tmp_path)[-1]["episodes"]]
    assert offered == ["check_off"]
    recorded = status(data_root)
    assert recorded.sources[Source.ACTION_ITEMS].watermark is not None
    # The run took it, and the publish after the run kept the note on the page.
    assert recorded.check_offs.waiting == 0
    assert f"{item}\n    - pushed to the spring\n" in page.read_text()


# The research step (#222): after the librarian run and dreaming, and before the backup, over
# the wiki as committed, whenever the cap is above 0. Its worker's sessions are the stand-in's,
# scripted by question (conftest.py); every question, answer and source here is fictional.

ASKED = (datetime.now(CHICAGO).date() - timedelta(days=10)).isoformat()
HOURS = "What are the opening hours of Lakeside Tile Supply in Duluth?"
DELIVERY = "Does Lakeside Tile Supply in Duluth deliver to homes?"
RETURNS = "What is the return policy of Lakeside Tile Supply in Duluth?"
OPENS = "Lakeside Tile Supply opens at 8 a.m. on weekdays."
FACT = "- Lakeside Tile Supply opens at 8 a.m. on weekdays · retrieved"
"""How the hours' fact line starts on the kitchen's page."""
SHOP = {"title": "Lakeside Tile Supply | Hours", "url": "https://tile.example.com/hours"}


def asking_page(episode: str, *questions: str) -> str:
    """The kitchen's page, asking the web `questions` in its External facts section."""
    lines = "".join(f"- [needs lookup: {q}] · asked {ASKED} [ep:{episode}]\n" for q in questions)
    return kitchen_page(episode) + "\n## External facts\n" + lines


@pytest.fixture
def asking(data_root: Path, orphan: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """The `orphan` fixture's wiki, whose kitchen page has since been committed asking three
    questions, with dreaming off. Returns the id of the episode the page cites."""
    monkeypatch.setenv(INTERVAL, "0")
    repository = GitWikiRepository.open(data_root / "wiki", data_root / "wiki.git")
    page = asking_page(orphan, HOURS, DELIVERY, RETURNS)
    (data_root / "wiki" / "topics" / "kitchen.md").write_text(page)
    repository.commit(repository.commits()[0].message)
    return orphan


def answering(tmp_path: Path) -> dict:
    """The worker's sessions: the hours are found, the delivery has no answer, and the
    returns' session fails."""
    found = {"found": True, "answer": OPENS, "sources": [SHOP]}
    return {
        HOURS: {
            "searches": [{"query": "Lakeside Tile Supply hours", "links": [SHOP]}],
            "answer": found,
        },
        RETURNS: {"fail": "Something went wrong"},
    }


def script_research(tmp_path: Path, research: dict, **phases: list[dict]) -> None:
    (tmp_path / "script.json").write_text(json.dumps({"research": research, **phases}))


def research_log(data_root: Path) -> list[dict]:
    log = data_root / "research-log"
    files = sorted(log.glob("W*.json")) if log.is_dir() else []
    return [json.loads(path.read_text()) for path in files]


def kitchen(data_root: Path) -> str:
    return subprocess.run(
        ["git", f"--git-dir={data_root / 'wiki.git'}", "show", "HEAD:topics/kitchen.md"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


CONTENT = (HOURS, DELIVERY, RETURNS, OPENS, "Lakeside", "tile.example.com", "Something went")
"""What no status, and nothing `pa status` or the night prints, may hold."""


def test_the_research_step_runs_after_dreaming_and_the_backup_holds_its_log_and_commit(
    data_root: Path, vault: Path, tmp_path: Path, asking: str, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv(INTERVAL)
    script_research(tmp_path, answering(tmp_path), dreaming=DISMISSING)

    outcome = night(data_root, vault, FIRST_NIGHT)

    assert outcome.research is not None and outcome.research_failure is None
    phases = [session["phase"] for session in all_sessions(tmp_path)]
    assert phases[-4:] == ["dreaming", "research", "research", "research"]
    assert head_message(data_root).startswith("research step:")
    # The backup came after: it holds the night's recording, and its log of three lookups.
    [backup] = backups(tmp_path)[-1:]
    assert backup["wiki_head"] == wiki_head(data_root)
    assert "research-log" in backup["args"]
    assert backup["research_log"] == ["W1.json", "W2.json", "W3.json", "last-id"]
    recorded = status(data_root)
    assert recorded.research.last_run is not None
    assert recorded.wiki.last_dreaming is not None and recorded.backup.last_success is not None
    assert recorded.wiki.last_dreaming.at <= recorded.research.last_run.at
    assert recorded.research.last_run.at <= recorded.backup.last_success


def test_after_a_night_that_sent_three_questions_the_status_counts_how_each_went(
    data_root: Path,
    vault: Path,
    tmp_path: Path,
    asking: str,
    capsys: pytest.CaptureFixture[str],
):
    script_research(tmp_path, answering(tmp_path))
    capsys.readouterr()

    # A lookup that failed is the night's count, tried again the next night: no step failed.
    assert main(["nightly"]) == 0

    recorded = status(data_root)
    run = recorded.research.last_run
    assert run is not None and run.succeeded and run.reason is None
    assert (run.questions_per_night, run.sent, run.sessions) == (5, 3, 3)
    assert (run.answered, run.no_answer, run.failed) == (1, 1, 1)
    assert (run.waiting, run.refused, run.from_log, run.facts) == (0, 0, 0, 1)
    # The answered and the no-answer sessions each reported a search at list price; the failed
    # one reported nothing.
    assert run.cost_usd == pytest.approx(0.0252)
    # The returns are still asked; the hours are a fact, and the delivery is marked.
    assert recorded.wiki.questions_waiting == 1
    assert recorded.research.last_failure is None
    output = capsys.readouterr()
    assert "nightly: research: sent 3 questions (1 answered, 1 no answer, 1 failed)" in output.out

    assert main(["status"]) == 0

    shown = capsys.readouterr().out
    [line] = [line for line in shown.splitlines() if line.startswith("research:")]
    assert "succeeded, sent 3 questions (1 answered, 1 no answer, 1 failed) in 3 sessions" in line
    assert "0 waiting past the cap" in line and "1 fact lines recorded" in line
    assert "cost $0.0252" in line
    assert "lookups: up to 5 questions a night; 1 questions waiting" in shown
    printed = output.out + output.err + shown + (data_root / "status/status.json").read_text()
    for value in CONTENT:
        assert value not in printed, value


def test_with_the_cap_at_zero_the_night_sends_nothing_and_the_status_says_lookups_are_off(
    data_root: Path,
    vault: Path,
    tmp_path: Path,
    asking: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.setenv("PA_RESEARCH_QUESTIONS_PER_NIGHT", "0")
    script_research(tmp_path, answering(tmp_path))
    committed = wiki_head(data_root)

    assert main(["nightly"]) == 0

    assert sessions(tmp_path, "research") == [] and research_log(data_root) == []
    assert wiki_head(data_root) == committed
    recorded = status(data_root)
    run = recorded.research.last_run
    assert run is not None and run.succeeded and run.questions_per_night == 0
    assert recorded.wiki.questions_waiting == 3
    capsys.readouterr()

    assert main(["status"]) == 0

    shown = capsys.readouterr().out
    assert "lookups: off (PA_RESEARCH_QUESTIONS_PER_NIGHT is 0); 3 questions waiting" in shown
    for value in CONTENT:
        assert value not in shown, value


def test_a_night_whose_librarian_run_failed_still_runs_the_research_step_over_the_wiki(
    data_root: Path, vault: Path, tmp_path: Path, asking: str
):
    write_note(vault, "2020-01-02", "## Errands\nPicked up the bikes.\n")
    script_research(tmp_path, answering(tmp_path), observation=[{"fail": "API Error: overloaded"}])

    outcome = night(data_root, vault, FIRST_NIGHT)

    assert outcome.librarian_failure is not None
    assert outcome.research is not None and outcome.research_failure is None
    assert {session["question"] for session in sessions(tmp_path, "research")} == {
        HOURS,
        DELIVERY,
        RETURNS,
    }
    assert FACT in kitchen(data_root)
    assert outcome.snapshot is not None


def test_a_night_whose_librarian_run_was_held_back_still_runs_the_research_step(
    data_root: Path, vault: Path, tmp_path: Path, asking: str
):
    script_research(tmp_path, answering(tmp_path))
    catalog = data_root / "catalog" / "catalog.sqlite"
    catalog.unlink()
    catalog.mkdir()  # so the catalog can't open, and the night's cycle fails to ingest

    outcome = night(data_root, vault, FIRST_NIGHT)

    assert outcome.librarian_failure == HELD_BACK
    assert outcome.research is not None and len(outcome.research.lookups) == 3
    assert outcome.snapshot is not None


FAILING_SANDBOX = """\
import sys
sys.exit(1 if sys.argv[1] == "start" else 0)
"""
"""A research worker's sandbox whose VM never starts: a search outage, as the night sees it."""


def test_a_research_step_that_fails_is_recorded_with_a_reason_and_the_backup_still_runs(
    data_root: Path,
    vault: Path,
    tmp_path: Path,
    asking: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    sandbox = tmp_path / "research-sandbox"
    sandbox.write_text(f"#!{sys.executable}\n{FAILING_SANDBOX}")
    sandbox.chmod(sandbox.stat().st_mode | stat.S_IXUSR)
    monkeypatch.delenv("PA_RESEARCH_COMMAND")
    monkeypatch.setenv("PA_RESEARCH_SANDBOX", str(sandbox))
    script_research(tmp_path, answering(tmp_path))
    committed = wiki_head(data_root)
    capsys.readouterr()

    assert main(["nightly"]) == 1

    reason = "the research worker's sandbox could not be set up or taken down"
    recorded = status(data_root)
    run = recorded.research.last_run
    assert run is not None and not run.succeeded and run.reason == reason
    assert (run.sent, run.answered, run.sessions) == (None, None, 0)
    failure = recorded.research.last_failure
    assert failure is not None and failure.reason == reason and failure.at == run.at
    # Nothing left, and the log says so; the wiki is as committed, and the backup ran.
    assert research_log(data_root) == [] and sessions(tmp_path, "research") == []
    assert backups(tmp_path)[-1]["wiki_head"] == wiki_head(data_root) == committed
    assert recorded.backup.last_success is not None
    assert recorded.wiki.questions_waiting == 3
    output = capsys.readouterr()
    assert f"pa: nightly: research: {reason}" in output.err
    assert "nightly: backup: took snapshot 5d3f0a9b" in output.out

    assert main(["status"]) == 0

    shown = capsys.readouterr().out
    assert f"research: last run {_moment_of(run.at)} failed ({reason})" in shown
    printed = output.out + output.err + shown + (data_root / "status/status.json").read_text()
    for value in CONTENT:
        assert value not in printed, value


REFUSING_HOOK = """\
#!/bin/sh
# Refuses the research step's commit, naming a page as git's own errors do.
if grep -q '^research step' "$1"; then
  echo "error: topics/rowan-street-lawsuit.md is held by another process" >&2
  exit 1
fi
"""
"""A `commit-msg` hook that fails the recording's commit alone, saying a page's path."""


def test_a_research_step_whose_commit_fails_names_the_error_and_not_what_git_said(
    data_root: Path,
    vault: Path,
    tmp_path: Path,
    asking: str,
    capsys: pytest.CaptureFixture[str],
):
    hook = data_root / "wiki.git" / "hooks" / "commit-msg"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(REFUSING_HOOK)
    hook.chmod(0o755)
    script_research(tmp_path, answering(tmp_path))
    capsys.readouterr()

    assert main(["nightly"]) == 1

    run = status(data_root).research.last_run
    assert run is not None and not run.succeeded
    assert run.reason == "unexpected WikiRepositoryError"
    night_output = capsys.readouterr()

    assert main(["status"]) == 0

    shown = capsys.readouterr().out
    assert "research: last run" in shown and "unexpected WikiRepositoryError" in shown
    printed = (
        night_output.out + night_output.err + shown + (data_root / "status/status.json").read_text()
    )
    for value in (*CONTENT, "rowan-street", "held by another process"):
        assert value not in printed, value


def _moment_of(at: datetime) -> str:
    """`at` as `pa status` shows a time: in the owner's time zone, to the minute, with the
    zone's abbreviation (`2026-12-21 03:10 CST`)."""
    return at.astimezone(CHICAGO).strftime("%Y-%m-%d %H:%M %Z")


def test_a_research_step_without_its_configuration_is_recorded_and_the_backup_still_runs(
    data_root: Path, vault: Path, tmp_path: Path, asking: str, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("PA_RESEARCH_TIMEOUT_SECONDS", "soon")

    outcome = night(data_root, vault, FIRST_NIGHT)

    assert outcome.research is None and outcome.research_failure is not None
    assert "PA_RESEARCH_TIMEOUT_SECONDS" in outcome.research_failure
    run = status(data_root).research.last_run
    assert run is not None and not run.succeeded and run.reason == outcome.research_failure
    assert run.questions_per_night is None
    assert outcome.snapshot is not None


def test_the_view_is_published_after_the_research_step_with_the_new_fact_line(
    data_root: Path, vault: Path, tmp_path: Path, asking: str, monkeypatch: pytest.MonkeyPatch
):
    view = name_view(vault, monkeypatch)
    script_research(tmp_path, answering(tmp_path))

    outcome = night(data_root, vault, FIRST_NIGHT, view=view)

    assert outcome.view_after_research is not None
    assert outcome.view_after_research.failure is None
    published = files_in(view)["topics/kitchen.md"]
    assert FACT in published
    assert published == kitchen(data_root)
    assert status(data_root).view.last_published == FIRST_NIGHT


def test_pa_research_run_records_the_step_and_publishes_the_view(
    data_root: Path,
    vault: Path,
    tmp_path: Path,
    asking: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    view = name_view(vault, monkeypatch)
    script_research(tmp_path, answering(tmp_path))
    capsys.readouterr()

    assert main(["research", "run"]) == 0

    assert FACT in files_in(view)["topics/kitchen.md"]
    recorded = status(data_root)
    run = recorded.research.last_run
    assert run is not None and (run.answered, run.no_answer, run.failed) == (1, 1, 1)
    assert recorded.view.last_published is not None
    out = capsys.readouterr().out
    assert "research run: view: wrote" in out
    for value in CONTENT:
        assert value not in out, value


def test_pa_research_run_that_fails_still_publishes_the_view(
    data_root: Path,
    vault: Path,
    tmp_path: Path,
    asking: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    """As the nightly job publishes after its research step however it went."""
    view = name_view(vault, monkeypatch)
    sandbox = tmp_path / "research-sandbox"
    sandbox.write_text(f"#!{sys.executable}\n{FAILING_SANDBOX}")
    sandbox.chmod(sandbox.stat().st_mode | stat.S_IXUSR)
    monkeypatch.delenv("PA_RESEARCH_COMMAND")
    monkeypatch.setenv("PA_RESEARCH_SANDBOX", str(sandbox))
    capsys.readouterr()

    assert main(["research", "run"]) == 1

    assert files_in(view)["topics/kitchen.md"] == kitchen(data_root)
    recorded = status(data_root)
    assert recorded.research.last_failure is not None
    assert recorded.view.last_published is not None
    output = capsys.readouterr()
    assert "research run: view: wrote" in output.out
    assert "pa: The research worker's sandbox failed to start" in output.err


def test_pa_status_reads_a_status_written_before_the_research_step(
    data_root: Path, capsys: pytest.CaptureFixture[str]
):
    path = data_root / "status" / "status.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "updated_at": "2026-10-20T09:00:00Z",
                "wiki": {"current_through": "2026-10-20T08:00:00Z", "open_proposals": 2},
                "backup": {"last_success": "2026-10-20T09:00:00Z"},
                "nightly": {"running_since": None},
            }
        )
    )

    assert main(["status"]) == 0

    shown = capsys.readouterr().out
    assert "research: last run never; last failure none" in shown
    assert "lookups: not counted yet" in shown


def test_the_glossary_says_the_nightly_job_runs_the_research_step_before_the_backup():
    glossary = (Path(__file__).parents[3] / "GLOSSARY.md").read_text()
    entries = dict(re.findall(r"^\*\*(.+?)\*\*:\n(.+)$", glossary, re.M))

    nightly = entries["Nightly job"]
    assert "dreaming on the nights it is due, the research step, and the backup" in nightly
    assert "whatever the librarian run did" in nightly
    assert "a cap of 0 lookups are off" in nightly
    assert "after dreaming, and after the research step" in nightly
