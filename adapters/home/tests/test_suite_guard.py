"""The suite's guard: no test starts the real `claude` or the real `incus` by mistake (the
conftest at the repository root says how).

While #220 was being built, a test started the real `claude` on the devbox twice, because a
command defaulted to it. These tests do what that test did, and worse, and show the guard's
stand-ins took the call. Everything here is fictional.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from pa_core.librarian.worker import WorkerFailure
from pa_home.config import ResearchConfig
from pa_home.research_worker import ClaudeResearchWorker

ROOT_CONFTEST = Path(__file__).parents[3] / "conftest.py"


def test_a_worker_session_run_as_bare_claude_reaches_the_guard_not_the_real_one(
    tmp_path: Path, real_binaries_guard
):
    worker = ClaudeResearchWorker(ResearchConfig(), command=("claude",), project=tmp_path)

    reply = worker.ask("When does the Franklin public library open on Saturdays", date(2026, 3, 2))

    assert isinstance(reply, WorkerFailure)
    assert real_binaries_guard.started() == ["claude"]


def test_a_script_run_on_the_systems_path_reaches_the_guards_incus(real_binaries_guard):
    run = subprocess.run(
        ["/bin/sh", "-c", "incus list"],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert run.returncode != 0
    assert "the real incus" in run.stderr
    assert real_binaries_guard.started() == ["incus"]


def test_a_stand_in_ahead_on_the_path_still_runs(tmp_path: Path, real_binaries_guard):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stand_in = bin_dir / "incus"
    stand_in.write_text("#!/bin/sh\necho stand-in\n")
    stand_in.chmod(0o755)

    run = subprocess.run(
        ["/bin/sh", "-c", "incus list"],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )

    assert run.stdout == "stand-in\n"
    assert real_binaries_guard.started() == []


def test_a_path_that_reaches_no_real_one_is_left_as_it_is(tmp_path: Path, real_binaries_guard):
    """A test may check the PATH a script hands on: the guard changes it only where a real one
    would be found."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("incus", "claude"):
        (bin_dir / name).write_text("#!/bin/sh\n")
        (bin_dir / name).chmod(0o755)
    path = f"{bin_dir}:/usr/bin:/bin"

    run = subprocess.run(
        ["/bin/sh", "-c", 'printf %s "$PATH"'],
        env={"PATH": path},
        capture_output=True,
        text=True,
        check=True,
    )

    assert run.stdout == path


@pytest.mark.skipif(shutil.which("claude") is None, reason="no claude is installed to guard")
def test_the_real_claude_named_by_its_path_is_refused_before_it_starts(real_binaries_guard):
    real = real_binaries_guard.real["claude"]

    with pytest.raises(RuntimeError, match="the real claude"):
        subprocess.run([real, "--version"], capture_output=True, check=False)


def test_a_test_that_starts_claude_unawares_fails(pytester: pytest.Pytester):
    pytester.makeconftest(ROOT_CONFTEST.read_text())
    pytester.makepyfile(
        test_unaware="""
        import subprocess

        def test_asks_claude():
            subprocess.run(["claude", "-p"], input="", text=True, check=False)
        """
    )

    result = pytester.runpytest_subprocess("-p", "no:cacheprovider")

    result.assert_outcomes(passed=1, errors=1)
    result.stdout.fnmatch_lines(["*started claude, which the suite never starts*"])


def test_the_guard_steps_aside_for_the_smoke_tests_alone(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
):
    """A smoke test runs only when its own variable asks for it, and then means to reach what
    is installed: it is the one kind of test the guard leaves the PATH alone for."""
    monkeypatch.setenv("OUTER_PATH", os.environ["PATH"])
    pytester.makeconftest(ROOT_CONFTEST.read_text())
    pytester.makepyfile(
        test_smoke="""
        import os

        def test_smoke_sees_the_path_as_it_is():
            assert os.environ["PATH"] == os.environ["OUTER_PATH"]

        def test_any_other_sees_the_guard_first():
            first, rest = os.environ["PATH"].split(os.pathsep, 1)
            assert "real-binaries-guard" in first and rest == os.environ["OUTER_PATH"]
        """
    )

    result = pytester.runpytest_subprocess("-p", "no:cacheprovider")

    result.assert_outcomes(passed=2)
