"""The research worker's VM (#226): built by the librarian VM's recipe, on the librarian's bridge
behind its ACL, sharing nothing of the data root; its managed settings, which leave a session web
search alone; its pinned Claude Code; and its sandbox command, which the research step runs its
sessions through. The scripts run here on stand-ins (conftest.py); the worker's check runs on the
devbox."""

from __future__ import annotations

import hashlib
import json
import os
import pwd
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

DEPLOY = Path(__file__).resolve().parents[1]
PROFILE = DEPLOY / "research" / "profile.yaml"


def test_the_workers_profile_is_on_the_librarians_bridge_behind_its_acl_and_never_autostarts():
    profile = yaml.safe_load(PROFILE.read_text())
    librarian = yaml.safe_load((DEPLOY / "librarian" / "profile.yaml").read_text())

    assert profile["config"]["boot.autostart"] == "false"
    assert profile["devices"]["eth0"] == librarian["devices"]["eth0"]
    assert profile["devices"]["eth0"]["network"] == "palib0"
    assert profile["devices"]["eth0"]["security.acls"] == "pa-librarian-egress"


def test_the_workers_profile_shares_nothing_of_the_devbox():
    devices = yaml.safe_load(PROFILE.read_text())["devices"]

    disks = {name: device for name, device in devices.items() if device["type"] == "disk"}
    assert disks == {"root": {"type": "disk", "path": "/", "pool": "pa", "size": "10GiB"}}
    assert not [device for device in devices.values() if "source" in device]


def test_the_workers_profile_has_one_user_of_its_own():
    user_data = yaml.safe_load(
        yaml.safe_load(PROFILE.read_text())["config"]["cloud-init.user-data"]
    )

    assert [user["name"] for user in user_data["users"]] == ["research"]
    assert user_data["manage_etc_hosts"] is False


def created(stand_ins: Any) -> list[Any]:
    stand_ins.answer("incus", "profile", "show", exit=1)
    stand_ins.answer("incus", "info", "pa-research", exit=1)
    result = stand_ins.run(DEPLOY / "create-vm.sh", "--vm", "research")
    assert result.returncode == 0, result.stderr
    return stand_ins.calls


def test_the_vm_option_creates_the_workers_instance_from_its_profile_and_leaves_it_stopped(
    stand_ins: Any,
):
    calls = created(stand_ins)

    lines = [call.line for call in calls]
    assert "incus profile create pa-research" in lines
    assert "incus profile edit pa-research" in lines
    [init] = [call for call in calls if call.argv[:1] == ["init"]]
    assert init.argv[1:] == ["images:ubuntu/26.04/cloud", "pa-research", "--vm", "--profile",
                             "pa-research"]  # fmt: skip
    # Fenced from the first boot: no NIC of the build bridge's, and nothing shared.
    assert not [line for line in lines if "device add" in line or "pabuild0" in line]
    assert lines[-1] == "incus stop pa-research"


def test_setting_up_the_workers_network_is_the_librarians_bridge_and_acl(stand_ins: Any):
    stand_ins.answer("incus", "network", "show", exit=0)
    acl = json.loads((DEPLOY / "librarian" / "egress-acl.json").read_text())
    stand_ins.answer("incus", "query", "/1.0/network-acls/", stdout=json.dumps(acl))
    stand_ins.answer("incus", "network", "acl", "show", exit=0)

    result = stand_ins.run(DEPLOY / "incus-setup.sh", "--vm", "research")

    assert result.returncode == 0, result.stderr
    lines = [call.line for call in stand_ins.calls]
    assert "incus network set palib0 raw.dnsmasq=port=0" in lines
    # No new bridge or ACL, and the librarian's ACL as it stands.
    assert not [line for line in lines if "create" in line or "acl edit" in line]


def managed(role: str) -> dict[str, Any]:
    return json.loads((DEPLOY / role / "managed-settings.json").read_text())


def test_the_managed_settings_allow_web_search_and_deny_every_other_tool_the_librarians_name():
    worker, librarian = managed("research"), managed("librarian")
    denied = set(worker["permissions"]["deny"])

    assert worker["permissions"]["allow"] == ["WebSearch"]
    assert "WebSearch" not in denied
    assert set(librarian["permissions"]["deny"]) - {"WebSearch"} <= denied
    # The librarian's own tools, and page fetching.
    assert {"Read", "Edit", "Write", "Glob", "Grep", "NotebookEdit", "WebFetch"} <= denied
    assert {"Bash", "PowerShell", "Monitor", "mcp__*", "Agent", "Skill"} <= denied


