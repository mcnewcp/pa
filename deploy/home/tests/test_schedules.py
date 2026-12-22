"""The schedules on the devbox (#98): the capture cycle every 15 minutes and the nightly job
overnight, as system units and timers run as the devbox user, both catching up after the devbox
was off, and confined to what they write. These run here with HOME in a temporary directory and
stand-ins for `pa`, sudo and systemctl; nothing is installed on the host. `systemd-analyze`
checks the units and computes the timers' schedules where it's installed."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from pa_home.config import (
    ConfigError,
    load_capture_config,
    load_librarian_config,
    load_research_config,
)

DEPLOY = Path(__file__).resolve().parents[1]
LIB = DEPLOY / "lib.sh"
UNITS = ("pa-capture.service", "pa-capture.timer", "pa-nightly.service", "pa-nightly.timer")
BACKUP_MOUNT_UNIT = r"mnt-pa\x2dbackup.mount"

requires_systemd_analyze = pytest.mark.skipif(
    shutil.which("systemd-analyze") is None, reason="needs systemd-analyze"
)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    return home


def lib(script: str, home: Path, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        ["bash", "-c", f'set -euo pipefail; source "{LIB}"; {script}'],
        capture_output=True,
        text=True,
        env={"HOME": str(home), "USER": "owner", "PATH": "/usr/bin:/bin", **(env or {})},
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def value(name: str, home: Path) -> str:
    return lib(f'printf %s "${name}"', home)


def rendered(name: str, home: Path) -> str:
    return lib(f"render_schedule_unit {name}", home)


def settings(name: str, home: Path) -> dict[str, list[str]]:
    """The rendered unit's settings: each key's values, in order, whatever its section; a
    space-separated list setting given several times is one list."""
    found: dict[str, list[str]] = {}
    for line in rendered(name, home).splitlines():
        if "=" in line and not line.startswith("#"):
            key, setting = line.split("=", 1)
            found.setdefault(key, []).extend(setting.split())
    return found


def writable(name: str, home: Path) -> set[str]:
    """What the service may write, as paths ("-" only lets a missing one be), read as systemd
    reads the setting: words apart at spaces, a quoted word whole, and %% a percent sign."""
    granted: set[str] = set()
    for line in rendered(name, home).splitlines():
        if line.startswith("ReadWritePaths="):
            for word in shlex.split(line.removeprefix("ReadWritePaths=")):
                granted.add(word.removeprefix("-").replace("%%", "%"))
    return granted


def name_a_view(home: Path, view: str, daily_notes: str = "Daily") -> None:
    """vault.env as the wizard writes it, naming the view's folder `view` beside the daily notes."""
    vault_env = Path(value("PA_VAULT_ENV", home))
    vault_env.parent.mkdir(parents=True, exist_ok=True)
    vault_env.write_text(
        f'PA_VAULT_DIR="{value("PA_VAULT", home)}"\n'
        f'PA_VAULT_DAILY_NOTES="{daily_notes}"\n'
        f'PA_VAULT_VIEW="{view}"\n'
    )


def in_the_vault_copy(paths: set[str], home: Path) -> set[str]:
    """Those of `paths` that are the vault copy, in it, or hold it. The test's home is under /tmp,
    which the nightly job writes; the devbox user's isn't."""
    vault = value("PA_VAULT", home)
    return {path for path in paths - {"/tmp"} if os.path.commonpath([path, vault]) in (path, vault)}


# The schedules


def next_elapses(calendar: str, count: int) -> list[datetime]:
    result = subprocess.run(
        ["systemd-analyze", "calendar", f"--iterations={count}", calendar],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "TZ": "UTC", "LC_ALL": "C"},
    )
    return [
        datetime.strptime(" ".join(line.split(":", 1)[1].split()[1:3]), "%Y-%m-%d %H:%M:%S")
        for line in result.stdout.splitlines()
        if "Next elapse:" in line or line.strip().startswith("Iteration #")
    ]


@requires_systemd_analyze
def test_the_capture_cycle_starts_every_15_minutes_on_the_quarter_hour(home: Path):
    [calendar] = settings("pa-capture.timer", home)["OnCalendar"]

    elapses = next_elapses(calendar, 9)

    assert len(elapses) == 9
    assert {b - a for a, b in pairwise(elapses)} == {timedelta(minutes=15)}
    assert {moment.minute for moment in elapses} <= {0, 15, 30, 45}


@requires_systemd_analyze
def test_the_nightly_job_starts_once_a_day_overnight(home: Path):
    [day, time] = settings("pa-nightly.timer", home)["OnCalendar"]

    elapses = next_elapses(f"{day} {time}", 4)

    assert len(elapses) == 4
    assert {b - a for a, b in pairwise(elapses)} == {timedelta(days=1)}
    assert all(1 <= moment.hour < 5 for moment in elapses)


@pytest.mark.parametrize(
    ("timer", "service"),
    [("pa-capture.timer", "pa-capture.service"), ("pa-nightly.timer", "pa-nightly.service")],
)
def test_each_timer_catches_up_after_the_devbox_was_off_and_never_piles_up(
    home: Path, timer: str, service: str
):
    """Persistent: a start missed while the devbox was off happens at boot. A oneshot service is
    still starting until its job exits, so the timer starts no second one meanwhile."""
    timer_settings = settings(timer, home)

    assert timer_settings["Persistent"] == ["true"]
    assert timer_settings["Unit"] == [service]
    assert timer_settings["WantedBy"] == ["timers.target"]
    assert settings(service, home)["Type"] == ["oneshot"]


