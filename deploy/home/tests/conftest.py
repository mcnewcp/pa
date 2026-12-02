"""Stand-ins for the commands the deploy scripts run on the devbox (`incus`, `sudo`, `getent`,
`curl`, ...), for the tests that run a script whole. Each stand-in records how it was called, what
was piped to it, and what a `file push` pushed; it answers by the first rule that matches.

No stand-in unpacks what a script pushes into a VM. `vm_side` does, for the tests of what the VM's
tar prints and how it fails."""

from __future__ import annotations

import io
import json
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

DEPLOY = Path(__file__).resolve().parents[1]

STAND_IN = """\
import json, os, sys
prog, argv = os.path.basename(sys.argv[0]), sys.argv[1:]
if prog == "sudo" and argv[:1] == ["incus"]:
    os.execvp(os.path.join(os.path.dirname(sys.argv[0]), "incus"), argv)
stdin = ""
if prog == "incus" and argv[:1] == ["exec"] or prog in os.environ.get("READS_STDIN", "").split():
    stdin = sys.stdin.buffer.read().decode(errors="replace")
pushed = None
if prog == "incus" and argv[:2] == ["file", "push"] and os.path.isfile(argv[-2]):
    with open(argv[-2], "rb") as source:
        pushed = source.read(1 << 20).decode(errors="replace")
env = {k: v for k, v in os.environ.items() if k.startswith(("UV_", "GIT_"))}
with open(os.environ["CALLS"], "a") as calls:
    calls.write(json.dumps({"prog": prog, "argv": argv, "stdin": stdin, "pushed": pushed,
                            "env": env, "cwd": os.getcwd()}) + "\\n")
joined = " ".join(argv)
used_path = os.environ["RULES"] + ".used"
used = json.load(open(used_path)) if os.path.exists(used_path) else {}
for index, rule in enumerate(json.load(open(os.environ["RULES"]))):
    if rule["prog"] == prog and all(m in joined for m in rule["match"]):
        if rule["times"] is not None:
            if used.get(str(index), 0) >= rule["times"]:
                continue
            used[str(index)] = used.get(str(index), 0) + 1
            with open(used_path, "w") as out:
                json.dump(used, out)
        for path, content in rule.get("writes", {}).items():
            path = path.replace("{last}", argv[-1] if argv else "")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as out:
                out.write(content)
        sys.stdout.write(rule["stdout"])
        sys.stderr.write(rule["stderr"])
        sys.exit(rule["exit"])
"""


@dataclass
class Call:
    prog: str
    argv: list[str]
    stdin: str
    pushed: str | None
    env: dict[str, str]
    cwd: str

    @property
    def line(self) -> str:
        return " ".join([self.prog, *self.argv])


class StandIns:
    """A bin directory of stand-ins, the rules they answer by, and the calls they record."""

    def __init__(self, tmp_path: Path, progs: tuple[str, ...]):
        self.root = tmp_path
        self.bin = tmp_path / "bin"
        self.bin.mkdir(parents=True, exist_ok=True)
        self.home = tmp_path / "home"
        self.home.mkdir(exist_ok=True)
        self._calls = tmp_path / "calls"
        self._rules_file = tmp_path / "rules.json"
        self._rules: list[dict[str, Any]] = []
        for prog in progs:
            self.add(prog)

    def add(self, prog: str) -> None:
        script = self.bin / prog
        script.write_text(f"#!{sys.executable}\n{STAND_IN}")
        script.chmod(script.stat().st_mode | stat.S_IXUSR)

    def answer(
        self,
        prog: str,
        *match: str,
        stdout: str = "",
        stderr: str = "",
        exit: int = 0,
        writes: dict[str, str] | None = None,
        times: int | None = None,
    ) -> None:
        """Calls of `prog` whose arguments hold every `match` print `stdout`, and `stderr` to
        theirs, and exit `exit`, for the first `times` such calls if given. Rules added first
        win."""
        rule: dict[str, Any] = {"prog": prog, "match": list(match), "stdout": stdout, "exit": exit}
        rule["stderr"] = stderr
        rule["writes"] = writes or {}
        rule["times"] = times
        self._rules.append(rule)

    def run(
        self, script: str | Path, *args: str, env: dict[str, str] | None = None, stdin: str = ""
    ) -> subprocess.CompletedProcess[str]:
        self._rules_file.write_text(json.dumps(self._rules))
        return subprocess.run(
            ["bash", str(script), *map(str, args)],
            input=stdin,
            capture_output=True,
            text=True,
            env={
                "HOME": str(self.home),
                "USER": "owner",
                "PATH": f"{self.bin}:/usr/bin:/bin",
                "CALLS": str(self._calls),
                "RULES": str(self._rules_file),
                **(env or {}),
            },
            check=False,
        )

    @property
    def calls(self) -> list[Call]:
        if not self._calls.exists():
            return []
        return [Call(**json.loads(line)) for line in self._calls.read_text().splitlines()]

    def of(self, prog: str) -> list[Call]:
        return [c for c in self.calls if c.prog == prog]

    def index(self, found: Any) -> int:
        """The index of the one call `found` accepts."""
        [index] = [i for i, call in enumerate(self.calls) if found(call)]
        return index