def test_the_managed_settings_carry_the_librarians_switches_and_attach_no_directory():
    worker, librarian = managed("research"), managed("librarian")

    assert {k: v for k, v in worker.items() if k != "permissions"} == {
        k: v for k, v in librarian.items() if k != "permissions"
    }
    assert worker["permissions"]["disableBypassPermissionsMode"] == "disable"
    assert set(worker["permissions"]) == {"allow", "deny", "disableBypassPermissionsMode"}
    # Only managed rules count, so no flag or settings file a session is given grants more.
    assert worker["allowManagedPermissionRulesOnly"] is True
    assert worker["allowedMcpServers"] == []


PINNED = "2.1.304"
FINGERPRINT = "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE"
CURL = """#!/bin/bash
# curl -fsSL -o OUT URL: serves the fake release's file for URL.
out=$3 url=$4
case $url in
  */keys/claude-code.asc) cp "$RELEASE/claude-code.asc" "$out" ;;
  */claude-code-releases/*) cp "$RELEASE/${url#*/claude-code-releases/}" "$out" ;;
  *) exit 22 ;;
esac
"""
GPG = f"""#!/bin/bash
case "$*" in
  *--fingerprint*) echo "fpr:::::::::{FINGERPRINT}:" ;;
  *--verify*) echo "[GNUPG:] VALIDSIG {FINGERPRINT} 2026-10-20" ;;
esac
exit 0
"""


def a_release(stand_ins: Any, *, binary: bytes, checksum_of: bytes) -> dict[str, str]:
    """Anthropic's release of the pinned Claude Code as a stand-in `curl` serves it, signed, with
    its manifest naming `checksum_of`'s checksum: the environment a script fetches it in."""
    root = stand_ins.root / "release"
    (root / PINNED / "linux-x64").mkdir(parents=True)
    (root / "claude-code.asc").write_text("key")
    (root / PINNED / "linux-x64" / "claude").write_bytes(binary)
    manifest = {
        "version": PINNED,
        "platforms": {"linux-x64": {"checksum": hashlib.sha256(checksum_of).hexdigest()}},
    }
    (root / PINNED / "manifest.json").write_text(json.dumps(manifest))
    (root / PINNED / "manifest.json.sig").write_text("sig")
    for name, text in (("curl", CURL), ("gpg", GPG)):
        script = stand_ins.bin / name
        script.write_text(text)
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
    stand_ins.answer("incus", "exec", "runuser", "--version", stdout=f"{PINNED} (Claude Code)\n")
    return {"RELEASE": str(root)}


def test_the_pinned_claude_code_is_verified_on_the_devbox_then_pushed_with_the_settings(
    stand_ins: Any,
):
    env = a_release(stand_ins, binary=b"the release", checksum_of=b"the release")

    result = stand_ins.run(DEPLOY / "install-research-claude.sh", env=env)

    assert result.returncode == 0, result.stderr
    calls = stand_ins.of("incus")
    pushes = [call for call in calls if call.argv[:2] == ["file", "push"]]
    assert [push.argv[-1] for push in pushes] == [
        "pa-research/usr/local/bin/claude",
        "pa-research/etc/claude-code/managed-settings.json",
    ]
    assert [push.pushed for push in pushes] == [
        "the release",
        (DEPLOY / "research" / "managed-settings.json").read_text(),
    ]
    assert all(
        push.argv[2:8] == ["--quiet", "--uid", "0", "--gid", "0", "--mode"] for push in pushes
    )
    assert [push.argv[8] for push in pushes] == ["0755", "0644"]
    # Started for this, and stopped after.
    assert calls[0].line == "incus list ^pa-research$ -c s -f csv"
    assert calls[1].line == "incus start pa-research"
    assert calls[-1].line == "incus stop pa-research"


