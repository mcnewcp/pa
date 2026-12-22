"""One command of a VM's sandbox script (librarian-sandbox.sh, research-sandbox.sh), as the
librarian's run and the research step run theirs: `<sandbox> start …`, `kill` or `stop`."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence

from pa_core.errors import PaError


def sandbox_command(
    sandbox: Sequence[str],
    *args: str,
    whose: str,
    error: type[PaError],
    answers: bool = False,
) -> str:
    """Runs `sandbox` with `args`, reading nothing, and returns what it printed when it
    `answers` (otherwise nothing it prints is kept). Its progress goes to stderr, which is the
    owner's terminal. Raises `error`, naming the sandbox as `whose` (`the librarian's`), when
    it can't be run or exits other than 0."""
    command = [*sandbox, *args]
    try:
        completed = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if answers else subprocess.DEVNULL,
            text=True,
            check=False,
        )
    except OSError as failure:
        raise error(f"Could not run {whose} sandbox {command[0]!r}: {failure}") from failure
    if completed.returncode != 0:
        raise error(
            f"{whose[:1].upper()}{whose[1:]} sandbox failed to {args[0]} "
            f"(exit {completed.returncode}): {' '.join(command)}"
        )
    return completed.stdout or ""
