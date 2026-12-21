"""run-evals.sh with a files-plus-wiki run: the eval wiki is pushed into the VM, and the run
asks with the VM's copy. It runs here on a stand-in `incus` (and `sudo`) that records each call
and what was piped to it."""

from __future__ import annotations

import io
import json
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1]
RUN_EVALS = DEPLOY / "run-evals.sh"
EVAL_WIKI = DEPLOY.parents[1] / "evals" / "tests" / "fixtures" / "eval-wiki"
VM_EVAL_WIKI = "/srv/pa/eval/eval-wiki"
VM_RUNS = "/srv/pa/eval/runs"
VM_EVAL_TMP = "/srv/pa/eval/tmp"

STAND_IN_INCUS = """\
import json, os, shlex, sys
calls = os.environ["CALLS"]
number = len(os.listdir(calls))
argv = sys.argv[1:]
stdin = sys.stdin.buffer.read() if argv[0] == "exec" else b""
with open(os.path.join(calls, f"{number:02}.json"), "w") as call:
    json.dump({"argv": argv, "stdin": stdin.hex()}, call)
# The VM's directories, as far as the script can learn or change them: those a push moved into
# place (`... && mv -T PARTIAL DIR`), kept in a file between calls.
vm_dirs = os.environ["VM_DIRS"]
known = open(vm_dirs).read().split() if os.path.exists(vm_dirs) else []
command = argv[-1] if argv[0] == "exec" else ""
words = shlex.split(command)
if words[:2] == ["test", "-d"]:
    sys.exit(0 if words[2] in known else 1)
if "tar" in words and "UNPACK_SAYS" in os.environ:
    # The VM's tar fails to unpack what was pushed, saying so.
    sys.stderr.write(os.environ["UNPACK_SAYS"])
    sys.exit(2)
if "-T" in words and words[words.index("-T") - 1] == "mv":
    with open(vm_dirs, "a") as listed:
        listed.write(words[-1] + "\\n")
if command.startswith("bash -s"):
    print("run directory: /srv/pa/eval/runs/2026-10-19T000000Z")
"""


STAND_IN_PA_EVAL = """\
import json, os, sys
with open(os.environ["PA_EVAL_CALLS"], "a") as calls:
    calls.write(json.dumps(sys.argv[1:]) + "\\n")
if os.environ.get("PA_EVAL_SAYS"):
    sys.stderr.write(os.environ["PA_EVAL_SAYS"])
    sys.exit(1)
"""
"""The devbox's `pa-eval`, which run-evals.sh holds a cut's wiki to its research log with:
it records each call's arguments, and fails, saying `PA_EVAL_SAYS`, when that is set."""


@pytest.fixture
def calls(tmp_path: Path) -> Path:
    directory = tmp_path / "calls"
    directory.mkdir()
    return directory


DEFAULT = Path("<the default>")
"""For `runs_dir`: leave PA_EVAL_RUNS_DIR unset."""


