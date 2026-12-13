"""The vault copy on the devbox (#87): Obsidian's headless Sync client keeps it, pull-only, at a
pinned version on Node 22, as a service, outside every VM's shares. Once vault.env names a view's
folder (#193), the client must sync two-way with conflicts merged instead, and the check counts
the view's folder too. These run here on stand-ins: a stand-in `node` plays the client, which is
never run, and Incus's device lists are written out. The live checks run on the devbox
(check-vault-sync.sh)."""

from __future__ import annotations

import getpass
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

DEPLOY = Path(__file__).resolve().parents[1]
LIB = DEPLOY / "lib.sh"
RUNNER = DEPLOY / "vault-sync" / "pa-vault-sync"

# A stand-in for Node running the client: it answers `sync-config --json` with the configuration
# in $STAND_IN_CONFIG (or fails as the client does when nothing is set up there), says which Node
# and which client it stands in for, and records the arguments of anything else it's asked to run.
STAND_IN_NODE = """#!/usr/bin/env bash
[[ $1 != --version ]] || { echo "v${STAND_IN_NODE_VERSION:-}"; exit; }
shift  # the client's cli.js
case $1 in
  --version) echo "${STAND_IN_CLIENT_VERSION:-}" ;;
  sync-config)
    if [[ -z ${STAND_IN_CONFIG:-} ]]; then
      echo "No sync configuration found for $3" >&2
      exit 3
    fi
    printf '%s\\n' "$STAND_IN_CONFIG"
    ;;
  *) printf '%s\\n' "$*" >>"$STAND_IN_LOG" ;;
esac
"""


def installed(tmp_path: Path) -> Path:
    """The runner installed as install-vault-sync.sh lays it out, with the stand-in Node."""
    root = tmp_path / "vault-sync"
    (root / "bin").mkdir(parents=True)
    shutil.copy(RUNNER, root / "bin" / "pa-vault-sync")
    node = root / "node" / "bin" / "node"
    node.parent.mkdir(parents=True)
    node.write_text(STAND_IN_NODE)
    node.chmod(node.stat().st_mode | stat.S_IXUSR)
    client = root / "node_modules" / "obsidian-headless" / "cli.js"
    client.parent.mkdir(parents=True)
    client.write_text("")
    return root


def a_config(vault: Path, mode: str | None = "pull-only", conflicts: str | None = "merge") -> str:
    """What `ob sync-config --json` prints for a vault set up for sync. The client leaves the
    mode out of what it stores for a two-way vault and reports it as `bidirectional`; a conflict
    strategy it doesn't hold, it doesn't report."""
    config = {
        "vaultId": "0123abcd",
        "vaultName": "Stand-in vault",
        "vaultPath": str(vault),
        "syncMode": mode or "bidirectional",
        "conflictStrategy": conflicts,
        "deviceName": "pa-devbox",
    }
    return json.dumps({key: value for key, value in config.items() if value is not None}, indent=2)


def vault_env(home: Path, *lines: str) -> Path:
    """vault.env as the wizard's sync stage writes it, with `lines` after the daily-notes folder:
    `PA_VAULT_VIEW="Wiki"` names the view's folder."""
    env = home / ".config" / "pa" / "vault.env"
    env.parent.mkdir(parents=True, exist_ok=True)
    vault = home / ".local" / "share" / "pa-vault"
    settings = [f'PA_VAULT_DIR="{vault}"', 'PA_VAULT_DAILY_NOTES="Daily"', *lines]
    env.write_text("".join(f"{line}\n" for line in settings))
    return env