def test_the_nightly_job_waits_for_a_capture_cycle_under_way_rather_than_skip_the_night(
    home: Path,
):
    """At boot both timers catch up at once: the cycle runs first, then the night's job."""
    assert "pa-capture.service" in settings("pa-nightly.service", home)["After"]
    assert "pa-nightly.service" not in settings("pa-capture.service", home).get("After", [])


def test_the_nightly_job_wants_the_backup_drive_but_runs_without_it(home: Path):
    """Without the drive the job still runs, and the backup records the missing repository."""
    nightly = settings("pa-nightly.service", home)

    assert BACKUP_MOUNT_UNIT in nightly["Wants"]
    assert BACKUP_MOUNT_UNIT in nightly["After"]
    assert "Requires" not in nightly and "RequiresMountsFor" not in nightly
    assert "network-online.target" in nightly["After"]
    assert "incus.service" in nightly["After"]


def test_the_jobs_run_as_the_devbox_user_from_this_checkout(home: Path):
    capture, nightly = settings("pa-capture.service", home), settings("pa-nightly.service", home)

    assert capture["User"] == nightly["User"] == ["owner"]
    assert capture["ExecStart"] == [str(DEPLOY / "capture.sh")]
    assert nightly["ExecStart"] == [str(DEPLOY / "nightly.sh")]


# Confinement


def test_the_capture_service_writes_only_the_store_s_capture_paths(home: Path):
    data = value("PA_DATA_ROOT", home)
    capture = settings("pa-capture.service", home)

    assert writable("pa-capture.service", home) == {
        f"{data}/{path}" for path in ("inbox", "l0", "catalog", "state", "status", "pa.lock")
    }
    assert capture["ProtectSystem"] == ["strict"]
    assert capture["ProtectHome"] == ["read-only"]
    assert capture["PrivateTmp"] == ["yes"]
    assert capture["NoNewPrivileges"] == ["yes"]
    assert capture["CapabilityBoundingSet"] == []


@pytest.mark.parametrize("service", ["pa-capture.service", "pa-nightly.service"])
def test_neither_job_can_write_the_credentials_the_vault_copy_or_the_code(home: Path, service: str):
    """Under a read-only home, they read what they're not given to write."""
    read_only = [
        value(name, home)
        for name in (
            "PA_GMAIL_TOKEN",
            "PA_ICLOUD_PASSWORD_FILE",
            "PA_ICLOUD_ENV",
            "PA_BACKUP_PASSWORD_FILE",
            "PA_LIBRARIAN_TOKEN",
            "PA_VAULT",
            "PA_VAULT_ENV",
            "PA_OWNER_ENV",
        )
    ] + [str(DEPLOY.parents[1])]

    # The test's home is under /tmp, which the nightly job writes; the devbox user's isn't.
    for path in writable(service, home) - {"/tmp"}:
        for kept in read_only:
            assert os.path.commonpath([path, kept]) not in (path, kept), (path, kept)
    assert settings(service, home)["ProtectHome"] == ["read-only"]


# The fence (#193): of the vault copy, the jobs write the view's folder and nothing else.

SERVICES = ("pa-capture.service", "pa-nightly.service")


@pytest.mark.parametrize("service", SERVICES)
def test_with_a_view_named_the_jobs_write_its_folder_and_nothing_else_in_the_vault_copy(
    home: Path, service: str
):
    without = writable(service, home)
    name_a_view(home, "Wiki")

    granted = writable(service, home)

    assert granted == without | {f"{value('PA_VAULT', home)}/Wiki"}
    assert in_the_vault_copy(granted, home) == {f"{value('PA_VAULT', home)}/Wiki"}


@pytest.mark.parametrize("service", SERVICES)
def test_with_no_view_named_the_jobs_write_nothing_in_the_vault_copy(home: Path, service: str):
    """As before the fence, and as after the way back: vault.env names the daily notes alone."""
    before = rendered(service, home)
    vault_env = Path(value("PA_VAULT_ENV", home))
    vault_env.parent.mkdir(parents=True)
    vault = value("PA_VAULT", home)
    vault_env.write_text(f'PA_VAULT_DIR="{vault}"\nPA_VAULT_DAILY_NOTES="Daily"\n')

    assert in_the_vault_copy(writable(service, home), home) == set()
    assert rendered(service, home) == before
    assert "@VAULT_VIEW@" not in before


@pytest.mark.parametrize("view", ["Wiki view", "PA/The wiki, 100% mine", "Wiki's & co"])
@pytest.mark.parametrize("service", SERVICES)
def test_a_views_folder_with_a_space_in_its_name_is_granted_exactly(
    home: Path, service: str, view: str
):
    """One path to systemd, whatever its name holds: never the folders its words would name."""
    name_a_view(home, view)

    assert in_the_vault_copy(writable(service, home), home) == {f"{value('PA_VAULT', home)}/{view}"}