@pytest.fixture
def stand_ins(tmp_path: Path) -> StandIns:
    return StandIns(tmp_path, ("incus", "sudo"))


class VmSide:
    """The VM's side of a push, played on the devbox: it runs a command a script ran in the VM
    to unpack an archive, whole, on the devbox's own tar, with every path the command names
    moved under a directory here.

    Such a command is steps joined by `&&`, each of them `rm`, `mkdir`, `tar` or `mv`. Anything
    else in one (a redirect, a `||`, a path that can't be moved) stops the test: it could hide
    what tar says, or reach the devbox's own files."""

    PROGRAMS = ("rm", "mkdir", "tar", "mv")

    def __init__(self, tmp_path: Path):
        self.root = tmp_path / "vm-root"

    def unpacking(self, commands: Iterable[str]) -> list[str]:
        """Those of `commands`, which a script ran in the VM, that unpack an archive there."""
        return [command for command in commands if "tar" in command.split()]

    def says_nothing_of_newer_files(self, command: str) -> bool:
        """`command` unpacks an archive whose one file is stamped an hour ahead of this clock,
        as the devbox's are to a VM whose clock runs behind, and prints nothing."""
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w") as archive:
            member = tarfile.TarInfo("made-just-now")
            member.mtime = time.time() + 3600
            archive.addfile(member)
        code, said = self._play(command, packed.getvalue())
        unpacked = [path.name for path in self.root.rglob("*") if path.is_file()]
        return (code, said, unpacked) == (0, "", ["made-just-now"])

    def fails_on_a_bad_archive(self, command: str) -> bool:
        """`command` fails on what isn't an archive, with tar saying why."""
        code, said = self._play(command, b"not an archive")
        return code != 0 and "tar: " in said

    def _play(self, command: str, archive: bytes) -> tuple[int, str]:
        """Runs `command`'s steps until one fails, each with `archive` to read: the code it
        ends with, and everything it printed."""
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir()
        said = ""
        for program, *arguments in self._steps(command):
            step = subprocess.run(
                [program, *map(self._moved, arguments)],
                input=archive,
                capture_output=True,
                cwd=self.root,
                check=False,
            )
            said += (step.stdout + step.stderr).decode()
            if step.returncode:
                return step.returncode, said
        return 0, said

    def _steps(self, command: str) -> list[list[str]]:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        steps: list[list[str]] = [[]]
        for word in lexer:
            if word == "&&":
                steps.append([])
            elif set(word) <= set(lexer.punctuation_chars):
                raise ValueError(f"{word} in a command that unpacks in the VM: {command}")
            else:
                steps[-1].append(word)
        if not all(step and step[0] in self.PROGRAMS for step in steps):
            raise ValueError(f"a step that isn't one of {self.PROGRAMS}: {command}")
        return steps

    def _moved(self, word: str) -> str:
        """`word` of a step, with the path it names, if any, moved under the root."""
        if ".." in word or ("/" in word and not word.startswith("/")):
            raise ValueError(f"{word} may name a path outside {self.root}")
        if not word.startswith("/"):
            return word
        moved = self.root / word.lstrip("/")
        moved.parent.mkdir(parents=True, exist_ok=True)
        return str(moved)


@pytest.fixture
def vm_side(tmp_path: Path) -> VmSide:
    return VmSide(tmp_path)
