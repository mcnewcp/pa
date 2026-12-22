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
    [[ $1 != start ]] || exit "${START_EXIT:-0}"
    if [[ $1 == claude ]]; then
      cat >/dev/null
      # The token it runs on: PA_RESEARCH_TOKEN, as lib.sh has it.
      token=${PA_RESEARCH_TOKEN:-$HOME/.config/pa/librarian.token}
      echo "$(stat -c %a "$token") $(cat "$token")" >>"$TOKENS_SEEN"
      [[ ! -e $HOME/.config/pa/librarian.token ]] ||
        echo "the token's place was taken during the trial" >>"$STEPS"
      if [[ -n ${TAKE_PLACE:-} ]]; then
        # Another token is saved at the place while this one is tried.
        printf 'sk-ant-oat01-saved-meanwhile\n' >"$HOME/.config/pa/librarian.token"
      fi
      if [[ -n ${INTERRUPT:-} ]]; then
        # Ctrl-C reaches the wizard, the shell it reads the session's output in, and this.
        wizard=$(ps -o ppid= -p "$PPID" | tr -d ' ')
        kill -INT "$wizard" "$PPID"
        kill -INT $$
      fi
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
    # The token was tried as it was pasted, from a private file, before it took its place, and
    # is never printed. Nothing else is left beside it.
    assert stage.tokens_seen.read_text() == f"600 {TOKEN}\n"
    assert TOKEN not in result.stdout + result.stderr
    assert list(stage.token.parent.iterdir()) == [stage.token]
    assert not [c for c in stage.stand_ins.calls if TOKEN in c.line]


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
    assert list(stage.token.parent.iterdir()) == []
    assert stage.ran[-1] == "research-sandbox.sh stop"
    assert "check-research.sh " not in stage.ran


def test_a_trial_whose_start_was_refused_leaves_the_vm_as_it_was(stage: Stage):
    """A research step has the VM: the trial didn't start it, so doesn't stop it."""
    stage.vm_exists()
    stage.claude_installed()
    stage.env["START_EXIT"] = "1"

    result = stage.run(pasted=TOKEN + "\n")

    assert result.returncode != 0
    assert "the worker's VM wouldn't start" in result.stdout
    assert stage.ran[-1].startswith("research-sandbox.sh start /")
    assert "research-sandbox.sh stop" not in stage.ran
    assert not stage.token.exists()
    assert list(stage.token.parent.iterdir()) == []


def test_an_interrupted_trial_stops_the_vm_it_started_and_keeps_no_token(stage: Stage):
    stage.vm_exists()
    stage.claude_installed()
    stage.env["INTERRUPT"] = "1"

    result = stage.run(pasted=TOKEN + "\n")

    assert result.returncode == 130
    assert stage.ran[-1] == "research-sandbox.sh stop"
    assert not stage.token.exists()
    assert list(stage.token.parent.iterdir()) == []


def test_a_token_file_that_appears_at_its_place_during_the_trial_is_left_as_it_is(stage: Stage):
    """The token tried takes its place by a link, which never replaces a file that came to
    be there meanwhile: that file is kept, and the token tried is not."""
    stage.vm_exists()
    stage.claude_installed()
    stage.env["TAKE_PLACE"] = "1"

    result = stage.run(pasted=TOKEN + "\n")

    assert result.returncode != 0
    out = result.stdout + result.stderr
    assert f"{stage.token} came to be there while the token was tried" in out
    assert stage.token.read_text() == "sk-ant-oat01-saved-meanwhile\n"
    assert list(stage.token.parent.iterdir()) == [stage.token]
    assert TOKEN not in out
    assert "check-research.sh " not in stage.ran


@pytest.mark.parametrize("mode", [0o640, 0o644], ids=["0640", "0644"])
def test_the_librarians_token_not_private_is_left_as_it_is_and_stops_the_stage(
    stage: Stage, mode: int
):
    """The worker shares it, and the nightly job's librarian runs on it: the stage never writes
    over it or deletes it, whatever comes of a trial."""
    stage.vm_exists()
    stage.claude_installed()
    stage.token_saved()
    stage.token.chmod(mode)

    result = stage.run(pasted=TOKEN + "\n")

    assert result.returncode != 0
    out = result.stdout + result.stderr
    assert str(stage.token) in out
    assert "chmod 600" in out
    assert "setup-wizard.sh --librarian" in out
    assert "the-librarians" not in out
    assert stage.token.read_text() == "sk-ant-oat01-the-librarians\n"
    assert stage.token.stat().st_mode & 0o777 == mode
    assert list(stage.token.parent.iterdir()) == [stage.token]
    assert not [step for step in stage.ran if step.startswith("research-sandbox.sh")]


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


def test_the_stage_refuses_to_start_while_the_nightly_job_runs(stage: Stage):
    """Its research step has the worker's VM, and its librarian the librarian's."""
    stage.done()
    stage.stand_ins.answer("systemctl", "pa-nightly.service", "ActiveState", stdout="activating\n")

    result = stage.run()

    assert result.returncode != 0
    assert "the nightly job is running" in result.stdout + result.stderr
    assert stage.ran == []
    assert not [c for c in stage.stand_ins.of("incus") if c.argv[:1] in (["start"], ["stop"])]
