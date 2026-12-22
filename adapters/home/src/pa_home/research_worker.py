"""The home adapter's research worker: one `claude -p` session a question, whose only tool is
web search, and what its stream shows it did (spec #184, `pa_core.librarian.worker`).

A session is told the question and the day on standard input, as two lines, and nothing else:
no name of the owner's, no page, no episode, no appended system prompt, and no settings. It runs
in the research worker's project (`pa_home.research_project`), rendered for the step into a
temporary directory removed after it, whose instructions are all it holds, with no variable of
the PA's in its environment, and keeps no transcript (`--no-session-persistence`). It gives its
answer through the answer's schema (`--json-schema`, `pa_core.librarian.lookups.ANSWER_SCHEMA`),
which the spike found to hold under the worker's managed settings where a fenced block didn't
(#216).

What the session did is read from its stream, in the shapes Claude Code 2.1.304 prints them
(docs/research/search-only-spike.md, appendix F):

- a search is a `WebSearch` tool call in an assistant event; its input holds the query, and
  sometimes the domains to keep to;
- its result is the tool result with the call's id in a user event, and the links it returned
  are the addresses in that event's structured result (`tool_use_result.results[*].content`),
  exactly as given;
- a call the session wasn't granted comes back as a tool result too: one the last result event
  lists in its `permission_denials`, or a `permission_denied` system event names, never reached
  the search provider, and is left out;
- the answer is the result event's `structured_output`; the searches billed are its
  `modelUsage.<model>.webSearchRequests`, summed over models.

Where the session runs is its command's to say (`ResearchConfig.command`): a command that
reaches the worker's VM, which holds the fence. With the worker's sandbox configured
(`ResearchConfig.sandbox`, research-sandbox.sh), a step wraps its sessions in it, as a librarian
run is wrapped in the librarian's (`pa_home.librarian`):

- `<sandbox> start <project>` is given the step's rendered project when the step makes the
  worker ready (`ClaudeResearchWorker.ready`), before its first question's record is written,
  and only once there is a question to send: it makes the project the sessions' working
  directory where they run (in the VM: read-only, and nothing else shared);
- `<sandbox> kill` kills every session process in it, when a session runs out of time: killing
  the command that started a session there doesn't reach it, and it must be dead before the step
  sends the next question;
- `<sandbox> stop` takes it down after the step's last session, whatever happened, even after a
  failed start. It is never called for a step that started nothing.

The session's environment in the VM is the sandbox's to clear: the command on the host runs in
this process's, less the PA's own variables, and the worker's sandbox starts each session in the
VM from an empty one.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from pa_core.errors import PaError
from pa_core.librarian.lookups import ANSWER_SCHEMA
from pa_core.librarian.worker import WorkerFailure, WorkerReply, WorkerSearch
from pa_home.claude_cli import (
    ClaudeCliError,
    ClaudeCliTimeoutError,
    StreamedPrint,
    result_number,
    run_print_stream,
    without_capture,
)
from pa_home.config import ResearchConfig
from pa_home.research_project import render_research_project


class ResearchSandboxError(PaError):
    """The sandbox the research worker's sessions run in could not be set up, rid of a session,
    or taken down."""


def worker_prompt(question: str, day: date) -> str:
    """Everything a worker's session is told: the day, and the question as it is sent."""
    return f"Today's date: {day.isoformat()}\nQuestion: {question}\n"


@contextmanager
def research_worker(config: ResearchConfig) -> Iterator[ClaudeResearchWorker]:
    """The research worker for one step, run as `config` says: the worker's project rendered
    into a temporary directory, and, with a sandbox, the sandbox started when the step makes
    the worker ready, before its first question, and stopped after its last, whatever
    happened. Both are gone when it exits.

    When the step fails and the sandbox then fails to stop too, the step's error is the one
    raised, with the stop's failure added to it as a note."""
    with tempfile.TemporaryDirectory(prefix="pa-research-") as directory:
        project = Path(directory) / "project"
        render_research_project(project)
        sandbox = WorkerSandbox(config.sandbox, project)
        try:
            yield ClaudeResearchWorker(
                config, command=config.command or (), project=project, sandbox=sandbox
            )
        except BaseException as error:
            try:
                sandbox.stop()
            except ResearchSandboxError as stopping:
                error.add_note(str(stopping))
            raise
        sandbox.stop()


@dataclass
class WorkerSandbox:
    """The worker's sandbox for one step (the module docstring says what each command does):
    started once, when the step makes the worker ready; never stopped or killed unless a start
    was tried."""

    command: Sequence[str] | None
    """The sandbox's command, or None for no sandbox, when each of these does nothing."""
    project: Path
    _started: bool = field(default=False, init=False)

    def start(self) -> None:
        if self.command is None or self._started:
            return
        # A failed start may leave it half up: stop takes it down.
        self._started = True
        _sandbox_command(self.command, "start", str(self.project))

    def kill(self) -> None:
        if self.command is not None and self._started:
            _sandbox_command(self.command, "kill")

    def stop(self) -> None:
        if self.command is not None and self._started:
            self._started = False
            _sandbox_command(self.command, "stop")