def refusal(name: str, home: Path) -> str:
    """Why rendering the unit `name` was refused; it printed no unit."""
    result = subprocess.run(
        ["bash", "-c", f'set -euo pipefail; source "{LIB}"; render_schedule_unit {name}'],
        capture_output=True,
        text=True,
        env={"HOME": str(home), "USER": "owner", "PATH": "/usr/bin:/bin"},
        check=False,
    )
    assert result.returncode == 1, result.stdout
    assert result.stdout == ""
    return result.stderr


@pytest.mark.parametrize(
    ("view", "why"),
    [
        ("", "is empty"),
        ("/srv/wiki", "is an absolute path"),
        ("/", "is an absolute path"),
        ("..", "climbs out of the vault"),
        ("../pa-home/wiki", "climbs out of the vault"),
        ("Wiki/../../pa-home", "climbs out of the vault"),
        ("Wiki/..", "climbs out of the vault"),
    ],
)
@pytest.mark.parametrize("service", SERVICES)
def test_a_views_folder_that_is_empty_absolute_or_climbs_out_of_the_vault_is_refused(
    home: Path, service: str, view: str, why: str
):
    name_a_view(home, view)

    assert f"PA_VAULT_VIEW in {value('PA_VAULT_ENV', home)} {why}" in refusal(service, home)


@pytest.mark.parametrize(
    ("view", "why"),
    [
        (".", "isn't a folder's plain path"),
        ("./Wiki", "isn't a folder's plain path"),
        ("Wiki/", "isn't a folder's plain path"),
        ("Wiki//Pages", "isn't a folder's plain path"),
        (".obsidian", "is hidden, or in a hidden folder"),
        (".obsidian/plugins", "is hidden, or in a hidden folder"),
        ("Wiki/.trash", "is hidden, or in a hidden folder"),
    ],
)
def test_a_views_folder_that_is_the_vault_itself_or_obsidians_own_is_refused(
    home: Path, view: str, why: str
):
    """A path that comes to the vault itself would grant all of it, and a hidden folder is
    where Obsidian keeps its settings and its plugins' code."""
    name_a_view(home, view)

    assert f"PA_VAULT_VIEW in {value('PA_VAULT_ENV', home)} {why}" in refusal(
        "pa-capture.service", home
    )


@pytest.mark.parametrize(
    ("view", "daily_notes"),
    [("Daily", "Daily"), ("Journal", "Journal/Daily"), ("Journal/Daily/Wiki", "Journal/Daily")],
)
def test_a_views_folder_that_overlaps_the_daily_notes_is_refused(
    home: Path, view: str, daily_notes: str
):
    """The fence would let the jobs write the owner's daily notes, or the notes' folder would
    hold the wiki's day logs (#183, story 15)."""
    name_a_view(home, view, daily_notes)

    assert "is the daily-notes folder, holds it, or is in it" in refusal("pa-capture.service", home)


def test_a_views_folder_beside_the_daily_notes_with_a_longer_name_is_granted(home: Path):
    name_a_view(home, "Daily wiki", daily_notes="Daily")

    assert in_the_vault_copy(writable("pa-capture.service", home), home) == {
        f"{value('PA_VAULT', home)}/Daily wiki"
    }


@pytest.mark.parametrize("view", ['Wiki\\"quoted\\"', "Wiki\\\\Pages", "Wiki\tPages"])
def test_a_views_folder_systemd_couldnt_be_given_exactly_is_refused(home: Path, view: str):
    """A quote or a backslash would end or bend the quoted path, and vault.env can't hold them
    as the wizard writes it either."""
    name_a_view(home, view)

    assert "holds a quote, a backslash or a control character" in refusal(
        "pa-capture.service", home
    )


@pytest.mark.parametrize("view", ["Wiki #1", "Wiki^", "PA|Wiki", "Notes/[Wiki]"])
def test_a_views_folder_a_link_couldnt_name_is_refused(home: Path, view: str):
    """Every published link names its file by the folder's path (#196), and Obsidian reads
    each of these characters in a link. `pa` refuses the same names."""
    name_a_view(home, view)

    assert "holds a character a link can't (# ^ | [ ])" in refusal("pa-capture.service", home)


@pytest.mark.parametrize("unit", UNITS)
def test_a_refused_views_folder_is_never_printed(home: Path, unit: str):
    """The folder's name is the owner's, and what a script says of it can reach an issue."""
    name_a_view(home, "../Stand-in view")

    assert "Stand-in" not in refusal(unit, home)


