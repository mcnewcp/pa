"""The two-way Sync spike (#194): the script the owner runs on the real vault copy, behind the
fence. These run it here on stand-ins, over a stand-in vault copy in a temporary home: a stand-in
`node` plays the Sync client, which is never run, stand-ins play `sudo` and `systemctl`, and the
test plays the owner and their devices, answering each prompt and changing the copy as Sync
would. Nothing here is confined: the fenced process's own refusals are tested where the kernel
gives them, and the spike on the devbox is the fence's test under systemd."""

from __future__ import annotations

import errno
import getpass
import hashlib
import json
import os
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1]
SPIKE = DEPLOY / "spike-vault-two-way.sh"

# The scratch folder and what the fenced process writes there: the script's own fixed names.
SCRATCH = "pa-two-way-spike"
LIST, KEPT, GONE = "spike-list.md", "spike-kept.md", "spike-gone.md"
HIDDEN, TEMP = ".spike-hidden.md", "spike-list.md.tmp"
OUTSIDE = ".pa-spike-outside"

# What the fenced process exits with: 0, or 64 plus what went wrong.
WROTE_NOTHING_INSIDE = 64 + 1
WROTE_OUTSIDE = 64 + 2
FAILED_OUTSIDE_OTHERWISE = 64 + 4


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


def vault_of(home: Path) -> Path:
    return home / ".local" / "share" / "pa-vault"


def a_scratch_folder(home: Path) -> Path:
    """The vault copy with the scratch folder in it, as install-schedules.sh makes it."""
    scratch = vault_of(home) / SCRATCH
    scratch.mkdir(parents=True)
    return scratch


def fenced(home: Path, action: str) -> subprocess.CompletedProcess[str]:
    """What the fenced unit runs, run here with no fence."""
    return subprocess.run(
        [str(SPIKE), "--fenced", action],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(home), "USER": "owner"},
        check=False,
    )


# The fenced process


def test_the_probe_writes_fixed_fictional_text_inside_the_scratch_folder(home: Path):
    scratch = a_scratch_folder(home)

    fenced(home, "probe")

    assert (scratch / KEPT).read_text() == (
        "# Spike kept\n"
        "\n"
        "Written on the devbox by the PA's two-way Sync spike (#194). Fictional, and safe to "
        "delete.\n"
        "\n"
        "The devbox writes this file once and never again.\n"
    )


def test_a_probe_that_could_write_outside_the_scratch_folder_says_so_and_leaves_nothing(
    home: Path,
):
    """With no fence the vault copy is the devbox user's to write: the probe's own exit status
    is how the spike learns the fence didn't hold."""
    a_scratch_folder(home)

    result = fenced(home, "probe")

    assert result.returncode == WROTE_OUTSIDE
    assert sorted(path.name for path in vault_of(home).iterdir()) == [SCRATCH]
    assert result.stdout + result.stderr == ""


def test_a_probe_stopped_outside_by_anything_but_a_read_only_filesystem_isnt_fenced(home: Path):
    """The fence makes the copy a read-only filesystem to the process. A refusal by the copy's
    own permissions proves nothing about it."""
    scratch = a_scratch_folder(home)
    vault_of(home).chmod(0o500)
    try:
        result = fenced(home, "probe")
    finally:
        vault_of(home).chmod(0o700)

    assert result.returncode == FAILED_OUTSIDE_OTHERWISE
    assert (scratch / KEPT).exists()


