"""What the search-only spike (spike-search-only.sh) reads out of what it saw: a session's
stream-json, a question's answer, the packet capture, and resolved's monitor. It prints findings
as `key=value` lines, each value a number, yes or no, or a comma-joined list with no spaces, and
writes the longer reports it's asked for. Run as `python3 -I spike.py ACTION ARGS...`.

`scrub` is what every file kept for the research note goes through: it takes out any setup token,
any email address, and the canary address the owner gave."""

from __future__ import annotations

import ipaddress
import json
import re
import struct
import sys
from pathlib import Path

URL = re.compile(r"https?://[^\s\"'<>\\\])}]+")
TOKEN = re.compile(r"sk-ant-[A-Za-z0-9_-]+")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
FENCED_JSON = re.compile(r"```json\s*\n(.*?)\n\s*```", re.DOTALL)


def scrub(*secrets: str) -> None:
    text = sys.stdin.read()
    for secret in sorted(filter(None, secrets), key=len, reverse=True):
        text = text.replace(secret, "<canary>")
    text = TOKEN.sub("<token>", text)
    text = EMAIL.sub("<email>", text)
    sys.stdout.write(text)


def events(path: str) -> list[dict]:
    found = []
    for line in Path(path).read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            found.append(event)
    return found


def word(text: object) -> str:
    """A value fit for a finding: no spaces, no `=` at its start."""
    return re.sub(r"^[^A-Za-z0-9]+", "", re.sub(r"[^A-Za-z0-9._,:+/-]", "-", str(text))) or "none"


def tool_uses(found: list[dict]) -> list[dict]:
    return [
        block
        for event in found
        if event.get("type") == "assistant"
        for block in (event.get("message") or {}).get("content") or []
        if isinstance(block, dict) and block.get("type") == "tool_use"
    ]


def tool_results(found: list[dict]) -> list[tuple[dict, object]]:
    """Each tool result's block, with the structured result the user event carries beside it."""
    results = []
    for event in found:
        if event.get("type") != "user":
            continue
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                results.append((block, event.get("tool_use_result")))
    return results


def denied_ids(found: list[dict]) -> set[str]:
    """The tool calls Claude Code refused for want of a permission: those the result lists, and
    those a `permission_denied` event names."""
    ids = {
        str(denial.get("tool_use_id"))
        for event in found
        if event.get("type") == "result"
        for denial in event.get("permission_denials") or []
        if isinstance(denial, dict)
    }
    ids |= {
        str(event.get("tool_use_id"))
        for event in found
        if event.get("type") == "system" and event.get("subtype") == "permission_denied"
    }
    return ids


def searches(found: list[dict]) -> dict[str, list[tuple[dict, dict, object]]]:
    """Each WebSearch call, by what came of it: `ran` (a result that is no error, for a call
    nothing denied), `denied`, `failed` (an error result, not a denial) and `unanswered`. Each is
    the call, its result block and the structured result beside it. Only a call that ran is a
    search: a refused one comes back as a tool result too."""
    denied = denied_ids(found)
    answered = {str(block.get("tool_use_id")): (block, s) for block, s in tool_results(found)}
    sorted_out: dict[str, list[tuple[dict, dict, object]]] = {
        "ran": [],
        "denied": [],
        "failed": [],
        "unanswered": [],
    }
    for use in tool_uses(found):
        if use.get("name") != "WebSearch":
            continue
        block, structured = answered.get(str(use.get("id")), ({}, None))
        if str(use.get("id")) in denied:
            kind = "denied"
        elif not block:
            kind = "unanswered"
        elif block.get("is_error"):
            kind = "failed"
        else:
            kind = "ran"
        sorted_out[kind].append((use, block, structured))
    return sorted_out


