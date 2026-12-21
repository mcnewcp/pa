"""Stand-ins shared by every test root: the guard that keeps every test from the real `claude`
and the real `incus`, and the librarian's sessions' stand-in `claude`.

They live here, above the four test roots (`pyproject.toml`'s `testpaths`), because the tests
of the home adapter, the eval harness, and the deploy scripts all start sessions and VM
commands, and test modules can't import each other (`--import-mode=importlib`).

**The guard** (`real_binaries_guard`, autouse) holds for every test but a smoke test (named
`test_smoke_…`, run only when its own variable asks). A command that defaults to `claude`, or
a script that calls `incus`, would otherwise start the real one on the devbox: a paid session,
or a change to a VM. So for each test:

- a stand-in `claude` and `incus` that refuse, loudly, stand first on the PATH;
- a child started with a PATH of its own (`env={"PATH": "/usr/bin:/bin"}`) has the stand-ins
  put in it just ahead of the first directory that holds a real one, so a test's own stand-ins
  ahead of that still run;
- the real ones named by their paths are refused before they start;
- a test that reached a refusing stand-in fails, even when the code under it took the refusal
  as a failed session, unless it says it meant to (`real_binaries_guard.started()`).

The rest of this docstring is the librarian's sessions' stand-in `claude`.

The stand-in plays one session. It appends what it was given to `sessions.jsonl` beside it,
follows the script for its phase in `script.json` beside it, and prints what
`claude -p --output-format json` prints. `adapters/home/tests/test_librarian_run.py` describes
the record and the actions a librarian run's session uses. It also records the check-offs
listed under the prompt's `## Check-offs` heading, as `check_offs`. For dreaming it also:

- records the candidates listed under the prompt's `## Candidates` heading, as `candidates`,
  and the open proposals listed under its `## Open proposals` heading, as `proposals`;
- takes `{"outcomes": [<outcome>, ...]}`: end the session with those outcomes in its final
  message, as a fenced `json` block after a line of prose;
- takes `{"final": <text>}`: end the session with exactly that final message.

Without either its final message is `Done.`. The script's key is the phase (`dreaming`), or
`<phase>_resume` for a resumed session (`dreaming_resume`), which every resume follows.

It plays a research worker's session too, which it knows by `--json-schema` among its
arguments: no wiki, no settings, no phase, and the question and the day on stdin as
`Today's date: <day>` and `Question: <question>` lines. It records `phase` `research`, its
`argv`, `prompt`, `cwd`, what its working directory holds (`cwd_entries`), the names of the
`PA_` variables in its environment (`pa_environment`), and the `question` and `day` it read.
Its script is `script.json`'s `research`, a reply for each question by the question's text:

- `searches`: each search the session makes, in order, as `{"query": ..., "links": [{"title":
  ..., "url": ...}]}`, with `allowed_domains` to give the search a domain filter, `denied`
  for a search it wasn't granted, or `error` for one that failed;
- `answer`: what it gives through `StructuredOutput`, or null for nothing;
- `billed`, `cost`: the searches billed (default: those that ran) and its cost;
- `sleep` (seconds before it answers) and `fail` (a message to fail with, exit 1);
- `crash`: kill the process that started the session, as a power cut would, before answering.

A question's reply may be a list: one reply a session asking it, in order, and the last for
every session after.

A question with no reply gets one search returning one link, and `found` false. It prints
what `claude -p --output-format stream-json --verbose` prints, in the shapes Claude Code 2.1.304
does (docs/research/search-only-spike.md, appendix F).
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import textwrap
from collections.abc import Iterator, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest

pytest_plugins = ("pytester",)

GUARDED = ("claude", "incus")
"""What no test starts for real: the CLI that runs a paid session, and the one that runs VMs."""


def _real(name: str) -> str | None:
    """Where the real `name` is, as this process's PATH found it before any test ran."""
    found = shutil.which(name)
    return os.path.realpath(found) if found else None


_REAL = {name: real for name in GUARDED if (real := _real(name)) is not None}