@requires_systemd_analyze
def test_systemd_reads_a_views_folder_with_a_space_in_its_name_as_one_path(
    tmp_path: Path, home: Path
):
    """systemd warns of a path that isn't absolute, which is what it would make of the second
    word of a name it had split."""
    name_a_view(home, "Wiki view/100% mine")
    units = tmp_path / "units"
    units.mkdir()
    for name in UNITS:
        text = rendered(name, home).replace("User=owner", f"User={os.getuid()}")
        (units / name).write_text(text)

    result = subprocess.run(
        ["systemd-analyze", "verify", *(str(units / name) for name in UNITS)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    for name in UNITS:
        assert name not in result.stderr


def test_the_nightly_job_writes_the_wiki_the_research_log_and_the_backup_too(home: Path):
    """The research step writes the research log (#222), and a failed run keeps its whole
    error under run-errors/, which the job wrote before and the unit didn't grant."""
    data = value("PA_DATA_ROOT", home)

    assert value("PA_RESEARCH_LOG", home) == f"{data}/research-log"
    assert writable("pa-nightly.service", home) == writable("pa-capture.service", home) | {
        f"{data}/wiki",
        f"{data}/wiki.git",
        f"{data}/research-log",
        f"{data}/run-errors",
        value("PA_BACKUP_REPOSITORY", home),
        value("PA_RESTIC_CACHE", home),
        "/tmp",
    }


def test_the_nightly_job_shares_the_hosts_tmp_for_the_librarians_vm(home: Path):
    """The run renders the librarian project in /tmp, and Incus, outside the unit, shares that
    path into the VM: a private /tmp would share nothing."""
    assert settings("pa-nightly.service", home).get("PrivateTmp", ["no"]) == ["no"]


@requires_systemd_analyze
def test_systemd_accepts_the_units(tmp_path: Path, home: Path):
    units = tmp_path / "units"
    units.mkdir()
    for name in UNITS:
        text = rendered(name, home).replace("User=owner", f"User={os.getuid()}")
        (units / name).write_text(text)

    result = subprocess.run(
        ["systemd-analyze", "verify", *(str(units / name) for name in UNITS)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    for name in UNITS:
        assert name not in result.stderr  # no warnings about them either


# The jobs' scripts

# Records its arguments and the environment it was given, as `pa` would see it.
STAND_IN_PA = """\
import json, os, sys
with open(os.environ["PA_LOG"], "a") as log:
    log.write(json.dumps({"argv": sys.argv[1:], "env": dict(os.environ)}) + "\\n")
"""

# Never the devbox's own Incus: it records its arguments, then tells the VM's clock as VM_CLOCK
# holds it, or says what INCUS_SAYS holds, or fails as an unreachable VM does.
STAND_IN_INCUS = """\
import json, os, sys
argv = sys.argv[1:]
with open(os.environ["INCUS_LOG"], "a") as log:
    log.write(json.dumps(argv) + "\\n")
says = os.environ.get("VM_CLOCK" if argv[-2:] == ["date", "+%s%N"] else "INCUS_SAYS")
if not says:
    sys.exit(1)
print(says)
"""

# The devbox's clock, in nanoseconds: each reading the next of DEVBOX_CLOCKS. The real `date` for
# the rest.
STAND_IN_DATE = """\
import os, sys
clocks = os.environ.get("DEVBOX_CLOCKS", "").split()
if sys.argv[1:] != ["+%s%N"] or not clocks:
    os.execv("/usr/bin/date", ["date", *sys.argv[1:]])
read = os.environ["INCUS_LOG"] + ".clock"
count = int(open(read).read()) if os.path.exists(read) else 0
open(read, "w").write(str(count + 1))
print(clocks[count])
"""


def executable(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


@pytest.fixture
def instance(home: Path, tmp_path: Path) -> dict[str, str]:
    """An instance set up as the wizard leaves it, with a stand-in `pa`."""
    owner_env = Path(value("PA_OWNER_ENV", home))
    owner_env.parent.mkdir(parents=True)
    owner_env.write_text("PA_OWNER_NAME='Argus McNevans'\nPA_TIME_ZONE=America/Chicago\n")
    vault_env = Path(value("PA_VAULT_ENV", home))
    vault_env.parent.mkdir(parents=True, exist_ok=True)
    vault_env.write_text('PA_VAULT_DIR="/vault"\nPA_VAULT_DAILY_NOTES="Daily"\n')
    Path(value("PA_ICLOUD_ENV", home)).write_text(
        'PA_ICLOUD_USERNAME="argus@example.com"\nPA_ICLOUD_CALENDARS="Home,Work"\n'
    )
    pa = tmp_path / "pa"
    executable(pa, f"#!{sys.executable}\n{STAND_IN_PA}")
    (tmp_path / "job-bin").mkdir()
    for name, stand_in in (("incus", STAND_IN_INCUS), ("date", STAND_IN_DATE)):
        executable(tmp_path / "job-bin" / name, f"#!{sys.executable}\n{stand_in}")
    return {"PA_BIN": str(pa), "PA_LOG": str(tmp_path / "pa.jsonl")}


def job_bin(env: dict[str, str]) -> Path:
    return Path(env["PA_LOG"]).parent / "job-bin"


def incus_calls(env: dict[str, str]) -> list[list[str]]:
    log = job_bin(env) / "incus.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def run_job(script: str, home: Path, env: dict[str, str], *args: str) -> dict:
    stand_ins = job_bin(env)
    result = subprocess.run(
        [str(DEPLOY / script), *args],
        capture_output=True,
        text=True,
        env={
            "HOME": str(home),
            "USER": "owner",
            "PATH": f"{stand_ins}:/usr/bin:/bin",
            "INCUS_LOG": str(stand_ins / "incus.jsonl"),
            **env,
        },
        check=False,
    )
    assert result.returncode == 0, result.stderr
    [call] = [json.loads(line) for line in Path(env["PA_LOG"]).read_text().splitlines()]
    return call


def test_the_capture_job_runs_a_cycle_with_the_instances_configuration(
    home: Path, instance: dict[str, str]
):
    call = run_job("capture.sh", home, instance)

    env = call["env"]
    assert call["argv"] == ["capture"]
    assert env["PA_DATA_DIR"] == value("PA_DATA_ROOT", home)
    assert (env["PA_OWNER_NAME"], env["PA_TIME_ZONE"]) == ("Argus McNevans", "America/Chicago")
    assert (env["PA_VAULT_DIR"], env["PA_VAULT_DAILY_NOTES"]) == ("/vault", "Daily")
    assert env["PA_ICLOUD_CALENDARS"] == "Home,Work"
    assert env["PA_ICLOUD_PASSWORD_FILE"] == value("PA_ICLOUD_PASSWORD_FILE", home)
    # Gmail only once its token is saved.
    assert "PA_GMAIL_TOKEN" not in env


def test_the_capture_job_collects_gmail_once_its_token_is_saved(
    home: Path, instance: dict[str, str]
):
    token = Path(value("PA_GMAIL_TOKEN", home))
    token.write_text("{}")

    call = run_job("capture.sh", home, instance, "--backfill", "2026-08-26")

    assert call["argv"] == ["capture", "--backfill", "2026-08-26"]
    assert call["env"]["PA_GMAIL_TOKEN"] == str(token)


def test_the_nightly_job_runs_with_its_own_sandbox_and_backup_repository(
    home: Path, instance: dict[str, str]
):
    """Never a librarian or research worker command, a research worker's token, or restic
    variables from the environment, which could run claude elsewhere or on another account,
    or point the backup elsewhere."""
    elsewhere = {
        "PA_LIBRARIAN_COMMAND": "claude",
        "PA_RESEARCH_COMMAND": "claude",
        "PA_RESEARCH_TOKEN": "/elsewhere/research.token",
        "RESTIC_PASSWORD": "hunter2",
        "RESTIC_REPOSITORY": "/elsewhere",
        "RESTIC_PASSWORD_COMMAND": "cat /elsewhere",
        "RESTIC_REPOSITORY_FILE": "/elsewhere",
    }

    call = run_job("nightly.sh", home, {**instance, **elsewhere})

    env = call["env"]
    assert call["argv"] == ["nightly"]
    assert env["PA_DATA_DIR"] == value("PA_DATA_ROOT", home)
    assert env["PA_TIME_ZONE"] == "America/Chicago"
    assert env["PA_ICLOUD_CALENDARS"] == "Home,Work"
    assert env["PA_LIBRARIAN_SANDBOX"] == str(DEPLOY / "librarian-sandbox.sh")
    assert env["PA_RESEARCH_SANDBOX"] == str(DEPLOY / "research-sandbox.sh")
    assert env["RESTIC_REPOSITORY"] == value("PA_BACKUP_REPOSITORY", home)
    assert env["RESTIC_PASSWORD_FILE"] == value("PA_BACKUP_PASSWORD_FILE", home)
    for name in ("PA_LIBRARIAN_COMMAND", "PA_RESEARCH_COMMAND", "PA_RESEARCH_TOKEN"):
        assert name not in env
    for name in ("RESTIC_PASSWORD",):
        assert name not in env
    assert "RESTIC_PASSWORD_COMMAND" not in env
    assert "RESTIC_REPOSITORY_FILE" not in env


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"PA_LIBRARIAN_DREAMING_INTERVAL_DAYS": "0"},
        {"PA_LIBRARIAN_DREAMING_INTERVAL_DAYS": "30"},
    ],
)
def test_the_nightly_job_dreams_weekly_whatever_the_environment_says(
    home: Path, instance: dict[str, str], environment: dict[str, str]
):
    """The home deployment's interval is lib.sh's PA_DREAMING_INTERVAL_DAYS: 7 since dreaming
    went live (#153), and never the environment's, where a 0 would turn the step off."""
    call = run_job("nightly.sh", home, {**instance, **environment})

    assert value("PA_DREAMING_INTERVAL_DAYS", home) == "7"
    # As the nightly job reads it.
    assert load_librarian_config(call["env"]).dreaming_interval_days == 7


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"PA_RESEARCH_QUESTIONS_PER_NIGHT": "5"},
        {"PA_RESEARCH_QUESTIONS_PER_NIGHT": "15"},
    ],
)
def test_the_nightly_job_sends_no_question_whatever_the_environment_says(
    home: Path, instance: dict[str, str], environment: dict[str, str]
):
    """The home deployment's cap is lib.sh's PA_QUESTIONS_PER_NIGHT, and never the
    environment's: 0 while lookups go live off (#232), until the owner has read the questions
    that would be sent. Unset, `pa nightly` would send 5."""
    call = run_job("nightly.sh", home, {**instance, **environment})

    assert value("PA_QUESTIONS_PER_NIGHT", home) == "0"
    # As the nightly job reads it.
    assert load_research_config(call["env"]).questions_per_night == 0