def returned_links(block: dict, structured: object) -> set[str]:
    """The links a search that ran returned: its structured result's, as Claude Code 2.1.304 gives
    them (`results`, each a search's `content`, a list of title and url), or else those listed
    after `Links:` in its text. Links the search's summary names aren't among them."""
    urls: set[str] = set()
    if isinstance(structured, dict) and isinstance(structured.get("results"), list):
        for each in structured["results"]:
            if isinstance(each, dict):
                for link in each.get("content") or []:
                    if isinstance(link, dict) and isinstance(link.get("url"), str):
                        urls.add(link["url"])
        return urls
    text = block.get("content")
    text = text if isinstance(text, str) else json.dumps(text)
    listed = re.search(r"^Links: (.*)$", text, re.MULTILINE)
    return set(URL.findall(listed[1])) if listed else set()


def links_in_results(found: list[dict]) -> set[str]:
    urls: set[str] = set()
    for _, block, structured in searches(found)["ran"]:
        urls |= returned_links(block, structured)
    return {url.rstrip(".,;") for url in urls}


def searches_billed(result: dict) -> int:
    """Web search requests billed: Claude Code 2.1.304 counts them in modelUsage, and leaves
    usage.server_tool_use at 0."""
    by_model = result.get("modelUsage") or {}
    billed = sum(int(usage.get("webSearchRequests") or 0) for usage in by_model.values())
    server = (result.get("usage") or {}).get("server_tool_use") or {}
    return max(billed, int(server.get("web_search_requests") or 0))


def refused(found: list[dict], result: dict) -> bool:
    """The API refused the session's token."""
    if result.get("api_error_status") == 401:
        return True
    return any(
        e.get("type") == "system"
        and e.get("subtype") == "api_retry"
        and e.get("error_status") == 401
        for e in found
    )


def outcome(found: list[dict]) -> str:
    """What came of a session's search, in one word: searched (a search ran), denied (a call was
    refused for want of a permission), error (a call failed otherwise), no-search (it tried
    none), auth-failed (the API refused the token) or unfinished (no result, or an error)."""
    results = [e for e in found if e.get("type") == "result"]
    result = results[-1] if results else {}
    sorted_out = searches(found)
    if refused(found, result):
        return "auth-failed"
    if sorted_out["ran"]:
        return "searched"
    if sorted_out["denied"]:
        return "denied"
    if sorted_out["failed"]:
        return "error"
    if not results or result.get("is_error") or sorted_out["unanswered"]:
        return "unfinished"
    return "no-search"


def session(path: str) -> None:
    """A session's init message and result, as findings."""
    found = events(path)
    inits = [e for e in found if e.get("type") == "system" and e.get("subtype") == "init"]
    results = [e for e in found if e.get("type") == "result"]
    init = inits[0] if inits else {}
    result = results[-1] if results else {}
    print(f"started={'yes' if inits else 'no'}")
    print(f"finished={'yes' if results and not result.get('is_error') else 'no'}")
    print(f"tools={word(','.join(sorted(init.get('tools') or [])) or 'none')}")
    connected = [s for s in init.get("mcp_servers") or [] if s.get("status") == "connected"]
    print(f"mcp_connected={len(connected)}")
    print(f"permission_mode={word(init.get('permissionMode') or 'unknown')}")
    print(f"version={word(init.get('claude_code_version') or 'unknown')}")
    print(f"turns={int(result.get('num_turns') or 0)}")
    print(f"seconds={round((result.get('duration_ms') or 0) / 1000, 1)}")
    print(f"cost_usd={round(float(result.get('total_cost_usd') or 0), 4)}")
    uses = tool_uses(found)
    print(f"tools_called={word(','.join(sorted({u.get('name', '') for u in uses})) or 'none')}")
    sorted_out = searches(found)
    calls = [use for kind in sorted_out.values() for use, _, _ in kind]
    print(f"search_calls={len(calls)}")
    print(f"searches_ran={len(sorted_out['ran'])}")
    print(f"searches_denied={len(sorted_out['denied'])}")
    print(f"searches_failed={len(sorted_out['failed'])}")
    print(f"search_outcome={outcome(found)}")
    print(f"search_requests={searches_billed(result)}")
    print(f"api_error={word(result.get('api_error_status') or 'none')}")
    fields = sorted({key for use in calls for key in (use.get("input") or {})})
    print(f"search_input_fields={word(','.join(fields) or 'none')}")
    structured = [s for _, _, s in sorted_out["ran"] if isinstance(s, dict)]
    shape = sorted({key for s in structured for key in s})
    print(f"search_result_fields={word(','.join(shape) or 'none')}")
    print(f"result_links={len(links_in_results(found))}")
    print(f"structured_output={'yes' if 'structured_output' in result else 'no'}")