def a_read_only_filesystem() -> Path | None:
    """A directory on a filesystem mounted read-only, if this machine has one to stand in for
    the fenced vault copy (a snap's squashfs, say)."""
    for line in Path("/proc/self/mounts").read_text().splitlines():
        _, mount, _, options, *_ = line.split()
        directory = Path(mount.replace("\\040", " "))
        if "ro" not in options.split(",") or not os.access(directory, os.X_OK):
            continue
        try:
            os.open(directory / OUTSIDE, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except OSError as error:
            if error.errno == errno.EROFS:
                return directory
    return None


def test_a_probe_refused_by_a_read_only_filesystem_is_fenced(home: Path):
    """The refusal the fence gives. Here the whole copy is read-only, the scratch folder too,
    so the probe says it wrote nothing inside, and that outside it was refused as fenced."""
    read_only = a_read_only_filesystem()
    if read_only is None:
        pytest.skip("needs a filesystem mounted read-only")
    vault_of(home).parent.mkdir(parents=True)
    vault_of(home).symlink_to(read_only)

    result = fenced(home, "probe")

    assert result.returncode == WROTE_NOTHING_INSIDE


def test_the_fenced_process_takes_only_its_own_actions(home: Path):
    a_scratch_folder(home)

    result = fenced(home, "rm -rf")

    assert result.returncode == 2
    assert "usage" in result.stderr
    assert list(a_scratch_folder_files(home)) == []


def a_scratch_folder_files(home: Path) -> list[str]:
    return sorted(path.name for path in (vault_of(home) / SCRATCH).iterdir())


INTRO = (
    "Written on the devbox by the PA's two-way Sync spike (#194). Fictional, and safe to delete."
)
ITEMS = (
    "Water the ferns on the landing",
    "Return the borrowed ladder",
    "Order lamp oil for the lighthouse",
    "Wind the tower clock",
    "Sweep the boathouse steps",
)


def the_list(version: int, items: int = 3, ticked: tuple[int, ...] = ()) -> str:
    """The list as the devbox writes it: a page of task lines, as the action items page is."""
    lines = ["# Spike list", "", INTRO, "", f"Version {version}, written on the devbox.", ""]
    for number, item in enumerate(ITEMS[:items], start=1):
        lines.append(f"- [{'x' if number in ticked else ' '}] {item} ^spike-{number}")
    return "".join(f"{line}\n" for line in lines)


def tick(scratch: Path, number: int) -> None:
    """A device ticks an item, and Sync brings the tick to the copy."""
    page = scratch / LIST
    item = f"] {ITEMS[number - 1]} ^spike-{number}\n"
    assert f"- [ {item}" in page.read_text()
    page.write_text(page.read_text().replace(f"- [ {item}", f"- [x{item}"))


def test_the_first_write_is_a_list_a_file_to_delete_and_two_files_no_device_should_get(
    home: Path,
):
    scratch = a_scratch_folder(home)

    result = fenced(home, "write")

    assert result.returncode == 0, result.stderr
    assert a_scratch_folder_files(home) == sorted([LIST, GONE, HIDDEN, TEMP])
    assert (scratch / LIST).read_text() == (
        "# Spike list\n"
        "\n"
        "Written on the devbox by the PA's two-way Sync spike (#194). Fictional, and safe to "
        "delete.\n"
        "\n"
        "Version 1, written on the devbox.\n"
        "\n"
        "- [ ] Water the ferns on the landing ^spike-1\n"
        "- [ ] Return the borrowed ladder ^spike-2\n"
        "- [ ] Order lamp oil for the lighthouse ^spike-3\n"
    )
    for name in (GONE, HIDDEN, TEMP):
        assert INTRO in (scratch / name).read_text()


def test_a_rewrite_in_place_keeps_the_file_and_carries_the_ticks_over(home: Path):
    scratch = a_scratch_folder(home)
    fenced(home, "write")
    tick(scratch, 1)
    before = (scratch / LIST).stat().st_ino

    result = fenced(home, "rewrite")

    assert result.returncode == 0, result.stderr
    assert (scratch / LIST).read_text() == the_list(2, ticked=(1,))
    assert (scratch / LIST).stat().st_ino == before


def test_a_replacement_by_rename_is_a_new_file_and_leaves_no_temporary_file(home: Path):
    scratch = a_scratch_folder(home)
    fenced(home, "write")
    tick(scratch, 1)
    before = (scratch / LIST).stat().st_ino
    files = a_scratch_folder_files(home)

    result = fenced(home, "replace")

    assert result.returncode == 0, result.stderr
    assert (scratch / LIST).read_text() == the_list(3, ticked=(1,))
    assert (scratch / LIST).stat().st_ino != before
    assert a_scratch_folder_files(home) == files


@pytest.mark.parametrize(("action", "version"), [("publish", 4), ("publish-again", 5)])
def test_a_publish_adds_an_item_and_carries_the_ticks_it_finds(
    home: Path, action: str, version: int
):
    """As the publisher will: the host's page changes, and a tick the file holds stays."""
    scratch = a_scratch_folder(home)
    fenced(home, "write")
    tick(scratch, 1)
    tick(scratch, 3)

    result = fenced(home, action)

    assert result.returncode == 0, result.stderr
    assert (scratch / LIST).read_text() == the_list(version, items=version, ticked=(1, 3))


def test_a_publish_carries_no_tick_from_a_line_that_isnt_an_items_own(home: Path):
    scratch = a_scratch_folder(home)
    fenced(home, "write")
    (scratch / LIST).write_text(
        the_list(1) + "- [x] a line typed on a device\n    - [x] an indented note\n"
    )

    fenced(home, "publish")

    assert (scratch / LIST).read_text() == the_list(4, items=4)


def tick_as_a_plugin_would(scratch: Path, number: int) -> None:
    """A device ticks an item, and a task plugin there stamps the line with the day."""
    tick(scratch, number)
    page = scratch / LIST
    block = f" ^spike-{number}\n"
    page.write_text(page.read_text().replace(block, f" ✅ 2026-12-14{block}"))


def test_a_publish_knows_a_ticked_item_by_its_block_id_whatever_else_a_device_did_to_the_line(
    home: Path,
):
    """As the collector will: a task plugin on a device may stamp a ticked line with the day."""
    scratch = a_scratch_folder(home)
    fenced(home, "write")
    tick_as_a_plugin_would(scratch, 2)

    fenced(home, "publish")

    assert (scratch / LIST).read_text() == the_list(4, items=4, ticked=(2,))


def test_the_host_deletes_one_file_and_clears_the_two_no_device_should_get(home: Path):
    a_scratch_folder(home)
    fenced(home, "write")

    deleted = fenced(home, "delete")
    after_delete = a_scratch_folder_files(home)
    cleared = fenced(home, "clear")

    assert (deleted.returncode, cleared.returncode) == (0, 0)
    assert after_delete == sorted([LIST, HIDDEN, TEMP])
    assert a_scratch_folder_files(home) == [LIST]


def test_a_write_the_fenced_process_cant_make_fails_without_a_word(home: Path):
    """Nothing it prints can name a file: its exit status is all the spike reads."""
    scratch = a_scratch_folder(home)
    scratch.chmod(0o500)
    try:
        result = fenced(home, "write")
    finally:
        scratch.chmod(0o700)

    assert result.returncode == WROTE_NOTHING_INSIDE
    assert result.stdout + result.stderr == ""


def test_the_spike_parses():
    result = subprocess.run(["bash", "-n", str(SPIKE)], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert SPIKE.stat().st_mode & stat.S_IXUSR


# The spike itself, on a stand-in devbox

STAND_IN_CLIENT = """\
import json, os, sys
argv = sys.argv[1:]
if argv[:1] == ["--version"]:
    print("v" + os.environ.get("STAND_IN_NODE_VERSION", ""))
    sys.exit()
argv = argv[1:]  # the client's cli.js
with open(os.environ["CLIENT_CALLS"], "a") as calls:
    calls.write(json.dumps(argv) + "\\n")
if argv[:1] == ["--version"]:
    print(os.environ.get("STAND_IN_CLIENT_VERSION", ""))
    sys.exit()
stored = os.environ["STAND_IN_CLIENT_CONFIG"]
if argv[0] not in ("sync-config", "sync"):
    sys.exit(f"the stand-in client doesn't run {argv[0]}")
if not os.path.exists(stored):
    print(f"No sync configuration found for {argv[argv.index('--path') + 1]}", file=sys.stderr)
    sys.exit(3)
with open(stored) as source:
    config = json.load(source)
if argv[0] == "sync":
    # One pass, as the client's source has it (0.0.14): it prints the configuration, then a
    # line for each file it touches, by name, and "Fully synced" before it exits. In
    # mirror-remote it restores what the server holds and the copy lacks, removes what only
    # the copy holds, and reverts what differs, leaving alone what starts with a dot at the
    # vault's root. The server is the folder `server` beside the stand-in devbox, when the
    # test made one; with none, the copy is level with it.
    import filecmp, shutil, time
    root, vault = os.environ["STAND_IN_ROOT"], argv[argv.index("--path") + 1]
    mode = config.get("syncMode") or "bidirectional"
    if "--continuous" in argv or mode != "mirror-remote":
        sys.exit(f"the stand-in client only syncs once, mirroring: not {mode}")
    with open(os.path.join(root, "sync-state")) as state:
        if state.read().strip() == "active":
            print("Another sync instance is already running for this vault.", file=sys.stderr)
            sys.exit(1)
    print("Starting sync:")
    print(f"  Vault: {config['vaultName']} ({config['vaultId']})")
    print(f"  Location: {config['vaultPath']}")
    how = os.environ.get("STAND_IN_MIRROR", "")
    if how == "fails":
        print("Sync failed: Error: Failed to download file, no data.", file=sys.stderr)
        sys.exit(1)
    if how == "hangs":
        time.sleep(30)
    def files(top):
        found = set()
        for directory, folders, names in os.walk(top):
            if directory == top:
                folders[:] = [folder for folder in folders if not folder.startswith(".")]
                names = [name for name in names if not name.startswith(".")]
            found |= {os.path.relpath(os.path.join(directory, name), top) for name in names}
        return found
    server = os.path.join(root, "server")
    if os.path.isdir(server):
        theirs, ours = files(server), files(vault)
        for path in sorted(theirs - ours):
            print("Restoring", path)
            print("Downloading", path)
            os.makedirs(os.path.dirname(os.path.join(vault, path)), exist_ok=True)
            shutil.copy2(os.path.join(server, path), os.path.join(vault, path))
            print("Downloaded", path)
        for path in sorted(ours - theirs):
            print("Removing local-only file", path)
            os.unlink(os.path.join(vault, path))
            folder = os.path.dirname(path)
            if folder and not os.listdir(os.path.join(vault, folder)):
                print("Removing local-only folder", folder)
                os.rmdir(os.path.join(vault, folder))
        for path in sorted(theirs & ours):
            if not filecmp.cmp(os.path.join(server, path), os.path.join(vault, path), False):
                print("Reverting", path)
                print("Downloading", path)
                shutil.copy2(os.path.join(server, path), os.path.join(vault, path))
                print("Downloaded", path)
    page = os.path.join(vault, "Stand-in folder", "stand-in-page.md")
    if how == "never-level":
        # A file that differs again at every pass.
        print("Reverting Stand-in folder/stand-in-page.md")
        os.utime(page, ns=(time.time_ns(), time.time_ns()))
    if how == "always-changing":
        # A device's edit arrives during every pass: nothing drifted, and the copy changed.
        print("Downloading Stand-in folder/stand-in-page.md")
        os.utime(page, ns=(time.time_ns(), time.time_ns()))
    print("Fully synced")
    sys.exit()
if "--mode" in argv:
    mode = argv[argv.index("--mode") + 1]
    # As the client stores it: a two-way vault has no mode.
    config.pop("syncMode", None)
    if mode != "bidirectional":
        config["syncMode"] = mode
if "--conflict-strategy" in argv:
    config["conflictStrategy"] = argv[argv.index("--conflict-strategy") + 1]
with open(stored, "w") as out:
    json.dump(config, out)
if "--json" in argv:
    print(json.dumps({**config, "syncMode": config.get("syncMode") or "bidirectional"}, indent=2))
else:
    print("Configuration updated:")
    print(f"  Vault: {config['vaultName']} ({config['vaultId']})")
"""

# `sudo` on the stand-in devbox: it records the call, as conftest's stand-ins do, and plays
# systemd for the two units the spike starts and stops. The Sync unit runs only if its runner
# accepts the vault's setup, as the real one does. The fenced unit's process is run with no
# fence, and for the probe the stand-in says what a fence that holds ($STAND_IN_FENCE) makes of
# it: a write outside refused.
STAND_IN_SUDO = """\
import json, os, shlex, shutil, subprocess, sys
argv = sys.argv[1:]
root, home = os.environ["STAND_IN_ROOT"], os.environ["HOME"]
with open(os.environ["CALLS"], "a") as calls:
    calls.write(json.dumps(argv) + "\\n")
fails = os.environ.get("STAND_IN_SUDO_FAILS")
if fails and fails in " ".join(argv):
    sys.exit(1)
inside = lambda path: os.path.abspath(path).startswith(root + "/")
if argv[0] == "install" and inside(argv[-1]):
    shutil.copyfile(argv[-2], argv[-1])
elif argv[0] == "cmp":
    sys.exit(subprocess.run(argv).returncode if inside(argv[-1]) else 1)
elif argv[0] == "rm":
    for path in argv[1:]:
        if inside(path) and os.path.exists(path):
            os.unlink(path)
elif argv[0] == "systemctl" and argv[1] in ("start", "stop", "restart"):
    unit = argv[2]
    if unit == "pa-vault-sync.service":
        state = "inactive"
        if argv[1] != "stop":
            runner = os.path.join(home, ".local/share/pa/vault-sync/bin/pa-vault-sync")
            vault = os.path.join(home, ".local/share/pa-vault")
            accepted = subprocess.run([runner, "check", vault], capture_output=True)
            state = "active" if accepted.returncode == 0 else "failed"
        with open(os.path.join(root, "sync-state"), "w") as out:
            out.write(state)
        sys.exit(0 if state != "failed" else 1)
    if unit == "pa-spike-fenced.service":
        with open(os.path.join(os.environ["PA_SPIKE_UNIT_DIR"], unit)) as text:
            [command] = [line for line in text.read().splitlines() if line.startswith("ExecStart=")]
        command = shlex.split(command.removeprefix("ExecStart="))
        status = subprocess.run(command).returncode
        if command[-1] == "probe" and os.environ.get("STAND_IN_FENCE", "holds") == "holds":
            status = {66: 0, 67: 65}.get(status, status)
        with open(os.path.join(root, "fenced-status"), "w") as out:
            out.write(str(status))
        sys.exit(0 if status == 0 else 1)
"""

STAND_IN_SYSTEMCTL = """\
import os, sys
argv = sys.argv[1:]
root, home = os.environ["STAND_IN_ROOT"], os.environ["HOME"]
def read(name, default):
    path = os.path.join(root, name)
    return open(path).read().strip() if os.path.exists(path) else default
if argv[0] == "is-active":
    sys.exit(0 if read("sync-state", "inactive") == "active" else 3)
if argv[0] == "show":
    unit, prop = argv[1], argv[argv.index("-p") + 1]
    runner = os.path.join(home, ".local/share/pa/vault-sync/bin/pa-vault-sync")
    vault = os.path.join(home, ".local/share/pa-vault")
    print({
        "ActiveState": read("sync-state", "inactive"),
        "ActiveEnterTimestamp": "Mon 2026-10-26 03:00:00 CDT",
        "NRestarts": "0",
        "ExecStart": f"{{ path={runner} ; argv[]={runner} run {vault} ; }}",
        "ExecMainStatus": read("fenced-status", "0"),
    }[prop])
"""

# What no line the spike prints, and no file it keeps, may hold: the names and lines of the
# stand-in vault's files, the daily-notes folder aside (a path the check prints), and the
# remote vault's name, which the client's configuration holds.
KEPT_OUT = ("Stand-in", "stand-in", "2026-10-01")
UNITS = ("pa-capture.service", "pa-capture.timer", "pa-nightly.service", "pa-nightly.timer")
SERVICES = ("pa-capture.service", "pa-nightly.service")
CONTINUE = "Press Enter to continue"


def executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class Devbox:
    """A devbox as the wizard leaves it and #193 found it, in a temporary home: the vault copy
    syncing pull-only with no view named, the client installed at its pins (a stand-in), the
    Sync unit running, and the schedules' units installed to run another checkout's code, the
    one the devbox keeps."""

    def __init__(self, root: Path):
        self.root = root
        self.home = root / "home"
        self.home.mkdir(exist_ok=True)
        self.vault = vault_of(self.home)
        self.scratch = self.vault / SCRATCH
        self.systemd = root / "systemd"
        self.run_systemd = root / "run-systemd"
        self.kept_checkout = root / "kept-checkout"
        self.client_config = root / "client-config.json"
        self.vault_env = self.home / ".config" / "pa" / "vault.env"
        self.spike_dir = self.home / ".local" / "state" / "pa" / "vault-two-way-spike"
        self.env = {
            "HOME": str(self.home),
            "USER": getpass.getuser(),
            "PATH": f"{root / 'bin'}:/usr/bin:/bin",
            "CALLS": str(root / "calls"),
            "CLIENT_CALLS": str(root / "client-calls"),
            "STAND_IN_ROOT": str(root),
            "STAND_IN_CLIENT_CONFIG": str(self.client_config),
            "PA_SYSTEMD_DIR": str(self.systemd),
            "PA_SPIKE_UNIT_DIR": str(self.run_systemd),
            "PA_SPIKE_WAIT": "2",
            "PA_SPIKE_POLL": "0.05",
            "PA_SPIKE_SETTLE": "0",
        }
        self.env["STAND_IN_NODE_VERSION"] = self.lib('printf %s "$PA_NODE_VERSION"')
        self.env["STAND_IN_CLIENT_VERSION"] = self.lib('printf %s "$PA_VAULT_SYNC_VERSION"')
        self._the_vault_copy()
        self._the_client()
        self._the_schedules()
        for name, stand_in in (("sudo", STAND_IN_SUDO), ("systemctl", STAND_IN_SYSTEMCTL)):
            executable(root / "bin" / name, f"#!{sys.executable}\n{stand_in}")
        executable(root / "bin" / "incus", "#!/bin/sh\necho '[]'\n")
        executable(root / "bin" / "uname", "#!/bin/sh\necho Linux x86_64\n")
        (root / "sync-state").write_text("active")

    def lib(self, script: str, **env: str) -> str:
        result = subprocess.run(
            ["bash", "-c", f'set -euo pipefail; source "{DEPLOY / "lib.sh"}"; {script}'],
            capture_output=True,
            text=True,
            env={"HOME": str(self.home), "USER": getpass.getuser(), "PATH": "/usr/bin:/bin", **env},
            check=False,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    def _the_vault_copy(self) -> None:
        for path, text in {
            "Daily/2026-10-01.md": "a stand-in note\n",
            "Stand-in folder/stand-in-page.md": "a stand-in line\n",
            ".obsidian/app.json": "{}\n",
        }.items():
            (self.vault / path).parent.mkdir(parents=True, exist_ok=True)
            (self.vault / path).write_text(text)
        state = self.home / ".config" / "obsidian-headless"
        state.mkdir(parents=True)
        for directory in (self.vault, state):
            directory.chmod(0o700)
        self.vault_env.parent.mkdir(parents=True, exist_ok=True)
        self.vault_env.write_text(f'PA_VAULT_DIR="{self.vault}"\nPA_VAULT_DAILY_NOTES="Daily"\n')
        owner_env = self.home / ".local" / "share" / "pa-home" / "owner.env"
        owner_env.parent.mkdir(parents=True)
        owner_env.write_text("PA_OWNER_NAME='Argus McNevans'\nPA_TIME_ZONE=America/Chicago\n")

    def _the_client(self) -> None:
        """Installed as install-vault-sync.sh lays it out, so that running it again installs
        nothing but the runner and the unit."""
        installed = self.home / ".local" / "share" / "pa" / "vault-sync"
        executable(installed / "node" / "bin" / "node", f"#!{sys.executable}\n{STAND_IN_CLIENT}")
        client = installed / "node_modules" / "obsidian-headless"
        client.mkdir(parents=True)
        (client / "cli.js").write_text("")
        (client / "package.json").write_text(
            json.dumps({"version": self.env["STAND_IN_CLIENT_VERSION"]})
        )
        for name in ("package.json", "package-lock.json"):
            shutil.copy(DEPLOY / "vault-sync" / name, installed / name)
        (installed / "bin").mkdir()
        shutil.copy(DEPLOY / "vault-sync" / "pa-vault-sync", installed / "bin" / "pa-vault-sync")
        node, cli = installed / "node" / "bin" / "node", client / "cli.js"
        executable(installed / "bin" / "ob", f'#!/bin/sh\nexec {node} {cli} "$@"\n')
        self.set_up_sync("pull-only")

    def set_up_sync(self, mode: str, conflicts: str | None = "merge") -> None:
        config = {
            "vaultId": "0123abcd",
            "vaultName": "Stand-in vault",
            "vaultPath": str(self.vault),
            "syncMode": mode,
            "conflictStrategy": conflicts,
            "deviceName": "pa-devbox",
        }
        self.client_config.write_text(
            json.dumps({key: value for key, value in config.items() if value is not None})
        )

    def _the_schedules(self) -> None:
        for script in ("deploy/home/capture.sh", "deploy/home/nightly.sh", ".venv/bin/pa"):
            executable(self.kept_checkout / script, "#!/bin/sh\n")
        self.systemd.mkdir()
        self.run_systemd.mkdir()
        for unit in UNITS:
            rendered = self.lib(
                f"render_schedule_unit {unit}", PA_JOBS_CHECKOUT=str(self.kept_checkout)
            )
            (self.systemd / unit).write_text(rendered)
        (self.systemd / "pa-vault-sync.service").write_text(self.lib("render_vault_sync_unit"))

    # What the spike left

    def findings(self) -> dict[str, str]:
        lines = (self.spike_dir / "findings").read_text().splitlines()
        return dict(line.split("=", 1) for line in lines)

    def sync_mode(self) -> str:
        return json.loads(self.client_config.read_text()).get("syncMode", "bidirectional")

    def sync_state(self) -> str:
        return (self.root / "sync-state").read_text()

    def client_calls(self) -> list[list[str]]:
        log = self.root / "client-calls"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def sudo_calls(self) -> list[list[str]]:
        log = self.root / "calls"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def granted_in_the_copy(self) -> list[str]:
        """Each line of the installed services that lets one write anything in the copy."""
        return [
            line
            for service in SERVICES
            for line in (self.systemd / service).read_text().splitlines()
            if line.startswith("ReadWritePaths=") and str(self.vault) in line
        ]

    def jobs(self) -> list[str]:
        """What the installed services run."""
        return [
            line
            for service in SERVICES
            for line in (self.systemd / service).read_text().splitlines()
            if line.startswith("ExecStart=")
        ]

    def outside_the_scratch_folder(self) -> dict[str, str]:
        return {
            str(path.relative_to(self.vault)): path.read_text()
            for path in sorted(self.vault.rglob("*"))
            if path.is_file() and SCRATCH not in path.parts
        }

    def is_as_it_was(self) -> bool:
        """Back: pull-only with no view named, the Sync unit running, the jobs granted nothing
        in the copy and running the checkout they ran, and the fenced unit gone."""
        return (
            "PA_VAULT_VIEW" not in self.vault_env.read_text()
            and self.sync_mode() == "pull-only"
            and self.sync_state() == "active"
            and self.granted_in_the_copy() == []
            and self.jobs()
            == [
                f"ExecStart={self.kept_checkout}/deploy/home/capture.sh",
                f"ExecStart={self.kept_checkout}/deploy/home/nightly.sh",
            ]
            and list(self.run_systemd.iterdir()) == []
        )

    def check(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(DEPLOY / "check-vault-sync.sh")],
            capture_output=True,
            text=True,
            env=self.env,
            check=False,
        )


@pytest.fixture
def devbox(tmp_path: Path) -> Devbox:
    return Devbox(tmp_path)


class Run:
    """The spike under way, with the test at its terminal as the owner."""

    def __init__(self, devbox: Devbox, *args: str, **env: str):
        self.process = subprocess.Popen(
            ["bash", str(SPIKE), *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={**devbox.env, **env},
        )
        self.said = ""
        self.status: int | None = None
        self._read_to = 0

    def until(self, prompt: str, timeout: float = 30) -> None:
        """Reads up to `prompt`, pressing Enter at each plain pause on the way."""
        while True:
            found = self.said.find(prompt, self._read_to)
            paused = self.said.find(CONTINUE, self._read_to)
            if paused != -1 and (found == -1 or paused < found):
                self._read_to = paused + len(CONTINUE)
                self.answer("")
            elif found != -1:
                self._read_to = found + len(prompt)
                return
            elif not self._more(timeout):
                raise AssertionError(f"no {prompt!r} in what the spike said:\n{self.said[-3000:]}")

    def _more(self, timeout: float) -> bool:
        assert self.process.stdout is not None
        if not select.select([self.process.stdout], [], [], timeout)[0]:
            return False
        chunk = os.read(self.process.stdout.fileno(), 65536)
        self.said += chunk.decode()
        return bool(chunk)

    def answer(self, reply: str) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(f"{reply}\n".encode())
        self.process.stdin.flush()

    def interrupt(self) -> int:
        """Ctrl-C at the prompt it's waiting at."""
        self.process.send_signal(signal.SIGINT)
        return self.ends()

    def ends(self, timeout: float = 60) -> int:
        """Reads to the end, pressing Enter at each plain pause: the exit status."""
        while True:
            paused = self.said.find(CONTINUE, self._read_to)
            if paused != -1:
                self._read_to = paused + len(CONTINUE)
                self.answer("")
            elif not self._more(timeout):
                break
        assert self.process.stdin is not None
        self.process.stdin.close()
        self.status = self.process.wait(timeout)
        return self.status


@dataclass
class Step:
    """One prompt the owner answers, and what their devices and Sync did to the copy first."""

    prompt: str
    reply: str = ""
    first: Callable[[], object] | None = None


def the_owner(devbox: Devbox) -> dict[str, Step]:
    """The owner's part when everything works, in order: each prompt, by a name the tests know
    it by. Their devices merge both sides of each conflict."""
    scratch = devbox.scratch

    def edit_a_daily_note() -> None:
        note = devbox.vault / "Daily" / "2026-10-01.md"
        note.write_text("a stand-in note, edited\n")
        os.utime(note, (time.time() + 5, time.time() + 5))

    return {
        "go ahead": Step("for the length of the spike? [y/N]", "y"),
        "nothing sent at first": Step("Type one of them:", "nothing"),
        "the list shows on the phone": Step("Press Enter the moment spike-list shows there"),
        "the kept file is there too": Step("Is spike-kept there too", "y"),
        "the list is on the Mac": Step("Does the Mac show spike-list", "y"),
        "tick on the phone": Step(
            "Press Enter here, then tick it right away", first=lambda: tick(scratch, 1)
        ),
        "the Mac shows the rewrite": Step("Press Enter the moment it reads Version 2"),
        "the rewrite is whole": Step("with the ferns still ticked?", "y"),
        "the phone shows the replacement": Step("Press Enter the moment it reads Version 3"),
        "the replacement is whole": Step("with the ferns still ticked?", "y"),
        "ticked offline": Step("Press Enter once it's ticked, with the phone still offline"),
        "the Mac shows the publish": Step("Press Enter the moment it reads Version 4"),
        "back online": Step("Press Enter as you turn it off", first=lambda: tick(scratch, 2)),
        "what the phone shows": Step("Type one of them:", "both"),
        "ticked while the devbox is behind": Step(
            "Press Enter once the Mac shows it ticked", first=lambda: tick(scratch, 3)
        ),
        "what the phone shows then": Step("Type one of them:", "both"),
        "the deleted file leaves": Step("Press Enter the moment spike-gone disappears"),
        "stray files": Step("Type one of them:", "neither"),
        "Sync's activity": Step("Type one of them:", "nothing"),
        "delete the scratch folder": Step(
            "Press Enter once you've deleted it", first=lambda: shutil.rmtree(scratch)
        ),
        "edit a daily note": Step("Press Enter once you've edited it", first=edit_a_daily_note),
    }


def play(run: Run, steps: dict[str, Step], *, to: str | None = None) -> None:
    """Answers each of `steps` in turn, through the one named `to` if given."""
    for name, step in steps.items():
        run.until(step.prompt)
        if step.first:
            step.first()
        run.answer(step.reply)
        if name == to:
            return


def the_spike(devbox: Devbox, steps: dict[str, Step] | None = None, **env: str) -> Run:
    """The spike run whole, with the owner answering `steps`."""
    run = Run(devbox, **env)
    play(run, steps or the_owner(devbox))
    run.ends()
    return run


def test_the_spike_measures_each_question_and_goes_back(devbox: Devbox):
    before = devbox.outside_the_scratch_folder()

    run = the_spike(devbox)

    assert run.status == 0, run.said
    findings = devbox.findings()
    timed = {key for key in findings if key.endswith("_seconds")}
    assert all(findings[key].isdigit() for key in timed)
    assert {key: value for key, value in findings.items() if key not in timed} == {
        # The copy against the server, before the switch
        "copy_level": "yes",
        "level_passes": "1",
        "level_last_pass": "clean",
        "level_restored": "0",
        "level_removed": "0",
        "level_reverted": "0",
        "level_added_in_copy": "0",
        "level_removed_in_copy": "0",
        "level_changed_in_copy": "0",
        # Right after the switch
        "outside_files_first_pass": "3",
        "outside_bytes_first_pass": "35",
        "outside_added_first_pass": "0",
        "outside_removed_first_pass": "0",
        "outside_changed_first_pass": "0",
        "first_pass_activity_outside_scratch": "nothing",
        # The fence
        "fence_wrote_inside": "yes",
        "fence_refused_outside": "yes",
        "fence_outside_attempt": "refused",
        "jobs_kept_their_checkout": "yes",
        # The client's mode and conflict strategy
        "conflict_strategy_before": "merge",
        "client_reports_mode": "yes",
        "client_reports_conflict_strategy": "yes",
        "wrapper_accepts_two_way": "yes",
        "sync_unit_running_two_way": "yes",
        "sync_unit_restarts": "0",
        # A file the host writes
        "host_write_reached_phone": "yes",
        "first_file_reached_phone": "yes",
        "host_write_reached_mac": "yes",
        # A tick on the phone
        "phone_tick_came_back": "yes",
        "phone_tick_changed_only_its_box": "yes",
        "phone_tick_left_the_rest": "yes",
        # How the host replaces a file
        "in_place_reached_mac": "yes",
        "in_place_whole_on_mac": "yes",
        "in_place_copy_as_written": "yes",
        "by_rename_reached_phone": "yes",
        "by_rename_whole_on_phone": "yes",
        "by_rename_copy_as_written": "yes",
        "stray_files_on_mac": "neither",
        # The merges
        "offline_rewrite_reached_mac": "yes",
        "offline_tick_came_back": "yes",
        "offline_merge_in_copy": "both",
        "offline_other_lines_in_copy": "0",
        "offline_extra_files_in_copy": "0",
        "offline_merge_on_phone": "both",
        "unsynced_tick_came_back": "yes",
        "unsynced_merge_in_copy": "both",
        "unsynced_other_lines_in_copy": "0",
        "unsynced_extra_files_in_copy": "0",
        "unsynced_merge_on_phone": "both",
        # A deletion, and a file left alone
        "host_delete_left_phone": "yes",
        "unchanged_file_left_alone": "yes",
        # What two-way sent
        "outside_files_before": "3",
        "outside_bytes_before": "35",
        "outside_files_two_way": "3",
        "outside_bytes_two_way": "35",
        "outside_added_two_way": "0",
        "outside_removed_two_way": "0",
        "outside_changed_two_way": "0",
        "device_activity_outside_scratch": "nothing",
        # After going back
        "back_pull_only": "yes",
        "back_view_named": "no",
        "scratch_delete_arrived": "yes",
        "scratch_files_left": "0",
        "outside_files_after_back": "3",
        "outside_bytes_after_back": "35",
        "outside_added_after_back": "0",
        "outside_removed_after_back": "0",
        "outside_changed_after_back": "0",
        "back_check_passed": "yes",
        "daily_notes_after_back": "1",
        "daily_note_edit_arrived": "yes",
    }
    assert timed == {
        f"{key}_seconds"
        for key in (
            "host_write_reached_phone",
            "phone_tick_came_back",
            "in_place_reached_mac",
            "by_rename_reached_phone",
            "offline_rewrite_reached_mac",
            "offline_tick_came_back",
            "unsynced_tick_came_back",
            "host_delete_left_phone",
            "scratch_delete_arrived",
            "daily_note_edit_arrived",
        )
    }
    assert devbox.is_as_it_was()
    assert not devbox.scratch.exists()
    after = devbox.outside_the_scratch_folder()
    assert after == {**before, "Daily/2026-10-01.md": "a stand-in note, edited\n"}
    assert devbox.check().returncode == 0


def test_a_tick_that_changes_more_of_its_line_than_the_box_still_counts_and_is_told_apart(
    devbox: Devbox,
):
    """What the collector must expect of a ticked line, in a number: the tick is known by the
    item's block id, and the spike says the line came back changed."""
    steps = the_owner(devbox)
    steps["tick on the phone"].first = lambda: tick_as_a_plugin_would(devbox.scratch, 1)

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert findings["phone_tick_came_back"] == "yes"
    assert findings["phone_tick_changed_only_its_box"] == "no"
    assert findings["phone_tick_left_the_rest"] == "yes"
    # The host's next version carries the tick, and writes the line its own way again.
    assert findings["in_place_copy_as_written"] == "yes"


# The copy is level with the server before it goes two-way


def set_two_way(calls: list[list[str]]) -> list[list[str]]:
    return [call for call in calls if "bidirectional" in call]


def how_the_client_was_run(devbox: Devbox) -> list[str]:
    """Each mode the client was set to and each sync it ran, in order."""
    return [
        "sync" if call[0] == "sync" else call[call.index("--mode") + 1]
        for call in devbox.client_calls()
        if call[0] == "sync" or "--mode" in call
    ]


def test_the_copy_is_levelled_in_a_mode_that_sends_nothing_before_the_fence_and_the_switch(
    devbox: Devbox,
):
    """The first two-way pass sends every difference between the copy and the server, so the
    client first mirrors the server, once, with the Sync unit stopped."""
    run = Run(devbox)
    play(run, the_owner(devbox), to="nothing sent at first")
    run.until("Press Enter the moment spike-list shows there")
    sudo = [" ".join(call) for call in devbox.sudo_calls()]
    run.interrupt()

    assert how_the_client_was_run(devbox) == ["mirror-remote", "sync", "pull-only", "bidirectional"]
    [once] = [call for call in devbox.client_calls() if call[0] == "sync"]
    assert once == ["sync", "--path", str(devbox.vault)]
    said = run.said
    assert said.index("Bring the copy level with the server") < said.index("Fence the scratch")
    assert sudo.index("systemctl stop pa-vault-sync.service") < sudo.index(
        "systemctl start pa-spike-fenced.service"
    )


def a_copy_that_drifted(devbox: Devbox) -> dict[str, str]:
    """A copy that holds a file the server lacks (as the wizard's pull-only probe would be,
    left behind), lacks one the server holds, and holds one that differs. What the server
    holds is returned."""
    server = {
        "Daily/2026-10-01.md": "a stand-in note\n",
        "Stand-in folder/stand-in-page.md": "a stand-in line, as the devices have it\n",
        "Stand-in folder/another stand-in page.md": "a stand-in page the copy lacks\n",
    }
    for path, text in server.items():
        (devbox.root / "server" / path).parent.mkdir(parents=True, exist_ok=True)
        (devbox.root / "server" / path).write_text(text)
    (devbox.vault / "pa-pull-only-check.md").write_text("Written on the devbox.\n")
    (devbox.vault / "Stand-in drafts").mkdir()
    (devbox.vault / "Stand-in drafts" / "stand-in-draft.md").write_text("only in the copy\n")
    return server


def test_a_copy_that_drifted_is_brought_level_and_what_that_took_is_counted(devbox: Devbox):
    server = a_copy_that_drifted(devbox)

    run = Run(devbox)
    play(run, the_owner(devbox), to="nothing sent at first")
    run.until("Press Enter the moment spike-list shows there")
    in_the_copy = devbox.outside_the_scratch_folder()
    run.interrupt()

    # The copy holds what the server holds, and its own hidden files, which never sync.
    assert in_the_copy == {**server, ".obsidian/app.json": "{}\n"}
    findings = devbox.findings()
    assert {key: value for key, value in findings.items() if key.startswith("level_")} == {
        "level_passes": "2",
        "level_last_pass": "clean",
        "level_restored": "1",
        "level_removed": "3",  # two files and the folder one of them left empty
        "level_reverted": "1",
        "level_added_in_copy": "1",
        "level_removed_in_copy": "2",
        "level_changed_in_copy": "1",
    }
    assert findings["copy_level"] == "yes"
    assert (findings["outside_files_before"], findings["outside_added_first_pass"]) == ("4", "0")
    assert how_the_client_was_run(devbox) == [
        *("mirror-remote", "sync", "sync", "pull-only"),
        "bidirectional",
    ]
    # The client names each file it touches, and the configuration: none of it is said or kept.
    kept = [path.read_text() for path in devbox.spike_dir.iterdir()]
    for text in (run.said, *kept):
        for kept_out in (*KEPT_OUT, "pa-pull-only-check", "0123abcd", "Restoring", "Reverting"):
            assert kept_out not in text, kept_out


@pytest.mark.parametrize(
    ("mirror", "passes", "last_pass"),
    [
        ("never-level", "3", "drifted"),
        ("always-changing", "3", "changed"),
        ("fails", "1", "failed"),
        ("hangs", "1", "timed-out"),
    ],
)
def test_a_copy_that_cant_be_shown_level_never_goes_two_way(
    devbox: Devbox, mirror: str, passes: str, last_pass: str
):
    """What can't be shown level could send something to the owner's devices: go back."""
    steps = the_owner(devbox)
    run = Run(devbox, STAND_IN_MIRROR=mirror, PA_SPIKE_PASS="1" if mirror == "hangs" else "60")
    play(run, steps, to="go ahead")
    run.until("the copy can't be shown level with the server")
    play(run, {"edit a daily note": steps["edit a daily note"]})
    status = run.ends()

    assert status == 1
    findings = devbox.findings()
    assert findings["copy_level"] == "no"
    assert (findings["level_passes"], findings["level_last_pass"]) == (passes, last_pass)
    assert set_two_way(devbox.client_calls()) == []
    assert "fence_wrote_inside" not in findings
    assert not devbox.scratch.exists()
    assert "named pa-two-way-spike" not in run.said
    assert devbox.is_as_it_was()
    assert findings["back_check_passed"] == "yes"
    for kept_out in KEPT_OUT:
        assert kept_out not in run.said


def test_going_back_after_the_copy_was_levelled_starts_the_sync_unit_again(devbox: Devbox):
    run = Run(devbox)
    play(run, the_owner(devbox), to="go ahead")
    run.until("Fence the scratch folder")
    run.until("Now a process confined")
    run.interrupt()

    back = going_back(devbox)

    assert back.status == 0, back.said
    assert devbox.is_as_it_was()
    assert not devbox.scratch.exists()


# Right after the switch


def test_anything_this_devbox_sent_outside_the_folder_at_first_sends_the_spike_back_at_once(
    devbox: Devbox,
):
    steps = the_owner(devbox)
    steps["nothing sent at first"].reply = "something"
    run = Run(devbox)
    play(run, steps, to="nothing sent at first")
    play(run, {name: steps[name] for name in ("delete the scratch folder", "edit a daily note")})
    status = run.ends()

    assert status == 1
    findings = devbox.findings()
    assert findings["first_pass_activity_outside_scratch"] == "something"
    assert "Sync's version history" in run.said[run.said.index("Going back now") :]
    assert "--fenced write" not in run.said
    assert "host_write_reached_phone" not in findings
    assert devbox.is_as_it_was()
    assert findings["back_check_passed"] == "yes"


def test_a_spike_stopped_before_that_question_was_answered_asks_it_again(devbox: Devbox):
    steps = the_owner(devbox)
    run = Run(devbox)
    play(run, steps, to="go ahead")
    run.until(steps["nothing sent at first"].prompt)
    run.interrupt()

    again = Run(devbox)
    again.until("Type one of them:")
    again.answer("continue")
    play(again, {"nothing sent at first": steps["nothing sent at first"]})
    again.until(steps["the list shows on the phone"].prompt)
    again.interrupt()

    assert devbox.findings()["first_pass_activity_outside_scratch"] == "nothing"
    assert len(set_two_way(devbox.client_calls())) == 1
    assert how_the_client_was_run(devbox).count("sync") == 1


# The fence comes first


def test_the_fenced_process_runs_as_the_capture_unit_is_installed_but_for_what_it_runs(
    devbox: Devbox,
):
    """Its confinement is the installed capture unit's, word for word: nothing restates it."""
    run = Run(devbox)
    play(run, the_owner(devbox), to="nothing sent at first")
    run.until("Press Enter the moment spike-list shows there")

    fenced_unit = (devbox.run_systemd / "pa-spike-fenced.service").read_text().splitlines()
    capture = (devbox.systemd / "pa-capture.service").read_text().splitlines()
    run.interrupt()

    lines = zip(fenced_unit, capture, strict=True)
    differing = [(ours, theirs) for ours, theirs in lines if ours != theirs]
    assert [theirs.split("=")[0] for _, theirs in differing] == ["Description", "ExecStart"]
    assert f"ExecStart={SPIKE} --fenced write" in fenced_unit
    assert f'ReadWritePaths="-{devbox.scratch}"' in fenced_unit
    assert "ProtectHome=read-only" in fenced_unit


def test_the_fence_is_proved_before_anything_syncs_two_way(devbox: Devbox):
    run = Run(devbox)
    play(run, the_owner(devbox), to="nothing sent at first")
    run.until("Press Enter the moment spike-list shows there")
    sudo = [" ".join(call) for call in devbox.sudo_calls()]
    run.interrupt()

    stopped = sudo.index("systemctl stop pa-vault-sync.service")
    probed = sudo.index("systemctl start pa-spike-fenced.service")
    started = sudo.index("systemctl restart pa-vault-sync.service")
    assert stopped < probed < started
    [two_way] = set_two_way(devbox.client_calls())
    assert two_way == [
        "sync-config",
        "--path",
        str(devbox.vault),
        "--mode",
        "bidirectional",
        "--conflict-strategy",
        "merge",
    ]


@pytest.mark.parametrize(
    ("closed_by_its_mode", "attempt"),
    [(False, "written"), (True, "failed-otherwise")],
    ids=["it wrote outside", "it was stopped, but not by the fence"],
)
def test_a_fence_that_doesnt_hold_sends_the_spike_back_before_the_copy_goes_two_way(
    devbox: Devbox, closed_by_its_mode: bool, attempt: str
):
    """The stand-in confines nothing, so the probe writes outside the folder unless the copy's
    own mode stops it, which is no fence either."""
    steps = the_owner(devbox)
    run = Run(devbox, STAND_IN_FENCE="broken")
    run.until(steps["go ahead"].prompt)
    if closed_by_its_mode:
        devbox.scratch.mkdir()  # install-schedules.sh makes it, and here finds it made
        devbox.vault.chmod(0o500)
    try:
        run.answer(steps["go ahead"].reply)
        run.until("the fence didn't hold")
    finally:
        devbox.vault.chmod(0o700)
    play(run, {"edit a daily note": steps["edit a daily note"]})
    status = run.ends()

    assert status == 1
    findings = devbox.findings()
    assert findings["fence_wrote_inside"] == "yes"
    assert findings["fence_outside_attempt"] == attempt
    assert findings["fence_refused_outside"] == "no"
    assert set_two_way(devbox.client_calls()) == []
    assert devbox.is_as_it_was()
    assert not devbox.scratch.exists()
    assert findings["back_check_passed"] == "yes"
    assert "wrapper_accepts_two_way" not in findings
    assert [path.name for path in devbox.vault.iterdir() if path.name.startswith(".pa")] == []


# Where it starts from


def changed_nothing(devbox: Devbox) -> bool:
    return (
        devbox.sudo_calls() == []
        and not devbox.spike_dir.exists()
        and devbox.is_as_it_was()
        and all("--mode" not in call for call in devbox.client_calls())
    )


def a_view_named(devbox: Devbox) -> None:
    devbox.vault_env.write_text(devbox.vault_env.read_text() + 'PA_VAULT_VIEW="Stand-in view"\n')


def the_scratch_folders_name_taken(devbox: Devbox) -> None:
    devbox.scratch.mkdir()
    (devbox.scratch / "stand-in-page.md").write_text("a stand-in line\n")


@pytest.mark.parametrize(
    ("found", "why"),
    [
        (a_view_named, "vault.env already names a view"),
        (the_scratch_folders_name_taken, f"the copy already holds something named {SCRATCH}"),
        (lambda devbox: devbox.set_up_sync("bidirectional"), "doesn't sync pull-only"),
        (lambda devbox: devbox.client_config.unlink(), "no sync is set up"),
        (lambda devbox: (devbox.root / "sync-state").write_text("failed"), "isn't running"),
        (lambda devbox: (devbox.systemd / "pa-nightly.service").unlink(), "isn't installed"),
    ],
    ids=[
        "a view named",
        "the scratch name taken",
        "two-way already",
        "no sync",
        "sync stopped",
        "no units",
    ],
)
def test_the_spike_starts_only_from_a_pull_only_copy_with_no_view_and_changes_nothing_else(
    devbox: Devbox, found: Callable[[Devbox], object], why: str
):
    found(devbox)
    in_the_copy = sorted(str(path) for path in devbox.vault.rglob("*"))
    vault_env, config = devbox.vault_env.read_text(), devbox.client_config.exists()

    run = Run(devbox)
    status = run.ends()

    assert status == 1
    assert why in run.said
    assert "To go back" not in run.said
    assert devbox.sudo_calls() == []
    assert not devbox.spike_dir.exists()
    assert sorted(str(path) for path in devbox.vault.rglob("*")) == in_the_copy
    assert devbox.vault_env.read_text() == vault_env
    assert devbox.client_config.exists() == config
    assert all("--mode" not in call for call in devbox.client_calls())
    for kept_out in KEPT_OUT:
        assert kept_out not in run.said


def test_the_owner_can_decline_before_anything_changes(devbox: Devbox):
    run = Run(devbox)
    run.until("for the length of the spike? [y/N]")
    run.answer("")
    status = run.ends()

    assert status == 0
    assert "Nothing was changed." in run.said
    assert changed_nothing(devbox)


# The jobs keep running the code they run


def test_the_jobs_units_are_installed_to_run_the_checkout_they_already_run(devbox: Devbox):
    """The live jobs run the checkout the devbox keeps, not the one that holds the spike."""
    run = Run(devbox)
    play(run, the_owner(devbox), to="nothing sent at first")
    run.until("Press Enter the moment spike-list shows there")
    jobs, granted = devbox.jobs(), devbox.granted_in_the_copy()
    run.interrupt()

    assert jobs == [
        f"ExecStart={devbox.kept_checkout}/deploy/home/capture.sh",
        f"ExecStart={devbox.kept_checkout}/deploy/home/nightly.sh",
    ]
    assert granted == [f'ReadWritePaths="-{devbox.scratch}"'] * 2
    assert f"the capture and nightly units run {devbox.kept_checkout}, and keep running it" in (
        run.said
    )


def test_a_checkout_named_that_the_jobs_dont_run_is_refused_before_anything_changes(
    devbox: Devbox, tmp_path: Path
):
    """The spike changes the jobs' confinement, and never the code they run."""
    other = tmp_path / "another-checkout"
    shutil.copytree(devbox.kept_checkout, other)

    run = Run(devbox, PA_JOBS_CHECKOUT=str(other))
    status = run.ends()

    assert status == 1
    assert f"the capture and nightly units run {devbox.kept_checkout}, not the checkout" in run.said
    assert changed_nothing(devbox)


def test_naming_the_checkout_the_jobs_run_changes_nothing_of_the_spike(devbox: Devbox):
    run = Run(devbox, PA_JOBS_CHECKOUT=str(devbox.kept_checkout))
    play(run, the_owner(devbox), to="nothing sent at first")
    run.until("Press Enter the moment spike-list shows there")
    jobs = devbox.jobs()
    run.interrupt()

    assert jobs == [
        f"ExecStart={devbox.kept_checkout}/deploy/home/capture.sh",
        f"ExecStart={devbox.kept_checkout}/deploy/home/nightly.sh",
    ]


def test_going_back_takes_the_checkout_named_when_the_units_dont_say(devbox: Devbox):
    """The way out when a unit is gone or unreadable: the owner names the checkout."""
    steps = the_owner(devbox)
    run = Run(devbox)
    play(run, steps, to="the list is on the Mac")
    run.until(steps["tick on the phone"].prompt)
    run.interrupt()
    (devbox.systemd / "pa-nightly.service").unlink()

    unnamed = Run(devbox, "--back")
    status = unnamed.ends()
    back = going_back(devbox, PA_JOBS_CHECKOUT=str(devbox.kept_checkout))

    assert status == 1
    assert "name it, PA_JOBS_CHECKOUT=/path/to/it" in unnamed.said
    assert back.status == 0, back.said
    assert devbox.is_as_it_was()
    assert devbox.check().returncode == 0


# Going back


def test_a_spike_interrupted_says_how_to_go_back_by_hand(devbox: Devbox):
    run = Run(devbox)
    play(run, the_owner(devbox), to="tick on the phone")
    run.until("Press Enter the moment it reads Version 2")

    status = run.interrupt()

    assert status == 130
    assert devbox.sync_mode() == "bidirectional"
    by_hand = run.said[run.said.index("The spike stopped.") :]
    deploy, vault = DEPLOY, devbox.vault
    for line in (
        f"{SPIKE} --back",
        "sudo systemctl stop pa-vault-sync.service",
        f"{devbox.home}/.local/share/pa/vault-sync/bin/ob sync-config --path {vault} "
        "--mode pull-only >/dev/null",
        f"sed -i '/^PA_VAULT_VIEW=/d' {devbox.vault_env}",
        f"PA_JOBS_CHECKOUT={devbox.kept_checkout} {deploy}/install-schedules.sh",
        f"sudo rm -f {devbox.run_systemd}/pa-spike-fenced.service && sudo systemctl daemon-reload",
        f"{deploy}/install-vault-sync.sh",
        f"{deploy}/check-vault-sync.sh",
        f"delete the folder {SCRATCH} on the Mac or the phone",
    ):
        assert line in by_hand, line
    steps = [by_hand.index(line) for line in ("systemctl stop", "--mode pull-only", "sed -i")]
    assert steps == sorted(steps)
    # And kept where a terminal that's gone can't lose it.
    kept = (devbox.spike_dir / "way-back").read_text()
    assert f"{SPIKE} --back" in kept
    assert "sudo systemctl stop pa-vault-sync.service" in kept


def test_a_terminal_that_hangs_up_leaves_the_way_back_on_the_devbox(devbox: Devbox):
    """A dropped SSH session: nobody reads what the spike prints, so it keeps it."""
    steps = the_owner(devbox)
    run = Run(devbox)
    play(run, steps, to="tick on the phone")
    run.until("Press Enter the moment it reads Version 2")

    run.process.send_signal(signal.SIGHUP)
    status = run.ends()
    again = Run(devbox)
    again.until("Type one of them:")
    again.interrupt()

    assert status == 129
    assert f"{SPIKE} --back" in (devbox.spike_dir / "way-back").read_text()
    assert "A spike is under way" in again.said
    assert f"{SPIKE} --back" in again.said

    back = going_back(devbox)

    assert back.status == 0, back.said
    assert not (devbox.spike_dir / "way-back").exists()
    assert devbox.is_as_it_was()


@pytest.mark.parametrize(
    "failing",
    ["systemctl stop pa-vault-sync.service", "restart pa-vault-sync.service"],
    ids=["stopping the unit", "starting it again"],
)
def test_going_back_that_fails_with_no_spike_under_way_still_says_how_by_hand(
    devbox: Devbox, failing: str
):
    """`--back` stops the Sync unit first: failing after that, it leaves nothing syncing."""
    failed = Run(devbox, "--back", STAND_IN_SUDO_FAILS=failing)
    status = failed.ends()

    assert status == 1
    by_hand = failed.said[failed.said.index("To go back") :]
    assert f"PA_JOBS_CHECKOUT={devbox.kept_checkout} {DEPLOY}/install-schedules.sh" in by_hand
    assert f"{DEPLOY}/install-vault-sync.sh" in by_hand


def test_the_spike_says_what_the_first_two_way_pass_can_do_before_it_asks(devbox: Devbox):
    run = Run(devbox)
    run.until("for the length of the spike? [y/N]")
    run.answer("n")
    run.ends()

    opening = " ".join(run.said.split())
    assert "Sync's version history" in opening
    assert "tmux" in opening
    assert "isn't on the server is removed from the copy" in opening
    assert changed_nothing(devbox)


def test_a_folder_of_daily_notes_that_cant_be_read_doesnt_stop_going_back(devbox: Devbox):
    """As check-vault-sync.sh counts them: what can't be read is left out, and the count goes on."""
    locked = devbox.vault / "Daily" / "A stand-in folder"
    locked.mkdir()
    locked.chmod(0)
    try:
        run = the_spike(devbox)
    finally:
        locked.chmod(0o700)

    assert run.status == 0, run.said
    assert devbox.findings()["daily_notes_after_back"] == "1"
    assert devbox.findings()["daily_note_edit_arrived"] == "yes"


def going_back(devbox: Devbox, **env: str) -> Run:
    """`--back`, with the owner deleting the scratch folder and editing a daily note if asked."""
    owner = the_owner(devbox)
    run = Run(devbox, "--back", **env)
    state = devbox.spike_dir / "state"
    switched = state.exists() and "switched=" in state.read_text()
    if devbox.scratch.exists() and switched:
        play(run, {"delete the scratch folder": owner["delete the scratch folder"]})
    play(run, {"edit a daily note": owner["edit a daily note"]})
    run.ends()
    return run


INTERRUPTED_AT = (
    "go ahead",
    "the list is on the Mac",
    "the replacement is whole",
    "ticked offline",
    "ticked while the devbox is behind",
    "Sync's activity",
)


@pytest.mark.parametrize("last_answer", INTERRUPTED_AT)
def test_going_back_works_from_wherever_the_spike_stopped(devbox: Devbox, last_answer: str):
    before = devbox.outside_the_scratch_folder()
    steps = the_owner(devbox)
    following = list(steps)[list(steps).index(last_answer) + 1]
    run = Run(devbox)
    play(run, steps, to=last_answer)
    run.until(steps[following].prompt)
    assert run.interrupt() == 130

    back = going_back(devbox)

    assert back.status == 0, back.said
    assert devbox.is_as_it_was()
    assert not devbox.scratch.exists()
    assert devbox.check().returncode == 0
    assert devbox.findings()["back_check_passed"] == "yes"
    assert devbox.outside_the_scratch_folder() == {
        **before,
        "Daily/2026-10-01.md": "a stand-in note, edited\n",
    }
    assert "The spike stopped." not in back.said


def test_going_back_again_changes_nothing_and_passes_again(devbox: Devbox):
    the_spike(devbox)

    again = going_back(devbox)

    assert again.status == 0, again.said
    assert devbox.is_as_it_was()
    assert devbox.check().returncode == 0


def test_going_back_with_no_spike_begun_leaves_the_spike_to_run(devbox: Devbox):
    back = going_back(devbox)

    run = the_spike(devbox)

    assert back.status == 0, back.said
    assert run.status == 0, run.said
    assert devbox.findings()["host_write_reached_phone"] == "yes"
    assert devbox.is_as_it_was()


@pytest.mark.parametrize(
    "failing",
    ["systemctl stop pa-vault-sync.service", "install -m 0644", "restart pa-vault-sync.service"],
)
def test_going_back_that_fails_at_a_step_says_how_to_finish_by_hand_and_can_be_run_again(
    devbox: Devbox, failing: str
):
    steps = the_owner(devbox)
    run = Run(devbox)
    play(run, steps, to="the list is on the Mac")
    run.until(steps["tick on the phone"].prompt)
    run.interrupt()

    failed = Run(devbox, "--back", STAND_IN_SUDO_FAILS=failing)
    status = failed.ends()
    back = going_back(devbox)

    assert status == 1
    assert "failed: " in failed.said
    assert f"{SPIKE} --back" in failed.said[failed.said.index("Going back stopped part-way.") :]
    assert back.status == 0, back.said
    assert devbox.is_as_it_was()
    assert devbox.check().returncode == 0


def test_going_back_leaves_a_view_that_isnt_the_spikes_alone(devbox: Devbox):
    """Once a real view is named (#183), `--back` isn't the way back from it."""
    a_view_named(devbox)
    devbox.set_up_sync("bidirectional")
    vault_env = devbox.vault_env.read_text()

    run = Run(devbox, "--back")
    status = run.ends()

    assert status == 1
    assert "a view that isn't the spike's scratch folder" in run.said
    assert devbox.vault_env.read_text() == vault_env
    assert devbox.sync_mode() == "bidirectional"
    assert devbox.sudo_calls() == []
    assert "Stand-in" not in run.said


def test_the_owner_can_leave_deleting_the_scratch_folder_and_the_daily_note_for_later(
    devbox: Devbox,
):
    steps = the_owner(devbox)
    steps["delete the scratch folder"] = Step("Press Enter once you've deleted it", "s")
    steps["edit a daily note"] = Step("Press Enter once you've edited it", "s")

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert findings["scratch_delete_arrived"] == "skipped"
    assert findings["daily_note_edit_arrived"] == "skipped"
    assert findings["scratch_files_left"] == "2"
    # Out of the copy all the same: left there, it would be sent again by a later two-way.
    assert not devbox.scratch.exists()
    assert f"delete the folder {SCRATCH} on the Mac or the phone" in run.said
    assert devbox.is_as_it_was()
    assert devbox.check().returncode == 0


def test_a_deletion_that_never_arrives_doesnt_leave_the_scratch_folder_in_the_copy(
    devbox: Devbox,
):
    """Going back soon after a write leaves files no device ever had: no deletion comes for
    them, and left in the copy they would be sent when a real view goes two-way."""
    steps = the_owner(devbox)
    steps["delete the scratch folder"] = Step("Press Enter once you've deleted it")

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert findings["scratch_delete_arrived"] == "no"
    assert findings["scratch_files_left"] == "2"
    assert not devbox.scratch.exists()
    assert f"delete the folder {SCRATCH} on the Mac or the phone" in run.said
    assert devbox.is_as_it_was()
    assert devbox.check().returncode == 0


def test_going_back_asks_for_the_folder_on_a_device_once_the_copy_may_have_synced_two_way(
    devbox: Devbox,
):
    """A spike killed between the Sync unit's two-way restart and the note that it ran: the
    folder may be on the devices, so going back doesn't say it never synced."""
    steps = the_owner(devbox)
    run = Run(devbox)
    play(run, steps, to="nothing sent at first")
    run.until(steps["the list shows on the phone"].prompt)
    run.interrupt()
    findings = devbox.spike_dir / "findings"
    findings.write_text(
        "".join(
            line
            for line in findings.read_text().splitlines(keepends=True)
            if not line.startswith(("sync_unit_running_two_way=", "first_pass_"))
        )
    )

    back = Run(devbox, "--back")
    play(back, {name: steps[name] for name in ("delete the scratch folder", "edit a daily note")})
    status = back.ends()

    assert status == 0, back.said
    assert "it never synced" not in back.said
    assert devbox.findings()["scratch_delete_arrived"] == "yes"
    assert not devbox.scratch.exists()


def test_what_sync_left_behind_in_the_scratch_folder_is_counted_and_removed(devbox: Devbox):
    """The device's deletion takes what Sync carried. Anything else there is the spike's own."""
    steps = the_owner(devbox)

    def deleted_on_a_device() -> None:
        (devbox.scratch / LIST).unlink()
        (devbox.scratch / KEPT).unlink()
        (devbox.scratch / "spike-list (Conflicted copy).md").write_text("left by a merge\n")

    steps["delete the scratch folder"].first = deleted_on_a_device

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    assert devbox.findings()["scratch_files_left"] == "1"
    assert not devbox.scratch.exists()


# Carrying on


def test_a_spike_run_again_carries_on_with_what_isnt_measured_yet(devbox: Devbox):
    steps = the_owner(devbox)
    run = Run(devbox)
    play(run, steps, to="the replacement is whole")
    run.until(steps["ticked offline"].prompt)
    run.interrupt()
    measured = devbox.findings()

    again = Run(devbox)
    again.until("Type one of them:")
    again.answer("continue")
    rest = list(steps)[list(steps).index("ticked offline") :]
    play(again, {name: steps[name] for name in rest})
    status = again.ends()

    assert status == 0, again.said
    findings = devbox.findings()
    assert {key: findings[key] for key in measured} == measured
    assert findings["offline_merge_in_copy"] == "both"
    assert findings["back_check_passed"] == "yes"
    assert re.findall(r"\(--fenced ([a-z-]+)\)", again.said) == [
        "publish",
        "publish-again",
        "delete",
        "clear",
    ]
    assert steps["tick on the phone"].prompt not in again.said
    assert devbox.is_as_it_was()


def test_a_spike_run_again_can_go_straight_back(devbox: Devbox):
    steps = the_owner(devbox)
    run = Run(devbox)
    play(run, steps, to="the list is on the Mac")
    run.until(steps["tick on the phone"].prompt)
    run.interrupt()

    again = Run(devbox)
    again.until("Type one of them:")
    again.answer("back")
    play(again, {name: steps[name] for name in ("delete the scratch folder", "edit a daily note")})
    status = again.ends()

    assert status == 0, again.said
    assert devbox.is_as_it_was()
    assert "phone_tick_came_back" not in devbox.findings()


# What the merges left, and what never arrived


def the_phones_side_alone(devbox: Devbox) -> None:
    """The phone's file replaced the host's rewrite: its tick, on the version it had."""
    (devbox.scratch / LIST).write_text(the_list(3, ticked=(1, 2)))


def a_conflict_copy(devbox: Devbox) -> None:
    """The host's rewrite stands, and the phone's side is a second file."""
    copy = devbox.scratch / "spike-list (Conflicted copy pa-devbox 202612141030).md"
    copy.write_text(the_list(3, ticked=(1, 2)))


def both_sides_and_a_line_of_neither(devbox: Devbox) -> None:
    tick(devbox.scratch, 2)
    page = devbox.scratch / LIST
    page.write_text(page.read_text() + "- [ ] Wind the tower clockWind ^spike\n")


@pytest.mark.parametrize(
    ("back_online", "owner_saw", "expected"),
    [
        (the_phones_side_alone, "tick", ("yes", "phone", "0", "0")),
        (lambda devbox: None, "host", ("no", "host", "0", "0")),
        (a_conflict_copy, "conflict-copy", ("no", "host", "0", "1")),
        (both_sides_and_a_line_of_neither, "other", ("yes", "both", "1", "0")),
    ],
    ids=["the phone's side", "the host's side", "a conflict copy", "a mangled line"],
)
def test_what_an_offline_ticks_merge_left_is_told_apart_in_fixed_words_and_counts(
    devbox: Devbox,
    back_online: Callable[[Devbox], object],
    owner_saw: str,
    expected: tuple[str, str, str, str],
):
    steps = the_owner(devbox)
    steps["back online"].first = lambda: back_online(devbox)
    steps["what the phone shows"].reply = owner_saw
    # Whatever came of it, the copy is brought to both sides for the stage that follows.
    steps["ticked while the devbox is behind"].first = lambda: (devbox.scratch / LIST).write_text(
        the_list(5, items=5, ticked=(1, 2, 3))
    )

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert expected == (
        findings["offline_tick_came_back"],
        findings["offline_merge_in_copy"],
        findings["offline_other_lines_in_copy"],
        findings["offline_extra_files_in_copy"],
    )
    assert findings["offline_merge_on_phone"] == owner_saw
    assert ("offline_tick_came_back_seconds" in findings) == (expected[0] == "yes")
    assert devbox.is_as_it_was()


def test_a_merge_by_the_client_itself_that_keeps_one_side_is_told_apart_too(devbox: Devbox):
    """The devbox held a rewrite it hadn't sent: here the client sends it over the tick."""
    steps = the_owner(devbox)
    steps["ticked while the devbox is behind"].first = None
    steps["what the phone shows then"].reply = "host"

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert findings["unsynced_tick_came_back"] == "no"
    assert findings["unsynced_merge_in_copy"] == "host"
    assert findings["unsynced_merge_on_phone"] == "host"
    assert findings["offline_merge_in_copy"] == "both"


def test_what_never_shows_on_a_device_or_arrives_in_the_copy_is_a_no_with_no_time(
    devbox: Devbox,
):
    steps = the_owner(devbox)
    steps["the list shows on the phone"].reply = "n"
    steps["the list is on the Mac"].reply = "n"
    steps["tick on the phone"].first = None
    steps["the deleted file leaves"].reply = "n"
    steps["edit a daily note"].first = None

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    findings = devbox.findings()
    for key in (
        "host_write_reached_phone",
        "host_write_reached_mac",
        "phone_tick_came_back",
        "host_delete_left_phone",
        "daily_note_edit_arrived",
    ):
        assert findings[key] == "no", key
        assert f"{key}_seconds" not in findings, key
    assert devbox.is_as_it_was()


def test_a_file_the_client_touched_though_the_host_left_it_alone_is_found(devbox: Devbox):
    steps = the_owner(devbox)
    steps["the deleted file leaves"].first = lambda: os.utime(devbox.scratch / KEPT, (1, 1))

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    assert devbox.findings()["unchanged_file_left_alone"] == "no"


def test_a_change_outside_the_scratch_folder_while_two_way_is_counted(devbox: Devbox):
    """Whoever made it. The owner's own edits count too, and the findings say so."""
    steps = the_owner(devbox)

    def changed_outside() -> None:
        (devbox.vault / "Stand-in folder" / "stand-in-page.md").write_text("another line\n")
        (devbox.vault / "Stand-in folder" / "a new stand-in page.md").write_text("new\n")
        (devbox.vault / ".obsidian" / "app.json").unlink()

    steps["stray files"].first = changed_outside
    steps["Sync's activity"].reply = "something"

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert (
        findings["outside_files_two_way"],
        findings["outside_bytes_two_way"],
        findings["outside_added_two_way"],
        findings["outside_removed_two_way"],
        findings["outside_changed_two_way"],
    ) == ("3", "33", "1", "1", "1")
    assert findings["outside_changed_after_back"] == "1"
    assert findings["device_activity_outside_scratch"] == "something"


# The owner's answers, and what the spike says and keeps


def test_an_answer_is_one_of_the_fixed_words_and_nothing_typed_is_kept(devbox: Devbox):
    steps = the_owner(devbox)
    typed = "the ladder, as in my note about the stand-in roofer"
    run = Run(devbox)
    play(run, steps, to="the list shows on the phone")
    run.until(steps["the kept file is there too"].prompt)
    run.answer(typed)
    run.until("y or n")
    following = list(steps)[list(steps).index("the kept file is there too") :]
    play(run, {name: steps[name] for name in following}, to="back online")
    run.until(steps["what the phone shows"].prompt)
    run.answer(typed)
    run.until("that isn't one of them")
    following = list(steps)[list(steps).index("what the phone shows") :]
    play(run, {name: steps[name] for name in following})
    status = run.ends()

    assert status == 0, run.said
    findings = devbox.findings()
    assert findings["first_file_reached_phone"] == "yes"
    assert findings["offline_merge_on_phone"] == "both"
    for kept in devbox.spike_dir.iterdir():
        assert "roofer" not in kept.read_text(), kept.name


def test_every_finding_is_a_number_or_a_fixed_word(devbox: Devbox):
    the_spike(devbox)

    for key, value in devbox.findings().items():
        assert re.fullmatch(r"[a-z_]+", key), key
        assert re.fullmatch(r"\d+|[a-z]+(-[a-z]+)*", value), key


def test_the_spike_prints_and_keeps_no_name_or_line_of_the_vault_copy_nor_the_clients_setup(
    devbox: Devbox,
):
    """Counts, sizes, times, and yes or no: whatever a check prints can reach an issue."""
    steps = the_owner(devbox)
    run = Run(devbox)
    play(run, steps, to="nothing sent at first")
    run.until("A file the host writes")
    kept_meanwhile = {path.name: path.read_text() for path in devbox.spike_dir.iterdir()}
    following = list(steps)[list(steps).index("the list shows on the phone") :]
    play(run, {name: steps[name] for name in following})
    status = run.ends()

    assert status == 0, run.said
    kept = {path.name: path.read_text() for path in devbox.spike_dir.iterdir()}
    assert sorted(kept) == ["findings", "findings.md", "state"]
    assert sorted(kept_meanwhile) == ["findings", "outside-before", "state"]
    for text in (run.said, *kept.values(), *kept_meanwhile.values()):
        for kept_out in (*KEPT_OUT, "0123abcd", "app.json"):
            assert kept_out not in text, kept_out
    # What it keeps of the copy's files while it runs: numbers alone, a line a file.
    manifest = kept_meanwhile["outside-before"].splitlines()
    assert len(manifest) == 3
    assert all(re.fullmatch(r"\d+( \d+){3}", line) for line in manifest)
    # And nothing made from a file's name, which a guess at the name could be checked against.
    names = [str(path.relative_to(devbox.vault)) for path in devbox.vault.rglob("*")]
    names += [path.name for path in devbox.vault.rglob("*")]
    for text in (*kept.values(), *kept_meanwhile.values()):
        for name in names:
            for digest in (hashlib.sha256, hashlib.sha1, hashlib.md5):
                assert digest(name.encode()).hexdigest() not in text
    assert stat.S_IMODE(devbox.spike_dir.stat().st_mode) == 0o700


def test_the_findings_are_kept_under_the_tickets_questions_for_the_research_note(
    devbox: Devbox,
):
    the_spike(devbox)

    report = (devbox.spike_dir / "findings.md").read_text()
    headings = [line.removeprefix("## ") for line in report.splitlines() if line.startswith("## ")]
    assert headings[0].startswith("Before the switch: the copy against the server")
    assert headings[1].startswith("The fence")
    assert [heading[:2] for heading in headings[2:]] == [
        *("1.", "2.", "3.", "3,", "4.", "5.", "6.", "7.", "8."),
    ]
    listed = [line for line in report.splitlines() if line.startswith("- ")]
    # Every finding is under a question, with its time beside it.
    findings = devbox.findings()
    timed = [key for key in findings if key.endswith("_seconds")]
    assert len(listed) == 2 + len(findings) - len(timed)
    assert sum(bool(re.search(r", after \d+ seconds$", line)) for line in listed) == len(timed)
    assert "not measured" not in report.replace("`not measured` means", "")
    assert "- It wrote a file inside the scratch folder: yes" in listed
    assert "- What the copy held then (both, phone, host, neither): both" in listed

    shown = subprocess.run(
        [str(SPIKE), "--findings"], capture_output=True, text=True, env=devbox.env, check=False
    )
    assert shown.returncode == 0
    assert report in shown.stdout


def test_findings_before_any_spike_say_there_are_none(devbox: Devbox):
    shown = subprocess.run(
        [str(SPIKE), "--findings"], capture_output=True, text=True, env=devbox.env, check=False
    )

    assert shown.returncode == 0
    assert "No findings yet" in shown.stdout
    assert not devbox.spike_dir.exists()


def test_an_unknown_option_is_refused_with_the_usage(devbox: Devbox):
    result = subprocess.run(
        [str(SPIKE), "--forward"], capture_output=True, text=True, env=devbox.env, check=False
    )

    assert result.returncode == 2
    assert "usage: spike-vault-two-way.sh [--back | --findings]" in result.stderr
    assert changed_nothing(devbox)


def stages_in(function: str) -> int:
    body = re.search(rf"^{function}\(\) {{\n(.*?)^}}", SPIKE.read_text(), re.M | re.S)
    assert body, f"no {function} in the spike"
    return len(re.findall(r'^\s*stage "', body.group(1), re.M))


def test_the_progress_line_counts_every_stage_it_shows(devbox: Devbox):
    """As the wizard's: the spike never reads "Stage 14/13"."""
    text = SPIKE.read_text()
    whole = re.search(r"^whole_spike\(\) {\n(.*?)^}", text, re.M | re.S)
    assert whole
    forward = re.findall(r"^  (stage_\w+)$", whole.group(1), re.M)

    assert all(stages_in(function) == 1 for function in forward)
    assert f"SPIKE_STAGES={len(forward)}\n" in text
    assert f"BACK_STAGES={stages_in('back_stages')}\n" in text
    run = the_spike(devbox)
    total = len(forward) + stages_in("back_stages")
    assert re.findall(r"Stage (\d+)/(\d+)", run.said) == [
        (str(index), str(total)) for index in range(1, total + 1)
    ]


def test_a_spike_that_ran_isnt_run_over_its_findings(devbox: Devbox):
    the_spike(devbox)
    findings = (devbox.spike_dir / "findings").read_text()
    calls = len(devbox.sudo_calls())

    again = Run(devbox)
    status = again.ends()

    assert status == 1
    assert "the spike already ran, and went back" in again.said
    assert "To go back" not in again.said
    assert (devbox.spike_dir / "findings").read_text() == findings
    assert len(devbox.sudo_calls()) == calls