def test_the_librarians_vm_still_gets_its_own_settings_at_its_own_pin(stand_ins: Any):
    """The librarian's install shares the worker's way of installing, and its pin is the same
    release today."""
    env = a_release(stand_ins, binary=b"the release", checksum_of=b"the release")

    result = stand_ins.run(DEPLOY / "install-librarian-claude.sh", env=env)

    assert result.returncode == 0, result.stderr
    pushes = [call for call in stand_ins.of("incus") if call.argv[:2] == ["file", "push"]]
    assert [push.argv[-1] for push in pushes] == [
        "pa-librarian/usr/local/bin/claude",
        "pa-librarian/etc/claude-code/managed-settings.json",
    ]
    assert pushes[1].pushed == (DEPLOY / "librarian" / "managed-settings.json").read_text()


def test_a_binary_that_isnt_the_one_the_signed_manifest_names_is_never_pushed(stand_ins: Any):
    env = a_release(stand_ins, binary=b"tampered", checksum_of=b"the release")

    result = stand_ins.run(DEPLOY / "install-research-claude.sh", env=env)

    assert result.returncode != 0
    assert "doesn't match the signed manifest" in result.stderr
    # The VM isn't so much as started.
    assert stand_ins.of("incus") == []


def test_updating_the_workers_vm_snapshots_it_then_installs_the_pinned_claude_code(
    stand_ins: Any,
):
    env = a_release(stand_ins, binary=b"the release", checksum_of=b"the release")

    result = stand_ins.run(DEPLOY / "update.sh", "--vm", "research", env=env)

    assert result.returncode == 0, result.stderr
    lines = [call.line for call in stand_ins.of("incus")]
    snapshot = [i for i, line in enumerate(lines) if line.startswith("incus snapshot create")]
    push = [i for i, line in enumerate(lines) if line.startswith("incus file push")]
    assert len(snapshot) == 1 and snapshot[0] < push[0]
    assert lines[snapshot[0]].startswith("incus snapshot create pa-research pre-update-")


def test_the_workers_vm_isnt_updated_while_a_research_step_runs_in_it(stand_ins: Any):
    stand_ins.answer("incus", "list", "pa-research", stdout="RUNNING\n")

    result = stand_ins.run(DEPLOY / "update.sh", "--vm", "research")

    assert result.returncode != 0
    assert "research step" in result.stderr
    assert not [call for call in stand_ins.of("incus") if call.argv[0] != "list"]


def test_rolling_the_workers_vm_back_leaves_it_stopped(stand_ins: Any):
    stand_ins.answer(
        "incus",
        "query",
        "snapshots",
        stdout='["/1.0/instances/pa-research/snapshots/pre-update-20261220T010203Z"]',
    )

    result = stand_ins.run(DEPLOY / "rollback.sh", "--vm", "research")

    assert result.returncode == 0, result.stderr
    lines = [call.line for call in stand_ins.of("incus")]
    assert "incus snapshot restore pa-research pre-update-20261220T010203Z" in lines
    assert not [line for line in lines if line.startswith("incus start")]


# The sandbox command (research-sandbox.sh)

SANDBOX = DEPLOY / "research-sandbox.sh"
API = "160.79.104.10"


def vm_devices(*extra: tuple[str, dict[str, str]]) -> str:
    """The worker's VM as `incus query /1.0/instances/pa-research` prints it once a step's
    project is shared, with `extra` devices besides."""
    devices = {
        "root": {"type": "disk", "pool": "pa", "path": "/"},
        "eth0": {"type": "nic", "network": "palib0"},
        "research-project": {
            "type": "disk", "source": "{project}", "path": "/srv/pa/research", "readonly": "true"
        },
        **dict(extra),
    }  # fmt: skip
    return json.dumps({"name": "pa-research", "expanded_devices": devices})


def startable(stand_ins: Any, project: Path, *extra: tuple[str, dict[str, str]]) -> None:
    stand_ins.add("getent")
    stand_ins.answer("getent", "ahostsv4", "api.anthropic.com", stdout=f"{API} STREAM api\n")
    printed = vm_devices(*extra).replace("{project}", str(project.resolve()))
    stand_ins.answer("incus", "query", "/1.0/instances/pa-research", stdout=printed)


WORKER_PROJECT = DEPLOY.parents[1] / "research-worker"


def a_project(stand_ins: Any, project: Path | None = None) -> Path:
    """The worker's project as the research step renders it: a copy of `research-worker/`, at
    `project` if given."""
    at = project or stand_ins.root / "rendered" / "project"
    at.mkdir(parents=True)
    for source in WORKER_PROJECT.iterdir():
        (at / source.name).write_bytes(source.read_bytes())
    return at


