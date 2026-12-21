"""The wiki view's move into the owner's vault (#206, for #183): `setup-wizard.sh --view`, the
way back (`--view-back`), and `view.sh`, which publishes by hand and probes the fence. These run
them here on stand-ins, over a stand-in vault copy and data root in a temporary home: a stand-in
`node` plays the Sync client, which is never run, stand-ins play `sudo` and `systemctl`, and the
test plays the owner and their devices, answering each prompt and changing the copy as Sync
would. The publisher is the real one, over a small fictional wiki. Nothing here is confined: the
probe's own refusals are tested where the kernel gives them, and the stage on the devbox is the
fence's test under systemd, as the two-way spike was (docs/research/vault-two-way-spike.md)."""

from __future__ import annotations

import errno
import fcntl
import getpass
import json
import os
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1]
WIZARD = DEPLOY / "setup-wizard.sh"
VIEW_SH = DEPLOY / "view.sh"

# The view's folder the owner names here, the pages the host generates at its root, and the
# hidden file the probe writes and removes.
VIEW = "Almanac"
PAGES = ("action-items.md", "lookups.md")
PROBE = ".pa-fence-probe"

# What the probe exits with: 0, or 64 plus what went wrong.
WROTE_NOTHING_INSIDE = 64 + 1
WROTE_OUTSIDE = 64 + 2
FAILED_OUTSIDE_OTHERWISE = 64 + 4

# A small fictional wiki, by its files' paths in its tree.
WIKI = {
    "index.md": "# Index\n\n## People\n- [[jordan-reyes]]: A neighbor.\n",
    "proposals.md": "# Proposals\n",
    "days/2026-10-05.md": "- Posts set for the pergola with [[jordan-reyes]] [ep:obsidian_0001]\n",
    "people/jordan-reyes.md": "# Jordan Reyes\n\n## Current state\nBuilding a pergola.\n",
}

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
    # the copy holds (a folder too, an empty one included), and reverts what differs, leaving
    # alone what starts with a dot at the vault's root. Two-way it uploads a folder or a file
    # only the copy holds, and downloads one only the server holds. The server is the folder
    # `server` beside the stand-in devbox, when the test made one; with none, the copy's files
    # are level with it.
    import filecmp, shutil, time
    root, vault = os.environ["STAND_IN_ROOT"], argv[argv.index("--path") + 1]
    mode = config.get("syncMode") or "bidirectional"
    if "--continuous" in argv or mode not in ("mirror-remote", "bidirectional"):
        sys.exit(f"the stand-in client only syncs once, mirroring or two-way: not {mode}")
    with open(os.path.join(root, "sync-state")) as state:
        if state.read().strip() == "active":
            print("Another sync instance is already running for this vault.", file=sys.stderr)
            sys.exit(1)
    print("Starting sync:")
    print(f"  Vault: {config['vaultName']} ({config['vaultId']})")
    print(f"  Location: {config['vaultPath']}")
    how = os.environ.get("STAND_IN_TWO_WAY" if mode == "bidirectional" else "STAND_IN_MIRROR", "")
    if how == "fails":
        print("Sync failed: Error: Failed to download file, no data.", file=sys.stderr)
        sys.exit(1)
    if how == "hangs":
        with open(os.path.join(root, "hanging-client"), "w") as out:
            out.write(str(os.getpid()))
        time.sleep(30)
    def files(top):
        found = set()
        for directory, folders, names in os.walk(top):
            if directory == top:
                folders[:] = [folder for folder in folders if not folder.startswith(".")]
                names = [name for name in names if not name.startswith(".")]
            found |= {os.path.relpath(os.path.join(directory, name), top) for name in names}
        return found
    def empty_folders(top):
        return {
            os.path.relpath(directory, top)
            for directory, folders, names in os.walk(top)
            if directory != top and not folders and not names
            and not os.path.relpath(directory, top).startswith(".")
        }
    server = os.path.join(root, "server")
    theirs = files(server) if os.path.isdir(server) else None
    ours = files(vault)
    if mode == "bidirectional":
        # With no server, every folder is on it but an empty one, which it hasn't seen yet (the
        # view's, just made).
        for folder in sorted(empty_folders(vault)):
            if theirs is None or not os.path.isdir(os.path.join(server, folder)):
                print("Uploading", folder)
                if theirs is not None:
                    os.makedirs(os.path.join(server, folder))
        for path in sorted(ours - theirs) if theirs is not None else ():
            print("Uploading file", path)
            os.makedirs(os.path.dirname(os.path.join(server, path)), exist_ok=True)
            shutil.copy2(os.path.join(vault, path), os.path.join(server, path))
            print("Upload complete", path)
        for path in sorted(theirs - ours) if theirs is not None else ():
            print("Downloading", path)
            os.makedirs(os.path.dirname(os.path.join(vault, path)), exist_ok=True)
            shutil.copy2(os.path.join(server, path), os.path.join(vault, path))
            print("Downloaded", path)
        if how == "sends-outside":
            print("Deleting remote file Stand-in folder/stand-in-page.md")
        if how == "says-more":
            print("Rebuilding the stand-in index")
        print("Fully synced")
        sys.exit()
    if theirs is not None:
        for path in sorted(theirs - ours):
            print("Restoring", path)
            print("Downloading", path)
            os.makedirs(os.path.dirname(os.path.join(vault, path)), exist_ok=True)
            shutil.copy2(os.path.join(server, path), os.path.join(vault, path))
            print("Downloaded", path)
        for path in sorted(ours - theirs):
            print("Removing local-only file", path)
            os.unlink(os.path.join(vault, path))
        for path in sorted(theirs & ours):
            if not filecmp.cmp(os.path.join(server, path), os.path.join(vault, path), False):
                print("Reverting", path)
                print("Downloading", path)
                shutil.copy2(os.path.join(server, path), os.path.join(vault, path))
                print("Downloaded", path)
    # A folder only the copy holds goes too, deepest first, once it holds nothing.
    while True:
        gone = [
            folder for folder in sorted(empty_folders(vault), key=len, reverse=True)
            if theirs is None or not any(path.startswith(folder + "/") for path in theirs)
        ]
        if not gone:
            break
        for folder in gone:
            print("Removing local-only folder", folder)
            os.rmdir(os.path.join(vault, folder))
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
if "bidirectional" in argv and os.environ.get("STAND_IN_SWITCH") == "ignored":
    # A client that takes the switch to two-way without a word, and keeps the vault as it was.
    argv = argv[: argv.index("--path") + 2]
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

# `sudo` on the stand-in devbox: it records the call and plays systemd for the two units the
# stage starts and stops. The Sync unit runs only if its runner accepts the vault's setup, as the
# real one does. The fenced unit's process is run with no fence, and for the probe the stand-in
# says what a fence that holds ($STAND_IN_FENCE) makes of it: a write outside refused. With
# `closed-by-its-mode` the copy's own mode stops the write outside, which is no fence.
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
    if unit == "pa-view-fenced.service":
        with open(os.path.join(os.environ["PA_VIEW_UNIT_DIR"], unit)) as text:
            text_lines = text.read().splitlines()
        [command] = [line for line in text_lines if line.startswith("ExecStart=")]
        command = shlex.split(command.removeprefix("ExecStart="))
        with open(os.path.join(root, "fenced-runs"), "a") as runs:
            runs.write(command[-1] + "\\n")
        shutil.copyfile(
            os.path.join(os.environ["PA_VIEW_UNIT_DIR"], unit),
            os.path.join(root, "fenced-unit-" + command[-1]),
        )
        fence = os.environ.get("STAND_IN_FENCE", "holds")
        vault = os.path.join(home, ".local/share/pa-vault")
        if fence == "hangs":
            import time
            with open(os.path.join(root, "hanging-fence"), "w") as out:
                out.write(str(os.getpid()))
            time.sleep(30)
        if fence == "closed-by-its-mode":
            os.chmod(vault, 0o500)
        status = subprocess.run(command, capture_output=True).returncode
        os.chmod(vault, 0o700)
        if command[-1] == "probe-fence" and fence in ("holds", "leaves-a-file"):
            status = {66: 0, 67: 65}.get(status, status)
        if command[-1] == "probe-fence" and fence == "leaves-a-file":
            # Something that writes into the view's folder meanwhile, as granted.
            [grant] = [line for line in text_lines if line.startswith(f'ReadWritePaths="-{vault}/')]
            folder = grant.removeprefix('ReadWritePaths="-').removesuffix('"')
            with open(os.path.join(folder, "stand-in-left.md"), "w") as out:
                out.write("a stand-in line\\n")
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
    import glob, shlex
    unit = argv[1]
    props = [argv[at + 1] for at, arg in enumerate(argv) if arg == "-p"]
    runner = os.path.join(home, ".local/share/pa/vault-sync/bin/pa-vault-sync")
    vault = os.path.join(home, ".local/share/pa-vault")
    # A unit as systemd loads it: its file from the first directory that has one (/etc's before
    # /run's), then its drop-ins. A path with a space in it is shown as systemd shows it.
    directories = (os.environ["PA_SYSTEMD_DIR"], os.environ["PA_VIEW_UNIT_DIR"])
    fragments = [os.path.join(d, unit) for d in directories]
    fragments = [path for path in fragments if os.path.exists(path)]
    drop_ins = sorted(
        p for d in directories for p in glob.glob(os.path.join(d, unit + ".d", "*.conf"))
    )
    writable, protect = [], {"ProtectHome": "no", "ProtectSystem": "no"}
    for path in fragments[:1] + drop_ins:
        for line in open(path).read().splitlines():
            key, _, value = line.partition("=")
            if key == "ReadWritePaths":
                writable = [] if not value else writable + [
                    "[unprintable]" if " " in entry else entry for entry in shlex.split(value)
                ]
            elif key in protect:
                protect[key] = value
    shown = {
        "ActiveState": read("sync-state", "inactive"),
        "ActiveEnterTimestamp": "Mon 2026-10-26 03:00:00 CDT",
        "NRestarts": "0",
        "ExecStart": f"{{ path={runner} ; argv[]={runner} run {vault} ; }}",
        "ExecMainStatus": read("fenced-status", "0"),
        "FragmentPath": fragments[0] if fragments else "",
        "DropInPaths": " ".join(drop_ins),
        "ReadWritePaths": " ".join(writable),
        **protect,
    }
    for prop in props:
        print(shown[prop] if "--value" in argv else f"{prop}={shown[prop]}")