def runner(
    root: Path, *args: str, config: str | None, log: Path
) -> subprocess.CompletedProcess[str]:
    """The runner run as the unit runs it: as the devbox user, whose home holds vault.env."""
    env = {"PATH": "/usr/bin:/bin", "STAND_IN_LOG": str(log), "HOME": str(root.parent / "home")}
    if config is not None:
        env["STAND_IN_CONFIG"] = config
    return subprocess.run(
        [str(root / "bin" / "pa-vault-sync"), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    path = tmp_path / "pa-vault"
    path.mkdir()
    return path


def test_the_runner_syncs_a_pull_only_vault_continuously(tmp_path: Path, vault: Path):
    root, log = installed(tmp_path), tmp_path / "ran"

    result = runner(root, "run", str(vault), config=a_config(vault), log=log)

    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == [f"sync --continuous --path {vault}"]


# The runner's exit status for a configuration it won't sync (EX_CONFIG): the unit doesn't
# restart on it.
REFUSED = 78


@pytest.mark.parametrize("mode", ["bidirectional", "mirror-remote", None])
def test_the_runner_refuses_a_vault_that_isnt_pull_only(
    tmp_path: Path, vault: Path, mode: str | None
):
    root, log = installed(tmp_path), tmp_path / "ran"

    result = runner(root, "run", str(vault), config=a_config(vault, mode), log=log)

    assert result.returncode == REFUSED
    assert f"{vault} syncs {mode or 'bidirectional'}, not pull-only" in result.stderr
    assert not log.exists()


def test_the_runner_refuses_a_vault_with_no_sync_set_up(tmp_path: Path, vault: Path):
    root, log = installed(tmp_path), tmp_path / "ran"

    result = runner(root, "run", str(vault), config=None, log=log)

    assert result.returncode == REFUSED
    assert f"no sync is set up for {vault}" in result.stderr
    assert not log.exists()


def test_the_runner_never_prints_the_remote_vaults_name(tmp_path: Path, vault: Path):
    root, log = installed(tmp_path), tmp_path / "ran"

    for mode in ("pull-only", "bidirectional"):
        result = runner(root, "check", str(vault), config=a_config(vault, mode), log=log)
        assert "Stand-in vault" not in result.stdout + result.stderr


def test_check_says_whether_the_vault_is_pull_only(tmp_path: Path, vault: Path):
    root, log = installed(tmp_path), tmp_path / "ran"

    pull_only = runner(root, "check", str(vault), config=a_config(vault), log=log)
    both_ways = runner(root, "check", str(vault), config=a_config(vault, None), log=log)

    assert pull_only.returncode == 0, pull_only.stderr
    assert pull_only.stdout.strip() == f"{vault} syncs pull-only"
    assert both_ways.returncode == REFUSED
    assert not log.exists()


# With a view named (#193): the vault must sync two-way, conflicts merged.


def test_the_runner_syncs_a_two_way_vault_with_conflicts_merged_once_a_view_is_named(
    tmp_path: Path, vault: Path, home: Path
):
    root, log = installed(tmp_path), tmp_path / "ran"
    vault_env(home, 'PA_VAULT_VIEW="Wiki"')

    result = runner(root, "run", str(vault), config=a_config(vault, "bidirectional"), log=log)

    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == [f"sync --continuous --path {vault}"]


@pytest.mark.parametrize(
    ("mode", "conflicts", "why"),
    [
        ("pull-only", "merge", "syncs pull-only, not two-way"),
        ("mirror-remote", "merge", "syncs mirror-remote, not two-way"),
        ("bidirectional", "conflict", "its conflict strategy conflict, not merge"),
        ("bidirectional", None, "its conflict strategy unset, not merge"),
    ],
)
def test_with_a_view_named_the_runner_refuses_any_other_setup(
    tmp_path: Path, vault: Path, home: Path, mode: str, conflicts: str | None, why: str
):
    root, log = installed(tmp_path), tmp_path / "ran"
    vault_env(home, 'PA_VAULT_VIEW="Wiki"')

    result = runner(root, "run", str(vault), config=a_config(vault, mode, conflicts), log=log)

    assert result.returncode == REFUSED
    assert why in result.stderr
    assert not log.exists()


def test_with_no_view_named_in_vault_env_the_vault_must_still_be_pull_only(
    tmp_path: Path, vault: Path, home: Path
):
    """The way back (#183, story 13): the view's folder unset, and the client pull-only again."""
    root, log = installed(tmp_path), tmp_path / "ran"
    vault_env(home)

    pull_only = runner(root, "check", str(vault), config=a_config(vault), log=log)
    both_ways = runner(root, "check", str(vault), config=a_config(vault, "bidirectional"), log=log)

    assert pull_only.returncode == 0, pull_only.stderr
    assert pull_only.stdout.strip() == f"{vault} syncs pull-only"
    assert both_ways.returncode == REFUSED
    assert f"{vault} syncs bidirectional, not pull-only" in both_ways.stderr


def test_check_says_a_vault_with_a_view_syncs_two_way_with_conflicts_merged(
    tmp_path: Path, vault: Path, home: Path
):
    root, log = installed(tmp_path), tmp_path / "ran"
    vault_env(home, 'PA_VAULT_VIEW="Wiki"')

    result = runner(root, "check", str(vault), config=a_config(vault, "bidirectional"), log=log)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"{vault} syncs two-way, conflicts merged"
    assert not log.exists()


@pytest.mark.parametrize("mode", ["pull-only", "bidirectional"])
def test_the_runner_refuses_a_view_named_by_nothing(
    tmp_path: Path, vault: Path, home: Path, mode: str
):
    """Unset is no view. Set to nothing is neither, so no mode is the one expected."""
    root, log = installed(tmp_path), tmp_path / "ran"
    vault_env(home, 'PA_VAULT_VIEW=""')

    result = runner(root, "run", str(vault), config=a_config(vault, mode), log=log)

    assert result.returncode == REFUSED
    assert "PA_VAULT_VIEW is empty" in result.stderr
    assert not log.exists()


def test_the_runner_reads_the_view_from_the_vault_env_the_deploy_scripts_read(
    tmp_path: Path, vault: Path, home: Path
):
    root, log = installed(tmp_path), tmp_path / "ran"
    assert vault_env(home, 'PA_VAULT_VIEW="Wiki"') == Path(lib_value("PA_VAULT_ENV", home))

    result = runner(root, "check", str(vault), config=a_config(vault), log=log)

    assert result.returncode == REFUSED


def test_the_runner_never_prints_the_views_folder_or_a_setting_it_doesnt_know(
    tmp_path: Path, vault: Path, home: Path
):
    """What it says of a refusal reaches the journal: the configuration's own words stay out."""
    root, log = installed(tmp_path), tmp_path / "ran"
    vault_env(home, 'PA_VAULT_VIEW="Stand-in view"')
    configs = [
        a_config(vault, "bidirectional"),
        a_config(vault, "pull-only"),
        a_config(vault, "a mode from a later client"),
        a_config(vault, "bidirectional", "a strategy from a later client"),
    ]

    results = [runner(root, "check", str(vault), config=config, log=log) for config in configs]

    assert [result.returncode for result in results] == [0, REFUSED, REFUSED, REFUSED]
    said = "".join(result.stdout + result.stderr for result in results)
    assert "syncs unknown, not two-way" in said
    assert "its conflict strategy unknown, not merge" in said
    for kept_out in ("Stand-in", "later client"):
        assert kept_out not in said


def lib(script: str, *, stdin: str = "", home: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", f'set -euo pipefail; source "{LIB}"; {script}'],
        input=stdin,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(home), "USER": "owner"},
        check=False,
    )


def lib_value(name: str, home: Path) -> str:
    result = lib(f'echo "${name}"', home=home)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def disk(source: Path | str, path: str, readonly: bool = True) -> dict[str, str]:
    return {"type": "disk", "source": str(source), "path": path, "readonly": str(readonly).lower()}


def instance(name: str, **devices: dict[str, str]) -> dict[str, Any]:
    root = {"type": "disk", "pool": "pa", "path": "/"}
    return {"name": name, "expanded_devices": {"root": root, **devices}}


def vault_problems(home: Path, instances: list[dict[str, Any]]) -> list[str]:
    """What the check says of the VMs as `incus query /1.0/instances?recursion=1` prints them."""
    result = lib("vault_share_problems", stdin=json.dumps(instances), home=home)
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


def the_vms_as_set_up(home: Path) -> list[dict[str, Any]]:
    """Both VMs with every share the deploy scripts give them: the assistant's store, and a
    librarian run's L0, project and wiki (a replay's wiki is under replays/)."""
    shares = lib('printf "%s\\n" "${PA_SHARES[@]}"', home=home).stdout.splitlines()
    assistant = {}
    for share in shares:
        device, source, path, readonly = share.split("|")
        assistant[device] = disk(source, path, readonly == "true")
    replay_wiki = Path(lib_value("PA_REPLAYS", home)) / "backfill" / "wiki"
    librarian = {
        "lib-l0": disk(lib_value("PA_L0", home), "/srv/pa/l0"),
        "lib-project": disk("/tmp/pa-librarian-run/project", "/srv/pa/librarian"),
        "lib-wiki": disk(replay_wiki, "/srv/pa/wiki", readonly=False),
    }
    return [instance("pa-home", **assistant), instance("pa-librarian", **librarian)]


def test_no_vm_as_set_up_is_shared_the_vault_copy_or_the_clients_keys(home: Path):
    assert vault_problems(home, the_vms_as_set_up(home)) == []


def test_the_vault_copy_lies_outside_the_data_root(home: Path):
    vault = Path(lib_value("PA_VAULT", home))
    data_root = Path(lib_value("PA_DATA_ROOT", home))

    assert vault.is_relative_to(home)
    assert not vault.is_relative_to(data_root)
    assert not data_root.is_relative_to(vault)


def test_a_vm_shared_the_vault_or_anything_in_it_is_a_problem(home: Path):
    vault = Path(lib_value("PA_VAULT", home))
    vms = the_vms_as_set_up(home)
    vms[0]["expanded_devices"]["daily"] = disk(vault / "Daily", "/srv/daily")
    vms.append(instance("pa-other", notes=disk(vault, "/srv/notes")))

    assert vault_problems(home, vms) == [
        f"pa-home is shared {vault} (as {vault / 'Daily'}, at /srv/daily)",
        f"pa-other is shared {vault} (as {vault}, at /srv/notes)",
    ]


def test_a_vm_shared_a_directory_holding_the_vault_is_a_problem(home: Path):
    vault = Path(lib_value("PA_VAULT", home))
    keys = Path(lib_value("PA_VAULT_SYNC_CONFIG", home))
    vms = [instance("pa-home", everything=disk(home, "/mnt/home"))]

    assert vault_problems(home, vms) == [
        f"pa-home is shared {vault} (as {home}, at /mnt/home)",
        f"pa-home is shared {keys} (as {home}, at /mnt/home)",
    ]


def test_the_clients_keys_shared_are_a_problem(home: Path):
    keys = Path(lib_value("PA_VAULT_SYNC_CONFIG", home))
    vms = [instance("pa-librarian", ob=disk(keys / "sync", "/srv/ob"))]

    assert vault_problems(home, vms) == [
        f"pa-librarian is shared {keys} (as {keys / 'sync'}, at /srv/ob)"
    ]


def test_a_neighbour_with_a_longer_name_isnt_the_vault(home: Path):
    vault = Path(lib_value("PA_VAULT", home))
    vms = [instance("pa-home", other=disk(f"{vault}-old", "/srv/old"))]

    assert vault_problems(home, vms) == []


def unit(home: Path) -> dict[str, list[str]]:
    """The rendered unit's settings: each key's values, in order, whatever its section."""
    result = lib("render_vault_sync_unit", home=home)
    assert result.returncode == 0, result.stderr
    settings: dict[str, list[str]] = {}
    for line in result.stdout.splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            settings.setdefault(key, []).append(value)
    return settings


def test_the_unit_runs_the_pinned_client_over_the_vault_copy_as_the_devbox_user(home: Path):
    settings = unit(home)
    runner_path = Path(lib_value("PA_VAULT_SYNC_DIR", home)) / "bin" / "pa-vault-sync"

    assert settings["ExecStart"] == [f"{runner_path} run {lib_value('PA_VAULT', home)}"]
    assert settings["User"] == ["owner"]
    assert settings["WantedBy"] == ["multi-user.target"]


def test_the_unit_runs_continuously_but_stops_on_a_permanent_error(home: Path):
    """Restarts after a dropped connection or a crash, but not when the vault isn't set up
    pull-only (78), the client isn't logged in (2), or has no sync set up (3)."""
    settings = unit(home)

    assert settings["Restart"] == ["always"]
    assert sorted(settings["RestartPreventExitStatus"][0].split()) == ["2", "3", "78"]


def test_the_unit_can_write_only_the_vault_copy_and_the_clients_state(home: Path):
    settings = unit(home)

    assert sorted(settings["ReadWritePaths"][0].split()) == sorted(
        [lib_value("PA_VAULT", home), lib_value("PA_VAULT_SYNC_CONFIG", home)]
    )
    assert settings["ProtectSystem"] == ["strict"]
    assert settings["ProtectHome"] == ["read-only"]
    assert settings["NoNewPrivileges"] == ["yes"]
    assert settings["PrivateTmp"] == ["yes"]


def test_the_unit_keeps_the_note_names_the_client_prints_out_of_the_journal(home: Path):
    """The client prints each note it downloads by name; its errors still reach the journal."""
    settings = unit(home)

    assert settings["StandardOutput"] == ["null"]
    assert settings.get("StandardError", ["journal"]) == ["journal"]


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="needs systemd-analyze")
def test_systemd_accepts_the_unit(tmp_path: Path, home: Path):
    rendered = lib("render_vault_sync_unit", home=home).stdout
    runner_path = Path(lib_value("PA_VAULT_SYNC_DIR", home)) / "bin" / "pa-vault-sync"
    runner_path.parent.mkdir(parents=True)
    shutil.copy(RUNNER, runner_path)
    path = tmp_path / lib_value("PA_VAULT_SYNC_UNIT", home)
    path.write_text(rendered.replace("User=owner", f"User={os.getuid()}"))

    result = subprocess.run(
        ["systemd-analyze", "verify", str(path)], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr
    assert path.name not in result.stderr  # no warnings about it either


PACKAGE = DEPLOY / "vault-sync"


def test_the_client_is_pinned_exactly_in_the_package_and_its_lockfile(home: Path):
    pinned = lib_value("PA_VAULT_SYNC_VERSION", home)
    package = json.loads((PACKAGE / "package.json").read_text())
    lock = json.loads((PACKAGE / "package-lock.json").read_text())

    assert package["dependencies"] == {"obsidian-headless": pinned}
    assert lock["packages"][""]["dependencies"] == package["dependencies"]
    assert lock["packages"]["node_modules/obsidian-headless"]["version"] == pinned


def test_every_package_the_client_needs_is_locked_with_its_checksum():
    lock = json.loads((PACKAGE / "package-lock.json").read_text())
    installed_packages = {name: entry for name, entry in lock["packages"].items() if name}

    assert installed_packages
    for name, entry in installed_packages.items():
        assert entry["resolved"].startswith("https://registry.npmjs.org/"), name
        assert entry["integrity"].startswith("sha512-"), name


def test_node_is_pinned_to_a_22_release_the_client_accepts(home: Path):
    version = lib_value("PA_NODE_VERSION", home)
    lock = json.loads((PACKAGE / "package-lock.json").read_text())
    engines = lock["packages"]["node_modules/obsidian-headless"]["engines"]["node"]

    assert version.split(".")[0] == "22"
    assert engines == ">=22.0.0"
    assert len(lib_value("PA_NODE_SHA256", home)) == 64


@pytest.mark.skipif(os.uname().machine != "x86_64", reason="the pinned Node is x64's")
def test_a_node_download_that_isnt_the_pinned_release_is_refused(home: Path):
    """A tampered or wrong tarball in the download cache is deleted, and nothing is installed."""
    cache = Path(lib_value("PA_NODE_CACHE", home))
    tarball = cache / f"node-v{lib_value('PA_NODE_VERSION', home)}-linux-x64.tar.xz"
    tarball.parent.mkdir(parents=True)
    tarball.write_bytes(b"not node")

    result = subprocess.run(
        [str(DEPLOY / "install-vault-sync.sh")],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(home), "USER": "owner"},
        check=False,
    )

    assert result.returncode != 0
    assert "checksum doesn't match PA_NODE_SHA256: not installed" in result.stderr
    assert not tarball.exists()
    assert not (Path(lib_value("PA_VAULT_SYNC_DIR", home)) / "node").exists()


