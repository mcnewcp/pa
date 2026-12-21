"""The setup wizard's research worker stage (`setup-wizard.sh --research`, #228), run whole: the
wizard and lib.sh as they are, in a deploy directory of their own whose scripts are stand-ins
that say what they were asked to do, over the stand-in `incus` (conftest.py). The owner runs
the stage on the devbox."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

DEPLOY = Path(__file__).resolve().parents[1]
MANAGED = DEPLOY / "research" / "managed-settings.json"
TOKEN = "sk-ant-oat01-A-fictional_setup-token0123456789"

SCRIPT = """\
#!/bin/bash
# A stand-in for a deploy script: it says how it was run, and does what the test asks.
echo "${0##*/} $*" >>"$STEPS"
name=${0##*/}
case $name in
  check-research.sh) exit "${CHECK_EXIT:-0}" ;;
  research-sandbox.sh)
    if [[ $1 == claude ]]; then
      cat >/dev/null
      cat "$HOME/.config/pa/librarian.token" >>"$TOKENS_SEEN"
      cat "$SESSION"
    fi ;;
esac
"""


def stream(tools: list[str], *, is_error: bool = False, reply: str = "OK") -> str:
    events = [
        {"type": "system", "subtype": "init", "tools": tools, "mcp_servers": [],
         "permissionMode": "default"},
        {"type": "result", "subtype": "success", "is_error": is_error, "result": reply},
    ]  # fmt: skip
    return "".join(json.dumps(event) + "\n" for event in events)


class Stage:
    def __init__(self, stand_ins: Any):
        self.stand_ins = stand_ins
        root = stand_ins.root / "repo" / "deploy" / "home"
        (root / "research").mkdir(parents=True)
        for name in ("setup-wizard.sh", "lib.sh"):
            shutil.copy(DEPLOY / name, root / name)
        shutil.copy(MANAGED, root / "research" / "managed-settings.json")
        for name in ("create-vm.sh", "update.sh", "check-research.sh", "research-sandbox.sh"):
            (root / name).write_text(SCRIPT)
            (root / name).chmod(0o755)
        self.wizard = root / "setup-wizard.sh"
        self.steps = stand_ins.root / "steps"
        self.tokens_seen = stand_ins.root / "tokens-seen"
        self.session = stand_ins.root / "session.jsonl"
        self.session.write_text(stream(["WebSearch"]))
        self.token = stand_ins.home / ".config" / "pa" / "librarian.token"
        for tool in ("systemctl", "uv"):
            stand_ins.add(tool)
        self.env = {
            "STEPS": str(self.steps),
            "TOKENS_SEEN": str(self.tokens_seen),
            "SESSION": str(self.session),
        }

    def done(self) -> None:
        """Everything the stage does is done already: the VM, its Claude Code, the token."""
        self.vm_exists()
        self.claude_installed()
        self.token_saved()

    def vm_exists(self) -> None:
        self.stand_ins.answer("incus", "info pa-research")

    def claude_installed(self, version: str = "2.1.304") -> None:
        digest = hashlib.sha256(MANAGED.read_bytes()).hexdigest()
        a = self.stand_ins.answer
        a("incus", "exec pa-research", "--version", stdout=f"{version} (Claude Code)\n")
        a("incus", "exec pa-research", "sha256sum", stdout=f"{digest}  managed-settings.json\n")

    def token_saved(self) -> None:
        self.token.parent.mkdir(parents=True, exist_ok=True)
        self.token.write_text("sk-ant-oat01-the-librarians\n")
        self.token.chmod(0o600)

    def run(self, pasted: str = "") -> subprocess.CompletedProcess[str]:
        # Unless a test says otherwise: there is no VM yet, it has no Claude Code, and the
        # librarian's stages are done.
        self.stand_ins.answer("incus", "info pa-research", exit=1)
        self.stand_ins.answer("incus", "exec pa-research", "--version", exit=1)
        self.stand_ins.answer("incus", "network show palib0")
        # The banner waits for a line; then the paste, ended by an empty line.
        lines = "\n" + pasted + "\n" * 10
        return self.stand_ins.run(self.wizard, "--research", env=self.env, stdin=lines)

    @property
    def ran(self) -> list[str]:
        return self.steps.read_text().splitlines() if self.steps.exists() else []


@pytest.fixture
def stage(stand_ins: Any) -> Stage:
    return Stage(stand_ins)


def test_a_rerun_skips_each_step_already_done_and_runs_the_check(stage: Stage):
    stage.done()

    result = stage.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert stage.ran == ["check-research.sh "]
    assert "pa-research exists" in result.stdout
    assert (
        "Claude Code 2.1.304 is installed in pa-research, with the managed settings"
        in result.stdout
    )
    assert "the worker shares the librarian's setup token" in result.stdout
    assert "every fence holds" in result.stdout
    # The VM was started to read its Claude Code, and stopped again.
    lines = [call.line for call in stage.stand_ins.of("incus")]
    assert lines.index("incus stop pa-research") > lines.index("incus start pa-research")


def test_a_first_run_builds_the_vm_installs_claude_code_takes_the_token_and_checks(stage: Stage):
    # The VM exists once create-vm.sh has run, and Claude Code is installed once update.sh has.
    stage.stand_ins.answer("incus", "info pa-research", exit=1, times=1)
    stage.vm_exists()
    stage.stand_ins.answer("incus", "exec pa-research", "--version", exit=1, times=1)
    stage.claude_installed()

    # A token wrapped across two lines, as a terminal may show it.
    result = stage.run(pasted=f"{TOKEN[:20]}\n{TOKEN[20:]}\n")

    assert result.returncode == 0, result.stdout + result.stderr
    built, tried = stage.ran[:2], stage.ran[2:]
    assert built == ["create-vm.sh --vm research", "update.sh --vm research"]
    assert tried[0].startswith("research-sandbox.sh start /")
    assert tried[1:] == [
        "research-sandbox.sh claude -p --output-format stream-json --verbose "
        "--model claude-haiku-5-5 --max-turns 4",
        "research-sandbox.sh stop",
        "check-research.sh ",
    ]
    assert stage.token.read_text() == TOKEN + "\n"
    assert oct(stage.token.stat().st_mode & 0o777) == "0o600"
    # The token was tried as it was pasted, and is never printed.
    assert stage.tokens_seen.read_text() == TOKEN + "\n"
    assert TOKEN not in result.stdout + result.stderr


def test_a_failed_check_stops_the_stage(stage: Stage):
    stage.done()
    stage.env["CHECK_EXIT"] = "1"

    result = stage.run()

    assert result.returncode != 0
    assert "the worker's check failed" in result.stdout
    assert "Setup complete" not in result.stdout


@pytest.mark.parametrize(
    "pasted",
    [
        "sk-ant-oat01-has a space?\n",  # spaces are dropped, but not the question mark
        "sk-ant-oat01-cut│off\n",  # a box border, picked up in copying
        "sk-ant-api03-not-a-setup-token\n",
        "\x1b[200~sk-ant-oat01-bracketed\n",
    ],
)
def test_a_token_a_setup_token_cant_be_is_refused_before_anything_is_tried(
    stage: Stage, pasted: str
):
    stage.vm_exists()
    stage.claude_installed()

    result = stage.run(pasted=pasted)

    assert result.returncode != 0
    assert not stage.token.exists()
    assert not [step for step in stage.ran if step.startswith("research-sandbox.sh")]
    assert "check-research.sh " not in stage.ran


def test_a_token_the_api_refuses_is_not_kept(stage: Stage):
    stage.vm_exists()
    stage.claude_installed()
    stage.session.write_text(
        stream(["WebSearch"], is_error=True, reply="API Error: 401 OAuth access token is invalid.")
    )

    result = stage.run(pasted=TOKEN + "\n")

    assert result.returncode != 0
    assert "401" in result.stdout
    assert not stage.token.exists()
    assert stage.ran[-1] == "research-sandbox.sh stop"
    assert "check-research.sh " not in stage.ran


def test_claude_code_still_not_the_pin_after_the_install_stops_the_stage(stage: Stage):
    stage.vm_exists()
    stage.claude_installed(version="2.1.400")

    result = stage.run()

    assert result.returncode != 0
    assert stage.ran == ["update.sh --vm research"]


def test_the_stage_needs_the_librarians_bridge_first(stage: Stage):
    stage.stand_ins.answer("incus", "network show palib0", exit=1)
    stage.done()

    result = stage.run()

    assert result.returncode != 0
    assert "setup-wizard.sh --librarian" in result.stdout
    assert stage.ran == []
