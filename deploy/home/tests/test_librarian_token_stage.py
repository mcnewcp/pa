"""The setup wizard's librarian stages (`setup-wizard.sh --librarian`), run whole for the setup
token's stage, L6: the wizard and lib.sh as they are, in a deploy directory of their own whose
scripts are stand-ins that say what they were asked to do, over the stand-in `incus`
(conftest.py). The token is fictional."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

DEPLOY = Path(__file__).resolve().parents[1]
TOKEN = "sk-ant-oat01-A-fictional_setup-token0123456789"
SCRIPTS = (
    "incus-setup.sh",
    "install-firewall.sh",
    "create-vm.sh",
    "install-wiki.sh",
    "update.sh",
    "check-librarian.sh",
)
SCRIPT = """\
#!/bin/bash
# A stand-in for a deploy script: it says how it was run.
echo "${0##*/} $*" >>"$STEPS"
"""


class Stages:
    def __init__(self, stand_ins: Any):
        self.stand_ins = stand_ins
        root = stand_ins.root / "repo" / "deploy" / "home"
        root.mkdir(parents=True)
        for name in ("setup-wizard.sh", "lib.sh"):
            shutil.copy(DEPLOY / name, root / name)
        for name in SCRIPTS:
            (root / name).write_text(SCRIPT)
            (root / name).chmod(0o755)
        self.wizard = root / "setup-wizard.sh"
        self.steps = stand_ins.root / "steps"
        self.token = stand_ins.home / ".config" / "pa" / "librarian.token"
        stand_ins.add("systemctl")

    def saved(self, text: str, mode: int) -> None:
        self.token.parent.mkdir(parents=True, exist_ok=True)
        self.token.write_text(text)
        self.token.chmod(mode)

    def run(self, pasted: str = "") -> subprocess.CompletedProcess[str]:
        # The banner and stages L1 to L5 each wait for a line; then the paste, ended by an empty
        # line, and the rest.
        lines = "\n" * 6 + pasted + "\n" * 10
        return self.stand_ins.run(
            self.wizard, "--librarian", env={"STEPS": str(self.steps)}, stdin=lines
        )

    @property
    def ran(self) -> list[str]:
        return self.steps.read_text().splitlines() if self.steps.exists() else []


@pytest.fixture
def stages(stand_ins: Any) -> Stages:
    return Stages(stand_ins)


def test_a_pasted_token_is_saved_mode_0600_and_nothing_else_is_left(stages: Stages):
    result = stages.run(pasted=TOKEN + "\n")

    assert result.returncode == 0, result.stdout + result.stderr
    assert stages.token.read_text() == TOKEN + "\n"
    assert stages.token.stat().st_mode & 0o777 == 0o600
    assert list(stages.token.parent.iterdir()) == [stages.token]
    assert f"saved at {stages.token}, mode 0600" in result.stdout
    assert TOKEN not in result.stdout + result.stderr
    assert stages.ran[-1] == "check-librarian.sh "


def test_a_saved_private_token_is_kept_and_nothing_is_asked(stages: Stages):
    stages.saved("sk-ant-oat01-the-librarians\n", 0o600)

    result = stages.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert f"the setup token is saved at {stages.token}" in result.stdout
    assert stages.token.read_text() == "sk-ant-oat01-the-librarians\n"


@pytest.mark.parametrize("mode", [0o640, 0o644, 0o400], ids=["0640", "0644", "0400"])
def test_a_token_file_not_private_is_left_as_it_is_and_stops_the_stage(stages: Stages, mode: int):
    """A paste never writes over a token file the stage finds, nor deletes it: the nightly
    job's librarian, and the research worker that shares it, run on it."""
    stages.saved("sk-ant-oat01-the-librarians\n", mode)

    result = stages.run(pasted=TOKEN + "\n")

    assert result.returncode != 0
    out = result.stdout + result.stderr
    assert str(stages.token) in out
    assert f"chmod 600 {stages.token}" in out
    assert "the-librarians" not in out
    assert stages.token.read_text() == "sk-ant-oat01-the-librarians\n"
    assert stages.token.stat().st_mode & 0o777 == mode
    assert list(stages.token.parent.iterdir()) == [stages.token]
    assert "check-librarian.sh " not in stages.ran


def test_a_link_at_the_tokens_place_is_left_as_it_is_and_stops_the_stage(stages: Stages):
    elsewhere = stages.stand_ins.root / "elsewhere"
    elsewhere.write_text("kept\n")
    stages.token.parent.mkdir(parents=True)
    stages.token.symlink_to(elsewhere)

    result = stages.run(pasted=TOKEN + "\n")

    assert result.returncode != 0
    assert str(stages.token) in result.stdout
    assert stages.token.is_symlink() and elsewhere.read_text() == "kept\n"
    assert list(stages.token.parent.iterdir()) == [stages.token]


def test_a_paste_that_isnt_a_setup_token_is_refused_and_nothing_is_saved(stages: Stages):
    result = stages.run(pasted="sk-ant-oat01-cut│off\n")

    assert result.returncode != 0
    assert "a setup token can't" in result.stdout
    assert not stages.token.exists()
    assert not stages.token.parent.exists() or list(stages.token.parent.iterdir()) == []