def check(stand_ins: Any) -> subprocess.CompletedProcess[str]:
    """check-vault-sync.sh run whole, with stand-ins for systemctl and incus, over a vault copy
    with one daily note."""
    stand_ins.add("systemctl")
    home = stand_ins.home
    daily = home / ".local" / "share" / "pa-vault" / "Daily"
    daily.mkdir(parents=True)
    (daily / "2026-10-01.md").write_text("a stand-in note\n")
    env = home / ".config" / "pa" / "vault.env"
    env.parent.mkdir(parents=True)
    env.write_text(f'PA_VAULT_DIR="{daily.parent}"\nPA_VAULT_DAILY_NOTES="Daily"\n')
    return stand_ins.run(DEPLOY / "check-vault-sync.sh")


def test_unreadable_vm_devices_fail_the_share_check_and_the_check_carries_on(stand_ins):
    stand_ins.answer("incus", "query", exit=1)

    result = check(stand_ins)

    assert result.returncode == 1
    assert "  FAIL  can't read the VMs' devices" in result.stdout
    assert "1 daily notes of" in result.stdout


def test_an_unreadable_folder_in_the_vault_copy_doesnt_stop_the_count(stand_ins):
    stand_ins.answer("incus", "query", stdout="[]")
    locked = stand_ins.home / ".local" / "share" / "pa-vault" / "Locked"
    locked.mkdir(parents=True)
    locked.chmod(0)
    try:
        result = check(stand_ins)
    finally:
        locked.chmod(0o700)

    assert "1 daily notes of 1 files" in result.stdout