def test_the_nightly_job_finds_restic_installed_in_the_owners_bin_directory(
    home: Path, instance: dict[str, str]
):
    """systemd starts the job with the system's PATH alone; restic's release binary installs
    without sudo in ~/.local/bin, after the system's directories so a packaged restic wins (#99)."""
    call = run_job("nightly.sh", home, instance)

    assert call["env"]["PATH"].split(":") == [
        str(job_bin(instance)),
        "/usr/bin",
        "/bin",
        str(home / ".local" / "bin"),
    ]


def test_the_nightly_job_is_told_when_the_assistants_login_ends(
    home: Path, instance: dict[str, str]
):
    """Read in the assistant's VM, as its user, by an isolated Python (nothing from its working
    directory or environment loads): the time only, never the login itself."""
    call = run_job("nightly.sh", home, {**instance, "INCUS_SAYS": "2026-12-06T17:53:00+00:00"})

    assert call["env"]["PA_ASSISTANT_LOGIN_EXPIRES"] == "2026-12-06T17:53:00+00:00"
    [asked] = [" ".join(argv) for argv in incus_calls(instance) if "runuser" in argv]
    assert asked.startswith(
        f"exec {value('PA_VM', home)} -- runuser -u {value('PA_USER', home)} -- python3 -I -c "
    )
    assert "refreshTokenExpiresAt" in asked