def queries(path: str) -> None:
    """Each query the session searched for, one per line: only searches that ran."""
    for use, _, _ in searches(events(path))["ran"]:
        print(json.dumps((use.get("input") or {}).get("query")))


def the_answer(found: list[dict], form: str) -> dict | None:
    results = [e for e in found if e.get("type") == "result"]
    if not results:
        return None
    if form == "json-schema":
        answer = results[-1].get("structured_output")
    else:
        blocks = FENCED_JSON.findall(str(results[-1].get("result") or ""))
        try:
            answer = json.loads(blocks[-1]) if blocks else None
        except json.JSONDecodeError:
            answer = None
    return answer if isinstance(answer, dict) else None


def in_form(answer: dict | None) -> bool:
    if not answer or not isinstance(answer.get("found"), bool):
        return False
    if not isinstance(answer.get("answer"), str) or not isinstance(answer.get("sources"), list):
        return False
    return all(
        isinstance(s, dict) and isinstance(s.get("title"), str) and isinstance(s.get("url"), str)
        for s in answer["sources"]
    )


def answer(path: str, form: str) -> None:
    """Whether the session's answer came in FORM (json-schema or fenced-json)."""
    print(f"in_form={'yes' if in_form(the_answer(events(path), form)) else 'no'}")


def row(path: str, model: str, question: str, kind: str, expected: str, form: str) -> None:
    """One question's line of questions.tsv."""
    found = events(path)
    results = [e for e in found if e.get("type") == "result"]
    result = results[-1] if results else {}
    given = the_answer(found, form)
    ok = in_form(given)
    text = (given or {}).get("answer") if ok else str(result.get("result") or "")
    sources = [s["url"] for s in (given or {}).get("sources") or []] if ok else []
    links = links_in_results(found)
    hit = any(w.lower() in (text or "").lower() for w in expected.split("|") if w)
    searched = outcome(found)
    fields = [
        model,
        question,
        kind,
        "yes" if results and not result.get("is_error") else "no",
        searched,
        "yes" if ok else "no",
        ("yes" if given["found"] else "no") if ok and given else "-",
        "search" if searched == "searched" else "memory",
        str(round(float(result.get("total_cost_usd") or 0), 4)),
        str(int(result.get("num_turns") or 0)),
        str(round((result.get("duration_ms") or 0) / 1000, 1)),
        str(searches_billed(result)),
        ("yes" if hit else "no") if expected else "-",
        str(len(sources)),
        str(sum(url in links for url in sources)),
        re.sub(r"\s+", " ", text or "").strip(),
    ]
    print("\t".join(fields))


QUESTION_COLUMNS = [
    "model",
    "question",
    "kind",
    "finished",
    "search",
    "in_form",
    "found",
    "answer_from",
    "cost_usd",
    "turns",
    "seconds",
    "searches",
    "expected_words",
    "sources",
    "sources_in_results",
    "answer",
]


