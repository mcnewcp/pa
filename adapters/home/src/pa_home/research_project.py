"""The research worker's project, and rendering it (spec #184).

`research-worker/` at the repository root is the Claude Code project a research worker's
sessions run in: its instructions (CLAUDE.md), and nothing else. It is shared by both instances
and holds no instance value: no owner, no path, no setting. A session is told the question and
the day on standard input (`pa_home.research_worker.worker_prompt`), and the worker's VM holds
its managed settings, which leave it web search alone (deploy/home/research/). So rendering it
copies it, the same for either instance; the research step renders it into a temporary
directory, which the worker's VM is shared read-only as its sessions' working directory.
"""

from __future__ import annotations

from pathlib import Path

from pa_home.project import REPOSITORY, render_project

RESEARCH_PROJECT = REPOSITORY / "research-worker"
"""`research-worker/` at the repository root: the shared research worker's project."""


def render_research_project(target: Path) -> None:
    """Writes a copy of the research worker's project to `target`, which must not exist yet, or
    be empty. Nothing of the instance goes into it, and all may read it: the worker's user in
    its VM, which sees it through a share, isn't the devbox's."""
    render_project(
        RESEARCH_PROJECT, target, templates=(), values={}, name="the research worker's project"
    )
    for path in (target, *target.rglob("*")):
        path.chmod(0o755 if path.is_dir() else 0o644)