@dataclass
class RealBinariesGuard:
    """The guard's state: its stand-ins' directory and log, and the test it holds for."""

    bin: Path
    log: Path
    real: dict[str, str] = field(default_factory=lambda: dict(_REAL))
    """The real ones, by name, as found before any test ran."""
    active: bool = False
    _seen: int = 0

    def started(self) -> list[str]:
        """The names of the guard's stand-ins this test started, in order, since it began or
        last asked: a test that means to start one says so by asking."""
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        started, self._seen = lines[self._seen :], len(lines)
        return started

    def guarded_path(self, path: str) -> str:
        """`path` with the stand-ins' directory just ahead of the first of its directories
        where a guarded name would be found as the real one; as it is when no guarded name
        would be, because a stand-in of the test's own comes first, or none is on it."""
        parts = path.split(os.pathsep)
        reached = []
        for name in self.real:
            for index, directory in enumerate(parts):
                if directory == str(self.bin):
                    break
                candidate = Path(directory or ".") / name
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    if os.path.realpath(candidate) == self.real[name]:
                        reached.append(index)
                    break
        if not reached:
            return path
        first = min(reached)
        return os.pathsep.join([*parts[:first], str(self.bin), *parts[first:]])


_GUARD: RealBinariesGuard | None = None
"""The guard of the session, once it is made; it holds while a test runs."""


def _audit(event: str, args: tuple[object, ...]) -> None:
    """Holds every child a test starts to the guard (`subprocess.Popen` is audited before the
    child is looked for or given its environment)."""
    guard = _GUARD
    if event != "subprocess.Popen" or guard is None or not guard.active:
        return
    executable, _argv, _cwd, env = args
    if isinstance(env, MutableMapping):
        path = env.get("PATH", env.get(b"PATH"))
        if isinstance(path, str):
            env["PATH"] = guard.guarded_path(path)
        elif isinstance(path, bytes):
            env[b"PATH"] = os.fsencode(guard.guarded_path(os.fsdecode(path)))
    if isinstance(executable, (str, bytes, os.PathLike)):
        named = os.fsdecode(executable)
        for name, real in guard.real.items():
            if os.sep in named and os.path.realpath(named) == real:
                raise RuntimeError(
                    f"a test started the real {name} ({named}), which the suite never starts: "
                    "give it a stand-in"
                )


sys.addaudithook(_audit)

_REFUSING = """\
#!/bin/sh
name=${0##*/}
printf '%s\\n' "$name" >> '@LOG@'
echo "the suite's guard: a test started $name, and would have started the real $name;" \\
    "give it a stand-in" >&2
exit 97
"""


@pytest.fixture(scope="session")
def _real_binaries_guard(tmp_path_factory: pytest.TempPathFactory) -> RealBinariesGuard:
    global _GUARD
    directory = tmp_path_factory.mktemp("real-binaries-guard")
    guard = RealBinariesGuard(bin=directory / "bin", log=directory / "started.log")
    guard.bin.mkdir()
    for name in GUARDED:
        stand_in = guard.bin / name
        stand_in.write_text(_REFUSING.replace("@LOG@", str(guard.log)))
        stand_in.chmod(0o755)
    _GUARD = guard
    return guard