def run_evals(
    tmp_path: Path,
    calls: Path,
    *args: str,
    runs_dir: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    incus = bin_dir / "incus"
    incus.write_text(f"#!{sys.executable}\n{STAND_IN_INCUS}")
    sudo = bin_dir / "sudo"
    sudo.write_text('#!/bin/bash\nexec "$@"\n')
    pa_eval = bin_dir / "pa-eval"
    pa_eval.write_text(f"#!{sys.executable}\n{STAND_IN_PA_EVAL}")
    for script in (incus, sudo, pa_eval):
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
    home = tmp_path / "home"
    (home / ".local" / "share" / "pa-home" / "inbox" / "assistant_chat").mkdir(
        parents=True, exist_ok=True
    )
    environ = {
        "HOME": str(home),
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "CALLS": str(calls),
        "VM_DIRS": str(tmp_path / "vm-dirs"),
        # The run directory comes back here, never into the checkout's evals/runs/.
        "PA_EVAL_RUNS_DIR": str(tmp_path / "runs"),
        "PA_EVAL_BIN": str(pa_eval),
        "PA_EVAL_CALLS": str(tmp_path / "pa-eval-calls.jsonl"),
    }
    if runs_dir == DEFAULT:
        del environ["PA_EVAL_RUNS_DIR"]
    elif runs_dir is not None:
        environ["PA_EVAL_RUNS_DIR"] = str(runs_dir)
    return subprocess.run(
        ["bash", str(RUN_EVALS), *args],
        capture_output=True,
        text=True,
        env=environ | (env or {}),
        check=False,
    )


def recorded(calls: Path) -> list[dict]:
    return [json.loads(path.read_text()) for path in sorted(calls.iterdir())]


def on_the_devbox(tmp_path: Path) -> list[list[str]]:
    """The arguments of each call run-evals.sh made to the devbox's `pa-eval`."""
    path = tmp_path / "pa-eval-calls.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def pa_eval_args(call: dict) -> list[str]:
    """The `pa-eval run` options of the call that runs it as the assistant, from root's code,
    with its throwaway data root and rendered projects outside the assistant's home, whose
    CLAUDE.md files the managed settings exclude."""
    _bash, _s, _dashes, repo, tmp, *options = shlex.split(call["argv"][-1])
    assert repo == "/opt/pa"
    assert tmp == VM_EVAL_TMP
    return options


def pushed(call: dict) -> list[str]:
    with tarfile.open(fileobj=io.BytesIO(bytes.fromhex(call["stdin"]))) as archive:
        return sorted(member.name for member in archive.getmembers() if member.isfile())


@pytest.fixture
def replay(tmp_path: Path) -> Path:
    """A replay's target: the eval wiki, with the replay's git directory beside it."""
    target = tmp_path / "replay"
    shutil.copytree(EVAL_WIKI, target)
    (target / "wiki.git").mkdir()
    (target / "wiki.git" / "HEAD").write_text("ref: refs/heads/main\n")
    return target


def test_a_files_plus_wiki_run_pushes_the_eval_wiki_and_asks_with_the_vms_copy(
    tmp_path: Path, calls: Path, replay: Path
):
    options = ["--agent", "claude", "--judge", "model", "--configuration", "files-plus-wiki"]

    result = run_evals(tmp_path, calls, *options, "--wiki", str(replay), "--corpus", "scale")

    assert result.returncode == 0, result.stderr
    push, ask, pull = recorded(calls)
    assert pushed(push) == [
        "run-log.jsonl",
        "wiki/days/2026-09-14.md",
        "wiki/index.md",
        "wiki/topics/daves-wedding.md",
    ]
    assert push["argv"][:6] == ["exec", "pa-home", "--", "runuser", "-l", "assistant"]
    assert f" -C {VM_EVAL_WIKI} -xf -" in push["argv"][-1]
    assert pa_eval_args(ask) == [
        *options,
        "--wiki",
        VM_EVAL_WIKI,
        "--corpus",
        "scale",
        "--runs-dir",
        VM_RUNS,
    ]
    assert pull["argv"][:3] == ["file", "pull", "-r"]
    assert pull["argv"][-1] == f"{tmp_path / 'runs'}/"
    assert (tmp_path / "runs").is_dir()


def test_the_wiki_option_can_be_given_with_an_equals_sign(
    tmp_path: Path, calls: Path, replay: Path
):
    options = ["--agent", "claude", "--judge", "model", "--configuration", "files-plus-wiki"]

    result = run_evals(tmp_path, calls, *options, f"--wiki={replay}")

    assert result.returncode == 0, result.stderr
    push, ask, _ = recorded(calls)
    assert "run-log.jsonl" in pushed(push)
    assert pa_eval_args(ask) == [*options, "--wiki", VM_EVAL_WIKI, "--runs-dir", VM_RUNS]


def test_a_run_without_a_wiki_pushes_nothing(tmp_path: Path, calls: Path):
    result = run_evals(tmp_path, calls)

    assert result.returncode == 0, result.stderr
    ask, _ = recorded(calls)
    # The run directory goes beside the cuts, since the code is root's (#92).
    assert pa_eval_args(ask) == ["--agent", "claude", "--judge", "model", "--runs-dir", VM_RUNS]


def test_a_wiki_directory_that_isnt_an_eval_wiki_stops_before_the_vm_is_touched(
    tmp_path: Path, calls: Path
):
    empty = tmp_path / "empty"
    empty.mkdir()

    result = run_evals(
        tmp_path, calls, "--agent", "claude", "--judge", "model", "--wiki", str(empty)
    )

    assert result.returncode != 0
    assert f"{empty} isn't an eval wiki" in result.stderr
    assert recorded(calls) == []


# Runs over a cut (#90): the cut is pushed into the VM once and reused, the eval set each run.

VM_CUTS = "/srv/pa/eval/cuts"
VM_EVAL_SET = "/srv/pa/eval/eval-set.json"
CUT_NAME = "20261026T120000Z"


def data_root(tmp_path: Path) -> Path:
    """The instance's data root, under the stand-in home."""
    return tmp_path / "home" / ".local" / "share" / "pa-home"


@pytest.fixture
def cut(tmp_path: Path) -> Path:
    """A cut under the data root, as `pa cut` lays one out (its contents made up)."""
    path = data_root(tmp_path) / "cuts" / CUT_NAME
    (path / "l0" / "episodes" / "gmail" / "2026-10").mkdir(parents=True)
    (path / "l0" / "episodes" / "gmail" / "2026-10" / "gmail_0123456789abcdef.json").write_text(
        "{}\n"
    )
    (path / "cut.json").write_text('{"as_of": "2026-10-26T12:00:00Z"}\n')
    return path


@pytest.fixture
def eval_set(tmp_path: Path) -> Path:
    path = data_root(tmp_path) / "evals" / "real.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"questions": []}\n')
    return path


def over(cut: Path, eval_set: Path) -> list[str]:
    return ["--agent", "claude", "--judge", "model", "--cut", str(cut), "--eval-set", str(eval_set)]


def test_a_run_over_a_cut_pushes_the_cut_and_the_set_and_asks_with_the_vms_copies(
    tmp_path: Path, calls: Path, cut: Path, eval_set: Path
):
    result = run_evals(tmp_path, calls, *over(cut, eval_set), runs_dir=DEFAULT)

    assert result.returncode == 0, result.stderr
    check, push_cut, push_set, ask, pull = recorded(calls)
    assert check["argv"][-1] == f"test -d {VM_CUTS}/{CUT_NAME}"
    assert pushed(push_cut) == [
        "./cut.json",
        "./l0/episodes/gmail/2026-10/gmail_0123456789abcdef.json",
    ]
    assert push_cut["argv"][-1].endswith(
        f"mv -T {VM_CUTS}/.{CUT_NAME}.partial {VM_CUTS}/{CUT_NAME}"
    )
    assert bytes.fromhex(push_set["stdin"]) == eval_set.read_bytes()
    assert VM_EVAL_SET in push_set["argv"][-1]
    assert pa_eval_args(ask) == [
        "--agent",
        "claude",
        "--judge",
        "model",
        "--cut",
        f"{VM_CUTS}/{CUT_NAME}",
        "--eval-set",
        VM_EVAL_SET,
        "--runs-dir",
        VM_RUNS,
    ]
    # A real-data run comes back under the data root, never into the checkout.
    assert pull["argv"][-1] == f"{data_root(tmp_path) / 'evals' / 'runs'}/"


def test_a_cuts_research_log_stays_on_the_devbox_when_the_cut_is_pushed(
    tmp_path: Path, calls: Path, cut: Path, eval_set: Path
):
    # The research log is shared with no VM: its sources and searches stay the owner's.
    (cut / "research-log").mkdir()
    (cut / "research-log" / "W1.json").write_text("{}\n")
    # A page's own name is pushed, whatever it is.
    (cut / "wiki" / "topics").mkdir(parents=True)
    (cut / "wiki" / "topics" / "research-log.md").write_text("# Research log\n")

    result = run_evals(tmp_path, calls, *over(cut, eval_set), runs_dir=DEFAULT)

    assert result.returncode == 0, result.stderr
    _check, push_cut, *_ = recorded(calls)
    assert pushed(push_cut) == [
        "./cut.json",
        "./l0/episodes/gmail/2026-10/gmail_0123456789abcdef.json",
        "./wiki/topics/research-log.md",
    ]


def test_a_run_over_a_cut_holds_its_wiki_to_its_research_log_on_the_devbox_first(
    tmp_path: Path, calls: Path, cut: Path, eval_set: Path
):
    result = run_evals(tmp_path, calls, *over(cut, eval_set))

    assert result.returncode == 0, result.stderr
    # The cut's own path on the devbox, where its log is, not the VM's copy.
    assert on_the_devbox(tmp_path) == [["check-cut-wiki", "--cut", str(cut)]]


def test_a_cuts_wiki_not_held_to_its_log_stops_the_run_before_the_vm_is_touched(
    tmp_path: Path, calls: Path, cut: Path, eval_set: Path, dreamed: Path
):
    refused = "pa-eval: the cut's wiki is refused\n"
    wiki = ["--configuration", "files-plus-wiki", "--wiki", str(dreamed)]

    result = run_evals(tmp_path, calls, *over(cut, eval_set), *wiki, env={"PA_EVAL_SAYS": refused})

    assert result.returncode != 0
    assert on_the_devbox(tmp_path) == [
        ["check-cut-wiki", "--cut", str(cut), "--wiki", str(dreamed)]
    ]
    assert refused in result.stderr
    assert "nothing was pushed" in result.stderr
    assert recorded(calls) == []


PA_EVAL = Path(sys.executable).parent / "pa-eval"
"""This checkout's own `pa-eval`, in place of the stand-in."""


def test_a_cut_whose_research_log_is_missing_on_the_devbox_stops_the_run_before_the_vm_is_touched(
    tmp_path: Path, calls: Path, cut: Path, eval_set: Path
):
    # The manifest names a log, the cut doesn't hold it, and its wiki cites a lookup.
    manifest = {
        "as_of": "2026-10-26T12:00:00Z",
        "episodes": 1,
        "wiki": {"commit": "0" * 40, "librarian_version": None, "cursor": None},
        "status": False,
        "research_log": True,
    }
    (cut / "cut.json").write_text(json.dumps(manifest) + "\n")
    (cut / "wiki" / "topics").mkdir(parents=True)
    (cut / "wiki" / "topics" / "venue.md").write_text(
        "# Venue\n\n## External facts\n- The inn holds a block for 14 days · retrieved "
        "2026-10-25 [web:W1]\n"
    )

    result = run_evals(tmp_path, calls, *over(cut, eval_set), env={"PA_EVAL_BIN": str(PA_EVAL)})

    assert result.returncode != 0
    assert "names a research log it doesn't hold here, so 1 line of it" in result.stderr
    assert "nothing was pushed" in result.stderr
    assert recorded(calls) == []


def test_a_run_over_a_corpus_holds_nothing_to_a_research_log(
    tmp_path: Path, calls: Path, replay: Path
):
    options = ["--configuration", "files-plus-wiki", "--wiki", str(replay), "--corpus", "scale"]

    assert run_evals(tmp_path, calls, *options).returncode == 0

    assert on_the_devbox(tmp_path) == []


def test_a_cut_already_in_the_vm_is_reused_and_not_pushed_again(
    tmp_path: Path, calls: Path, cut: Path, eval_set: Path
):
    assert run_evals(tmp_path, calls, *over(cut, eval_set)).returncode == 0
    first = len(recorded(calls))

    result = run_evals(tmp_path, calls, *over(cut, eval_set))

    assert result.returncode == 0, result.stderr
    check, push_set, ask, _ = recorded(calls)[first:]
    assert check["argv"][-1] == f"test -d {VM_CUTS}/{CUT_NAME}"
    assert bytes.fromhex(push_set["stdin"]) == eval_set.read_bytes()
    assert f"--cut {VM_CUTS}/{CUT_NAME}" in ask["argv"][-1]
    assert "already in the VM" in result.stderr


def test_a_cut_run_without_its_eval_set_stops_before_the_vm_is_touched(
    tmp_path: Path, calls: Path, cut: Path
):
    result = run_evals(tmp_path, calls, "--agent", "claude", "--judge", "model", "--cut", str(cut))

    assert result.returncode != 0
    assert "--cut needs --eval-set" in result.stderr
    assert recorded(calls) == []


def test_a_directory_that_isnt_a_cut_stops_before_the_vm_is_touched(
    tmp_path: Path, calls: Path, eval_set: Path
):
    empty = tmp_path / "empty"
    empty.mkdir()

    result = run_evals(tmp_path, calls, *over(empty, eval_set))

    assert result.returncode != 0
    assert f"{empty} isn't a cut" in result.stderr
    assert recorded(calls) == []


@pytest.fixture
def dreamed(tmp_path: Path) -> Path:
    """A dreamed copy of the cut's wiki under the data root's replays, as
    `librarian.sh dream DIR --cut CUT` leaves one: its tree, its git directory, and the run log
    its dreaming run started (their contents made up)."""
    copy = data_root(tmp_path) / "replays" / "cut-dreamed"
    (copy / "wiki" / "people").mkdir(parents=True)
    (copy / "wiki" / "index.md").write_text("# Index\n")
    (copy / "wiki" / "people" / "someone.md").write_text("# Someone\n")
    # What dreaming leaves at a wiki's root: what it asked the owner, and what it retired.
    (copy / "wiki" / "proposals.md").write_text("# Proposals\n")
    (copy / "wiki" / "retired.md").write_text("# Retired\n")
    (copy / "wiki.git").mkdir()
    (copy / "wiki.git" / "HEAD").write_text("ref: refs/heads/main\n")
    (copy / "run-log.jsonl").write_text('{"run": "dreaming"}\n')
    return copy


def test_a_run_over_a_cut_with_a_dreamed_copy_of_its_wiki_pushes_the_copy_and_asks_with_it(
    tmp_path: Path, calls: Path, cut: Path, eval_set: Path, dreamed: Path
):
    wiki = ["--configuration", "files-plus-wiki", "--wiki", str(dreamed)]

    result = run_evals(tmp_path, calls, *over(cut, eval_set), *wiki, runs_dir=DEFAULT)

    assert result.returncode == 0, result.stderr
    push_wiki, _check, _push_cut, _push_set, ask, pull = recorded(calls)
    # The copy's tree and run log, never its git directory.
    assert pushed(push_wiki) == [
        "run-log.jsonl",
        "wiki/index.md",
        "wiki/people/someone.md",
        "wiki/proposals.md",
        "wiki/retired.md",
    ]
    assert f" -C {VM_EVAL_WIKI} -xf -" in push_wiki["argv"][-1]
    assert pa_eval_args(ask) == [
        "--agent",
        "claude",
        "--judge",
        "model",
        "--configuration",
        "files-plus-wiki",
        "--wiki",
        VM_EVAL_WIKI,
        "--cut",
        f"{VM_CUTS}/{CUT_NAME}",
        "--eval-set",
        VM_EVAL_SET,
        "--runs-dir",
        VM_RUNS,
    ]
    assert pull["argv"][-1] == f"{data_root(tmp_path) / 'evals' / 'runs'}/"


INSIDE = DEPLOY.parents[1] / "evals" / "runs" / "private-test-never-written"


@pytest.mark.parametrize("which", ["cut", "eval set", "runs directory", "wiki"])
def test_real_data_paths_inside_the_repository_stop_before_the_vm_is_touched(
    tmp_path: Path, calls: Path, cut: Path, eval_set: Path, dreamed: Path, which: str
):
    if which == "cut":
        INSIDE.mkdir(parents=True)
        (INSIDE / "cut.json").write_text("{}\n")
    if which == "wiki":
        # A dreamed copy of a cut's wiki is the owner's data, wherever it was put.
        shutil.copytree(dreamed, INSIDE)
    try:
        result = run_evals(
            tmp_path,
            calls,
            *over(INSIDE if which == "cut" else cut, INSIDE if which == "eval set" else eval_set),
            *("--wiki", str(INSIDE if which == "wiki" else dreamed)),
            runs_dir=INSIDE if which == "runs directory" else None,
        )
    finally:
        shutil.rmtree(INSIDE, ignore_errors=True)

    assert result.returncode != 0
    assert "is inside the repository" in result.stderr
    assert recorded(calls) == []


# Runs over a released reproduction (#168): it is pushed into the VM each run, and asked there.

VM_REPRODUCTION = "/srv/pa/eval/reproduction"
OVER_A_REPRODUCTION = ["--agent", "claude", "--judge", "model", "--reproduction"]


@pytest.fixture
def reproduction(tmp_path: Path) -> Path:
    """A released reproduction, as a diagnosis's release lays one out (its contents made up)."""
    path = tmp_path / "released" / "20261120T101500Z-made-up" / "reproductions" / "f1"
    for name in (
        "reproduction.json",
        "eval_set.json",
        "expectation.md",
        "payloads/gmail/rehearsal.eml",
        "wiki/index.md",
        "wiki/topics/choir.md",
    ):
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text("{}\n")
    return path


@pytest.fixture
def dreamed_reproduction(tmp_path: Path) -> Path:
    """A dreamed copy of the reproduction's starting wiki, as
    `librarian.sh dream DIR --reproduction REPRODUCTION` leaves one under the replays."""
    copy = data_root(tmp_path) / "replays" / "f1-dreamed"
    (copy / "wiki" / "topics").mkdir(parents=True)
    (copy / "wiki" / "index.md").write_text("# Index\n")
    (copy / "wiki" / "topics" / "choir.md").write_text("# Choir\n")
    (copy / "wiki.git").mkdir()
    (copy / "wiki.git" / "HEAD").write_text("ref: refs/heads/main\n")
    (copy / "run-log.jsonl").write_text('{"run": "dreaming"}\n')
    # The reproduction's record, which says whose copy it is.
    (copy / "reproduction.json").write_text("{}\n")
    return copy


def test_a_run_over_a_reproduction_pushes_it_and_asks_with_the_vms_copy(
    tmp_path: Path, calls: Path, reproduction: Path
):
    checkout_runs = DEPLOY.parents[1] / "evals" / "runs"
    there_already = checkout_runs.exists()
    try:
        result = run_evals(
            tmp_path, calls, *OVER_A_REPRODUCTION, str(reproduction), runs_dir=DEFAULT
        )
    finally:
        # The script makes the checkout's evals/runs/, which git ignores, for the run to land in.
        if not there_already and checkout_runs.is_dir() and not any(checkout_runs.iterdir()):
            checkout_runs.rmdir()

    assert result.returncode == 0, result.stderr
    push, ask, pull = recorded(calls)
    # The whole reproduction, as the assistant's, in place of the last run's.
    assert pushed(push) == [
        "./eval_set.json",
        "./expectation.md",
        "./payloads/gmail/rehearsal.eml",
        "./reproduction.json",
        "./wiki/index.md",
        "./wiki/topics/choir.md",
    ]
    assert push["argv"][:6] == ["exec", "pa-home", "--", "runuser", "-l", "assistant"]
    assert push["argv"][-1].startswith(f"rm -rf {VM_REPRODUCTION} && mkdir -p {VM_REPRODUCTION} &&")
    assert push["argv"][-1].endswith(f" -C {VM_REPRODUCTION} -xf -")
    assert pa_eval_args(ask) == [
        "--agent",
        "claude",
        "--judge",
        "model",
        "--reproduction",
        VM_REPRODUCTION,
        "--runs-dir",
        VM_RUNS,
    ]
    # A reproduction is fictional, so its run comes back to the checkout, as a corpus run's does.
    assert pull["argv"][-1] == f"{checkout_runs}/"


def test_the_reproduction_option_can_be_given_with_an_equals_sign(
    tmp_path: Path, calls: Path, reproduction: Path
):
    options = ["--agent", "claude", "--judge", "model", f"--reproduction={reproduction}"]

    result = run_evals(tmp_path, calls, *options)

    assert result.returncode == 0, result.stderr
    push, ask, pull = recorded(calls)
    assert "./reproduction.json" in pushed(push)
    assert pa_eval_args(ask)[-4:] == ["--reproduction", VM_REPRODUCTION, "--runs-dir", VM_RUNS]
    assert pull["argv"][-1] == f"{tmp_path / 'runs'}/"


def test_a_run_over_a_reproduction_with_a_dreamed_copy_of_its_wiki_pushes_both(
    tmp_path: Path, calls: Path, reproduction: Path, dreamed_reproduction: Path
):
    wiki = ["--configuration", "files-plus-wiki", "--wiki", str(dreamed_reproduction)]

    result = run_evals(tmp_path, calls, *OVER_A_REPRODUCTION, str(reproduction), *wiki)

    assert result.returncode == 0, result.stderr
    push_wiki, push, ask, _ = recorded(calls)
    # The copy's tree and run log, as an eval wiki is pushed, with the record the run checks
    # it by: never its git directory.
    assert pushed(push_wiki) == [
        "reproduction.json",
        "run-log.jsonl",
        "wiki/index.md",
        "wiki/topics/choir.md",
    ]
    assert f" -C {VM_EVAL_WIKI} -xf -" in push_wiki["argv"][-1]
    assert f" -C {VM_REPRODUCTION} -xf -" in push["argv"][-1]
    assert pa_eval_args(ask) == [
        "--agent",
        "claude",
        "--judge",
        "model",
        "--configuration",
        "files-plus-wiki",
        "--wiki",
        VM_EVAL_WIKI,
        "--reproduction",
        VM_REPRODUCTION,
        "--runs-dir",
        VM_RUNS,
    ]


def in_vm(calls: Path) -> list[str]:
    """Each command a call ran in the VM, in order."""
    return [call["argv"][-1] for call in recorded(calls) if call["argv"][0] == "exec"]


def test_the_vms_unpack_of_what_a_run_pushes_says_nothing_of_newer_files_and_fails_on_a_bad_archive(
    tmp_path: Path, calls: Path, reproduction: Path, dreamed_reproduction: Path, vm_side
):
    wiki = ["--configuration", "files-plus-wiki", "--wiki", str(dreamed_reproduction)]

    result = run_evals(tmp_path, calls, *OVER_A_REPRODUCTION, str(reproduction), *wiki)

    assert result.returncode == 0, result.stderr
    push_wiki, push = vm_side.unpacking(in_vm(calls))
    assert VM_EVAL_WIKI in push_wiki
    assert VM_REPRODUCTION in push
    for command in (push_wiki, push):
        assert vm_side.says_nothing_of_newer_files(command)
        assert vm_side.fails_on_a_bad_archive(command)


@pytest.mark.parametrize("pushes", ["an eval wiki", "a reproduction"])
def test_a_push_that_fails_to_unpack_fails_the_run_with_tars_message_shown(
    tmp_path: Path, calls: Path, reproduction: Path, dreamed_reproduction: Path, pushes: str
):
    said = "tar: Unexpected EOF in archive\n"
    wiki = ["--configuration", "files-plus-wiki", "--wiki", str(dreamed_reproduction)]
    options = [*OVER_A_REPRODUCTION, str(reproduction), *(wiki if pushes == "an eval wiki" else [])]

    result = run_evals(tmp_path, calls, *options, env={"UNPACK_SAYS": said})

    assert result.returncode != 0
    assert said in result.stderr
    # Nothing is asked of a wiki or a reproduction that isn't whole.
    [push] = in_vm(calls)
    assert (VM_EVAL_WIKI if pushes == "an eval wiki" else VM_REPRODUCTION) in push


@pytest.mark.parametrize("option", ["--cut", "--eval-set", "--corpus"])
@pytest.mark.parametrize("joined", [False, True], ids=["apart", "with an equals sign"])
def test_a_reproduction_is_run_alone(
    tmp_path: Path,
    calls: Path,
    reproduction: Path,
    cut: Path,
    eval_set: Path,
    option: str,
    joined: bool,
):
    another = {"--cut": cut, "--eval-set": eval_set, "--corpus": "scale"}[option]
    given = [f"{option}={another}"] if joined else [option, str(another)]

    result = run_evals(tmp_path, calls, *OVER_A_REPRODUCTION, str(reproduction), *given)

    assert result.returncode != 0
    assert f"--reproduction goes without {option}" in result.stderr
    assert recorded(calls) == []


def test_a_wiki_without_the_reproductions_record_stops_before_the_vm_is_touched(
    tmp_path: Path, calls: Path, reproduction: Path, dreamed_reproduction: Path
):
    (dreamed_reproduction / "reproduction.json").unlink()
    wiki = ["--configuration", "files-plus-wiki", "--wiki", str(dreamed_reproduction)]

    result = run_evals(tmp_path, calls, *OVER_A_REPRODUCTION, str(reproduction), *wiki)

    assert result.returncode != 0
    assert "isn't a dreamed copy of a reproduction's starting wiki" in result.stderr
    assert recorded(calls) == []


def test_a_directory_that_isnt_a_released_reproduction_stops_before_the_vm_is_touched(
    tmp_path: Path, calls: Path, reproduction: Path
):
    result = run_evals(tmp_path, calls, *OVER_A_REPRODUCTION, str(reproduction / "payloads"))

    assert result.returncode != 0
    assert f"{reproduction / 'payloads'} isn't a released reproduction" in result.stderr
    assert recorded(calls) == []