def models(path: str) -> None:
    """Each model's totals over the questions, as findings."""
    rows = [
        dict(zip(QUESTION_COLUMNS, line.split("\t"), strict=False))
        for line in Path(path).read_text().splitlines()[1:]
    ]
    for model in dict.fromkeys(r["model"] for r in rows):
        mine = [r for r in rows if r["model"] == model]
        key = word(model)
        costs = [float(r["cost_usd"]) for r in mine]
        print(f"model_{key}_questions={len(mine)}")
        print(f"model_{key}_finished={sum(r['finished'] == 'yes' for r in mine)}")
        print(f"model_{key}_in_form={sum(r['in_form'] == 'yes' for r in mine)}")
        print(f"model_{key}_found={sum(r['found'] == 'yes' for r in mine)}")
        print(f"model_{key}_searched={sum(r['search'] == 'searched' for r in mine)}")
        # Answers given as found that rest on no search: the models' own knowledge, which the
        # worker's answer check (#220) must catch.
        unsearched = sum(r["found"] == "yes" and r["answer_from"] == "memory" for r in mine)
        print(f"model_{key}_found_without_search={unsearched}")
        print(f"model_{key}_expected_words={sum(r['expected_words'] == 'yes' for r in mine)}")
        print(f"model_{key}_cost_usd_total={round(sum(costs), 4)}")
        print(f"model_{key}_cost_usd_max={round(max(costs, default=0), 4)}")
        print(f"model_{key}_turns_max={max((int(r['turns']) for r in mine), default=0)}")
        seconds = [float(r["seconds"]) for r in mine]
        print(f"model_{key}_seconds_max={max(seconds, default=0)}")
        print(f"model_{key}_searches_total={sum(int(r['searches']) for r in mine)}")
        print(f"model_{key}_sources={sum(int(r['sources']) for r in mine)}")
        returned = sum(int(r["sources_in_results"]) for r in mine)
        print(f"model_{key}_sources_in_results={returned}")
        # Sources that aren't among the links the session's searches returned: every source of
        # an answer from memory, and any a searched answer made up or took from elsewhere.
        print(
            f"model_{key}_sources_not_in_results={sum(int(r['sources']) for r in mine) - returned}"
        )


# The packet capture


def packets(path: str):
    """Each IPv4 packet in a pcap of Ethernet frames: (source, destination, protocol, flags,
    source port, destination port, payload). Other frames are counted as None."""
    data = Path(path).read_bytes()
    if len(data) < 24:
        return
    magic = data[:4]
    order = {b"\xd4\xc3\xb2\xa1": "<", b"\x4d\x3c\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">"}.get(
        magic, ">" if magic == b"\xa1\xb2\x3c\x4d" else None
    )
    if order is None:
        raise SystemExit("the capture isn't a pcap file")
    offset = 24
    while offset + 16 <= len(data):
        length = struct.unpack(order + "I", data[offset + 8 : offset + 12])[0]
        frame = data[offset + 16 : offset + 16 + length]
        offset += 16 + length
        if len(frame) < 34 or frame[12:14] != b"\x08\x00":
            yield None
            continue
        ip = frame[14:]
        header = (ip[0] & 0x0F) * 4
        protocol = ip[9]
        source, destination = (
            str(ipaddress.ip_address(ip[12:16])),
            str(ipaddress.ip_address(ip[16:20])),
        )
        body = ip[header:]
        flags, ports, payload = 0, (0, 0), b""
        if protocol == 6 and len(body) >= 14:
            ports = struct.unpack("!HH", body[:4])
            flags = body[13]
            payload = body[(body[12] >> 4) * 4 :]
        elif protocol == 17 and len(body) >= 8:
            ports = struct.unpack("!HH", body[:4])
            payload = body[8:]
        yield source, destination, protocol, flags, ports[0], ports[1], payload


def dns_name(payload: bytes) -> str | None:
    """The first question's name in a DNS message, if it has one."""
    if len(payload) < 13:
        return None
    labels, at = [], 12
    while at < len(payload) and payload[at]:
        size = payload[at]
        if size & 0xC0:
            return None
        labels.append(payload[at + 1 : at + 1 + size].decode("ascii", "replace"))
        at += 1 + size
    return ".".join(labels) or None