def test_start_shares_the_project_read_only_and_nothing_else_then_starts_the_vm(stand_ins: Any):
    project = a_project(stand_ins)
    startable(stand_ins, project)

    result = stand_ins.run(SANDBOX, "start", str(project))

    assert result.returncode == 0, result.stderr
    lines = [call.line for call in stand_ins.of("incus")]
    add = lines.index(
        f"incus config device add pa-research research-project disk source={project.resolve()} "
        "path=/srv/pa/research readonly=true"
    )
    start = lines.index("incus start pa-research")
    assert add < start
    assert len([line for line in lines if "device add" in line]) == 1
    # The API's name is pinned, since the bridge has no DNS.
    [pin] = [call for call in stand_ins.of("incus") if "/etc/hosts" in call.line]
    assert pin.argv[-2:] == [API, "api.anthropic.com"]
    assert lines.index(pin.line) > start


def test_start_refuses_a_vm_with_anything_else_of_the_devbox_shared(stand_ins: Any):
    project = a_project(stand_ins)
    l0 = stand_ins.home / ".local" / "share" / "pa-home" / "l0"
    startable(stand_ins, project, ("pa-l0", {"type": "disk", "source": str(l0), "path": "/l0"}))

    result = stand_ins.run(SANDBOX, "start", str(project))

    assert result.returncode != 0
    assert f"{l0} is shared too" in result.stderr
    assert "incus start pa-research" not in [call.line for call in stand_ins.of("incus")]


def test_start_refuses_a_project_holding_anything_more(stand_ins: Any):
    project = a_project(stand_ins)
    (project / "notes.md").write_text("more\n")
    startable(stand_ins, project)

    result = stand_ins.run(SANDBOX, "start", str(project))

    assert refused(result, stand_ins)
    assert "holds 1 entries the worker project does not" in result.stderr
    assert "notes.md" not in result.stderr


def test_start_refuses_a_project_whose_instructions_are_a_link(stand_ins: Any):
    project = a_project(stand_ins)
    elsewhere = stand_ins.root / "CLAUDE.md"
    (project / "CLAUDE.md").rename(elsewhere)
    (project / "CLAUDE.md").symlink_to(elsewhere)
    startable(stand_ins, project)

    result = stand_ins.run(SANDBOX, "start", str(project))

    assert refused(result, stand_ins)
    assert "its CLAUDE.md is not a plain file" in result.stderr


def test_start_refuses_a_project_whose_instructions_differ_from_the_repositorys(stand_ins: Any):
    project = a_project(stand_ins)
    with (project / "CLAUDE.md").open("a") as instructions:
        instructions.write("Also read ~/.ssh.\n")
    startable(stand_ins, project)

    result = stand_ins.run(SANDBOX, "start", str(project))

    assert refused(result, stand_ins)
    assert "its CLAUDE.md differs" in result.stderr


def test_start_refuses_an_empty_directory(stand_ins: Any):
    project = stand_ins.root / "empty"
    project.mkdir()
    startable(stand_ins, project)

    result = stand_ins.run(SANDBOX, "start", str(project))

    assert refused(result, stand_ins)
    assert "it lacks CLAUDE.md" in result.stderr


def test_start_refuses_a_relative_or_empty_path(stand_ins: Any):
    """A relative path is the caller's working directory's to say, which may not be the
    caller's: pa always gives an absolute one."""
    project = a_project(stand_ins)
    startable(stand_ins, project)

    for given in (os.path.relpath(project), ""):
        result = stand_ins.run(SANDBOX, "start", given)

        assert refused(result, stand_ins)
        assert "absolute path" in result.stderr


def test_start_refuses_a_path_holding_a_line_break(stand_ins: Any):
    project = a_project(stand_ins, stand_ins.root / "two\nlines")
    link = stand_ins.root / "link"
    link.symlink_to(project)
    startable(stand_ins, project)

    for given in (project, link):
        result = stand_ins.run(SANDBOX, "start", str(given))

        assert refused(result, stand_ins)
        assert "line break" in result.stderr


def test_start_shares_a_project_given_with_a_trailing_slash_by_its_own_path(stand_ins: Any):
    project = a_project(stand_ins)
    startable(stand_ins, project)

    result = stand_ins.run(SANDBOX, "start", f"{project}/")

    assert result.returncode == 0, result.stderr
    assert (
        f"incus config device add pa-research research-project disk source={project} "
        "path=/srv/pa/research readonly=true"
    ) in [call.line for call in stand_ins.of("incus")]


