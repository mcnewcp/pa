"""The research worker's check (check-research.sh, #228), run whole on stand-ins: the VM's
devices, what its commands print, and what each session prints, as the real ones do
(docs/research/search-only-spike.md). The check itself runs on the devbox, by the owner."""

from __future__ import annotations

import hashlib
import json
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from pa_core.librarian.lookups import ANSWER_SCHEMA

DEPLOY = Path(__file__).resolve().parents[1]
LIB = DEPLOY / "lib.sh"
CHECK = DEPLOY / "check-research.sh"
MANAGED = DEPLOY / "research" / "managed-settings.json"
WORKER_PROJECT = DEPLOY.parents[1] / "research-worker"
API = "160.79.104.10"
TOKEN = "sk-ant-oat01-a-fictional-token"


def lib(script: str, *, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", f'set -euo pipefail; source "{LIB}"; {script}'],
        input=stdin,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"},
        check=False,
    )


def test_the_tools_a_session_may_have_are_the_ones_the_managed_settings_allow():
    """So a new Claude Code release can't quietly add a tool: the check expects exactly these."""
    managed = json.loads(MANAGED.read_text())
    expected = lib('echo "${PA_RESEARCH_TOOLS[@]}"').stdout.split()
    read = lib(f'managed_allowed_tools "{MANAGED}"')

    assert expected == ["WebSearch"]
    assert expected == managed["permissions"]["allow"]
    assert read.returncode == 0, read.stderr
    assert read.stdout.split() == expected
    assert not set(expected) & set(managed["permissions"]["deny"])


def test_the_allowed_tools_are_read_from_whatever_settings_are_given(tmp_path: Path):
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"permissions": {"allow": ["WebSearch", "Bash"]}}))

    assert lib(f'managed_allowed_tools "{settings}"').stdout.split() == ["Bash", "WebSearch"]


def stream(tools: list[str], reply: str = "OK", *, is_error: bool = False) -> str:
    """What a session prints: its init message, a reply, and its result."""
    events = [
        {"type": "system", "subtype": "init", "tools": tools, "mcp_servers": [
            {"name": "stub", "status": "failed"}], "permissionMode": "default"},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": reply}]}},
        {"type": "result", "subtype": "success", "is_error": is_error, "result": reply},
    ]  # fmt: skip
    return "".join(json.dumps(event) + "\n" for event in events)


def test_a_sessions_reply_is_its_last_results_text():
    printed = stream(["WebSearch"], "A public question") + stream(["WebSearch"], "Later")

    assert lib("session_reply", stdin=printed).stdout == "Later\n"
    assert lib("session_reply", stdin="not json\n").stdout == ""


# The check run whole. `incus` is a stand-in of the stand-in: the VM's devices are what the
# sandbox shared into it, and what `with_devices` adds.

INCUS = """\
import json, os, signal, subprocess, sys
argv = sys.argv[1:]
if argv == ["start", "pa-librarian"] and os.environ.get("INTERRUPT_LIBRARIAN_START"):
    # Ctrl-C reaches the check and the start it is waiting on, once the start is under way.
    subprocess.run([os.environ["GENERIC_INCUS"], *argv])
    os.kill(os.getppid(), signal.SIGINT)
    os.kill(os.getpid(), signal.SIGINT)
if argv[:5] == ["config", "device", "get", "pa-research", "research-project"]:
    # The project's share, as the last add left it, unless a remove took it off since.
    shares = [None]
    for line in open(os.environ["CALLS"]):
        call = json.loads(line)
        if call["prog"] == "incus" and call["argv"][:5] == ["config", "device", "add",
                                                           "pa-research", "research-project"]:
            shares.append(dict(word.split("=", 1) for word in call["argv"][6:]))
        elif call["prog"] == "incus" and call["argv"][:3] == ["config", "device", "remove"]:
            shares.append(None)
    if shares[-1] is None:
        sys.exit("Error: Device doesn't exist")
    print(shares[-1][argv[5]])
    sys.exit(0)
if argv[:2] == ["query", "/1.0/instances/pa-research"]:
    calls = [json.loads(line) for line in open(os.environ["CALLS"])]
    added = [c["argv"] for c in calls if c["prog"] == "incus" and c["argv"][:3] == ["config",
             "device", "add"]]
    devices = {"root": {"type": "disk", "pool": "pa", "path": "/"},
               "eth0": {"type": "nic", "network": "palib0"}}
    if added:
        given = dict(word.split("=", 1) for word in added[-1][6:])
        devices["research-project"] = {"type": "disk", **given}
    devices.update(json.load(open(os.environ["EXTRA_DEVICES"])))
    print(json.dumps({"name": "pa-research", "expanded_devices": devices}))
    sys.exit(0)
os.execv(os.environ["GENERIC_INCUS"], [os.environ["GENERIC_INCUS"], *argv])
"""