def _sandbox_command(sandbox: Sequence[str], *args: str) -> None:
    command = [*sandbox, *args]
    try:
        # Its progress goes to stderr, which is the owner's terminal; it reads nothing, and
        # nothing it prints is kept.
        completed = subprocess.run(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=False
        )
    except OSError as error:
        raise ResearchSandboxError(
            f"Could not run the research worker's sandbox {command[0]!r}: {error}"
        ) from error
    if completed.returncode != 0:
        raise ResearchSandboxError(
            f"The research worker's sandbox failed to {args[0]} (exit {completed.returncode}): "
            f"{' '.join(command)}"
        )


@dataclass(frozen=True)
class ClaudeResearchWorker:
    """Asks each question in a fresh `claude -p` session run by `command` in `project`, as
    `config` says to run one, in `sandbox` when there is one."""

    config: ResearchConfig
    command: Sequence[str]
    project: Path
    """The rendered worker's project: the session's working directory on the host. In the
    sandbox, the sandbox gives the session its own (`WorkerSandbox`)."""
    sandbox: WorkerSandbox | None = None

    def ready(self) -> None:
        """Starts the sandbox, when there is one: a sandbox that fails to start raises
        ResearchSandboxError before the step logs a question as sent."""
        if self.sandbox is not None:
            self.sandbox.start()

    def ask(self, question: str, day: date) -> WorkerReply | WorkerFailure:
        config = self.config
        try:
            session = run_print_stream(
                self.command,
                session_flags(config),
                prompt=worker_prompt(question, day),
                cwd=self.project,
                timeout_seconds=config.timeout_seconds,
                env=_environment(os.environ),
            )
        except ClaudeCliTimeoutError:
            # Killing the command on the host doesn't reach a session in the VM.
            if self.sandbox is not None:
                self.sandbox.kill()
            return WorkerFailure(
                f"the worker's session ran out of time ({config.timeout_seconds:g} seconds)"
            )
        except ClaudeCliError:
            # Its message may quote what the session said: none of it is kept.
            return WorkerFailure("the worker's session could not run or failed")
        return reply(session)


def session_flags(config: ResearchConfig) -> list[str]:
    """The flags each of a step's sessions runs with, as `config` says: its model, its effort
    when one is configured, its turns, no transcript, and the answer's schema. The worker's
    check (check-research.sh) runs a session with these too."""
    flags = ["--model", config.model]
    if config.effort:
        flags += ["--effort", config.effort]
    return [
        *flags,
        "--max-turns",
        str(config.max_turns),
        "--no-session-persistence",
        "--json-schema",
        json.dumps(ANSWER_SCHEMA),
    ]


def _environment(environ: Mapping[str, str]) -> dict[str, str]:
    """The session's environment: this process's, without exchange capture and without any
    of the PA's own variables, which name the data root and the owner."""
    return {name: value for name, value in without_capture(environ).items() if name[:3] != "PA_"}


def reply(session: StreamedPrint) -> WorkerReply:
    """What a worker's session that ran to its end gave back, from its stream."""
    result = session.result
    denied = {
        str(denial.get("tool_use_id"))
        for denial in _list(result.get("permission_denials"))
        if isinstance(denial, Mapping)
    }
    calls: list[tuple[str, Mapping[str, Any]]] = []
    returned: dict[str, tuple[bool, tuple[str, ...]]] = {}
    for event in session.events:
        if event.get("type") == "system" and event.get("subtype") == "permission_denied":
            denied.add(str(event.get("tool_use_id")))
        for block in _content(event):
            if block.get("type") == "tool_use" and block.get("name") == "WebSearch":
                given = block.get("input")
                calls.append((str(block.get("id")), given if isinstance(given, Mapping) else {}))
            elif block.get("type") == "tool_result":
                ran = block.get("is_error") is not True
                returned[str(block.get("tool_use_id"))] = (ran, _links(event))
    searches = []
    for call, given in calls:
        if call in denied:
            continue
        ran, links = returned.get(call, (False, ()))
        domains = given.get("allowed_domains")
        searches.append(
            WorkerSearch(
                query=str(given.get("query", "")),
                allowed_domains=tuple(map(str, _list(domains))),
                links=links if ran else (),
                ran=ran,
            )
        )
    usage = result.get("modelUsage")
    models = (
        [entry for entry in usage.values() if isinstance(entry, Mapping)]
        if isinstance(usage, Mapping)
        else []
    )
    billed = [result_number(entry, "webSearchRequests", int) for entry in models]
    bases = {entry.get("costBasis") for entry in models}
    basis = bases.pop() if len(bases) == 1 else None
    return WorkerReply(
        reported=result.get("structured_output"),
        searches=tuple(searches),
        web_search_requests=None
        if not billed or None in billed
        else sum(count for count in billed if count is not None),
        cost_usd=result_number(result, "total_cost_usd", float),
        cost_basis=basis if isinstance(basis, str) else None,
    )


def _links(event: Mapping[str, Any]) -> tuple[str, ...]:
    """The addresses a search's structured result in `event` returned, exactly as given."""
    structured = event.get("tool_use_result")
    if not isinstance(structured, Mapping):
        return ()
    return tuple(
        str(link["url"])
        for part in _list(structured.get("results"))
        if isinstance(part, Mapping)
        for link in _list(part.get("content"))
        if isinstance(link, Mapping) and isinstance(link.get("url"), str)
    )


def _list(value: object) -> Sequence[Any]:
    return value if isinstance(value, list) else []


def _content(event: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The content blocks of an assistant or user message event (none for any other event)."""
    message = event.get("message")
    content = message.get("content") if isinstance(message, Mapping) else None
    return [block for block in _list(content) if isinstance(block, Mapping)]