def test_naming_the_daily_notes_again_keeps_the_view_vault_env_names(home: Path):
    """The wizard's sync stage is safe to re-run: it sets its own two settings in vault.env, and
    a view named since stays named, so the wrapper and the units go on expecting it."""
    env = vault_env(home, 'PA_VAULT_VIEW="Wiki view"')

    result = lib('set_vault_daily_notes "Journal/Daily"', home=home)

    assert result.returncode == 0, result.stderr
    assert sorted(env.read_text().splitlines()) == [
        'PA_VAULT_DAILY_NOTES="Journal/Daily"',
        f'PA_VAULT_DIR="{lib_value("PA_VAULT", home)}"',
        'PA_VAULT_VIEW="Wiki view"',
    ]
    assert stat.S_IMODE(env.stat().st_mode) == 0o600


def test_naming_the_daily_notes_first_writes_a_vault_env_with_no_view(home: Path):
    result = lib("set_vault_daily_notes Daily", home=home)

    assert result.returncode == 0, result.stderr
    env = Path(lib_value("PA_VAULT_ENV", home))
    assert env.read_text().splitlines() == [
        f'PA_VAULT_DIR="{lib_value("PA_VAULT", home)}"',
        'PA_VAULT_DAILY_NOTES="Daily"',
    ]
    assert lib("vault_view", home=home).stdout == ""