def test_a_nightly_job_whose_assistant_vm_doesnt_answer_still_runs(
    home: Path, instance: dict[str, str]
):
    call = run_job("nightly.sh", home, {**instance, "PA_ASSISTANT_LOGIN_EXPIRES": "stale"})

    assert call["argv"] == ["nightly"]
    assert "PA_ASSISTANT_LOGIN_EXPIRES" not in call["env"]


def clock_steps(env: dict[str, str]) -> list[list[str]]:
    """What the job ran in the assistant's VM as root, other than reading its clock: the login is
    read as the assistant's user."""
    return [
        argv[argv.index("--") + 1 :]
        for argv in incus_calls(env)
        if argv[-2:] != ["date", "+%s%N"] and "runuser" not in argv
    ]


def clock_set_by(command: list[str], vm_clock: str, tmp_path: Path) -> list[str]:
    """Runs a command the job sent the VM, here, with a stand-in `date` reading `vm_clock`, and
    returns each `date -s` it ran, its arguments joined."""
    vm_bin = tmp_path / "vm-bin"
    vm_bin.mkdir()
    executable(
        vm_bin / "date",
        "#!/bin/sh\n"
        f'[ "$*" = +%s%N ] && {{ echo {vm_clock}; exit; }}\n'
        f'printf "%s\\n" "$*" >>{tmp_path / "vm-date.log"}\n',
    )
    subprocess.run(command, env={"PATH": f"{vm_bin}:/usr/bin:/bin"}, check=True)
    return (tmp_path / "vm-date.log").read_text().splitlines()


# The devbox reads its clock either side of reading the VM's, 100 ms apart, and takes the
# midpoint: 1795052915.070506855.
DEVBOX_CLOCKS = "1795052915020506855 1795052915120506855"


@pytest.mark.parametrize("vm_clock", ["1795052842570506855", "1795052987570506855"])
def test_the_nightly_job_steps_the_assistants_drifting_clock_to_the_devboxs(
    home: Path, instance: dict[str, str], tmp_path: Path, vm_clock: str
):
    """The VM reaches no time server (#135): its clock runs 72.5 s slow, or fast, and is put
    right."""
    run_job("nightly.sh", home, {**instance, "DEVBOX_CLOCKS": DEVBOX_CLOCKS, "VM_CLOCK": vm_clock})

    [step] = clock_steps(instance)
    assert clock_set_by(step, vm_clock, tmp_path) == ["-u -s @1795052915.070506855"]


def test_the_nightly_job_leaves_a_clock_within_a_second_of_the_devboxs(
    home: Path, instance: dict[str, str]
):
    """Stepping the clock by the time it takes to reach the VM would only add jitter."""
    clocks = {"DEVBOX_CLOCKS": DEVBOX_CLOCKS, "VM_CLOCK": "1795052915970506855"}

    run_job("nightly.sh", home, {**instance, **clocks})

    assert clock_steps(instance) == []


@pytest.mark.parametrize("script", ["capture.sh", "nightly.sh"])
def test_a_job_refuses_an_instance_without_its_owner(home: Path, tmp_path: Path, script: str):
    result = subprocess.run(
        [str(DEPLOY / script)],
        capture_output=True,
        text=True,
        env={"HOME": str(home), "USER": "owner", "PATH": "/usr/bin:/bin"},
        check=False,
    )

    assert result.returncode == 1
    assert "owner.env is missing" in result.stderr


# Installing and enabling them


@pytest.fixture
def installer(stand_ins: Any, home: Path, instance: dict[str, str]) -> Any:
    """Stand-ins for sudo and systemctl (conftest.py), in the instance's home."""
    stand_ins.add("systemctl")
    assert stand_ins.home == home
    return stand_ins


def install(stand_ins: Any, instance: dict[str, str], *args: str):
    systemd = stand_ins.root / "systemd"
    systemd.mkdir(exist_ok=True)
    return stand_ins.run(
        DEPLOY / "install-schedules.sh",
        *args,
        env={**instance, "PA_SYSTEMD_DIR": str(systemd)},
    )