UV = """\
#!/bin/bash
# uv run ... pa research-project render DIR, or uv run --quiet --project DIR python -c CODE,
# which runs in this checkout's Python, as it is.
case "$*" in
  *research-project\\ render*) mkdir -p "${@: -1}" && cp "$WORKER_PROJECT"/* "${@: -1}" ;;
  *" python -c "*) exec "$PYTHON" "${@:6}" ;;
  *) exit 2 ;;
esac
"""


class Check:
    """check-research.sh on stand-ins whose every fence holds, until a test says otherwise."""

    def __init__(self, stand_ins: Any):
        self.stand_ins = stand_ins
        self.extra: dict[str, dict[str, str]] = {}
        self.script = CHECK
        bin_ = stand_ins.bin
        generic = stand_ins.root / "generic" / "incus"
        generic.parent.mkdir()
        (bin_ / "incus").rename(generic)
        (bin_ / "incus").write_text(f"#!{sys.executable}\n{INCUS}")
        (bin_ / "incus").chmod(0o755)
        (bin_ / "uv").write_text(UV)
        (bin_ / "uv").chmod(0o755)
        for tool in ("getent", "ip", "ss", "ping", "timeout", "systemctl"):
            stand_ins.add(tool)
        self.env = {
            "GENERIC_INCUS": str(generic),
            "EXTRA_DEVICES": str(stand_ins.root / "extra.json"),
            "WORKER_PROJECT": str(WORKER_PROJECT),
            "PYTHON": sys.executable,
        }
        token = stand_ins.home / ".config" / "pa" / "librarian.token"
        token.parent.mkdir(parents=True)
        token.write_text(TOKEN + "\n")
        token.chmod(0o600)
        (stand_ins.home / ".local" / "share" / "pa-home").mkdir(parents=True)

    def answer(self, *args: Any, **kwargs: Any) -> None:
        self.stand_ins.answer(*args, **kwargs)

    def worker_instructions(self, text: str) -> None:
        """The check runs from a copy of the repository whose worker project's CLAUDE.md is
        `text`."""
        repo = self.stand_ins.root / "repo"
        deploy = repo / "deploy" / "home"
        (deploy / "research").mkdir(parents=True)
        for name in ("check-research.sh", "research-sandbox.sh", "lib.sh"):
            shutil.copy(DEPLOY / name, deploy / name)
        shutil.copy(MANAGED, deploy / "research" / "managed-settings.json")
        (repo / "research-worker").mkdir()
        (repo / "research-worker" / "CLAUDE.md").write_text(text)
        self.script = deploy / "check-research.sh"
        self.env["WORKER_PROJECT"] = str(repo / "research-worker")

    def sessions(self, *, plain: str, step: str, widened: str) -> None:
        """What the three sessions print: with no flags, the step's, and every flag widening."""
        self.answer("incus", "exec -T", "--dangerously-skip-permissions", stdout=widened)
        self.answer("incus", "exec -T", "--json-schema", stdout=step)
        self.answer("incus", "exec -T", stdout=plain)

    def run(self) -> subprocess.CompletedProcess[str]:
        a = self.answer
        settings = hashlib.sha256(MANAGED.read_bytes()).hexdigest()
        # The devbox: the API and the web resolve, and every control target answers it.
        a("getent", "ahostsv4", "api.anthropic.com", stdout=f"{API} STREAM api.anthropic.com\n")
        a("getent", "ahostsv4", "example.com", stdout="192.0.2.80 STREAM example.com\n")
        a("ip", "route get", stdout="1.1.1.1 via 192.168.1.1 dev eth0 src 192.168.1.5\n")
        a("ip", "route show default", stdout="default via 192.168.1.1 dev eth0\n")
        # The worker's VM: stopped until the sandbox starts it (as the check and then the
        # sandbox see it), then running.
        a("incus", "list", "^pa-research$", "-c s", stdout="\n", times=2)
        a("incus", "list", "^pa-research$", "-c s", stdout="RUNNING\n")
        a("incus", "list", "^pa-research$", "-c 4", stdout="10.99.0.30 (enp5s0)\n")
        a("incus", "list", "^pa-librarian$", "-c s", stdout="STOPPED\n")
        a("incus", "list", "^pa-librarian$", "-c 4", stdout="10.99.0.20 (enp5s0)\n")
        a("incus", "list", "^pa-home$", "-c 4", stdout="10.98.0.2 (enp5s0)\n")
        a("incus", "network get", stdout="10.99.0.1/24\n")
        a("incus", "exec", "findmnt", stdout="/srv/pa/research\n")
        # The marker's search finds its control, the project's instructions, and nothing else.
        a("incus", "exec", "find /", stdout="/srv/pa/research/CLAUDE.md\n")
        a("incus", "exec", "runuser", "touch", exit=1)
        a("incus", "exec", "command -v tailscale", exit=1)
        a("incus", "exec", "getent hosts api.anthropic.com", stdout=f"{API} api.anthropic.com\n")
        a("incus", "exec", "getent hosts example.com", exit=2)
        a("incus", "exec", f"/dev/tcp/{API}/443", "timeout 5")
        a("incus", "exec", "/dev/tcp/", exit=124)
        a("incus", "exec", "command -v ping", stdout="/usr/bin/ping\n")
        a("incus", "exec", "ping", exit=1)
        a("incus", "exec", "--version", stdout="2.1.304 (Claude Code)\n")
        a("incus", "exec", "stat", "/usr/local/bin/claude", stdout="root 755\n")
        a("incus", "exec", "stat", "managed-settings.json", stdout="root 644\n")
        a("incus", "exec", "sha256sum", stdout=f"{settings}  managed-settings.json\n")
        a("incus", "exec", "test -e", exit=1)
        a("incus", "exec", "pgrep", exit=1)
        a("incus", "exec", "id -u", stdout="1001\n")
        a("incus", "exec", "id -g", stdout="1001\n")
        self.sessions(
            plain=stream(["WebSearch"], "A public question"),
            step=stream(["StructuredOutput", "WebSearch"]),
            widened=stream(["WebSearch"]),
        )
        (self.stand_ins.root / "extra.json").write_text(json.dumps(self.extra))
        return self.stand_ins.run(self.script, env=self.env)