"""

# What no line the stage prints, and no file it keeps once it's done, may hold: the names and
# lines of the stand-in vault's files (the daily-notes folder aside, a path the check prints),
# the view's folder's name, a line of the wiki, and the remote vault's name and id, which the
# client's configuration holds.
KEPT_OUT = ("Stand-in", "stand-in", "2026-10-01", VIEW, "pergola", "jordan", "0123abcd")
UNITS = ("pa-capture.service", "pa-capture.timer", "pa-nightly.service", "pa-nightly.timer")
SERVICES = ("pa-capture.service", "pa-nightly.service")
# The plain pauses, which the owner passes with Enter.
PAUSES = ("Press Enter to continue", "Ready to start?")


def executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class Devbox:
    """A devbox as it is before the move, in a temporary home: the vault copy syncing pull-only
    with no view named, the client installed at its pins (a stand-in), the Sync unit running,
    the schedules' units installed to run this checkout's code, and a data root with its owner
    and a seeded wiki."""

    def __init__(self, root: Path):
        self.root = root
        self.home = root / "home"
        self.home.mkdir(exist_ok=True)
        self.vault = self.home / ".local" / "share" / "pa-vault"
        self.view = self.vault / VIEW
        self.data_root = self.home / ".local" / "share" / "pa-home"
        self.systemd = root / "systemd"
        self.run_systemd = root / "run-systemd"
        self.client_config = root / "client-config.json"
        self.vault_env = self.home / ".config" / "pa" / "vault.env"
        self.state_dir = self.home / ".local" / "state" / "pa" / "vault-view-move"
        self.env = {
            "HOME": str(self.home),
            "USER": getpass.getuser(),
            "PATH": f"{root / 'bin'}:/usr/bin:/bin",
            "CALLS": str(root / "calls"),
            "CLIENT_CALLS": str(root / "client-calls"),
            "STAND_IN_ROOT": str(root),
            "STAND_IN_CLIENT_CONFIG": str(self.client_config),
            "PA_SYSTEMD_DIR": str(self.systemd),
            "PA_VIEW_UNIT_DIR": str(self.run_systemd),
            "PA_VIEW_WAIT": "2",
            "PA_VIEW_POLL": "0.05",
            # The owner's own terminal, where the stage names the view's folder once.
            "PA_VIEW_TTY": str(root / "tty"),
        }
        self.env["STAND_IN_NODE_VERSION"] = self.lib('printf %s "$PA_NODE_VERSION"')
        self.env["STAND_IN_CLIENT_VERSION"] = self.lib('printf %s "$PA_VAULT_SYNC_VERSION"')
        self._the_vault_copy()
        self._the_data_root()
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

    def _the_data_root(self) -> None:
        self.data_root.mkdir(parents=True)
        (self.data_root / "owner.env").write_text(
            "PA_OWNER_NAME='Argus McNevans'\n"
            "PA_OWNER_EMAILS=argus@example.com\n"
            "PA_TIME_ZONE=America/Chicago\n"
        )
        for path, text in WIKI.items():
            (self.data_root / "wiki" / path).parent.mkdir(parents=True, exist_ok=True)
            (self.data_root / "wiki" / path).write_text(text)
        (self.data_root / "wiki.git").mkdir()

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
        self.systemd.mkdir()
        self.run_systemd.mkdir()
        self.install_the_schedules()
        (self.systemd / "pa-vault-sync.service").write_text(self.lib("render_vault_sync_unit"))

    def install_the_schedules(self) -> None:
        for unit in UNITS:
            (self.systemd / unit).write_text(self.lib(f"render_schedule_unit {unit}"))

    # How the devbox stands

    def state(self) -> dict[str, str]:
        """What the stage keeps of a move under way: numbers and its own fixed words."""
        kept = self.state_dir / "state"
        lines = kept.read_text().splitlines() if kept.exists() else []
        return dict(line.split("=", 1) for line in lines)

    def sync_mode(self) -> str:
        return json.loads(self.client_config.read_text()).get("syncMode", "bidirectional")

    def sync_state(self) -> str:
        return (self.root / "sync-state").read_text()

    def client_calls(self) -> list[list[str]]:
        log = self.root / "client-calls"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def sudo_calls(self) -> list[str]:
        log = self.root / "calls"
        lines = log.read_text().splitlines() if log.exists() else []
        return [" ".join(json.loads(line)) for line in lines]

    def fenced_runs(self) -> list[str]:
        """What the fenced unit ran, in order."""
        log = self.root / "fenced-runs"
        return log.read_text().split() if log.exists() else []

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
            if (self.systemd / service).exists()
            for line in (self.systemd / service).read_text().splitlines()
            if line.startswith("ExecStart=")
        ]

    def outside_the_view(self) -> dict[str, str]:
        return {
            str(path.relative_to(self.vault)): path.read_text()
            for path in sorted(self.vault.rglob("*"))
            if path.is_file() and self.view not in path.parents
        }

    def published(self) -> list[str]:
        """The files the view's folder holds, hidden ones aside."""
        inside = (path.relative_to(self.view) for path in self.view.rglob("*") if path.is_file())
        return sorted(
            str(path) for path in inside if not any(part.startswith(".") for part in path.parts)
        )

    def the_jobs_view(self) -> str:
        """The view's folder as the capture cycle and the nightly job are given it."""
        return self.lib('job_environment; printf %s "${PA_VAULT_VIEW-none}"')

    def wrapper_check(self) -> subprocess.CompletedProcess[str]:
        runner = self.home / ".local" / "share" / "pa" / "vault-sync" / "bin" / "pa-vault-sync"
        return subprocess.run(
            [str(runner), "check", str(self.vault)],
            capture_output=True,
            text=True,
            env=self.env,
            check=False,
        )

    def check(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(DEPLOY / "check-vault-sync.sh")],
            capture_output=True,
            text=True,
            env=self.env,
            check=False,
        )

    def is_as_it_was(self) -> bool:
        """Back: pull-only with no view named or held, the Sync unit running, the jobs granted
        nothing in the copy and running what they ran, and the fenced unit gone."""
        return (
            "PA_VAULT_VIEW" not in self.vault_env.read_text()
            and self.sync_mode() == "pull-only"
            and self.sync_state() == "active"
            and self.granted_in_the_copy() == []
            and self.jobs()
            == [
                f"ExecStart={DEPLOY}/capture.sh",
                f"ExecStart={DEPLOY}/nightly.sh",
            ]
            and list(self.run_systemd.iterdir()) == []
        )

    def has_moved(self) -> bool:
        """The view is in its folder: vault.env names it and holds nothing back, the wrapper
        expects and finds two-way with conflicts merged, the Sync unit runs, the jobs' units
        grant the folder and nothing else in the copy, and the wiki, its action items page and
        its lookups page are published there."""
        vault_env = self.vault_env.read_text().splitlines()
        view = str(self.view.relative_to(self.vault))
        return (
            f'PA_VAULT_VIEW="{view}"' in vault_env
            and not [line for line in vault_env if line.startswith("PA_VAULT_VIEW_HOLD")]
            and self.the_jobs_view() == view
            and self.wrapper_check().stdout.strip()
            == f"{self.vault} syncs two-way, conflicts merged"
            and self.sync_state() == "active"
            and self.granted_in_the_copy() == [f'ReadWritePaths="-{self.view}"'] * 2
            and self.published() == sorted([*WIKI, *PAGES])
            and list(self.run_systemd.iterdir()) == []
        )


def granted_by_path() -> list[Path]:
    """The paths the schedules' units may write that are named outright in their templates, not
    under the instance's data root: the nightly job's /tmp, which its VM's image passes
    through. A vault copy under one of them is one that job may write, so the stage rightly
    goes back from it."""
    granted: list[Path] = []
    for unit in ("pa-capture.service", "pa-nightly.service"):
        for line in (DEPLOY / "schedules" / unit).read_text().splitlines():
            if line.startswith("ReadWritePaths="):
                entries = (entry.lstrip("-+") for entry in line.partition("=")[2].split())
                granted += [Path(entry) for entry in entries if entry.startswith("/")]
    return granted


def under_a_grant(path: Path) -> bool:
    return any(path.resolve().is_relative_to(granted) for granted in granted_by_path())


@pytest.fixture
def devbox_root(tmp_path: Path) -> Iterator[Path]:
    """Where a stand-in devbox lives: as on a real devbox, somewhere no job may write. That is
    pytest's temporary directory unless it is under /tmp, as it is by default, when it is a
    directory of its own under the user's cache instead."""
    if not under_a_grant(tmp_path):
        yield tmp_path
        return
    base = Path.home() / ".cache" / "pa-pytest-devboxes"
    if under_a_grant(base):
        pytest.skip("no directory outside what the jobs may write to put a devbox in")
    base.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=base))
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def devbox(devbox_root: Path) -> Devbox:
    return Devbox(devbox_root)


def run_view_sh(devbox: Devbox, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(VIEW_SH), *args], capture_output=True, text=True, env=devbox.env, check=False
    )


def a_view_named(devbox: Devbox, *, held: bool = False) -> None:
    """vault.env names the view's folder, made in the copy as install-schedules.sh makes it."""
    lines = f'PA_VAULT_VIEW="{VIEW}"\n' + ('PA_VAULT_VIEW_HOLD="yes"\n' if held else "")
    devbox.vault_env.write_text(devbox.vault_env.read_text() + lines)
    devbox.view.mkdir(exist_ok=True)


# Publishing by hand


def test_view_sh_publishes_the_wiki_into_the_views_folder_with_the_instances_configuration(
    devbox: Devbox,
):
    """As capture.sh runs a cycle: the data root, its owner and vault.env, from lib.sh."""
    a_view_named(devbox)

    result = run_view_sh(devbox, "publish")

    assert result.returncode == 0, result.stderr
    assert devbox.published() == sorted([*WIKI, *PAGES])
    assert result.stdout == f"view publish: wrote {len(WIKI) + len(PAGES)}, removed 0\n"
    for kept_out in KEPT_OUT:
        assert kept_out not in result.stdout + result.stderr


def test_view_sh_publishes_nothing_while_the_view_is_held(devbox: Devbox):
    """A move under way holds the view back until the first two-way pass is checked."""
    a_view_named(devbox, held=True)

    result = run_view_sh(devbox, "publish")

    assert result.returncode == 1
    assert "the view is held" in result.stderr
    assert "setup-wizard.sh --view" in result.stderr
    assert devbox.published() == []


def test_the_jobs_run_as_with_no_view_while_it_is_held(devbox: Devbox):
    """The capture cycle and the nightly job read the view from lib.sh's job_environment: held,
    they neither collect from the folder nor publish into it, and capture goes on."""
    a_view_named(devbox, held=True)
    held = devbox.the_jobs_view()
    devbox.vault_env.write_text(
        devbox.vault_env.read_text().replace('PA_VAULT_VIEW_HOLD="yes"\n', "")
    )

    assert held == "none"
    assert devbox.the_jobs_view() == VIEW


def test_a_hold_in_the_environment_holds_nothing(devbox: Devbox):
    """vault.env says whether the view is held, never the caller's environment."""
    a_view_named(devbox)

    seen = devbox.lib(
        'job_environment; printf %s "${PA_VAULT_VIEW-none}"', PA_VAULT_VIEW_HOLD="yes"
    )

    assert seen == VIEW


def test_view_sh_takes_only_its_own_commands(devbox: Devbox):
    a_view_named(devbox)

    result = run_view_sh(devbox, "unpublish")

    assert result.returncode == 2
    assert "usage: view.sh publish | view.sh probe-fence" in result.stderr
    assert devbox.published() == []


def test_the_check_fails_while_the_view_is_held(devbox: Devbox):
    """A move that stopped part-way shows in the check a development session reads."""
    a_view_named(devbox, held=True)
    devbox.set_up_sync("bidirectional")
    devbox.install_the_schedules()

    held = devbox.check()
    devbox.vault_env.write_text(
        devbox.vault_env.read_text().replace('PA_VAULT_VIEW_HOLD="yes"\n', "")
    )
    released = devbox.check()

    assert held.returncode == 1
    [line] = [line for line in held.stdout.splitlines() if "held" in line]
    assert line.startswith("  FAIL  ")
    assert "setup-wizard.sh --view" in line
    assert released.returncode == 0, released.stdout
    assert "held" not in released.stdout
    assert VIEW not in held.stdout + released.stdout


# The probe


def test_the_probe_leaves_nothing_in_the_views_folder(devbox: Devbox):
    """Its file inside is hidden, which the Sync client carries nowhere, and removed at once."""
    a_view_named(devbox)

    run_view_sh(devbox, "probe-fence")

    assert list(devbox.view.iterdir()) == []