@pytest.fixture(autouse=True)
def real_binaries_guard(
    request: pytest.FixtureRequest,
    _real_binaries_guard: RealBinariesGuard,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[RealBinariesGuard]:
    """Keeps this test from the real `claude` and `incus` (the module docstring says how), and
    fails it when it started either of the guard's stand-ins without saying it meant to."""
    guard = _real_binaries_guard
    if request.node.name.startswith("test_smoke_"):
        yield guard
        return
    guard.started()
    monkeypatch.setenv("PATH", f"{guard.bin}{os.pathsep}{os.environ.get('PATH', os.defpath)}")
    guard.active = True
    try:
        yield guard
    finally:
        guard.active = False
    if started := guard.started():
        pytest.fail(
            f"this test started {', '.join(started)}, which the suite never starts: the "
            "guard's stand-in refused it. Give the test a stand-in, or set the command it runs."
        )


_RESEARCH = """\
    def research(argv, prompt):
        # A research worker's session: no wiki and no phase, the question and the day on stdin,
        # and the answer through `StructuredOutput`, in the stream Claude Code 2.1.304 prints
        # (docs/research/search-only-spike.md, appendix F).
        question = re.search(r"^Question: (.*)$", prompt, re.M)
        day = re.search(r"^Today's date: (.*)$", prompt, re.M)
        question = question[1] if question else None
        with LOG.open("a") as log:
            log.write(json.dumps({
                "phase": "research", "argv": argv, "prompt": prompt, "cwd": os.getcwd(),
                "cwd_entries": sorted(os.listdir(".")),
                "pa_environment": sorted(name for name in os.environ if name.startswith("PA_")),
                "question": question, "day": day[1] if day else None,
            }) + "\\n")
        script = json.loads(SCRIPT.read_text()) if SCRIPT.exists() else {}
        default = {
            "searches": [{"query": question or "",
                          "links": [{"title": "Example", "url": "https://example.org/"}]}],
            "answer": {"found": False, "answer": "", "sources": []},
        }
        reply = script.get("research", {}).get(question, default)
        if isinstance(reply, list):
            # One reply a session, in order, the last for every session after.
            asked = [json.loads(line).get("question") for line in LOG.read_text().splitlines()]
            reply = reply[min(asked.count(question), len(reply)) - 1]
        model = argv[argv.index("--model") + 1] if "--model" in argv else "claude-haiku-5-5"
        def emit(event):
            print(json.dumps(event), flush=True)
        emit({"type": "system", "subtype": "init", "model": model,
              "tools": ["StructuredOutput", "WebSearch"], "mcp_servers": [],
              "permissionMode": "default", "apiKeySource": "none",
              "claude_code_version": "2.1.304"})
        if "sleep" in reply:
            time.sleep(reply["sleep"])
        if reply.get("crash"):
            # The step that started the session dies with it running, as a power cut would.
            os.kill(os.getppid(), signal.SIGKILL)
            sys.exit(0)
        if "fail" in reply:
            emit({"type": "result", "subtype": "error_during_execution", "is_error": True,
                  "result": reply["fail"]})
            sys.exit(1)
        denials, billed = [], 0
        for number, search in enumerate(reply.get("searches", []), start=1):
            call = f"toolu_search_{number}"
            given = {"query": search["query"]}
            if "allowed_domains" in search:
                given["allowed_domains"] = search["allowed_domains"]
            emit({"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": call, "name": "WebSearch", "input": given}]}})
            if search.get("denied"):
                text = ("Claude requested permissions to use WebSearch, but you haven't "
                        "granted it yet.")
                denials.append({"tool_name": "WebSearch", "tool_use_id": call,
                                "tool_input": given})
                emit({"type": "user", "message": {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": call, "is_error": True,
                     "content": text}]}, "tool_use_result": f"Error: {text}"})
            elif search.get("error"):
                emit({"type": "user", "message": {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": call, "is_error": True,
                     "content": "Web search error: unavailable"}]},
                      "tool_use_result": "Error: Web search error: unavailable"})
            else:
                billed += 1
                links = search.get("links", [])
                emit({"type": "user", "message": {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": call, "content":
                     f'Web search results for query: "{search["query"]}"\\n\\n'
                     f"Links: {json.dumps(links)}\\n\\nWhat the pages say, in summary.\\n\\n"
                     "REMINDER: You MUST include the sources above in your response to the "
                     "user using markdown hyperlinks."}]},
                      "tool_use_result": {
                          "query": search["query"],
                          "results": [{"tool_use_id": f"srvtoolu_{number}", "content": links},
                                      "What the pages say, in summary."],
                          "durationSeconds": 3.4, "searchCount": 1}})
        answer = reply.get("answer")
        if answer is not None:
            emit({"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "toolu_answer", "name": "StructuredOutput",
                 "input": answer}]}})
            emit({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_answer",
                 "content": "Structured output provided successfully"}]}})
        billed = reply.get("billed", billed)
        cost = reply.get("cost", 0.0126 if billed else 0.0006)
        result = {"type": "result", "subtype": "success", "is_error": False,
                  "num_turns": len(reply.get("searches", [])) + 2, "duration_ms": 8900,
                  "result": "", "session_id": "session-1", "total_cost_usd": cost,
                  "usage": {"server_tool_use": {"web_search_requests": 0}},
                  "modelUsage": {model: {"inputTokens": 14200, "outputTokens": 180,
                                         "webSearchRequests": billed, "costUSD": cost,
                                         "costBasis": "list"}},
                  "permission_denials": denials}
        if answer is not None:
            result["structured_output"] = answer
        emit(result)
        sys.exit(0)
"""
"""The stand-in's research worker's session (the module docstring says how it's scripted)."""


def write_stand_in_claude(directory: Path) -> Path:
    """The stand-in `claude` (the module docstring says what it does), in `directory`, which
    also holds its log (`sessions.jsonl`) and its script (`script.json`)."""
    script = directory / "claude"
    script.write_text(
        f"#!{sys.executable}\n"
        + textwrap.dedent(
            f"""\
            import json, os, re, signal, sys, time
            from pathlib import Path
            LOG = Path({str(directory / "sessions.jsonl")!r})
            SCRIPT = Path({str(directory / "script.json")!r})
            """
        )
        + textwrap.dedent(_RESEARCH)
        + textwrap.dedent(
            """\
            argv = sys.argv[1:]
            prompt = sys.stdin.read()
            if "--json-schema" in argv:
                research(argv, prompt)
            settings = json.loads(Path(argv[argv.index("--settings") + 1]).read_text())
            wiki = Path(settings["permissions"]["additionalDirectories"][1])
            phase = re.search(r"^Phase: (\\w+)$", prompt, re.M)[1]
            listing = re.search(r"^```json\\n(.*?)^```$", prompt, re.M | re.S)
            episodes = json.loads(listing[1]) if listing else []
            table = re.search(r"^## Identity table$.*?^```json\\n(.*?)^```$", prompt, re.M | re.S)
            identity = json.loads(table[1]) if table else None
            found = re.search(r"^## Lint warnings$.*?^```json\\n(.*?)^```$", prompt, re.M | re.S)
            warnings = json.loads(found[1]) if found else None
            found = re.search(r"^## Lint errors$.*?^```json\\n(.*?)^```$", prompt, re.M | re.S)
            errors = json.loads(found[1]) if found else None
            found = re.search(r"^## Candidates$.*?^```json\\n(.*?)^```$", prompt, re.M | re.S)
            candidates = json.loads(found[1]) if found else None
            found = re.search(r"^## Open proposals$.*?^```json\\n(.*?)^```$", prompt, re.M | re.S)
            proposals = json.loads(found[1]) if found else None
            found = re.search(r"^## Check-offs$.*?^```json\\n(.*?)^```$", prompt, re.M | re.S)
            check_offs = json.loads(found[1]) if found else None
            phase_inputs = prompt[:table.start()] if table else prompt
            inputs = [json.loads(block) for block in
                      re.findall(r"^```json\\n(.*?)^```$", phase_inputs, re.M | re.S)]
            claude_md = Path("CLAUDE.md")
            with LOG.open("a") as log:
                log.write(json.dumps({
                    "phase": phase, "argv": argv, "prompt": prompt, "cwd": os.getcwd(),
                    "claude_md": claude_md.read_text() if claude_md.exists() else None,
                    "settings": settings, "episodes": episodes, "identity": identity,
                    "warnings": warnings, "errors": errors, "candidates": candidates,
                    "proposals": proposals, "check_offs": check_offs,
                    "inputs": inputs,
                }) + "\\n")
            script = json.loads(SCRIPT.read_text()) if SCRIPT.exists() else {}

            def write(path, text, mode="w"):
                target = wiki / path
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open(mode) as file:
                    file.write(text)

            final = "Done."
            default = {"observation": [{"observe": True}]}
            # A resumed session follows `<phase>_resume`; a new one, `<phase>`.
            key = f"{phase}_resume" if "--resume" in argv else phase
            for action in script.get(key, default.get(key, [])):
                if action.get("when") not in (None, *(e.get("subject") for e in episodes)):
                    continue
                if "observe" in action:
                    for episode in episodes:
                        slugs = action.get("links", {}).get(episode["subject"], ["someone"])
                        links = " and ".join(f"[[{slug}]]" for slug in slugs)
                        write(f"days/{episode['day']}.md",
                              f"- {episode['kind']} about {episode['subject']} with "
                              f"{links} [ep:{episode['id']}]\\n", "a")
                elif "delete" in action:
                    (wiki / action["delete"]).unlink()
                elif "write" in action:
                    write(action["write"], action["text"])
                elif "append" in action:
                    write(action["append"], action["text"], "a")
                elif "symlink" in action:
                    (wiki / action["symlink"]).parent.mkdir(parents=True, exist_ok=True)
                    (wiki / action["symlink"]).symlink_to(action["to"])
                elif "mkdir" in action:
                    (wiki / action["mkdir"]).mkdir(parents=True, exist_ok=True)
                elif "final" in action:
                    final = action["final"]
                elif "outcomes" in action:
                    reported = json.dumps({"outcomes": action["outcomes"]}, indent=2)
                    final = f"Every candidate is judged.\\n\\n```json\\n{reported}\\n```"
                elif "sleep" in action:
                    time.sleep(action["sleep"])
                elif "fail" in action:
                    print(json.dumps({"type": "result", "subtype": "error_during_execution",
                                      "is_error": True, "result": action["fail"]}))
                    sys.exit(1)
            print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                              "result": final, "session_id": "session-1",
                              "total_cost_usd": 0.0421, "num_turns": 6,
                              "duration_ms": 18250}))
            """
        )
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


@pytest.fixture
def stand_in_claude(tmp_path: Path) -> Path:
    """The librarian's sessions' stand-in `claude`, logging and scripted in `tmp_path`."""
    return write_stand_in_claude(tmp_path)