def test_the_wizards_sync_stage_names_the_daily_notes_without_replacing_vault_env():
    wizard = (DEPLOY / "setup-wizard.sh").read_text()

    assert 'set_vault_daily_notes "$daily"' in wizard
    assert '>"$PA_VAULT_ENV"' not in wizard


def test_the_wizard_writes_its_pull_only_probe_into_the_copy_only_with_no_view_named():
    """The probe proves nothing written on the devbox reaches the owner's devices. With a view
    named the copy syncs two-way, and the probe would reach them."""
    wizard = (DEPLOY / "setup-wizard.sh").read_text()
    guarded = wizard.index("if vault_view_named; then\n  # Two-way (#193)")
    written = wizard.index('>"$probe"')

    assert wizard.count('>"$probe"') == 1
    assert guarded < wizard.index("else\n", guarded) < written < wizard.index("\nfi\n", written)
    assert "$(vault_view)" not in wizard


@pytest.mark.parametrize(
    ("lines", "named"),
    [
        ((), False),
        (('PA_VAULT_VIEW="Wiki view"',), True),
        (('PA_VAULT_VIEW=""',), True),
        (('PA_VAULT_VIEW="../pa-home"',), True),
        (('PA_VAULT_VIEW="Daily"',), True),
        (('PA_VAULT_VIEW="unclosed',), True),
    ],
    ids=["none", "a view", "empty", "climbing out", "the daily notes", "an unreadable vault.env"],
)
def test_a_view_that_wont_do_still_counts_as_a_view_named(
    home: Path, lines: tuple[str, ...], named: bool
):
    """What the wizard goes by before it writes into the copy or sets the sync up again: a
    vault.env that names a view badly is never taken for one that names none."""
    vault_env(home, *lines)

    result = lib("vault_view_named", home=home)

    assert result.returncode == (0 if named else 1)
    assert result.stdout == ""