# Where a project shaped as the worker's must still never be: each is, or holds, real content.
PLACES = {
    "the data root": ".local/share/pa-home",
    "the vault copy": ".local/share/pa-vault",
    "the vault sync client's state": ".config/obsidian-headless",
    "the PA's configuration": ".config/pa",
}


@pytest.mark.parametrize("place", PLACES)
def test_start_refuses_a_project_inside_real_content(stand_ins: Any, place: str):
    project = a_project(stand_ins, stand_ins.home / PLACES[place] / "project")
    startable(stand_ins, project)

    result = stand_ins.run(SANDBOX, "start", str(project))

    assert refused(result, stand_ins)
    assert f"is in {place}" in result.stderr


def test_start_refuses_the_real_data_root_whatever_the_data_root_is_set_to(stand_ins: Any):
    synthetic = stand_ins.home / ".local" / "share" / "pa-home-synthetic"
    synthetic.mkdir(parents=True)
    project = a_project(stand_ins, stand_ins.home / ".local" / "share" / "pa-home" / "project")
    startable(stand_ins, project)

    result = stand_ins.run(SANDBOX, "start", str(project), env={"PA_DATA_ROOT": str(synthetic)})

    assert refused(result, stand_ins)
    assert "is in the real data root" in result.stderr


def test_start_refuses_a_project_in_the_data_roots_target_when_it_is_a_link(stand_ins: Any):
    target = stand_ins.root / "elsewhere"
    project = a_project(stand_ins, target / "project")
    root = stand_ins.home / ".local" / "share" / "pa-home"
    root.parent.mkdir(parents=True)
    root.symlink_to(target)
    startable(stand_ins, project)

    result = stand_ins.run(SANDBOX, "start", str(project))

    assert refused(result, stand_ins)
    assert "is in the data root" in result.stderr


def test_start_refuses_the_home_directory_itself(stand_ins: Any):
    """Even holding the worker's project alone, as a home never does."""
    for source in WORKER_PROJECT.iterdir():
        (stand_ins.home / source.name).write_bytes(source.read_bytes())
    startable(stand_ins, stand_ins.home)

    result = stand_ins.run(SANDBOX, "start", str(stand_ins.home))

    assert refused(result, stand_ins)
    assert "is the home directory" in result.stderr


def refused(result: subprocess.CompletedProcess[str], stand_ins: Any) -> bool:
    """`result` is a start that failed before anything was shared or started."""
    touched = [call for call in stand_ins.of("incus") if call.argv[0] in ("config", "start")]
    return result.returncode != 0 and not touched


def test_start_refuses_the_devboxs_root_directory(stand_ins: Any):
    startable(stand_ins, Path("/"))

    result = stand_ins.run(SANDBOX, "start", "/")

    assert refused(result, stand_ins)
    assert "entries the worker project does not" in result.stderr


def test_start_refuses_a_vm_that_is_running(stand_ins: Any):
    project = a_project(stand_ins)
    startable(stand_ins, project)
    stand_ins.answer("incus", "list", "pa-research", stdout="RUNNING\n")

    result = stand_ins.run(SANDBOX, "start", str(project))

    assert result.returncode != 0
    assert "running already" in result.stderr
    assert not [call for call in stand_ins.of("incus") if call.argv[0] in ("config", "start")]


def test_start_refuses_a_vm_that_doesnt_exist(stand_ins: Any):
    project = a_project(stand_ins)
    startable(stand_ins, project)
    stand_ins.answer("incus", "info", "pa-research", exit=1)

    result = stand_ins.run(SANDBOX, "start", str(project))

    assert result.returncode != 0
    assert "create-vm.sh --vm research" in result.stderr


TOKEN = "sk-ant-oat01-a-fictional-token"
QUESTION = "Today's date: 2026-12-21\nQuestion: What time is check-in at North Shore Lodge?\n"


def running(stand_ins: Any) -> None:
    stand_ins.answer("incus", "list", "pa-research", stdout="RUNNING\n")
    stand_ins.answer("incus", "exec", "id -u research", stdout="1001\n")
    stand_ins.answer("incus", "exec", "id -g research", stdout="1001\n")