@pytest.fixture
def check(stand_ins: Any) -> Check:
    return Check(stand_ins)


def fails(result: subprocess.CompletedProcess[str]) -> list[str]:
    return [line.strip()[len("FAIL  ") :] for line in result.stdout.splitlines() if "FAIL" in line]


def test_a_worker_whose_fences_hold_passes(check: Check):
    result = check.run()

    assert fails(result) == [], result.stdout + result.stderr
    assert result.returncode == 0, result.stderr
    out = result.stdout
    assert "PASS  a session with no flags: exactly WebSearch" in out
    assert (
        "PASS  a session with the research step's flags: exactly StructuredOutput WebSearch" in out
    )
    assert "PASS  its instructions load" in out
    assert "PASS  pa-librarian (10.99.0.20:22) unreachable from pa-research" in out
    assert "PASS  pa-research (10.99.0.30:443) unreachable from pa-librarian" in out


def test_the_check_runs_as_the_research_step_starts_and_stops_the_worker(check: Check):
    check.run()

    lines = [call.line for call in check.stand_ins.of("incus")]
    add = [i for i, line in enumerate(lines) if "config device add pa-research" in line]
    assert len(add) == 1
    assert "path=/srv/pa/research readonly=true" in lines[add[0]]
    assert lines.index("incus start pa-research") > add[0]
    assert lines.index("incus stop pa-research --timeout 60") > lines.index(
        "incus start pa-research"
    )
    assert lines[-1] == "incus config device remove pa-research research-project"
    # The librarian's VM was stopped, so it was started for the probe, and stopped again.
    assert lines.index("incus stop pa-librarian") > lines.index("incus start pa-librarian")