def test_no_vault_env_names_no_view(home: Path):
    assert lib("vault_view_named", home=home).returncode == 1


# The check with a view (#193). Everything a check prints can reach an issue, so the stand-in
# vault's names and lines are ones no check may print.

VIEW = "Stand-in view"
KEPT_OUT = ("Stand-in", "stand-in", "2026-10-01")
SERVICES = ("pa-capture.service", "pa-nightly.service")


def a_devbox(
    stand_ins: Any,
    *lines: str,
    mode: str = "pull-only",
    conflicts: str | None = "merge",
    units_rendered_with: tuple[str, ...] | None = None,
) -> dict[str, str]:
    """A devbox as the wizard leaves it, in the stand-ins' home: the runner installed with the
    stand-in Node at the pins, a vault copy with one daily note, vault.env (with `lines` after
    the daily-notes folder), the Sync unit running, no VM shared anything, and the schedules'
    services installed as rendered from that vault.env (or from one with `units_rendered_with`).
    Returns the environment check-vault-sync.sh runs in."""
    home = stand_ins.home
    vault = Path(lib_value("PA_VAULT", home))
    (vault / "Daily").mkdir(parents=True)
    (vault / "Daily" / "2026-10-01.md").write_text("a stand-in note\n")
    state = Path(lib_value("PA_VAULT_SYNC_CONFIG", home))
    state.mkdir(parents=True)
    for directory in (vault, state):
        directory.chmod(0o700)
    root = installed(Path(lib_value("PA_VAULT_SYNC_DIR", home)).parent)

    systemd = stand_ins.root / "systemd"
    systemd.mkdir()
    vault_env(home, *(lines if units_rendered_with is None else units_rendered_with))
    for service in SERVICES:
        rendered = lib(f"render_schedule_unit {service}", home=home)
        assert rendered.returncode == 0, rendered.stderr
        (systemd / service).write_text(rendered.stdout)
    vault_env(home, *lines)

    stand_ins.add("systemctl")
    stand_ins.answer("systemctl", "ActiveState", stdout="active\n")
    stand_ins.answer("systemctl", "ActiveEnterTimestamp", stdout="Mon 2026-10-26 03:00:00 CDT\n")
    stand_ins.answer("systemctl", "NRestarts", stdout="0\n")
    started = f"{{ path={root}/bin/pa-vault-sync ; argv[]={root}/bin/pa-vault-sync run {vault} ; }}"
    stand_ins.answer("systemctl", "ExecStart", stdout=f"{started}\n")
    stand_ins.answer("incus", "query", stdout="[]")
    return {
        "USER": getpass.getuser(),
        "PA_SYSTEMD_DIR": str(systemd),
        "STAND_IN_CONFIG": a_config(vault, mode, conflicts),
        "STAND_IN_LOG": str(stand_ins.root / "ran"),
        "STAND_IN_NODE_VERSION": lib_value("PA_NODE_VERSION", home),
        "STAND_IN_CLIENT_VERSION": lib_value("PA_VAULT_SYNC_VERSION", home),
    }