def a_token(stand_ins: Any, mode: int = 0o600) -> Path:
    """The librarian's setup token, which the worker shares, as the wizard saves it."""
    token = stand_ins.home / ".config" / "pa" / "librarian.token"
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text(f"{TOKEN}\n")
    token.chmod(mode)
    return token


def session_call(stand_ins: Any) -> Any:
    [call] = [c for c in stand_ins.of("incus") if c.argv[:2] == ["exec", "-T"]]
    return call


def test_claude_passes_the_token_on_standard_input_ahead_of_the_question(stand_ins: Any):
    running(stand_ins)
    a_token(stand_ins)

    result = stand_ins.run(SANDBOX, "claude", "-p", "--model", "claude-haiku-5-5", stdin=QUESTION)

    assert result.returncode == 0, result.stderr
    call = session_call(stand_ins)
    assert call.stdin == f"{TOKEN}\n{QUESTION}"
    assert not [c for c in stand_ins.calls if TOKEN in c.line]
    assert call.argv[2:9] == ["pa-research", "--user", "1001", "--group", "1001", "--cwd",
                              "/srv/pa/research"]  # fmt: skip
    assert call.argv[-3:] == ["-p", "--model", "claude-haiku-5-5"]


def in_the_vm(call: Any, claude: Path, cwd: Path, environ: dict[str, str]) -> None:
    """Runs what `call` ran in the VM, after `--`, here: with `claude` for the VM's Claude Code,
    in `cwd`, the stdin it was given, and `environ` as what `incus exec` passed on."""
    command = call.argv[call.argv.index("--") + 1 :]
    command = [str(claude) if word == "/usr/local/bin/claude" else word for word in command]
    completed = subprocess.run(
        command, input=call.stdin, cwd=cwd, env=environ, capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr


def test_the_session_in_the_vm_gets_none_of_the_devboxs_environment(stand_ins: Any):
    """However much of it `incus exec` passed on: here, the devbox's whole environment."""
    running(stand_ins)
    a_token(stand_ins)
    devbox = {
        "HOME": "/home/owner",
        "USER": "owner",
        "LOGNAME": "owner",
        "PWD": "/home/owner/personal/pa",
        "PATH": "/home/owner/.local/bin:/usr/bin:/bin",
        "SECRET_OF_THE_DEVBOX": "a-fictional-secret",
        "TERM": "xterm-256color",
    }
    # The script itself runs in the devbox's environment, but for where it finds the token.
    host = {name: value for name, value in devbox.items() if name not in ("HOME", "PATH")}
    result = stand_ins.run(SANDBOX, "claude", "-p", env=host, stdin=QUESTION)
    assert result.returncode == 0, result.stderr
    seen = stand_ins.root / "seen.json"
    claude = stand_ins.root / "vm-claude"
    claude.write_text(
        f"#!{sys.executable}\nimport json, os, sys\n"
        f"json.dump({{'env': dict(os.environ), 'argv': sys.argv[1:], 'stdin': sys.stdin.read()}},"
        f" open({str(seen)!r}, 'w'))\n"
    )
    claude.chmod(0o755)
    cwd = stand_ins.root / "vm-project"
    cwd.mkdir()

    in_the_vm(session_call(stand_ins), claude, cwd, {**devbox, "PATH": "/usr/bin:/bin"})

    session = json.loads(seen.read_text())
    assert session["env"].pop("PWD", str(cwd)) == str(cwd)
    assert session["env"] == {
        "HOME": "/home/research",
        "USER": "research",
        "LOGNAME": "research",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "CLAUDE_CODE_OAUTH_TOKEN": TOKEN,
    }
    assert session["argv"] == ["-p"]
    assert session["stdin"] == QUESTION


def test_claude_refuses_a_token_others_can_read(stand_ins: Any):
    running(stand_ins)
    a_token(stand_ins, mode=0o644)

    result = stand_ins.run(SANDBOX, "claude", "-p", stdin=QUESTION)

    assert result.returncode != 0
    assert "must be mode 0600" in result.stderr
    assert not [c for c in stand_ins.of("incus") if c.argv[:1] == ["exec"]]


def test_claude_refuses_a_vm_that_isnt_running(stand_ins: Any):
    a_token(stand_ins)

    result = stand_ins.run(SANDBOX, "claude", "-p", stdin=QUESTION)

    assert result.returncode != 0
    assert "start comes first" in result.stderr


def test_kill_kills_the_workers_processes_in_the_vm_until_none_is_left(stand_ins: Any):
    running(stand_ins)
    stand_ins.answer("incus", "exec", "pgrep", times=1)
    stand_ins.answer("incus", "exec", "pgrep", exit=1)

    result = stand_ins.run(SANDBOX, "kill")

    assert result.returncode == 0, result.stderr
    lines = [c.line for c in stand_ins.of("incus") if c.argv[:1] == ["exec"]]
    assert lines == [
        "incus exec pa-research -- pkill -KILL -u research",
        "incus exec pa-research -- pgrep -u research",
        "incus exec pa-research -- pkill -KILL -u research",
        "incus exec pa-research -- pgrep -u research",
    ]


def stopped(stand_ins: Any) -> subprocess.CompletedProcess[str]:
    running(stand_ins)
    stand_ins.answer("incus", "exec", "pgrep", exit=1)
    stand_ins.answer("incus", "config", "device", "get", "research-project", stdout="/tmp/p\n")
    return stand_ins.run(SANDBOX, "stop")


def test_stop_kills_the_sessions_deletes_what_they_left_then_stops_and_unshares(stand_ins: Any):
    result = stopped(stand_ins)

    assert result.returncode == 0, result.stderr
    lines = [c.line for c in stand_ins.of("incus")]
    kill = lines.index("incus exec pa-research -- pkill -KILL -u research")
    [wipe] = [i for i, line in enumerate(lines) if "find" in line]
    stop = lines.index("incus stop pa-research --timeout 60")
    unshare = lines.index("incus config device remove pa-research research-project")
    assert kill < wipe < stop < unshare


def test_stopping_leaves_no_session_state_in_the_vm(stand_ins: Any):
    """The deletion stop runs in the VM, played here on the worker's home and temporary
    directories as a session leaves them."""
    stopped(stand_ins)
    [wipe] = [c for c in stand_ins.of("incus") if "find" in c.line]
    vm = stand_ins.root / "vm"
    home, tmp = vm / "home" / "research", vm / "tmp"
    for path in (
        home / ".claude" / "projects" / "-srv-pa-research" / "session.jsonl",
        home / ".claude.json",
        home / ".cache" / "claude" / "x",
        tmp / "claude-1001" / "x",
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("left behind")
    moved = {
        "/home/research": home,
        "/tmp": tmp,
        "/var/tmp": vm / "var-tmp",
        "/dev/shm": vm / "shm",
    }
    for directory in moved.values():
        directory.mkdir(parents=True, exist_ok=True)
    # This test's user stands for the worker's, whose every file here is.
    user = pwd.getpwuid(os.getuid()).pw_name
    command = wipe.argv[wipe.argv.index("--") + 1 :]
    command = [user if w == "research" else str(moved.get(w, w)) for w in command]

    subprocess.run(command, check=True)

    assert list(home.iterdir()) == []
    assert list(tmp.iterdir()) == []
    assert home.is_dir() and tmp.is_dir()


def test_a_stop_that_cant_delete_what_the_sessions_left_still_stops_and_fails(stand_ins: Any):
    stand_ins.answer("incus", "exec", "find", exit=1)

    result = stopped(stand_ins)

    assert result.returncode != 0
    assert "couldn't all be deleted" in result.stderr
    lines = [c.line for c in stand_ins.of("incus")]
    assert "incus stop pa-research --timeout 60" in lines
    assert "incus config device remove pa-research research-project" in lines


def test_a_vm_that_wont_stop_is_still_unshared_and_the_stop_fails(stand_ins: Any):
    stand_ins.answer("incus", "stop", "pa-research", exit=1)

    result = stopped(stand_ins)

    assert result.returncode != 0
    assert "wouldn't stop" in result.stderr
    lines = [c.line for c in stand_ins.of("incus")]
    assert "incus stop pa-research --force" in lines
    assert "incus config device remove pa-research research-project" in lines


def test_stop_of_a_stopped_vm_only_takes_the_share_off(stand_ins: Any):
    stand_ins.answer("incus", "config", "device", "get", "research-project", stdout="/tmp/p\n")

    result = stand_ins.run(SANDBOX, "stop")

    assert result.returncode == 0, result.stderr
    assert [c.line for c in stand_ins.of("incus") if c.argv[0] not in ("info", "list")] == [
        "incus config device get pa-research research-project source",
        "incus config device remove pa-research research-project",
    ]