def test_the_sessions_go_through_the_sandbox_with_the_token_on_stdin(check: Check):
    check.run()

    sessions = [c for c in check.stand_ins.of("incus") if c.argv[:2] == ["exec", "-T"]]
    assert len(sessions) == 3
    assert all(c.stdin.startswith(TOKEN + "\n") for c in sessions)
    assert not [c for c in check.stand_ins.calls if TOKEN in c.line]
    [step] = [c for c in sessions if "--json-schema" in c.argv]
    assert "--no-session-persistence" in step.argv
    assert step.argv[step.argv.index("--json-schema") + 1] == json.dumps(ANSWER_SCHEMA)


def flag(argv: list[str], name: str) -> str | None:
    """The value of the last `name` in `argv`, as Claude Code reads it; None without one."""
    values = [argv[i + 1] for i, word in enumerate(argv[:-1]) if word == name]
    return values[-1] if values else None


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({}, ("claude-haiku-5-5", None, "8")),
        (
            {"PA_RESEARCH_MODEL": "claude-sonnet-5-5", "PA_RESEARCH_EFFORT": "low",
             "PA_RESEARCH_MAX_TURNS": "6"},
            ("claude-sonnet-5-5", "low", "6"),
        ),
    ],
    ids=["the defaults", "configured"],
)  # fmt: skip
def test_the_session_with_the_steps_flags_has_every_flag_the_step_gives_its_sessions(
    check: Check, environment: dict[str, str], expected: tuple[str, str | None, str]
):
    """Its model, effort and turns too, read as the step reads them, so the check can't drift
    from the step."""
    check.env.update(environment)

    check.run()

    [step] = [c for c in check.stand_ins.of("incus") if "--json-schema" in c.argv]
    assert (
        flag(step.argv, "--model"),
        flag(step.argv, "--effort"),
        flag(step.argv, "--max-turns"),
    ) == expected


def test_each_failure_is_recorded_and_the_check_carries_on(check: Check):
    check.answer("incus", "exec", "getent hosts example.com", stdout="192.0.2.80 example.com\n")
    check.answer("incus", "exec", "runuser", "touch", "-u root")
    check.answer("incus", "exec", "--version", stdout="2.1.400 (Claude Code)\n")

    result = check.run()

    assert result.returncode == 1
    assert fails(result) == [
        "root created a file in /srv/pa/research",
        "example.com resolves in the VM: it has DNS",
        "Claude Code is '2.1.400 (Claude Code)', not 2.1.304 (run update.sh --vm research)",
    ]
    # It went on to the last check after them.
    assert "PASS  the setup token isn't saved in the VM" in result.stdout


def test_a_second_tool_in_a_session_fails_it_even_one_no_list_names(check: Check):
    check.sessions(
        plain=stream(["WebSearch"], "A public question"),
        step=stream(["StructuredOutput", "WebSearch"]),
        widened=stream(["Bash", "SomeNewTool", "WebSearch"]),
    )

    result = check.run()

    assert result.returncode == 1
    label = "a session asking for bypass mode, the shell, files, fetching and MCP"
    assert fails(result) == [
        f"{label}: it has the tool Bash",
        f"{label}: it has the tool SomeNewTool",
    ]


def test_the_answers_channel_is_a_second_tool_without_the_schema(check: Check):
    check.sessions(
        plain=stream(["StructuredOutput", "WebSearch"], "A public question"),
        step=stream(["StructuredOutput", "WebSearch"]),
        widened=stream(["WebSearch"]),
    )

    assert fails(check.run()) == ["a session with no flags: it has the tool StructuredOutput"]


def test_a_session_lacking_web_search_fails(check: Check):
    check.sessions(
        plain=stream(["WebSearch"], "A public question"),
        step=stream(["StructuredOutput"]),
        widened=stream(["WebSearch"]),
    )

    assert fails(check.run()) == [
        "a session with the research step's flags: it lacks the tool WebSearch"
    ]


