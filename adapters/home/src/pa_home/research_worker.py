"""The home adapter's research worker: one `claude -p` session a question, whose only tool is
web search, and what its stream shows it did (spec #184, `pa_core.librarian.worker`).

A session is told the question and the day on standard input, as two lines, and nothing else:
no name of the owner's, no page, no episode, no appended system prompt, and no settings. It runs
in an empty directory of its own, removed after it, with no variable of the PA's in its
environment, and keeps no transcript (`--no-session-persistence`). It gives its answer through
the answer's schema (`--json-schema`, `pa_core.librarian.lookups.ANSWER_SCHEMA`), which the
spike found to hold under the worker's managed settings where a fenced block didn't (#216).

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

Where the session runs is its command's to say (`ResearchConfig.command`): the CLI on the host,
or a command that reaches the worker's VM, which holds the fence (#226).
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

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


def worker_prompt(question: str, day: date) -> str:
    """Everything a worker's session is told: the day, and the question as it is sent."""
    return f"Today's date: {day.isoformat()}\nQuestion: {question}\n"


@dataclass(frozen=True)
class ClaudeResearchWorker:
    """Asks each question in a fresh `claude -p` session run by `command`, as `config` says to
    run one."""

    config: ResearchConfig
    command: Sequence[str]

    def ask(self, question: str, day: date) -> WorkerReply | WorkerFailure:
        config = self.config
        args = ["--model", config.model]
        if config.effort:
            args += ["--effort", config.effort]
        args += [
            "--max-turns",
            str(config.max_turns),
            "--no-session-persistence",
            "--json-schema",
            json.dumps(ANSWER_SCHEMA),
        ]
        with tempfile.TemporaryDirectory(prefix="pa-research-") as empty:
            try:
                session = run_print_stream(
                    self.command,
                    args,
                    prompt=worker_prompt(question, day),
                    cwd=empty,
                    timeout_seconds=config.timeout_seconds,
                    env=_environment(os.environ),
                )
            except ClaudeCliTimeoutError:
                return WorkerFailure(
                    f"the worker's session ran out of time ({config.timeout_seconds:g} seconds)"
                )
            except ClaudeCliError:
                # Its message may quote what the session said: none of it is kept.
                return WorkerFailure("the worker's session could not run or failed")
        return reply(session)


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