def test_installing_puts_each_unit_in_place_and_reloads_systemd(
    installer: Any, instance: dict[str, str], home: Path
):
    result = install(installer, instance)

    assert result.returncode == 0, result.stderr
    systemd = installer.root / "systemd"
    installed = [call.argv for call in installer.of("sudo") if call.argv[:1] == ["install"]]
    assert [argv[-1] for argv in installed] == [str(systemd / name) for name in UNITS]
    assert all(argv[1:3] == ["-m", "0644"] for argv in installed)
    assert ["systemctl", "daemon-reload"] in [call.argv for call in installer.of("sudo")]
    assert not any("enable" in call.argv for call in installer.of("sudo"))
    # What the services may write exists before they start.
    data = Path(value("PA_DATA_ROOT", home))
    for path in ("inbox", "l0", "catalog", "state", "status", "research-log", "run-errors"):
        assert (data / path).is_dir(), path
    assert (data / "pa.lock").is_file()
    # The research log and the kept errors are real content: the owner's alone.
    for path in ("research-log", "run-errors"):
        assert (data / path).stat().st_mode & 0o777 == 0o700, path


def test_installing_with_a_view_named_makes_its_folder_for_the_jobs_to_write(
    installer: Any, instance: dict[str, str], home: Path
):
    """A path missing when a job starts stays read-only to it, and the job can't make a folder
    in the vault copy itself."""
    vault = Path(value("PA_VAULT", home))
    (vault / "Daily").mkdir(parents=True)
    name_a_view(home, "PA/Wiki view")

    result = install(installer, instance)

    assert result.returncode == 0, result.stderr
    assert (vault / "PA" / "Wiki view").is_dir()
    assert sorted(path.name for path in vault.iterdir()) == ["Daily", "PA"]


def test_installing_with_no_view_named_leaves_the_vault_copy_alone(
    installer: Any, instance: dict[str, str], home: Path
):
    vault = Path(value("PA_VAULT", home))
    (vault / "Daily").mkdir(parents=True)

    result = install(installer, instance)

    assert result.returncode == 0, result.stderr
    assert [path.name for path in vault.iterdir()] == ["Daily"]


def test_installing_with_a_view_named_needs_the_vault_copy(
    installer: Any, instance: dict[str, str], home: Path
):
    """Never a vault copy made here, with no client to keep it and not the client's mode."""
    name_a_view(home, "Wiki")

    result = install(installer, instance)

    assert result.returncode == 1
    assert "run install-vault-sync.sh first" in result.stderr
    assert not Path(value("PA_VAULT", home)).exists()
    assert installer.of("sudo") == []


def test_installing_with_a_views_folder_that_wont_do_installs_nothing(
    installer: Any, instance: dict[str, str], home: Path
):
    vault = Path(value("PA_VAULT", home))
    vault.mkdir(parents=True)
    name_a_view(home, "../pa-home")

    result = install(installer, instance)

    assert result.returncode == 1
    assert "climbs out of the vault" in result.stderr
    assert installer.of("sudo") == []
    assert list(vault.iterdir()) == []


def test_enabling_starts_both_timers_once_the_wiki_is_seeded(
    installer: Any, instance: dict[str, str], home: Path
):
    Path(value("PA_WIKI_GIT", home)).mkdir(parents=True)

    result = install(installer, instance, "--enable")

    assert result.returncode == 0, result.stderr
    assert ["systemctl", "enable", "--now", "pa-capture.timer", "pa-nightly.timer"] in [
        call.argv for call in installer.of("sudo")
    ]


def test_enabling_is_refused_until_the_wiki_is_seeded(installer: Any, instance: dict[str, str]):
    """A cycle between the go-live backfill and the seed would be replayed and offered again."""
    result = install(installer, instance, "--enable")

    assert result.returncode == 1
    assert "the wiki isn't seeded yet" in result.stderr
    assert not any("enable" in call.argv for call in installer.of("sudo"))


def test_installing_needs_the_checkouts_venv(installer: Any, instance: dict[str, str]):
    result = install(installer, {**instance, "PA_BIN": "/nonexistent/pa"})

    assert result.returncode == 1
    assert "run uv sync" in result.stderr
    assert installer.of("sudo") == []


FOLDER_VERDICTS = [
    ("Wiki", "Daily", ""),
    ("Notes/PA Wiki", "Journal/Daily", ""),
    ("Dailies", "Daily", ""),
    ("", "Daily", "is empty"),
    ("/Wiki", "Daily", "is an absolute path"),
    ('Wi"ki', "Daily", "holds a quote, a backslash or a control character"),
    ("Wi\\ki", "Daily", "holds a quote, a backslash or a control character"),
    ("Wi\tki", "Daily", "holds a quote, a backslash or a control character"),
    ("../Wiki", "Daily", "climbs out of the vault"),
    ("Notes/../Wiki", "Daily", "climbs out of the vault"),
    ("Wiki/", "Daily", "isn't a folder's plain path"),
    ("Notes//Wiki", "Daily", "isn't a folder's plain path"),
    ("./Wiki", "Daily", "isn't a folder's plain path"),
    (".obsidian", "Daily", "is hidden, or in a hidden folder"),
    ("Notes/.Wiki", "Daily", "is hidden, or in a hidden folder"),
    ("Daily", "Daily", "is the daily-notes folder, holds it, or is in it"),
    ("Daily/Wiki", "Daily", "is the daily-notes folder, holds it, or is in it"),
    ("Journal", "Journal/Daily", "is the daily-notes folder, holds it, or is in it"),
    ("Wiki#1", "Daily", "holds a character a link can't (# ^ | [ ])"),
    ("Wi^ki", "Daily", "holds a character a link can't (# ^ | [ ])"),
    ("A|B", "Daily", "holds a character a link can't (# ^ | [ ])"),
    ("[Wiki]", "Daily", "holds a character a link can't (# ^ | [ ])"),
]
"""Folder names for the view, beside a daily-notes folder, and why each won't do ("" for one
that will). Python compares the daily-notes folder without case and lib.sh with it (the wizard
asks again without), so no name here differs from it only in case."""