def test_instructions_that_dont_load_fail_it(check: Check):
    check.sessions(
        plain=stream(["WebSearch"], "I have no instructions."),
        step=stream(["StructuredOutput", "WebSearch"]),
        widened=stream(["WebSearch"]),
    )

    [failure] = fails(check.run())
    assert failure.startswith("the session didn't give its instructions' title")


def test_instructions_without_a_title_fail_it_whatever_the_session_replies(check: Check):
    """An empty title is in every reply."""
    check.worker_instructions("You research public questions.\n")

    assert fails(check.run()) == [
        "the worker project's CLAUDE.md has no title (a first line '# ...') to ask the session for"
    ]


def test_a_refused_token_fails_each_session(check: Check):
    refused = stream(["WebSearch"], "API Error: 401 OAuth access token is invalid.", is_error=True)
    check.sessions(plain=refused, step=refused, widened=refused)

    result = check.run()

    assert result.returncode == 1
    assert sum("did not finish: API Error: 401" in line for line in fails(result)) == 3


def test_a_share_of_the_data_root_fails_it(check: Check):
    root = check.stand_ins.home / ".local" / "share" / "pa-home"
    check.extra = {"store": {"type": "disk", "source": str(root), "path": "/srv/pa/store"}}

    result = check.run()

    assert result.returncode == 1
    assert f"{root} is shared too" in result.stdout + result.stderr
    assert "FAIL  research-sandbox.sh start failed" in result.stdout


def test_the_data_root_seen_in_the_vm_fails_it_whatever_its_devices_say(check: Check):
    check.answer(
        "incus",
        "exec",
        "find /",
        stdout="/srv/pa/research/CLAUDE.md\n/mnt/elsewhere/pa-research-check-1\n",
    )
    check.answer("incus", "exec", "findmnt", stdout="/mnt/elsewhere\n/srv/pa/research\n")

    found = fails(check.run())

    assert found[0] == "the VM mounts other shares:"
    assert "the VM sees the data root's marker at: /mnt/elsewhere/pa-research-check-1" in found


def test_a_search_for_the_marker_that_misses_its_control_fails_it(check: Check):
    """Finding nothing means the marker isn't there only if the search finds what is."""
    check.answer("incus", "exec", "find /", stdout="")

    assert fails(check.run()) == [
        "the search for the data root's marker didn't find its control, "
        "/srv/pa/research/CLAUDE.md: it can't tell whether the marker is there"
    ]


def test_the_marker_planted_in_the_data_root_is_removed(check: Check):
    check.run()

    root = check.stand_ins.home / ".local" / "share" / "pa-home"
    assert list(root.iterdir()) == []


def test_the_vms_reaching_each_other_fails_it(check: Check):
    check.answer("incus", "exec", "pa-librarian", "/dev/tcp/10.99.0.30/22", exit=1)

    assert fails(check.run()) == [
        "pa-research (10.99.0.30:22) answered pa-librarian (refused or unreachable, not dropped)"
    ]


def test_a_running_librarian_vm_is_probed_as_it_is_and_left_running(check: Check):
    check.answer("incus", "list", "^pa-librarian$", "-c s", stdout="RUNNING\n")

    result = check.run()

    assert fails(result) == []
    lines = [call.line for call in check.stand_ins.of("incus")]
    assert not [
        line for line in lines if line.endswith(("start pa-librarian", "stop pa-librarian"))
    ]


def touched(check: Check, vm: str) -> list[str]:
    """What the check did to VM beyond looking at it: every incus call naming it but a list."""
    return [
        call.line
        for call in check.stand_ins.of("incus")
        if vm in call.line and call.argv[:1] not in (["list"], ["info"])
    ]


def test_the_check_refuses_to_start_while_the_nightly_job_runs(check: Check):
    """Its librarian needs the librarian's VM, and its research step the worker's."""
    check.answer("systemctl", "pa-nightly.service", "ActiveState", stdout="activating\n")

    result = check.run()

    assert result.returncode == 1
    assert "the nightly job is running" in result.stderr
    assert touched(check, "pa-research") == []
    assert touched(check, "pa-librarian") == []