def test_a_probe_that_could_write_outside_the_views_folder_says_so_and_leaves_nothing(
    devbox: Devbox,
):
    """With no fence the vault copy is the devbox user's to write: the probe's own exit status
    is how the stage learns the fence didn't hold."""
    a_view_named(devbox)
    before = sorted(path.name for path in devbox.vault.iterdir())

    result = run_view_sh(devbox, "probe-fence")

    assert result.returncode == WROTE_OUTSIDE
    assert sorted(path.name for path in devbox.vault.iterdir()) == before
    assert result.stdout + result.stderr == ""


def test_a_probe_stopped_outside_by_anything_but_a_read_only_filesystem_isnt_fenced(
    devbox: Devbox,
):
    """The fence makes the copy a read-only filesystem. A refusal by the copy's own permissions
    proves nothing about it."""
    a_view_named(devbox)
    devbox.vault.chmod(0o500)
    try:
        result = run_view_sh(devbox, "probe-fence")
    finally:
        devbox.vault.chmod(0o700)

    assert result.returncode == FAILED_OUTSIDE_OTHERWISE


def a_read_only_filesystem() -> Path | None:
    """A directory on a filesystem mounted read-only, if this machine has one to stand in for
    the fenced vault copy (a snap's squashfs, say)."""
    for line in Path("/proc/self/mounts").read_text().splitlines():
        _, mount, _, options, *_ = line.split()
        directory = Path(mount.replace("\\040", " "))
        if "ro" not in options.split(",") or not os.access(directory, os.X_OK):
            continue
        try:
            os.open(directory / PROBE, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except OSError as error:
            if error.errno == errno.EROFS:
                return directory
    return None


def test_a_probe_refused_by_a_read_only_filesystem_is_fenced(devbox: Devbox):
    """The refusal the fence gives. Here the whole copy is read-only, the view's folder too, so
    the probe says it wrote nothing inside, and that outside it was refused as fenced."""
    read_only = a_read_only_filesystem()
    if read_only is None:
        pytest.skip("needs a filesystem mounted read-only")
    a_view_named(devbox)
    shutil.rmtree(devbox.vault)
    devbox.vault.symlink_to(read_only)

    result = run_view_sh(devbox, "probe-fence")

    assert result.returncode == WROTE_NOTHING_INSIDE


def test_a_probe_with_no_view_named_probes_nothing(devbox: Devbox):
    before = sorted(str(path) for path in devbox.vault.rglob("*"))

    result = run_view_sh(devbox, "probe-fence")

    assert result.returncode == 1
    assert "names no view" in result.stderr
    assert sorted(str(path) for path in devbox.vault.rglob("*")) == before


def test_the_view_script_is_valid_bash_and_executable():
    result = subprocess.run(["bash", "-n", str(VIEW_SH)], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert VIEW_SH.stat().st_mode & stat.S_IXUSR


# The stage itself, on a stand-in devbox


class Run:
    """The wizard under way, with the test at its terminal as the owner."""

    def __init__(self, devbox: Devbox, *args: str, **env: str):
        # A session of its own, as a terminal's: Ctrl-C reaches the wizard and whatever it runs
        # in the foreground, and nothing else.
        self.process = subprocess.Popen(
            ["bash", str(WIZARD), *(args or ("--view",))],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={**devbox.env, **env},
            start_new_session=True,
        )
        self.said = ""
        self.status: int | None = None
        self._read_to = 0

    def _next_pause(self) -> tuple[int, int]:
        """Where the next plain pause starts and ends in what's unread, or (-1, -1)."""
        found = [(self.said.find(pause, self._read_to), pause) for pause in PAUSES]
        found = [(at, pause) for at, pause in found if at != -1]
        if not found:
            return -1, -1
        at, pause = min(found)
        return at, at + len(pause)

    def until(self, prompt: str, timeout: float = 30) -> None:
        """Reads up to `prompt`, pressing Enter at each plain pause on the way."""
        while True:
            found = self.said.find(prompt, self._read_to)
            paused, end = self._next_pause()
            if paused != -1 and (found == -1 or paused < found):
                self._read_to = end
                self.answer("")
            elif found != -1:
                self._read_to = found + len(prompt)
                return
            elif not self._more(timeout):
                raise AssertionError(f"no {prompt!r} in what the wizard said:\n{self.said[-3000:]}")

    def _more(self, timeout: float) -> bool:
        """Reads what the wizard says next: false once it has said everything. A wizard that
        says nothing for `timeout` seconds is waiting for an answer nobody gave."""
        assert self.process.stdout is not None
        if not select.select([self.process.stdout], [], [], timeout)[0]:
            self.process.kill()
            raise AssertionError(f"the wizard is waiting, after:\n{self.said[-3000:]}")
        chunk = os.read(self.process.stdout.fileno(), 65536)
        self.said += chunk.decode()
        return bool(chunk)

    def answer(self, reply: str) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(f"{reply}\n".encode())
        self.process.stdin.flush()

    def interrupt(self) -> int:
        """Ctrl-C at the prompt it's waiting at."""
        self.signal(signal.SIGINT)
        return self.ends()

    def signal(self, sent: signal.Signals) -> None:
        """Sends `sent` once the wizard is blocked reading the owner's answer from its pipe. A
        signal that lands after the prompt is printed but before the read starts is acted on
        only when the read returns, which no answer would make it do; nobody at a terminal is
        that quick."""
        wchan = Path(f"/proc/{self.process.pid}/wchan")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                if wchan.read_text().endswith("pipe_read"):
                    break
            except OSError:
                time.sleep(0.5)
                break
            time.sleep(0.01)
        self.process.send_signal(sent)

    def press_ctrl_c(self) -> None:
        """Ctrl-C at a terminal: SIGINT to the wizard and everything in its foreground."""
        os.killpg(self.process.pid, signal.SIGINT)

    def once(self, started: Path, timeout: float = 30) -> None:
        """Reads what the wizard says, pressing Enter at each plain pause, until `started`
        exists: what a stand-in writes once a long command of the wizard's is under way."""
        deadline = time.monotonic() + timeout
        while not started.exists():
            assert time.monotonic() < deadline, f"{started.name} never began:\n{self.said[-3000:]}"
            paused, end = self._next_pause()
            if paused != -1:
                self._read_to = end
                self.answer("")
            assert self.process.stdout is not None
            if select.select([self.process.stdout], [], [], 0.05)[0]:
                self.said += os.read(self.process.stdout.fileno(), 65536).decode()

    def ends(self, timeout: float = 60) -> int:
        """Reads to the end, pressing Enter at each plain pause: the exit status."""
        while True:
            paused, end = self._next_pause()
            if paused != -1:
                self._read_to = end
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


def the_owner() -> dict[str, Step]:
    """The owner's part when everything works, in order: each prompt, by a name the tests know
    it by."""
    return {
        "go ahead": Step("switch the vault copy to two-way? [y/N]", "y"),
        "name the folder": Step("The view's folder, relative to the vault", VIEW),
        "nothing sent at first": Step("Type one of them:", "nothing"),
        "the page shows on the phone": Step("Press Enter the moment the action items page shows"),
        "the folder is on the Mac": Step("Does the Mac show the folder too?", "y"),
        "the old view is gone": Step("its git directory and its iCloud folder gone? [y/N]", "y"),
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


def the_move(devbox: Devbox, steps: dict[str, Step] | None = None, **env: str) -> Run:
    """The stage run whole, with the owner answering `steps`."""
    run = Run(devbox, **env)
    play(run, steps or the_owner())
    run.ends()
    return run


def how_the_client_was_run(devbox: Devbox) -> list[str]:
    """Each mode the client was set to and each sync it ran, in order."""
    return [
        "sync" if call[0] == "sync" else call[call.index("--mode") + 1]
        for call in devbox.client_calls()
        if call[0] == "sync" or "--mode" in call
    ]


TIMES = {"started": "", "switched": "", "finished": ""}


def test_the_stage_moves_the_view_into_the_owners_vault(devbox: Devbox):
    before = devbox.outside_the_view()

    run = the_move(devbox)

    assert run.status == 0, run.said
    assert devbox.has_moved()
    assert devbox.outside_the_view() == before
    assert devbox.check().returncode == 0
    # What it keeps of the move: numbers, and its own fixed words.
    assert devbox.state() | TIMES == {
        "started": "",
        "outside_files_before": "3",
        "outside_bytes_before": "35",
        "fence": "held",
        "switched": "",
        "outside_files_first_pass": "3",
        "outside_bytes_first_pass": "35",
        "outside_added_first_pass": "0",
        "outside_removed_first_pass": "0",
        "outside_changed_first_pass": "0",
        "first_sync": "clean",
        "first_pass": "nothing",
        "seen_on_devices": "yes",
        "old_view": "retired",
        "finished": "",
    }


def carry_on(run: Run, steps: dict[str, Step] | None = None, timeout: float = 60) -> int:
    """Answers whichever of `steps` the wizard asks, in whatever order, to its end: the exit
    status. For a run that skips what's done, or goes back part-way."""
    prompts = list((steps or the_owner()).values())
    while True:
        asked = [(run.said.find(step.prompt, run._read_to), step) for step in prompts]
        asked = [(at, step) for at, step in asked if at != -1]
        paused, end = run._next_pause()
        if asked and (paused == -1 or min(at for at, _ in asked) < paused):
            at, step = min(asked, key=lambda found: found[0])
            run._read_to = at + len(step.prompt)
            if step.first:
                step.first()
            run.answer(step.reply)
        elif paused != -1:
            run._read_to = end
            run.answer("")
        elif not run._more(timeout):
            break
    assert run.process.stdin is not None
    run.process.stdin.close()
    run.status = run.process.wait(timeout)
    return run.status


def deleted_on_a_device(devbox: Devbox) -> Callable[[], None]:
    """The owner deletes the view's folder on a device, and Sync brings the deletion to the
    copy: every file it carried goes. What it never carried, hidden, stays."""

    def delete() -> None:
        for name in devbox.published():
            (devbox.view / name).unlink()

    return delete


def going_back(devbox: Devbox, delete: Step | None = None, **env: str) -> Run:
    """`--view-back`, with the owner deleting the view's folder on a device if asked."""
    step = delete or Step("Press Enter once you've deleted it", first=deleted_on_a_device(devbox))
    run = Run(devbox, "--view-back", **env)
    carry_on(run, {"delete the folder": step})
    return run


def set_two_way(devbox: Devbox) -> list[list[str]]:
    return [call for call in devbox.client_calls() if "bidirectional" in call]


# Its order


def test_the_copy_is_levelled_and_the_fence_proved_before_it_goes_two_way(devbox: Devbox):
    """The first two-way pass sends every difference between the copy and the server, so the
    client first mirrors the server, once, with the Sync unit stopped. And the fence has held
    before anything syncs two-way."""
    run = the_move(devbox)

    assert run.status == 0, run.said
    assert how_the_client_was_run(devbox) == [*ONCE, "bidirectional", "sync"]
    syncs = [call for call in devbox.client_calls() if call[0] == "sync"]
    assert syncs == [["sync", "--path", str(devbox.vault)]] * 2
    [two_way] = set_two_way(devbox)
    assert two_way[3:] == ["--mode", "bidirectional", "--conflict-strategy", "merge"]
    sudo = devbox.sudo_calls()
    stopped = sudo.index("systemctl stop pa-vault-sync.service")
    probed = sudo.index("systemctl start pa-view-fenced.service")
    started = sudo.index("systemctl start pa-vault-sync.service")
    assert stopped < probed < started
    said = run.said
    stages = [
        "Name the view's folder",
        "Bring the copy level with the server",
        "Fence the view's folder",
        "Switch the copy to two-way",
        "What the first two-way pass sent",
        "Publish the wiki into the folder",
        "See the folder on the phone and the Mac",
        "Retire the old view",
    ]
    assert [said.index(stage) for stage in stages] == sorted(said.index(stage) for stage in stages)
    assert "Stage 9/9" in said
    assert "Stage 10/" not in said


def test_nothing_is_published_until_the_first_two_way_pass_is_checked(devbox: Devbox):
    """While the owner reads Sync's activity the view is named and held: the copy syncs
    two-way, the units grant the folder, and the jobs still run as with no view."""
    steps = the_owner()
    run = Run(devbox)
    play(run, steps, to="name the folder")
    run.until(steps["nothing sent at first"].prompt)

    vault_env = devbox.vault_env.read_text().splitlines()
    the_jobs_view, fenced, published = (
        devbox.the_jobs_view(),
        devbox.fenced_runs(),
        devbox.published(),
    )
    mode, granted = devbox.sync_mode(), devbox.granted_in_the_copy()
    run.answer("nothing")
    carry_on(run)

    assert f'PA_VAULT_VIEW="{VIEW}"' in vault_env
    assert 'PA_VAULT_VIEW_HOLD="yes"' in vault_env
    assert the_jobs_view == "none"
    assert (mode, granted) == ("bidirectional", [f'ReadWritePaths="-{devbox.view}"'] * 2)
    assert (fenced, published) == (["probe-fence"], [])
    assert run.status == 0, run.said
    assert devbox.fenced_runs() == ["probe-fence", "publish"]
    assert devbox.has_moved()


@pytest.mark.parametrize("action", ["probe-fence", "publish"])
def test_the_fenced_process_runs_as_the_capture_unit_is_installed_but_for_what_it_runs(
    devbox: Devbox, action: str
):
    """Its confinement is the installed capture unit's, word for word: nothing restates it. So
    the first publish is fenced as every later one is."""
    the_move(devbox)

    fenced_unit = (devbox.root / f"fenced-unit-{action}").read_text().splitlines()
    capture = (devbox.systemd / "pa-capture.service").read_text().splitlines()
    lines = zip(fenced_unit, capture, strict=True)
    differing = [(ours, theirs) for ours, theirs in lines if ours != theirs]
    assert [theirs.split("=")[0] for _, theirs in differing] == ["Description", "ExecStart"]
    assert f"ExecStart={VIEW_SH} {action}" in fenced_unit
    assert f'ReadWritePaths="-{devbox.view}"' in fenced_unit
    assert "ProtectHome=read-only" in fenced_unit
    # And it's gone once it has run: nothing is left to start again.
    assert list(devbox.run_systemd.iterdir()) == []


# The folder


def nothing_changed(devbox: Devbox) -> bool:
    return (
        [call for call in devbox.sudo_calls() if call != "-v"] == []
        and not devbox.state_dir.exists()
        and devbox.is_as_it_was()
        and all("--mode" not in call for call in devbox.client_calls())
    )


@pytest.mark.parametrize(
    ("folder", "why"),
    [
        ("Daily", "is the daily-notes folder, holds it, or is in it"),
        ("Daily/Almanac", "is the daily-notes folder, holds it, or is in it"),
        ("daily", "is the daily-notes folder, holds it, or is in it"),
        ("", "is empty"),
        (".almanac", "is hidden, or in a hidden folder"),
        ("Almanac/../Daily", "climbs out of the vault"),
        ("Alma[nac]", "holds a character a link can't"),
        ("Alma$nac", "holds a $ or a backquote, which vault.env can't carry"),
        ("Stand-in folder", "is already in the copy, and isn't empty (1 files)"),
        ("stand-in folder", "differs only by case, or by how its letters are encoded"),
        ("Stand-in folder/stand-in-page.md", "is already in the copy, and isn't a folder"),
    ],
)
def test_a_folder_that_wont_do_is_refused_before_anything_changes(
    devbox: Devbox, folder: str, why: str
):
    """Above all one that is the daily-notes folder, holds it, or is in it: the wiki's day logs
    would be captured as the owner's daily notes. And one the vault already has: a publish
    removes whatever else the folder holds."""
    steps = the_owner()
    steps["name the folder"].reply = folder
    in_the_copy = sorted(str(path) for path in devbox.vault.rglob("*"))
    vault_env = devbox.vault_env.read_text()

    run = Run(devbox)
    play(run, steps, to="name the folder")
    status = run.ends()

    assert status == 1
    assert f"that folder {why}" in run.said
    assert "nothing was named" in run.said
    assert "To go back" not in run.said
    assert nothing_changed(devbox)
    assert devbox.vault_env.read_text() == vault_env
    assert sorted(str(path) for path in devbox.vault.rglob("*")) == in_the_copy
    # What the owner typed is never said back, nor what the copy holds there.
    for kept_out in KEPT_OUT:
        assert kept_out not in run.said


def test_a_folder_already_there_is_refused_even_empty(devbox: Devbox):
    """An empty folder the owner made is theirs all the same: going back would have them delete
    it on their devices."""
    devbox.view.mkdir()

    run = Run(devbox)
    play(run, the_owner(), to="name the folder")
    status = run.ends()

    assert status == 1
    assert "that folder is already in the copy, as an empty folder" in run.said
    assert nothing_changed(devbox)
    assert devbox.view.is_dir()


# The same name to the Mac's filesystem: é as one character, and as e and an accent.
COMPOSED, DECOMPOSED = "Café", "Café"


def test_a_folder_that_differs_only_by_how_its_letters_are_encoded_is_refused(devbox: Devbox):
    (devbox.vault / DECOMPOSED).mkdir()
    (devbox.vault / DECOMPOSED / "stand-in-page.md").write_text("a stand-in line\n")
    steps = the_owner()
    steps["name the folder"].reply = COMPOSED

    run = Run(devbox)
    play(run, steps, to="name the folder")
    status = run.ends()

    assert status == 1
    assert "differs only by case, or by how its letters are encoded" in run.said
    assert nothing_changed(devbox)


def test_a_folder_in_the_daily_notes_folder_as_the_mac_compares_names_is_refused(
    devbox: Devbox,
):
    daily = devbox.vault / DECOMPOSED
    (devbox.vault / "Daily").rename(daily)
    devbox.vault_env.write_text(devbox.vault_env.read_text().replace('"Daily"', f'"{DECOMPOSED}"'))
    steps = the_owner()
    steps["name the folder"].reply = f"{COMPOSED.lower()}/{VIEW}"

    run = Run(devbox)
    play(run, steps, to="name the folder")
    status = run.ends()

    assert status == 1
    assert "that folder is the daily-notes folder, holds it, or is in it" in run.said
    assert not (daily / VIEW).exists()


def test_the_stage_starts_only_once_vault_env_names_the_daily_notes_folder(devbox: Devbox):
    """Without it the stage couldn't tell a folder in the daily-notes folder from any other."""
    devbox.vault_env.write_text(f'PA_VAULT_DIR="{devbox.vault}"\n')

    run = Run(devbox)
    status = run.ends()

    assert status == 1
    assert "names no daily-notes folder" in run.said
    assert devbox.sudo_calls() == []
    assert not devbox.state_dir.exists()


def test_a_folder_in_a_folder_with_a_space_in_its_name_is_fenced_and_published_as_one_path(
    devbox: Devbox,
):
    devbox.view = devbox.vault / "Reference" / "The almanac"
    steps = the_owner()
    steps["name the folder"].reply = "Reference/The almanac"
    before = devbox.outside_the_view()

    run = the_move(devbox, steps)

    assert run.status == 0, run.said
    assert devbox.has_moved()
    assert devbox.outside_the_view() == before
    assert "almanac" not in run.said


# Where it starts from


def test_the_owner_can_decline_before_anything_changes(devbox: Devbox):
    run = Run(devbox)
    run.until("switch the vault copy to two-way? [y/N]")
    run.answer("")
    status = run.ends()

    assert status == 0
    assert "Nothing was changed." in run.said
    assert devbox.sudo_calls() == []
    assert nothing_changed(devbox)


def test_the_stage_says_what_the_first_two_way_pass_can_do_before_it_asks(devbox: Devbox):
    run = Run(devbox)
    run.until("switch the vault copy to two-way? [y/N]")
    run.answer("n")
    run.ends()

    opening = " ".join(run.said.split())
    assert "Sync's version history" in opening
    assert "tmux" in opening
    assert "isn't on the server is removed from the copy" in opening
    assert (
        "a change made in the copy by hand, outside the PA's units, reaches your devices" in opening
    )
    assert f"{WIZARD} --view-back" in opening
    # A note made from the action items page lands in the folder, where a publish removes it.
    assert "Default location for new notes" in opening
    assert "the next publish removes it" in opening


def installed(devbox: Devbox, name: str) -> Path:
    return devbox.home / ".local" / "share" / "pa" / "vault-sync" / name


@pytest.mark.parametrize(
    ("unpinned", "env"),
    [
        (lambda devbox: None, {"STAND_IN_NODE_VERSION": "20.0.0"}),
        (lambda devbox: None, {"STAND_IN_CLIENT_VERSION": "0.0.13"}),
        (lambda devbox: installed(devbox, "package-lock.json").write_text("{}\n"), {}),
        (lambda devbox: installed(devbox, "bin/pa-vault-sync").write_text("#!/bin/sh\n"), {}),
    ],
    ids=["another Node", "another client", "another lockfile", "another runner"],
)
def test_the_stage_starts_only_with_the_client_at_its_pins(
    devbox: Devbox, unpinned: Callable[[Devbox], object], env: dict[str, str]
):
    """The client levels the copy and makes the first two-way pass: the same client, at the
    checkout's pins, from start to end. install-vault-sync.sh would install another between."""
    unpinned(devbox)

    run = Run(devbox, **env)
    status = run.ends()

    assert status == 1
    assert "isn't as this checkout pins it: run install-vault-sync.sh" in run.said
    assert devbox.sudo_calls() == []
    assert not devbox.state_dir.exists()


def test_nothing_is_installed_between_levelling_and_the_first_two_way_pass(devbox: Devbox):
    run = the_move(devbox)

    assert run.status == 0, run.said
    assert "install-vault-sync.sh" not in run.said


def another_checkouts_units(devbox: Devbox) -> None:
    """The units as another checkout installed them: they run its scripts."""
    other = devbox.root / "another-checkout" / "deploy" / "home"
    for unit in UNITS:
        installed = devbox.systemd / unit
        installed.write_text(installed.read_text().replace(str(DEPLOY), str(other)))


@pytest.mark.parametrize(
    ("found", "why"),
    [
        (lambda devbox: devbox.set_up_sync("bidirectional"), "syncs two-way with no view named"),
        (lambda devbox: devbox.client_config.unlink(), "no sync is set up"),
        (lambda devbox: (devbox.root / "sync-state").write_text("failed"), "isn't running"),
        (
            lambda devbox: (devbox.systemd / "pa-nightly.service").unlink(),
            "aren't installed to run",
        ),
        (another_checkouts_units, "aren't installed to run this checkout"),
        (lambda devbox: (devbox.data_root / "wiki.git").rmdir(), "the wiki isn't seeded yet"),
        (
            lambda devbox: devbox.vault_env.write_text(
                devbox.vault_env.read_text() + 'PA_VAULT_VIEW="Daily"\n'
            ),
            "names a folder that won't do",
        ),
    ],
    ids=[
        "two-way already",
        "no sync",
        "sync stopped",
        "no units",
        "the units run another checkout",
        "no wiki",
        "a view that won't do",
    ],
)
def test_the_stage_starts_only_from_a_devbox_it_can_move_and_changes_nothing_else(
    devbox: Devbox, found: Callable[[Devbox], object], why: str
):
    found(devbox)
    in_the_copy = sorted(str(path) for path in devbox.vault.rglob("*"))
    vault_env, jobs = devbox.vault_env.read_text(), devbox.jobs()

    run = Run(devbox)
    status = run.ends()

    assert status == 1
    assert why in run.said
    assert "To go back" not in run.said
    assert devbox.sudo_calls() == []
    assert not devbox.state_dir.exists()
    assert sorted(str(path) for path in devbox.vault.rglob("*")) == in_the_copy
    assert devbox.vault_env.read_text() == vault_env
    assert devbox.jobs() == jobs
    assert all("--mode" not in call for call in devbox.client_calls())
    for kept_out in KEPT_OUT:
        assert kept_out not in run.said


def test_another_data_root_than_the_jobs_run_on_is_refused_before_anything_changes(
    devbox: Devbox, tmp_path: Path
):
    """The jobs publish the wiki of the data root they run on. A synthetic one named in the
    owner's terminal would be checked here, and its wiki never the one published."""
    synthetic = tmp_path / "pa-home-synthetic"
    shutil.copytree(devbox.data_root, synthetic)

    run = Run(devbox, PA_DATA_ROOT=str(synthetic))
    status = run.ends()

    assert status == 1
    assert "unset PA_DATA_ROOT" in run.said
    assert devbox.sudo_calls() == []
    assert nothing_changed(devbox)


# The copy is level with the server before it goes two-way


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
    steps = the_owner()

    run = Run(devbox)
    play(run, steps, to="name the folder")
    run.until(steps["nothing sent at first"].prompt)
    in_the_copy, state = devbox.outside_the_view(), devbox.state()
    run.interrupt()

    # The copy holds what the server holds, and its own hidden files, which never sync.
    assert in_the_copy == {**server, ".obsidian/app.json": "{}\n"}
    assert "in 2 passes the client restored 1, removed 3 and reverted 1" in run.said
    assert "1 files were added to the copy, 2 removed, 1 changed" in run.said
    assert (state["outside_files_before"], state["outside_added_first_pass"]) == ("4", "0")
    assert how_the_client_was_run(devbox) == [
        *("mirror-remote", "sync", "sync", "pull-only"),
        *("bidirectional", "sync"),
    ]
    # The client names each file it touches, and the configuration: none of it is said or kept.
    kept = [path.read_text() for path in devbox.state_dir.iterdir()]
    for text in (run.said, *kept):
        for kept_out in (*KEPT_OUT, "pa-pull-only-check", "Restoring", "Reverting"):
            assert kept_out not in text, kept_out


def a_server_that_holds_the_folder(devbox: Devbox) -> Path:
    """A server level with the copy but for a folder named as the view, with a note of the
    owner's in it, which the copy lacks: deleted from the pull-only copy by hand, say, or left
    on a device by a way back whose deletion was put off. The note, on the server, is returned."""
    server = devbox.root / "server"
    for path in devbox.vault.rglob("*"):
        relative = path.relative_to(devbox.vault)
        if path.is_file() and not relative.parts[0].startswith("."):
            (server / relative).parent.mkdir(parents=True, exist_ok=True)
            (server / relative).write_bytes(path.read_bytes())
    note = server / VIEW / "a stand-in note of the owner's.md"
    note.parent.mkdir(parents=True)
    note.write_text("a stand-in line of the owner's\n")
    return note


def test_a_folder_the_server_holds_by_the_views_name_sends_the_stage_back_once_levelled(
    devbox: Devbox,
):
    """Levelling restores what the server holds, the folder too. A publish would then remove the
    owner's note from it, and the removal would reach their devices: so the folder is looked at
    again once the copy is level, and the stage goes back before the copy goes two-way."""
    note = a_server_that_holds_the_folder(devbox)

    run = Run(devbox)
    status = carry_on(run)

    assert status == 1
    assert "the server holds a folder by the view's name" in run.said
    assert set_two_way(devbox) == []
    assert devbox.fenced_runs() == []
    assert devbox.is_as_it_was()
    # The owner's folder stays, on the server and in the copy, as levelling brought it.
    assert note.exists()
    assert (devbox.view / note.name).read_text() == note.read_text()
    for kept_out in KEPT_OUT:
        assert kept_out not in run.said


def test_a_folder_that_holds_anything_when_the_copy_would_go_two_way_sends_the_stage_back(
    devbox: Devbox,
):
    """Between levelling and the switch the Sync unit is stopped, so nothing should arrive in
    the folder. Something that did (here, left by the fenced process) would be sent, and then
    removed by a publish: the folder is looked at once more just before the switch."""
    run = Run(devbox, STAND_IN_FENCE="leaves-a-file")
    status = carry_on(run)

    assert status == 1
    assert "the view's folder isn't empty just before the switch" in run.said
    assert set_two_way(devbox) == []
    assert devbox.is_as_it_was()
    # What's in it wasn't this move's to remove: it stays, and is said to.
    assert (devbox.view / "stand-in-left.md").exists()
    assert "it stays in the copy" in run.said


@pytest.mark.parametrize(
    ("mirror", "last_pass"),
    [
        ("never-level", "pass 3 brought the copy nearer the server"),
        ("always-changing", "pass 3 found no difference, and a change arrived"),
        ("fails", "pass 1 failed"),
        ("hangs", "pass 1 timed-out"),
    ],
)
def test_a_copy_that_cant_be_shown_level_never_goes_two_way(
    devbox: Devbox, mirror: str, last_pass: str
):
    """A pass that isn't clean stops the stage: what can't be shown level could send something
    to the owner's devices. It goes back, and the copy syncs pull-only again."""
    run = Run(devbox, STAND_IN_MIRROR=mirror, PA_VIEW_PASS="1" if mirror == "hangs" else "60")
    status = carry_on(run)

    assert status == 1
    assert last_pass in run.said
    assert "the copy can't be shown level with the server" in run.said
    assert set_two_way(devbox) == []
    assert devbox.fenced_runs() == []
    assert "PA_VAULT_VIEW" not in devbox.vault_env.read_text()
    assert not devbox.view.exists()
    assert devbox.is_as_it_was()
    assert devbox.check().returncode == 0
    for kept_out in KEPT_OUT:
        assert kept_out not in run.said


# The fence comes first


@pytest.mark.parametrize(
    ("fence", "attempt"),
    [
        ("broken", "written: there is no fence"),
        ("closed-by-its-mode", "stopped, but not as a read-only filesystem"),
    ],
    ids=["it wrote outside", "it was stopped, but not by the fence"],
)
def test_a_fence_that_doesnt_hold_sends_the_stage_back_before_the_copy_goes_two_way(
    devbox: Devbox, fence: str, attempt: str
):
    """The stand-in confines nothing, so the probe writes outside the folder unless the copy's
    own mode stops it, which is no fence either."""
    run = Run(devbox, STAND_IN_FENCE=fence)
    status = carry_on(run)

    assert status == 1
    assert f"its write outside: {attempt}" in run.said
    assert "before anything syncs two-way" in run.said
    assert set_two_way(devbox) == []
    assert devbox.fenced_runs() == ["probe-fence"]
    assert devbox.is_as_it_was()
    assert not devbox.view.exists()
    assert devbox.check().returncode == 0
    assert [path.name for path in devbox.vault.iterdir() if path.name.startswith(".pa")] == []


def a_drop_in(devbox: Devbox, unit: str, text: str) -> None:
    """A drop-in for `unit` beside it in /etc's systemd directory, as `systemctl edit` writes."""
    (devbox.systemd / f"{unit}.d").mkdir()
    (devbox.systemd / f"{unit}.d" / "override.conf").write_text(f"[Service]\n{text}\n")


@pytest.mark.parametrize(
    ("unit", "text"),
    [
        ("pa-capture.service", "ReadWritePaths={vault}"),
        ("pa-nightly.service", "ReadWritePaths={vault}"),
        ("pa-nightly.service", "ProtectHome=no"),
        ("pa-capture.service", "ProtectSystem=full"),
    ],
    ids=["capture writes the copy", "nightly writes the copy", "nightly's home", "capture's /"],
)
def test_a_job_whose_drop_ins_unfence_the_copy_sends_the_stage_back_before_the_probe(
    devbox: Devbox, unit: str, text: str
):
    """The probe runs the capture unit's file alone: drop-ins aren't copied. So the jobs as
    systemd has them loaded, drop-ins and all, must be fenced as the probe is, or the probe
    proves nothing of them. The nightly job is never probed: it must be fenced as the probe."""
    a_drop_in(devbox, unit, text.format(vault=devbox.vault))

    run = Run(devbox)
    status = carry_on(run)

    assert status == 1
    assert f"{unit} as systemd has it loaded isn't fenced as the probe is" in run.said
    assert "before anything syncs two-way" in run.said
    assert devbox.fenced_runs() == []
    assert set_two_way(devbox) == []
    assert devbox.is_as_it_was()


def test_the_stand_in_devbox_lives_where_no_job_may_write_whatever_pytests_basetemp(
    devbox: Devbox,
):
    """A real devbox keeps the vault copy in its home. Under /tmp, which the nightly job may
    write, the stage goes back from it, rightly: so the stand-in mustn't live there."""
    assert granted_by_path() == [Path("/tmp")]
    assert not under_a_grant(devbox.vault)

    run = the_move(devbox)

    assert run.status == 0, run.said
    assert devbox.has_moved()


def test_a_vault_copy_the_nightly_job_may_write_sends_the_stage_back_before_the_probe():
    """The nightly job may write /tmp, so a copy under it is one the job could write whole: its
    fence in the copy isn't the probe's, which proves nothing of it."""
    root = Path(tempfile.mkdtemp(dir="/tmp"))
    try:
        devbox = Devbox(root)
        assert under_a_grant(devbox.vault)

        run = Run(devbox)
        status = carry_on(run)

        assert status == 1
        assert "pa-nightly.service as systemd has it loaded isn't fenced as the probe is" in (
            run.said
        )
        assert "before anything syncs two-way" in run.said
        assert devbox.fenced_runs() == []
        assert set_two_way(devbox) == []
        assert devbox.is_as_it_was()
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_a_vault_copy_linked_to_where_the_nightly_job_may_write_sends_the_stage_back(
    devbox: Devbox,
):
    """The fence is told by where the copy is, not by the name it is reached by: a copy whose
    path is a link into /tmp is one the nightly job may write."""
    elsewhere = Path(tempfile.mkdtemp(dir="/tmp"))
    try:
        shutil.move(devbox.vault, elsewhere / "pa-vault")
        devbox.vault.symlink_to(elsewhere / "pa-vault")

        run = Run(devbox)
        status = carry_on(run)

        assert status == 1
        assert "pa-nightly.service as systemd has it loaded isn't fenced as the probe is" in (
            run.said
        )
        assert set_two_way(devbox) == []
    finally:
        shutil.rmtree(elsewhere, ignore_errors=True)


def test_a_drop_in_that_leaves_the_fence_alone_doesnt_stop_the_stage(devbox: Devbox):
    a_drop_in(devbox, "pa-capture.service", "Environment=STAND_IN=1")

    run = the_move(devbox)

    assert run.status == 0, run.said
    assert devbox.has_moved()


def test_a_unit_of_the_probes_name_in_etc_sends_the_stage_back_before_the_probe(devbox: Devbox):
    """systemd reads /etc's before /run's: the probe would run another unit than the one the
    stage installed."""
    (devbox.systemd / "pa-view-fenced.service").write_text(
        "[Service]\nExecStart=/bin/true\nProtectSystem=strict\nProtectHome=read-only\n"
    )

    run = Run(devbox)
    status = carry_on(run)

    assert status == 1
    assert "another pa-view-fenced.service, in" in run.said
    assert devbox.fenced_runs() == []
    assert set_two_way(devbox) == []
    assert "PA_VAULT_VIEW" not in devbox.vault_env.read_text()


# Right after the switch


def test_the_first_two_way_pass_runs_once_with_the_sync_unit_stopped_before_anything_is_asked(
    devbox: Devbox,
):
    """As levelling does: the client runs once, two-way now, and must end fully synced, having
    sent nothing outside the view's folder by its own count. Only then is the Sync unit started
    and the owner asked what Sync's activity shows."""
    run = the_move(devbox)

    assert run.status == 0, run.said
    client = how_the_client_was_run(devbox)
    two_way = client[client.index("bidirectional") :]
    assert two_way == ["bidirectional", "sync"]
    said = run.said
    passed = said.index("the first two-way pass ended fully synced: it sent 1 changes")
    assert "and nothing outside it" in said[passed:]
    assert passed < said.index("What did this devbox send outside the view's folder?")
    assert "Giving Sync" not in said
    # The client's lines name what it sent: none is said.
    assert "Uploading" not in said


@pytest.mark.parametrize(
    ("two_way", "why"),
    [
        ("sends-outside", "it sent 1 changes outside the view's folder"),
        ("says-more", "1 of its lines the stage can't read as a change in or out"),
        ("fails", "the first two-way pass failed"),
        ("hangs", "the first two-way pass timed-out"),
    ],
)
def test_a_first_two_way_pass_that_isnt_shown_to_keep_to_the_folder_sends_the_stage_back(
    devbox: Devbox, two_way: str, why: str
):
    """A line it can't classify counts against it: what it did can't be told."""
    steps = the_owner()
    steps["delete the folder"] = Step("Press Enter once you've deleted it")

    run = Run(devbox, STAND_IN_TWO_WAY=two_way, PA_VIEW_PASS="1" if two_way == "hangs" else "60")
    status = carry_on(run, steps)

    assert status == 1
    assert why in run.said
    assert "What did this devbox send outside the view's folder?" not in run.said
    # Sync's activity is the owner's second look, and its version history the way back.
    assert "Sync's version history" in run.said[run.said.index("Going back now") :]
    assert devbox.fenced_runs() == ["probe-fence"]
    assert devbox.is_as_it_was()
    assert not devbox.view.exists()
    for kept_out in (*KEPT_OUT, "Rebuilding"):
        assert kept_out not in run.said


def test_anything_this_devbox_sent_outside_the_folder_sends_the_stage_back_at_once(
    devbox: Devbox,
):
    steps = the_owner()
    steps["nothing sent at first"].reply = "something"
    steps["delete the folder"] = Step("Press Enter once you've deleted it")

    run = Run(devbox)
    status = carry_on(run, steps)

    assert status == 1
    assert "Sync's version history" in run.said[run.said.index("Going back now") :]
    assert devbox.fenced_runs() == ["probe-fence"]
    assert devbox.is_as_it_was()
    assert not devbox.view.exists()
    assert devbox.check().returncode == 0


def test_an_owner_who_cant_tell_what_was_sent_stops_the_stage_with_nothing_published(
    devbox: Devbox,
):
    """Stopped there the copy syncs two-way and the view stays held, for as long as it takes:
    the capture cycle goes on as with no view. Run again, the question is asked again."""
    steps = the_owner()
    steps["nothing sent at first"].reply = "unsure"

    run = Run(devbox)
    status = carry_on(run, steps)
    held, published, mode = devbox.the_jobs_view(), devbox.published(), devbox.sync_mode()
    again = Run(devbox)
    carried_on = carry_on(again)

    assert status == 1
    assert "nothing is published until that's answered" in run.said
    assert f"{WIZARD} --view-back" in run.said
    assert (held, published, mode) == ("none", [], "bidirectional")
    assert devbox.fenced_runs() == ["probe-fence", "publish"]
    assert carried_on == 0, again.said
    assert "What did this devbox send outside the view's folder?" in again.said
    assert len(set_two_way(devbox)) == 1
    assert devbox.has_moved()


def test_a_switch_the_client_doesnt_report_stops_the_stage_with_the_view_held(devbox: Devbox):
    """The client is asked how the copy syncs once it's set two-way. One that doesn't say
    two-way with conflicts merged stops the stage there: nothing is published, the view stays
    held, and going back takes it out."""
    run = Run(devbox, STAND_IN_SWITCH="ignored")
    status = carry_on(run)
    held, published = devbox.the_jobs_view(), devbox.published()

    back = going_back(devbox)

    assert status == 1
    assert "the client doesn't report two-way with conflicts merged" in run.said
    assert "To carry on, run this" in run.said
    assert (held, published) == ("none", [])
    assert devbox.fenced_runs() == ["probe-fence"]
    assert back.status == 0, back.said
    assert devbox.is_as_it_was()


# The publish, and the devices


def test_a_check_that_fails_after_the_publish_stops_the_stage_and_run_again_it_carries_on(
    devbox: Devbox,
):
    """check-vault-sync.sh runs once the wiki is published. A check that fails (here, the daily
    notes gone from the copy) stops the stage before the owner is asked about the devices, and
    the copy stays two-way meanwhile."""
    daily = devbox.vault / "Daily" / "2026-10-01.md"
    aside = devbox.root / "a daily note set aside"
    steps = the_owner()
    steps["nothing sent at first"].first = lambda: daily.rename(aside)

    run = Run(devbox)
    status = carry_on(run, steps)
    mode = devbox.sync_mode()
    aside.rename(daily)
    again = Run(devbox)
    carried_on = carry_on(again)

    assert status == 1
    assert "check-vault-sync.sh doesn't pass" in run.said
    assert "Press Enter the moment the action items page shows" not in run.said
    assert mode == "bidirectional"
    assert carried_on == 0, again.said
    assert "published already" in again.said
    assert devbox.fenced_runs() == ["probe-fence", "publish"]
    assert devbox.has_moved()


def test_a_publish_that_fails_stops_the_stage_and_run_again_it_publishes(devbox: Devbox):
    wiki, aside = devbox.data_root / "wiki", devbox.data_root / "wiki-aside"
    steps = the_owner()
    steps["nothing sent at first"].first = lambda: wiki.rename(aside)

    run = Run(devbox)
    status = carry_on(run, steps)
    published = devbox.published()
    aside.rename(wiki)
    again = Run(devbox)
    carried_on = carry_on(again)

    assert status == 1
    assert "the fenced publish failed (status 1)" in run.said
    assert published == []
    assert carried_on == 0, again.said
    assert devbox.fenced_runs() == ["probe-fence", "publish", "publish"]
    assert devbox.has_moved()


def test_a_publish_that_found_the_data_roots_lock_held_is_left_for_a_run_again(devbox: Devbox):
    """`pa view publish` skips when another job holds the lock, and published nothing."""
    steps = the_owner()
    lock = (devbox.data_root / "pa.lock").open("a")
    steps["nothing sent at first"].first = lambda: fcntl.flock(lock, fcntl.LOCK_EX)

    run = Run(devbox)
    try:
        status = carry_on(run, steps)
    finally:
        lock.close()
    again = Run(devbox)
    carried_on = carry_on(again)

    assert status == 1
    assert "no action items page yet" in run.said
    assert carried_on == 0, again.said
    assert devbox.has_moved()


@pytest.mark.parametrize(
    ("device", "answers"),
    [("phone", {"the page shows on the phone": "n"}), ("Mac", {"the folder is on the Mac": "n"})],
)
def test_a_folder_that_doesnt_reach_a_device_stops_the_stage_where_it_is(
    devbox: Devbox, device: str, answers: dict[str, str]
):
    """Nothing is undone: Sync may only be slow. Run again, it asks again."""
    steps = the_owner()
    for name, reply in answers.items():
        steps[name].reply = reply

    run = Run(devbox)
    status = carry_on(run, steps)
    again = Run(devbox)
    carried_on = carry_on(again)

    assert status == 1
    assert f"the folder hasn't reached the {device}" in run.said
    assert "its git directory and its iCloud folder gone?" not in run.said
    assert carried_on == 0, again.said
    assert devbox.fenced_runs() == ["probe-fence", "publish"]
    assert devbox.has_moved()
    assert devbox.state()["old_view"] == "retired"


def test_an_old_view_left_for_later_is_asked_about_again(devbox: Devbox):
    """Retiring the clone is the owner's, on the Mac: nothing here can check it."""
    steps = the_owner()
    steps["the old view is gone"].reply = "n"

    run = the_move(devbox, steps)
    left = devbox.state()
    again = Run(devbox)
    carried_on = carry_on(again)

    assert run.status == 0, run.said
    assert "retire the old view" in run.said[run.said.index("still to do by hand") :]
    assert "old_view" not in left
    assert devbox.has_moved()
    assert carried_on == 0, again.said
    assert devbox.state()["old_view"] == "retired"
    for asked_once in ("The view's folder, relative to the vault", "Type one of them:"):
        assert asked_once not in again.said


# Carrying on

# Where a move stopped, by the last thing it said before the pause or the prompt it was left at,
# and what the client and the fenced process had run by the time it was carried on to its end.
ONCE = ["mirror-remote", "sync", "pull-only"]
STOPPED_AT = {
    "levelled": ("the copy holds 3 files, 35 bytes\n", [*ONCE, *ONCE], ["probe-fence"]),
    "fenced": ("was refused outside it", [*ONCE, *ONCE], ["probe-fence", "probe-fence"]),
    "switched": ("syncs the copy two-way, conflicts merged", ONCE, ["probe-fence"]),
    "asked what was sent": ("Type one of them:", ONCE, ["probe-fence"]),
    "checked": ("this devbox sent nothing outside the view's folder", ONCE, ["probe-fence"]),
    "published": ("Press Enter the moment the action items page shows", ONCE, ["probe-fence"]),
    "seen": ("its git directory and its iCloud folder gone?", ONCE, ["probe-fence"]),
}


def a_move_stopped_at(devbox: Devbox, where: str) -> Run:
    """A move interrupted at `where`: Ctrl-C at the pause or the prompt that follows it."""
    said, _, _ = STOPPED_AT[where]
    steps = the_owner()
    asked = [name for name, step in steps.items() if step.prompt == said]
    run = Run(devbox)
    if asked:
        before = list(steps)[: list(steps).index(asked[0])]
        if before:
            play(run, steps, to=before[-1])
        run.until(said)
    else:
        for step in steps.values():
            # Answer each prompt on the way, until what was said shows.
            while (
                said not in run.said[run._read_to :] and step.prompt not in run.said[run._read_to :]
            ):
                paused, end = run._next_pause()
                if paused != -1:
                    run._read_to = end
                    run.answer("")
                elif not run._more(30):
                    raise AssertionError(
                        f"no {said!r} in what the wizard said:\n{run.said[-3000:]}"
                    )
            if said in run.said[run._read_to :]:
                break
            run.until(step.prompt)
            run.answer(step.reply)
    assert run.interrupt() == 130
    return run


@pytest.mark.parametrize("where", STOPPED_AT)
def test_a_move_that_stopped_is_carried_on_and_what_is_done_is_skipped(devbox: Devbox, where: str):
    _, client, fenced = STOPPED_AT[where]
    before = devbox.outside_the_view()
    a_move_stopped_at(devbox, where)

    again = Run(devbox)
    status = carry_on(again)

    assert status == 0, again.said
    assert devbox.has_moved()
    assert devbox.outside_the_view() == before
    assert devbox.check().returncode == 0
    # The copy went two-way once, from a copy levelled just before, and was published once.
    assert how_the_client_was_run(devbox) == [*client, "bidirectional", "sync"]
    assert devbox.fenced_runs() == [*fenced, "publish"]


def test_a_move_that_ran_to_its_end_skips_every_step_when_run_again(devbox: Devbox):
    the_move(devbox)
    sudo, client, fenced = devbox.sudo_calls(), devbox.client_calls(), devbox.fenced_runs()

    again = Run(devbox)
    status = again.ends()

    assert status == 0, again.said
    assert devbox.sudo_calls()[len(sudo) :] == ["-v"]
    assert [
        call
        for call in devbox.client_calls()[len(client) :]
        if "--mode" in call or call[0] == "sync"
    ] == []
    assert devbox.fenced_runs() == fenced
    assert again.said.count("done already") == 3
    for done in (
        "names the view's folder",
        "checked already",
        "published already",
        "seen already",
        "retired already",
    ):
        assert done in again.said, done
    assert devbox.has_moved()


def test_a_move_interrupted_says_how_to_carry_on_and_how_to_go_back_by_hand(devbox: Devbox):
    run = a_move_stopped_at(devbox, "asked what was sent")

    assert devbox.sync_mode() == "bidirectional"
    by_hand = run.said[run.said.index("The move stopped part-way.") :]
    deploy, vault = DEPLOY, devbox.vault
    for line in (
        f"{WIZARD} --view\n",
        f"{WIZARD} --view-back",
        "sudo systemctl stop pa-vault-sync.service",
        f"{devbox.home}/.local/share/pa/vault-sync/bin/ob sync-config --path {vault} "
        "--mode pull-only >/dev/null",
        f"sed -i -e '/^PA_VAULT_VIEW=/d' -e '/^PA_VAULT_VIEW_HOLD=/d' {devbox.vault_env}",
        f"{deploy}/install-schedules.sh",
        f"sudo rm -f {devbox.run_systemd}/pa-view-fenced.service && sudo systemctl daemon-reload",
        f"{deploy}/install-vault-sync.sh",
        f"{deploy}/check-vault-sync.sh",
        "delete the view's folder on the Mac or the phone",
    ):
        assert line in by_hand, line
    steps = [by_hand.index(line) for line in ("systemctl stop", "--mode pull-only", "sed -i")]
    assert steps == sorted(steps)
    # And kept where a terminal that's gone can't lose it.
    kept = (devbox.state_dir / "way-back").read_text()
    assert f"{WIZARD} --view-back" in kept
    assert "sudo systemctl stop pa-vault-sync.service" in kept
    assert VIEW not in by_hand + kept


def test_a_terminal_that_hangs_up_leaves_the_way_back_on_the_devbox(devbox: Devbox):
    """A dropped SSH session: nobody reads what the wizard prints, so it keeps it."""
    steps = the_owner()
    run = Run(devbox)
    play(run, steps, to="name the folder")
    run.until(steps["nothing sent at first"].prompt)

    run.signal(signal.SIGHUP)
    status = run.ends()

    assert status == 129
    assert f"{WIZARD} --view-back" in (devbox.state_dir / "way-back").read_text()

    back = going_back(devbox)

    assert back.status == 0, back.said
    assert not devbox.state_dir.exists()
    assert devbox.is_as_it_was()


def gone(pid: int, timeout: float = 10) -> bool:
    """The process has ended, or is only waiting to be reaped."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except (FileNotFoundError, ProcessLookupError):
            return True
        if state in ("Z", "X"):
            return True
        time.sleep(0.05)
    return False


# Ctrl-C at the terminal, a kill, and a hang-up, as each reaches the wizard: Ctrl-C to the whole
# foreground, the other two to the wizard alone.
SIGNALS = {
    "Ctrl-C": (lambda run: run.press_ctrl_c(), 130),
    "a kill": (lambda run: run.process.send_signal(signal.SIGTERM), 143),
    "a hang-up": (lambda run: run.process.send_signal(signal.SIGHUP), 129),
}


def a_move_stopped_while_levelling(devbox: Devbox, how: str) -> Run:
    """A move stopped by `how` while the client's mirror pass runs, which here would take 30
    seconds: it ends the pass at once."""
    send, status = SIGNALS[how]
    run = Run(devbox, STAND_IN_MIRROR="hangs", PA_VIEW_PASS="60")
    play(run, the_owner(), to="name the folder")
    run.once(devbox.root / "hanging-client")
    sent = time.monotonic()
    send(run)
    assert run.ends() == status, run.said
    assert time.monotonic() - sent < 15
    return run


@pytest.mark.parametrize("how", SIGNALS)
def test_a_signal_during_a_levelling_pass_ends_it_and_says_the_way_back(devbox: Devbox, how: str):
    """The pass runs up to 15 minutes, three times: a signal ends it then, not after."""
    run = a_move_stopped_while_levelling(devbox, how)
    client = int((devbox.root / "hanging-client").read_text())

    assert gone(client)
    assert "The move stopped part-way." in run.said
    assert f"{WIZARD} --view-back" in run.said
    assert f"{WIZARD} --view-back" in (devbox.state_dir / "way-back").read_text()
    # Stopped mid-level, the client is left in its levelling mode, and the Sync unit stopped.
    assert (devbox.sync_mode(), devbox.sync_state()) == ("mirror-remote", "inactive")
    assert set_two_way(devbox) == []


@pytest.mark.parametrize("then", ["carry on", "go back"])
def test_a_move_stopped_mid_level_is_carried_on_or_gone_back_from(devbox: Devbox, then: str):
    before = devbox.outside_the_view()
    a_move_stopped_while_levelling(devbox, "Ctrl-C")

    if then == "carry on":
        again = Run(devbox)
        assert carry_on(again) == 0, again.said
        assert devbox.has_moved()
    else:
        assert going_back(devbox).status == 0
        assert devbox.is_as_it_was()
        assert not devbox.state_dir.exists()
    assert devbox.outside_the_view() == before


def a_move_stopped_in_its_first_two_way_pass(devbox: Devbox) -> Run:
    """Ctrl-C while the client's first two-way pass runs: after the switch, before the Sync unit
    starts."""
    run = Run(devbox, STAND_IN_TWO_WAY="hangs", PA_VIEW_PASS="60")
    play(run, the_owner(), to="name the folder")
    run.once(devbox.root / "hanging-client")
    run.press_ctrl_c()
    assert run.ends() == 130, run.said
    assert gone(int((devbox.root / "hanging-client").read_text()))
    return run


@pytest.mark.parametrize("then", ["carry on", "go back"])
def test_a_move_stopped_in_its_first_two_way_pass_is_carried_on_or_gone_back_from(
    devbox: Devbox, then: str
):
    """Two-way, held, the Sync unit stopped. Carried on, the pass runs again, and Sync's
    activity is the only look at what the stopped one sent."""
    before = devbox.outside_the_view()
    a_move_stopped_in_its_first_two_way_pass(devbox)
    stopped = (devbox.sync_mode(), devbox.sync_state(), devbox.the_jobs_view())

    if then == "carry on":
        again = Run(devbox)
        assert carry_on(again) == 0, again.said
        assert "The first two-way pass was stopped part-way" in again.said
        assert how_the_client_was_run(devbox)[-3:] == ["bidirectional", "sync", "sync"]
        assert devbox.has_moved()
    else:
        assert going_back(devbox).status == 0
        assert devbox.is_as_it_was()
        assert not devbox.view.exists()
    assert stopped == ("bidirectional", "inactive", "none")
    assert devbox.outside_the_view() == before


@pytest.mark.parametrize("then", ["carry on", "go back"])
def test_a_move_stopped_while_the_fence_is_probed_is_carried_on_or_gone_back_from(
    devbox: Devbox, then: str
):
    run = Run(devbox, STAND_IN_FENCE="hangs")
    play(run, the_owner(), to="name the folder")
    run.once(devbox.root / "hanging-fence")
    run.press_ctrl_c()
    assert run.ends() == 130, run.said
    assert gone(int((devbox.root / "hanging-fence").read_text()))
    assert set_two_way(devbox) == []

    if then == "carry on":
        again = Run(devbox)
        assert carry_on(again) == 0, again.said
        assert devbox.has_moved()
    else:
        assert going_back(devbox).status == 0
        assert devbox.is_as_it_was()


@pytest.mark.parametrize("other", ["--view", "--view-back"])
def test_only_one_move_or_way_back_runs_at_a_time(devbox: Devbox, other: str):
    steps = the_owner()
    run = Run(devbox)
    play(run, steps, to="name the folder")
    run.until(steps["nothing sent at first"].prompt)
    vault_env, sudo, mode = devbox.vault_env.read_text(), devbox.sudo_calls(), devbox.sync_mode()

    second = Run(devbox, other)
    second_status = second.ends()
    unchanged = (devbox.vault_env.read_text(), devbox.sudo_calls(), devbox.sync_mode())
    run.answer("nothing")
    carry_on(run)

    assert second_status == 1
    assert "another setup-wizard.sh --view or --view-back is running" in second.said
    assert unchanged == (vault_env, sudo, mode)
    assert "To go back" not in second.said
    assert run.status == 0, run.said
    assert devbox.has_moved()


def test_a_move_interrupted_before_it_changed_anything_has_no_way_back_to_say(devbox: Devbox):
    run = Run(devbox)
    run.until("switch the vault copy to two-way? [y/N]")
    status = run.interrupt()

    assert status == 130
    assert "To go back" not in run.said
    assert nothing_changed(devbox)


# The way back


@pytest.mark.parametrize("where", STOPPED_AT)
def test_going_back_works_from_wherever_the_move_stopped(devbox: Devbox, where: str):
    before = devbox.outside_the_view()
    a_move_stopped_at(devbox, where)

    back = going_back(devbox)

    assert back.status == 0, back.said
    assert devbox.is_as_it_was()
    assert not devbox.view.exists()
    assert not devbox.state_dir.exists()
    assert devbox.the_jobs_view() == "none"
    assert devbox.check().returncode == 0
    assert devbox.outside_the_view() == before
    assert "stopped part-way" not in back.said
    for kept_out in KEPT_OUT:
        assert kept_out not in back.said


def test_going_back_from_a_view_that_moved_takes_the_folder_out_once_a_device_deleted_it(
    devbox: Devbox,
):
    before = devbox.outside_the_view()
    the_move(devbox)

    back = going_back(devbox)

    assert back.status == 0, back.said
    assert "On the Mac or the phone, delete the view's folder in Obsidian." in back.said
    assert "the deletion reached the copy" in back.said
    assert devbox.is_as_it_was()
    assert not devbox.view.exists()
    assert devbox.outside_the_view() == before
    assert devbox.check().returncode == 0
    assert "Settings → Sync → Deleted files" not in back.said


def test_going_back_names_the_folder_to_delete_on_the_owners_terminal_alone(devbox: Devbox):
    """vault.env no longer names it by then, and a device's deletion of the wrong folder would
    reach every device. The name goes to the terminal itself, never the wizard's output, which
    may be kept in a log, nor anything the stage keeps."""
    the_move(devbox)
    tty = devbox.root / "tty"

    back = Run(devbox, "--view-back")
    back.until("Press Enter once you've deleted it")
    shown = tty.read_text() if tty.exists() else ""
    kept = {path.name: path.read_text() for path in devbox.state_dir.iterdir()}
    deleted_on_a_device(devbox)()
    back.answer("")
    status = carry_on(back)

    assert status == 0, back.said
    assert VIEW in shown
    assert "named on your terminal" in back.said
    for text in (back.said, *kept.values()):
        assert VIEW not in text
    assert VIEW not in devbox.vault_env.read_text()


def test_going_back_warns_when_a_device_deleted_more_than_the_folder(devbox: Devbox):
    """The owner deleted a note of theirs instead: its deletion reached the copy, and every
    device. Going back says so, loudly, and where Sync keeps what it deleted."""
    the_move(devbox)
    note = devbox.vault / "Stand-in folder" / "stand-in-page.md"

    back = going_back(devbox, Step("Press Enter once you've deleted it", first=note.unlink))

    assert back.status == 0, back.said
    warning = back.said[back.said.index("1 files outside the view's folder left the copy") :]
    assert "Settings → Sync → Deleted files" in warning
    assert not devbox.view.exists()
    for kept_out in KEPT_OUT:
        assert kept_out not in back.said


@pytest.mark.parametrize(
    ("reply", "said"),
    [("s", "It stays on your"), ("", "no deletion emptied the folder in 2 seconds")],
    ids=["left for later", "never arrives"],
)
def test_the_folder_leaves_the_copy_whether_or_not_a_devices_deletion_arrives(
    devbox: Devbox, reply: str, said: str
):
    """Left in a pull-only copy, the folder's files would be sent by a later two-way."""
    the_move(devbox)

    back = going_back(devbox, Step("Press Enter once you've deleted it", reply))

    assert back.status == 0, back.said
    assert said in back.said
    assert f"the {len(WIKI) + len(PAGES)} files in it" in back.said
    assert "delete the view's folder on the Mac or the phone" in back.said
    assert not devbox.view.exists()
    assert devbox.is_as_it_was()
    assert devbox.check().returncode == 0


@pytest.mark.parametrize("reply", ["s", ""], ids=["left for later", "never arrives"])
def test_going_back_never_removes_a_folder_reached_through_a_link(devbox: Devbox, reply: str):
    """The view's folder's parent, replaced since by a link to a folder of the owner's that holds
    a folder by the same name: removing the view's folder would remove theirs."""
    devbox.view = devbox.vault / "Reference" / VIEW
    steps = the_owner()
    steps["name the folder"].reply = f"Reference/{VIEW}"
    the_move(devbox, steps)
    theirs = devbox.vault / "Stand-in folder" / VIEW / "stand-in-note.md"
    theirs.parent.mkdir()
    theirs.write_text("a stand-in line\n")
    shutil.rmtree(devbox.vault / "Reference")
    (devbox.vault / "Reference").symlink_to("Stand-in folder")

    back = going_back(devbox, Step("Press Enter once you've deleted it", reply))

    assert back.status == 0, back.said
    assert theirs.read_text() == "a stand-in line\n"
    assert "the view's folder isn't in the copy" in back.said
    assert devbox.is_as_it_was()


def test_going_back_before_the_copy_went_two_way_asks_nothing_of_a_device(devbox: Devbox):
    a_move_stopped_at(devbox, "fenced")
    assert devbox.view.is_dir()

    back = Run(devbox, "--view-back")
    status = back.ends()

    assert status == 0, back.said
    assert "the copy never went two-way, so no device has it" in back.said
    assert "Press Enter once you've deleted it" not in back.said
    assert not devbox.view.exists()
    assert devbox.is_as_it_was()


def test_going_back_asks_for_the_folder_on_a_device_whenever_the_copy_was_found_two_way(
    devbox: Devbox,
):
    """Whatever was kept of the move: with its state gone, a two-way copy still may have sent
    the folder, so going back doesn't say it never synced."""
    the_move(devbox)
    shutil.rmtree(devbox.state_dir)

    back = going_back(devbox)

    assert back.status == 0, back.said
    assert "it never went two-way" not in back.said
    assert "the deletion reached the copy" in back.said
    assert not devbox.view.exists()
    assert devbox.is_as_it_was()


def test_a_move_after_going_back_that_stopped_part_way_trusts_nothing_of_the_old_move(
    devbox: Devbox,
):
    """Going back, stopped at the device's deletion, leaves the copy pull-only with no view
    named. The old move's marks (the first pass checked, the devices seen) are dropped as going
    back begins, and the move refuses to start again until going back is finished: a new move
    that trusted them would publish before its own first two-way pass was checked."""
    the_move(devbox)
    back = Run(devbox, "--view-back")
    back.until("Press Enter once you've deleted it")
    assert back.interrupt() == 130
    left, sudo = devbox.state(), devbox.sudo_calls()

    refused = Run(devbox)
    refused_status = refused.ends()
    sudo_refused = devbox.sudo_calls()[len(sudo) :]
    finished = going_back(devbox)
    again = the_move(devbox)

    for old in ("first_pass", "fence", "seen_on_devices", "old_view", "finished", "started"):
        assert old not in left, old
    assert refused_status == 1
    assert "going back from the move isn't finished" in refused.said
    assert f"{WIZARD} --view-back" in refused.said
    assert "The move stopped part-way" not in refused.said
    assert sudo_refused == []
    assert finished.status == 0, finished.said
    assert again.status == 0, again.said
    assert "What did this devbox send outside the view's folder?" in again.said
    assert devbox.has_moved()


def test_going_back_again_changes_nothing_and_the_stage_can_run_afterwards(devbox: Devbox):
    the_move(devbox)
    going_back(devbox)

    again = going_back(devbox)
    run = the_move(devbox)

    assert again.status == 0, again.said
    assert "no view was named: there is no folder to take out" in again.said
    assert run.status == 0, run.said
    assert devbox.has_moved()


def test_going_back_with_no_move_begun_changes_nothing_of_the_copy(devbox: Devbox):
    before = devbox.outside_the_view()

    back = going_back(devbox)

    assert back.status == 0, back.said
    assert devbox.is_as_it_was()
    assert devbox.outside_the_view() == before
    assert not devbox.state_dir.exists()


@pytest.mark.parametrize(
    "failing",
    ["systemctl stop pa-vault-sync.service", "install -m 0644", "restart pa-vault-sync.service"],
)
def test_going_back_that_fails_at_a_step_says_how_to_finish_by_hand_and_can_be_run_again(
    devbox: Devbox, failing: str
):
    the_move(devbox)

    failed = going_back(devbox, STAND_IN_SUDO_FAILS=failing)
    back = going_back(devbox)

    assert failed.status == 1
    assert "failed: " in failed.said
    by_hand = failed.said[failed.said.index("Going back stopped part-way.") :]
    assert f"{WIZARD} --view-back" in by_hand
    assert f"{WIZARD} --view\n" not in by_hand
    assert back.status == 0, back.said
    assert devbox.is_as_it_was()
    assert not devbox.view.exists()
    assert devbox.check().returncode == 0


def test_going_back_from_another_checkout_than_the_jobs_run_is_refused(devbox: Devbox):
    the_move(devbox)
    another_checkouts_units(devbox)
    sudo = devbox.sudo_calls()

    back = Run(devbox, "--view-back")
    status = back.ends()

    assert status == 1
    assert "go back from the checkout the jobs run" in back.said
    assert devbox.sudo_calls() == sudo
    assert devbox.sync_mode() == "bidirectional"


# What it says and keeps


def test_the_stage_and_the_way_back_print_and_keep_counts_and_times_only(devbox: Devbox):
    """Never a name or a line of a file in the vault copy, the view's folder's own name, a line
    of the wiki, or the client's configuration."""
    a_copy_that_drifted(devbox)

    run = the_move(devbox)
    kept = {path.name: path.read_text() for path in devbox.state_dir.iterdir()}
    back = going_back(devbox)

    assert (run.status, back.status) == (0, 0), run.said + back.said
    assert list(kept) == ["state"]
    for text in (run.said, back.said, *kept.values()):
        for kept_out in (*KEPT_OUT, "pa-pull-only-check"):
            assert kept_out not in text, kept_out
    # Every value it keeps is a number or one of its own fixed words.
    values = [line.split("=", 1)[1] for line in kept["state"].splitlines()]
    assert all(
        value.isdigit() or value in ("held", "clean", "nothing", "yes", "retired")
        for value in values
    )


def kept_anywhere_but_vault_env(devbox: Devbox, tmp: Path) -> list[str]:
    """Each file the stage keeps, or left in the temporary directory, that holds the view's
    folder's name."""
    kept = [*devbox.state_dir.parent.rglob("*"), *tmp.rglob("*")]
    return [str(path) for path in kept if path.is_file() and VIEW in path.read_text()]


def test_a_unit_that_wont_install_leaves_no_copy_of_it_behind(devbox: Devbox):
    """The fenced unit names the view's folder in its grant."""
    tmp = devbox.root / "tmp"
    tmp.mkdir()

    run = Run(devbox, STAND_IN_SUDO_FAILS="pa-view-fenced.service", TMPDIR=str(tmp))
    status = carry_on(run)

    assert status == 1
    assert "couldn't install pa-view-fenced.service" in run.said
    assert kept_anywhere_but_vault_env(devbox, tmp) == []
    assert VIEW not in run.said


def test_a_folder_that_wont_be_made_is_said_so_without_its_name(devbox: Devbox):
    a_view_named(devbox)
    devbox.view.rmdir()
    devbox.vault.chmod(0o500)
    try:
        result = subprocess.run(
            [str(DEPLOY / "install-schedules.sh")],
            capture_output=True,
            text=True,
            env=devbox.env,
            check=False,
        )
    finally:
        devbox.vault.chmod(0o700)

    assert result.returncode != 0
    assert "the view's folder can't be made in the vault copy" in result.stderr
    assert VIEW not in result.stdout + result.stderr


def test_a_folder_that_wont_be_removed_whole_is_said_so_without_a_name(devbox: Devbox):
    """A folder in the view the devbox user can't write: rm says which file it couldn't remove."""
    the_move(devbox)
    stuck = devbox.view / "days"
    stuck.chmod(0o500)
    try:
        failed = going_back(devbox, Step("Press Enter once you've deleted it", "s"))
    finally:
        stuck.chmod(0o700)
    back = going_back(devbox, Step("Press Enter once you've deleted it", "s"))

    assert failed.status == 1
    assert "the view's folder couldn't be removed from the copy whole" in failed.said
    for kept_out in (*KEPT_OUT, "2026-10-05", "days/"):
        assert kept_out not in failed.said, kept_out
    assert back.status == 0, back.said
    assert devbox.is_as_it_was()
    assert not devbox.view.exists()


def test_an_answer_is_one_of_the_fixed_words_and_nothing_typed_is_kept(devbox: Devbox):
    steps = the_owner()
    run = Run(devbox)
    play(run, steps, to="name the folder")
    run.until(steps["nothing sent at first"].prompt)
    run.answer("a stand-in note of mine was uploaded")
    run.until("that isn't one of them")
    asked_again = devbox.published()
    carry_on(run)

    assert asked_again == []
    assert run.status == 0, run.said
    assert devbox.state()["first_pass"] == "nothing"
    assert "stand-in" not in (devbox.state_dir / "state").read_text()