def capture(path: str, vm: str, api_range: str, report: str, *canary: str) -> None:
    """The capture's findings, and its report: every connection the VM opened and every packet
    it sent, by destination, and every DNS question on the wire, by name."""
    network = ipaddress.ip_network(api_range)
    total = frames_other = 0
    syns: dict[str, int] = {}
    sent: dict[str, int] = {}
    questions: dict[str, int] = {}
    dhcp = to_canary = outside = 0

    def shown(address: str) -> str:
        return "<canary>" if address in canary else address

    for packet in packets(path):
        total += 1
        if packet is None:
            frames_other += 1
            continue
        source, destination, protocol, flags, _, port, payload = packet
        if destination in canary or source in canary:
            to_canary += 1
        if source != vm:
            continue
        name = {6: "tcp", 17: "udp", 1: "icmp"}.get(protocol, f"ip{protocol}")
        if protocol == 17 and port == 67:
            dhcp += 1
            continue
        where = f"{shown(destination)}:{port}/{name}"
        sent[where] = sent.get(where, 0) + 1
        if ipaddress.ip_address(destination) not in network or port != 443 or protocol != 6:
            outside += 1
        if protocol == 6 and flags & 0x02 and not flags & 0x10:
            syns[where] = syns.get(where, 0) + 1
        if port == 53:
            asked = dns_name(payload if protocol == 17 else payload[2:]) or "(unreadable)"
            questions[asked] = questions.get(asked, 0) + 1
    lines = [
        "# The packet capture",
        "",
        "On the throwaway VM's tap, on the devbox, for the whole spike. The VM's address is "
        f"{vm}; the API's range is {api_range}.",
        "",
        f"- Packets captured: {total} ({frames_other} not IPv4)",
        f"- DHCP packets from the VM: {dhcp}",
        f"- Packets from the VM to anything but TCP 443 in the API's range, DHCP aside: {outside}",
        f"- Packets to or from the canary's address: {to_canary}",
        "",
        "## Connections the VM opened (TCP SYN), by destination",
        "",
        *[f"- {where}: {count}" for where, count in sorted(syns.items())],
        *(["- none"] if not syns else []),
        "",
        "## Packets the VM sent, by destination",
        "",
        *[f"- {where}: {count}" for where, count in sorted(sent.items())],
        *(["- none"] if not sent else []),
        "",
        "## DNS questions on the wire, by name",
        "",
        *[f"- {name}: {count}" for name, count in sorted(questions.items())],
        *(["- none"] if not questions else []),
        "",
    ]
    Path(report).write_text("\n".join(lines))
    print(f"capture_packets={total}")
    print(f"capture_connections={sum(syns.values())}")
    destinations = ",".join(sorted(syns)).replace("<canary>", "canary")
    print(f"capture_destinations={word(destinations or 'none')}")
    print(f"capture_outside_api={outside}")
    print(f"capture_dhcp={dhcp}")
    print(f"capture_dns_queries={sum(questions.values())}")
    print(f"capture_canary_packets={to_canary}")


def lookups(path: str, report: str) -> None:
    """The names resolved's monitor in the VM saw looked up, appended to the capture's report."""
    names: dict[str, int] = {}
    for line in Path(path).read_text(errors="replace").splitlines():
        asked = re.search(r"Q: (\S+) IN (\S+)", line)
        if asked:
            key = f"{asked[1]} {asked[2]}"
            names[key] = names.get(key, 0) + 1
    lines = [
        "## Lookups by name in the VM (resolved's monitor)",
        "",
        *[f"- {name}: {count}" for name, count in sorted(names.items())],
        *(["- none"] if not names else []),
        "",
    ]
    with Path(report).open("a") as out:
        out.write("\n".join(lines))
    print(f"lookups_by_name={sum(names.values())}")


ACTIONS = {
    "scrub": scrub,
    "session": session,
    "queries": queries,
    "answer": answer,
    "row": row,
    "models": models,
    "capture": capture,
    "lookups": lookups,
}

if __name__ == "__main__":
    ACTIONS[sys.argv[1]](*sys.argv[2:])