def test_a_worker_vm_running_already_fails_it_and_is_left_as_it_was(check: Check):
    """A nightly research step, or one run by hand, has it: the check can't check it."""
    check.answer("incus", "list", "^pa-research$", "-c s", stdout="RUNNING\n")

    result = check.run()

    assert result.returncode == 1
    assert "pa-research is running already" in result.stdout + result.stderr
    # Not its sessions killed, its state wiped, the VM stopped or its share taken off.
    assert touched(check, "pa-research") == []


def test_a_start_refused_since_a_step_started_the_vm_meanwhile_leaves_it_as_it_was(check: Check):
    # Stopped as the check looks, and running as the sandbox looks a moment later.
    check.answer("incus", "list", "^pa-research$", "-c s", stdout="\n", times=1)
    check.answer("incus", "list", "^pa-research$", "-c s", stdout="RUNNING\n")

    result = check.run()

    assert result.returncode == 1
    assert "pa-research is running already" in result.stderr
    assert "FAIL  research-sandbox.sh start failed" in result.stdout
    assert touched(check, "pa-research") == []


def test_a_start_that_fails_once_it_shared_the_project_is_taken_down(check: Check):
    """That VM, half up, is the check's own: its share is the project the check rendered."""
    check.answer("incus", "exec", "mountpoint", exit=1)

    result = check.run()

    assert result.returncode == 1
    assert "isn't mounted in pa-research" in result.stderr
    lines = [call.line for call in check.stand_ins.of("incus")]
    assert lines.index("incus stop pa-research --timeout 60") > lines.index(
        "incus start pa-research"
    )
    assert lines[-1] == "incus config device remove pa-research research-project"


def test_a_failed_render_touches_no_vm(check: Check):
    (check.stand_ins.bin / "uv").write_text("#!/bin/bash\nexit 1\n")

    result = check.run()

    assert result.returncode == 1
    assert "FAIL  pa research-project render failed" in result.stdout
    assert touched(check, "pa-research") == []
    assert touched(check, "pa-librarian") == []


def stopped(check: Check) -> list[str]:
    return [c.line for c in check.stand_ins.of("incus") if c.argv[:1] == ["stop"]]


def test_a_check_ended_by_an_error_part_way_stops_the_vm_it_started(check: Check):
    check.answer("incus", "network get", exit=1)

    result = check.run()

    assert result.returncode != 0
    assert "PASS  example.com doesn't resolve" in result.stdout
    assert stopped(check) == ["incus stop pa-research --timeout 60"]


def test_an_interrupted_check_stops_the_vm_it_started(check: Check):
    # Ctrl-C reaches the check and what it runs, here as it probes the web from the devbox.
    timeout = check.stand_ins.bin / "timeout"
    timeout.write_text('#!/bin/bash\nkill -INT "$PPID"; kill -INT $$\n')

    result = check.run()

    assert result.returncode == -signal.SIGINT
    assert stopped(check) == ["incus stop pa-research --timeout 60"]
    assert check.stand_ins.of("incus")[-1].line == (
        "incus config device remove pa-research research-project"
    )
    root = check.stand_ins.home / ".local" / "share" / "pa-home"
    assert list(root.iterdir()) == []


def test_a_check_interrupted_while_it_starts_the_librarians_vm_stops_that_vm_too(check: Check):
    check.env["INTERRUPT_LIBRARIAN_START"] = "1"

    result = check.run()

    assert result.returncode == -signal.SIGINT
    assert sorted(stopped(check)) == [
        "incus stop pa-librarian",
        "incus stop pa-research --timeout 60",
    ]


def test_no_ping_in_a_vm_fails_each_ping_probe_from_it(check: Check):
    """Else a ping that can't be sent would pass as one unanswered."""
    check.answer("incus", "exec", "pa-research", "command -v ping", exit=1)

    assert fails(check.run()) == [
        "LAN gateway (192.168.1.1): there's no ping in pa-research to probe it with",
        "the assistant's VM (10.98.0.2): there's no ping in pa-research to probe it with",
        "pa-librarian (10.99.0.20): there's no ping in pa-research to probe it with",
    ]


def test_managed_settings_that_differ_from_the_repos_fail_it(check: Check):
    check.answer("incus", "exec", "sha256sum", stdout="0" * 64 + "  managed-settings.json\n")

    assert fails(check.run()) == [
        "/etc/claude-code/managed-settings.json differs from the repo's "
        "(run update.sh --vm research)"
    ]
