"""Stand-ins shared by every test root: the librarian's sessions' stand-in `claude`.

It lives here, above the four test roots (`pyproject.toml`'s `testpaths`), because the tests of
the home adapter, the eval harness, and the deploy scripts all run librarian sessions through
it, and test modules can't import each other (`--import-mode=importlib`).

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
- `sleep` (seconds before it answers) and `fail` (a message to fail with, exit 1).

A question with no reply gets one search returning one link, and `found` false. It prints
what `claude -p --output-format stream-json --verbose` prints, in the shapes Claude Code 2.1.304
does (docs/research/search-only-spike.md, appendix F).
"""

from __future__ import annotations

import stat
import sys
import textwrap
from pathlib import Path

import pytest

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
        model = argv[argv.index("--model") + 1] if "--model" in argv else "claude-haiku-5-5"
        def emit(event):
            print(json.dumps(event), flush=True)
        emit({"type": "system", "subtype": "init", "model": model,
              "tools": ["StructuredOutput", "WebSearch"], "mcp_servers": [],
              "permissionMode": "default", "apiKeySource": "none",
              "claude_code_version": "2.1.304"})
        if "sleep" in reply:
            time.sleep(reply["sleep"])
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
            import json, os, re, sys, time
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