def a_published_view(home: Path) -> Path:
    """The view's folder with two files in it, one in a folder of its own."""
    view = Path(lib_value("PA_VAULT", home)) / VIEW
    (view / "days").mkdir(parents=True)
    (view / "stand-in-page.md").write_text("a stand-in line\n")
    (view / "days" / "2026-10-01.md").write_text("a stand-in day\n")
    return view


def lines_of(result: subprocess.CompletedProcess[str], marked: str) -> list[str]:
    return [line.strip() for line in result.stdout.splitlines() if marked in line]


def test_the_check_passes_with_no_view_named_and_the_vault_pull_only(stand_ins):
    env = a_devbox(stand_ins)

    result = stand_ins.run(DEPLOY / "check-vault-sync.sh", env=env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert lines_of(result, "FAIL") == []
    vault = lib_value("PA_VAULT", stand_ins.home)
    unit = lib_value("PA_VAULT_SYNC_UNIT", stand_ins.home)
    assert lines_of(result, "syncs pull-only") == [
        f"PASS  {vault} syncs pull-only, as expected with no view named: nothing written "
        "here reaches the owner's devices"
    ]
    assert lines_of(result, "is running") == [
        f"PASS  {unit} is running, since Mon 2026-10-26 03:00:00 CDT, after 0 restarts"
    ]
    assert lines_of(result, "may write") == [
        "PASS  pa-capture.service may write nothing in the vault copy",
        "PASS  pa-nightly.service may write nothing in the vault copy",
    ]
    assert len(lines_of(result, "PASS  the copy holds 1 files; the newest changed 20")) == 1
    assert lines_of(result, "SKIP") == ["SKIP  no view is named"]


def test_the_check_passes_with_a_view_named_and_the_vault_two_way(stand_ins):
    env = a_devbox(stand_ins, f'PA_VAULT_VIEW="{VIEW}"', mode="bidirectional")
    a_published_view(stand_ins.home)

    result = stand_ins.run(DEPLOY / "check-vault-sync.sh", env=env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert lines_of(result, "FAIL") == []
    assert len(lines_of(result, "syncs two-way, conflicts merged, as expected with a view")) == 1
    assert lines_of(result, "may write") == [
        "PASS  pa-capture.service may write the view's folder and nothing else in the vault copy",
        "PASS  pa-nightly.service may write the view's folder and nothing else in the vault copy",
    ]
    assert len(lines_of(result, "PASS  the copy holds 3 files; the newest changed 20")) == 1
    [view] = lines_of(result, "PASS  the view's folder holds 2 files; the newest changed 20")
    assert view.endswith("minutes ago")


@pytest.mark.parametrize(
    ("lines", "mode", "conflicts", "why"),
    [
        ((), "bidirectional", "merge", "syncs bidirectional, not pull-only"),
        ((f'PA_VAULT_VIEW="{VIEW}"',), "pull-only", "merge", "syncs pull-only, not two-way"),
        ((f'PA_VAULT_VIEW="{VIEW}"',), "mirror-remote", "merge", "syncs mirror-remote, not"),
        ((f'PA_VAULT_VIEW="{VIEW}"',), "bidirectional", "conflict", "strategy conflict, not merge"),
    ],
)
def test_the_check_fails_when_the_vault_doesnt_sync_in_the_mode_expected(
    stand_ins, lines: tuple[str, ...], mode: str, conflicts: str, why: str
):
    env = a_devbox(stand_ins, *lines, mode=mode, conflicts=conflicts)
    a_published_view(stand_ins.home)

    result = stand_ins.run(DEPLOY / "check-vault-sync.sh", env=env)

    assert result.returncode == 1
    [failure] = lines_of(result, "FAIL")
    assert why in failure


def test_the_check_fails_when_the_units_were_installed_before_the_view_was_named(stand_ins):
    """The units follow vault.env only when install-schedules.sh renders them."""
    view = f'PA_VAULT_VIEW="{VIEW}"'
    env = a_devbox(stand_ins, view, mode="bidirectional", units_rendered_with=())
    a_published_view(stand_ins.home)

    result = stand_ins.run(DEPLOY / "check-vault-sync.sh", env=env)

    assert result.returncode == 1
    assert lines_of(result, "FAIL") == [
        f"FAIL  {service} isn't fenced as vault.env says (run install-schedules.sh)"
        for service in SERVICES
    ]


@pytest.mark.parametrize(
    "now", [(), ('PA_VAULT_VIEW="Another stand-in view"',)], ids=["unset", "renamed"]
)
def test_the_check_fails_when_the_units_still_grant_a_folder_that_is_no_longer_the_view(
    stand_ins, now: tuple[str, ...]
):
    """The way back (#183, story 13): the view unset, and the units must follow."""
    was = (f'PA_VAULT_VIEW="{VIEW}"',)
    mode = "bidirectional" if now else "pull-only"
    env = a_devbox(stand_ins, *now, mode=mode, units_rendered_with=was)
    (Path(lib_value("PA_VAULT", stand_ins.home)) / "Another stand-in view").mkdir()

    result = stand_ins.run(DEPLOY / "check-vault-sync.sh", env=env)

    assert result.returncode == 1
    assert lines_of(result, "FAIL") == [
        f"FAIL  {service} isn't fenced as vault.env says (run install-schedules.sh)"
        for service in SERVICES
    ]


def test_units_that_arent_installed_yet_are_neither_a_pass_nor_a_failure(stand_ins):
    """The wizard checks the vault copy before it installs the schedules."""
    env = a_devbox(stand_ins)
    for unit in (stand_ins.root / "systemd").iterdir():
        unit.unlink()

    result = stand_ins.run(DEPLOY / "check-vault-sync.sh", env=env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert lines_of(result, "isn't installed") == [
        "SKIP  pa-capture.service isn't installed yet (install-schedules.sh)",
        "SKIP  pa-nightly.service isn't installed yet (install-schedules.sh)",
    ]


def test_the_check_fails_when_the_views_folder_isnt_in_the_copy(stand_ins):
    env = a_devbox(stand_ins, f'PA_VAULT_VIEW="{VIEW}"', mode="bidirectional")

    result = stand_ins.run(DEPLOY / "check-vault-sync.sh", env=env)

    assert result.returncode == 1
    assert lines_of(result, "FAIL") == [
        "FAIL  the view's folder isn't in the copy (install-schedules.sh makes it)"
    ]


def test_a_view_with_nothing_published_yet_is_counted_as_empty(stand_ins):
    env = a_devbox(stand_ins, f'PA_VAULT_VIEW="{VIEW}"', mode="bidirectional")
    (Path(lib_value("PA_VAULT", stand_ins.home)) / VIEW).mkdir()

    result = stand_ins.run(DEPLOY / "check-vault-sync.sh", env=env)

    assert result.returncode == 0, result.stdout + result.stderr
    assert lines_of(result, "view's folder holds") == ["PASS  the view's folder holds no files yet"]


def test_the_check_fails_on_a_views_folder_that_wont_do_without_printing_it(stand_ins):
    env = a_devbox(stand_ins, mode="bidirectional")
    vault_env(stand_ins.home, 'PA_VAULT_VIEW="../Stand-in view"')

    result = stand_ins.run(DEPLOY / "check-vault-sync.sh", env=env)

    assert result.returncode == 1
    assert any("climbs out of the vault" in line for line in lines_of(result, "FAIL"))
    assert "Stand-in" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("lines", "mode", "stale"),
    [
        ((), "pull-only", False),
        ((f'PA_VAULT_VIEW="{VIEW}"',), "bidirectional", False),
        ((f'PA_VAULT_VIEW="{VIEW}"',), "pull-only", True),
    ],
    ids=["no view", "a view", "a view half set up"],
)
def test_the_check_prints_no_name_or_line_of_any_file(
    stand_ins, lines: tuple[str, ...], mode: str, stale: bool
):
    """Counts and times only: never the view's folder, a file's name, a line of one, or the
    remote vault's name, whether the checks pass or fail."""
    env = a_devbox(stand_ins, *lines, mode=mode, units_rendered_with=() if stale else None)
    a_published_view(stand_ins.home)

    result = stand_ins.run(DEPLOY / "check-vault-sync.sh", env=env)

    assert result.returncode == (1 if stale else 0), result.stdout + result.stderr
    for kept_out in KEPT_OUT:
        assert kept_out not in result.stdout + result.stderr
