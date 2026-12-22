"""research.sh (#228): `pa research run` and `pa research log` by hand on the devbox, with the
instance's configuration, the worker's sessions in its VM, and the deployment's nightly cap
unless the caller sets one."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

DEPLOY = Path(__file__).resolve().parents[1]

PA = """\
import json, os, sys
with open(os.environ["SEEN"], "w") as seen:
    json.dump({"argv": sys.argv[1:], "env": {k: v for k, v in os.environ.items()
               if k.startswith("PA_")}}, seen)
"""


@pytest.fixture
def pa(stand_ins: Any) -> dict[str, str]:
    root = stand_ins.home / ".local" / "share" / "pa-home"
    root.mkdir(parents=True)
    (root / "owner.env").write_text("PA_OWNER_NAME='Argus McNevans'\n")
    pa = stand_ins.bin / "pa"
    pa.write_text(f"#!{sys.executable}\n{PA}")
    pa.chmod(0o755)
    return {"PA_BIN": str(pa), "SEEN": str(stand_ins.root / "seen.json")}


def seen(env: dict[str, str]) -> dict[str, Any]:
    return json.loads(Path(env["SEEN"]).read_text())


@pytest.mark.parametrize("command", ["run", "log"])
def test_it_runs_pa_research_with_the_instances_configuration(
    stand_ins: Any, pa: dict[str, str], command: str
):
    result = stand_ins.run(DEPLOY / "research.sh", command, env=pa)

    assert result.returncode == 0, result.stderr
    ran = seen(pa)
    assert ran["argv"] == ["research", command]
    assert ran["env"]["PA_DATA_DIR"] == str(stand_ins.home / ".local" / "share" / "pa-home")
    assert ran["env"]["PA_OWNER_NAME"] == "Argus McNevans"
    assert ran["env"]["PA_RESEARCH_SANDBOX"] == str(DEPLOY / "research-sandbox.sh")


def test_it_sends_no_more_than_the_nightly_job_would(stand_ins: Any, pa: dict[str, str]):
    """Lookups are off in the deployment (PA_QUESTIONS_PER_NIGHT, lib.sh), so a step by hand
    sends nothing unless the owner says how many."""
    stand_ins.run(DEPLOY / "research.sh", "run", env=pa)

    assert seen(pa)["env"]["PA_RESEARCH_QUESTIONS_PER_NIGHT"] == "0"


def test_the_owner_may_say_how_many_to_send(stand_ins: Any, pa: dict[str, str]):
    stand_ins.run(DEPLOY / "research.sh", "run", env={**pa, "PA_RESEARCH_QUESTIONS_PER_NIGHT": "2"})

    assert seen(pa)["env"]["PA_RESEARCH_QUESTIONS_PER_NIGHT"] == "2"


def test_a_worker_command_from_the_environment_is_never_used(stand_ins: Any, pa: dict[str, str]):
    stand_ins.run(DEPLOY / "research.sh", "run", env={**pa, "PA_RESEARCH_COMMAND": "claude"})

    assert "PA_RESEARCH_COMMAND" not in seen(pa)["env"]


def test_a_worker_token_from_the_environment_is_never_used(stand_ins: Any, pa: dict[str, str]):
    """The worker's sandbox reads its token's place from lib.sh, which takes one the setup
    wizard sets for a token on trial: one inherited here would run the step on another
    account."""
    env = {**pa, "PA_RESEARCH_TOKEN": "/elsewhere/research.token"}

    stand_ins.run(DEPLOY / "research.sh", "run", env=env)

    assert "PA_RESEARCH_TOKEN" not in seen(pa)["env"]


@pytest.mark.parametrize("args", [(), ("send",), ("run", "--now")])
def test_anything_else_is_refused_with_the_usage(
    stand_ins: Any, pa: dict[str, str], args: tuple[str, ...]
):
    result = stand_ins.run(DEPLOY / "research.sh", *args, env=pa)

    assert result.returncode != 0
    assert "usage: research.sh run | log" in result.stderr
    assert not Path(pa["SEEN"]).exists()