@pytest.mark.parametrize(("view", "daily", "verdict"), FOLDER_VERDICTS)
def test_lib_sh_and_the_capture_config_give_a_view_folder_the_same_verdict(
    home: Path, tmp_path: Path, view: str, daily: str, verdict: str
):
    """The units' grant of the folder (lib.sh) and the publish (pa_home.config) go by the same
    rules, written twice since two languages need them."""
    in_bash = lib(f"vault_view_problem {shlex.quote(view)} {shlex.quote(daily)}", home).strip()
    environ = {"PA_VAULT_DIR": str(tmp_path), "PA_VAULT_DAILY_NOTES": daily, "PA_VAULT_VIEW": view}
    try:
        load_capture_config(environ)
    except ConfigError as error:
        in_python = str(error).removeprefix("PA_VAULT_VIEW ").partition(": name a folder")[0]
    else:
        in_python = ""

    assert in_bash == in_python == verdict


# Checking them


def check(
    installer: Any,
    instance: dict[str, str],
    nightly_result: str,
    *,
    nightly_ran: str = "Mon 2026-10-26 03:00:00 CDT",
):
    installer.answer("systemctl", "pa-nightly.service", "Result", stdout=f"{nightly_result}\n")
    installer.answer("systemctl", "Result", stdout="success\n")
    installer.answer("systemctl", "ExecMainStatus", stdout="0\n")
    installer.answer(
        "systemctl", "pa-nightly.service", "ExecMainStartTimestamp", stdout=f"{nightly_ran}\n"
    )
    installer.answer("systemctl", "ExecMainStartTimestamp", stdout="Mon 2026-10-26 03:00:00 CDT\n")
    installer.answer("systemctl", "pa-nightly.timer", "LastTriggerUSec", stdout=f"{nightly_ran}\n")
    installer.answer("systemctl", "LastTriggerUSec", stdout="Mon 2026-10-26 03:00:00 CDT\n")
    installer.answer("systemctl", "NextElapse", stdout="Tue 2026-10-27 03:00:00 CDT\n")
    return installer.run(DEPLOY / "check-schedules.sh", env=instance)


def test_the_check_passes_with_both_timers_waiting_and_each_jobs_last_run_succeeded(
    installer: Any, instance: dict[str, str]
):
    result = check(installer, instance, "success")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "FAIL" not in result.stdout
    assert (
        "PASS  pa-nightly.timer is enabled and waiting: last started Mon 2026-10-26 03:00:00 CDT, "
        "next Tue 2026-10-27 03:00:00 CDT"
    ) in result.stdout
    assert "PASS  pa-nightly.service's last run succeeded (exit 0)" in result.stdout
    # Then pa status, with the instance's configuration.
    [status] = [json.loads(line) for line in Path(instance["PA_LOG"]).read_text().splitlines()]
    assert status["argv"] == ["status"]
    assert status["env"]["PA_TIME_ZONE"] == "America/Chicago"


def test_a_job_that_hasnt_run_yet_is_neither_a_pass_nor_a_failure(
    installer: Any, instance: dict[str, str]
):
    # Just enabled (#99): systemd reports a job that never ran as a success.
    result = check(installer, instance, "success", nightly_ran="")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "pa-nightly.timer is enabled and waiting: last started never, next Tue" in result.stdout
    assert "SKIP  pa-nightly.service hasn't run yet" in result.stdout
    assert "pa-nightly.service's last run" not in result.stdout


def test_a_timer_whose_job_is_under_way_has_its_next_start_once_the_run_ends(
    installer: Any, instance: dict[str, str]
):
    # systemd works out a timer's next start only once the run it started ends.
    installer.answer("systemctl", "pa-capture.timer", "NextElapse", stdout="\n")
    result = check(installer, instance, "success")

    assert (
        "PASS  pa-capture.timer is enabled and waiting: last started Mon 2026-10-26 03:00:00 CDT, "
        "next once the run under way ends"
    ) in result.stdout


def test_the_check_fails_when_a_jobs_last_run_failed(installer: Any, instance: dict[str, str]):
    result = check(installer, instance, "exit-code")

    assert result.returncode == 1
    assert "FAIL  pa-nightly.service's last run: exit-code" in result.stdout


def test_the_check_fails_when_a_timer_isnt_enabled(installer: Any, instance: dict[str, str]):
    installer.answer("systemctl", "is-enabled", "pa-capture.timer", exit=1)

    result = check(installer, instance, "success")

    assert result.returncode == 1
    assert "FAIL  pa-capture.timer isn't enabled and waiting" in result.stdout
