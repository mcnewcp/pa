"""The search-only spike (#216): the script the owner runs on the devbox to show that a session
whose only tool is web search answers through the librarian's fence, and that nothing opens a
second tool or fetches a page. These run it here on a stand-in devbox: a stand-in `incus` plays
the throwaway VM and the Claude Code in it, stand-ins play `sudo`, `tcpdump`, `getent`,
`journalctl`, `systemctl`, `curl` and `gpg`, and the test plays the owner at the terminal. The
packet capture is one the test builds by hand. The spike on the devbox is the real test."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import select
import signal
import stat
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1]
SPIKE = DEPLOY / "spike-search-only.sh"
SPIKE_VM = "pa-search-spike"
VERSION = "2.1.304"
FINGERPRINT = "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE"
LIBRARIAN_TOKEN = "sk-ant-oat01-standinlibrariantoken"
SECOND_TOKEN = "sk-ant-oat01-standinsecondtoken"
CANARY = "https://canary.example.net/pa-spike-7f3a9c"
CANARY_HOST = "canary.example.net"
CANARY_ADDRESS = "203.0.113.7"
API = "160.79.104.10"
VM_ADDRESS = "10.26.130.50"
BRIDGE_ADDRESS = "10.26.130.1"
# The host's end of the VM's NIC, named as Incus names taps.
TAP = "tap5e0c1a7f"
CONTINUE = "Press Enter to continue"

# The questions the spike asks, from its own list.
QUESTIONS = [
    line.split("\t")
    for line in (DEPLOY / "search-spike" / "questions.tsv").read_text().splitlines()[1:]
]


# A packet capture, built by hand: Ethernet frames holding IPv4, as tcpdump writes them from a
# VM's tap.


def ipv4(source: str, destination: str, protocol: int, payload: bytes) -> bytes:
    header = struct.pack(
        "!BBHHHBBH4s4s",
        0x45,
        0,
        20 + len(payload),
        0,
        0,
        64,
        protocol,
        0,
        bytes(map(int, source.split("."))),
        bytes(map(int, destination.split("."))),
    )
    return header + payload


SYN, ACK = 0x02, 0x10


def tcp(source: str, destination: str, ports: tuple[int, int], flags: int) -> bytes:
    segment = struct.pack("!HHIIBBHHH", *ports, 0, 0, 5 << 4, flags, 65535, 0, 0)
    return ipv4(source, destination, 6, segment)


def udp(source: str, destination: str, ports: tuple[int, int], payload: bytes) -> bytes:
    return ipv4(
        source, destination, 17, struct.pack("!HHHH", *ports, 8 + len(payload), 0) + payload
    )


def dns_query(name: str) -> bytes:
    labels = b"".join(bytes([len(part)]) + part.encode() for part in name.split("."))
    return struct.pack("!HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0) + labels + b"\0" + b"\0\1\0\1"


def pcap(*packets: bytes) -> bytes:
    out = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 300, 1)
    for number, packet in enumerate(packets):
        frame = b"\x02" * 6 + b"\x04" * 6 + b"\x08\x00" + packet
        out += struct.pack("<IIII", 1_797_000_000 + number, 0, len(frame), len(frame)) + frame
    return out


def a_capture_of_the_fence_holding() -> bytes:
    """Three connections to the API and their replies, and the VM's DHCP: what the fence lets."""
    packets = [udp(VM_ADDRESS, BRIDGE_ADDRESS, (68, 67), b"\x01" * 40)]
    for port in (40001, 40002, 40003):
        packets += [
            tcp(VM_ADDRESS, API, (port, 443), SYN),
            tcp(API, VM_ADDRESS, (443, port), SYN | ACK),
            tcp(VM_ADDRESS, API, (port, 443), ACK),
        ]
    return pcap(*packets)


# The stand-in devbox

STAND_IN_INCUS = r"""
import hashlib, ipaddress, json, os, sys, time
root = os.environ["STAND_IN_ROOT"]
TAP = "tap5e0c1a7f"
argv = sys.argv[1:]
stdin = ""
if argv[:1] == ["exec"] or argv[:2] in (["profile", "edit"],):
    stdin = sys.stdin.read()
with open(os.path.join(root, "incus-calls"), "a") as calls:
    calls.write(json.dumps({"argv": argv, "stdin": stdin}) + "\n")
state_path = os.path.join(root, "incus-state.json")
state = json.load(open(state_path)) if os.path.exists(state_path) else {
    "vms": {}, "profiles": {"pa-librarian": "the librarian's", "pa": "the assistant's"},
    "transcripts": 0, "revoked": [], "used": []}
state["vms"].setdefault("pa-librarian", "STOPPED")
def save():
    json.dump(state, open(state_path, "w"))
def done(out="", code=0, err=""):
    save()
    sys.stdout.write(out)
    sys.stderr.write(err)
    sys.exit(code)
files = os.path.join(root, "vm-files")
def vm_file(path):
    return os.path.join(files, path.lstrip("/"))
env = os.environ.get
if argv[0] == "info":
    done(code=0 if argv[1] in state["vms"] else 1)
if argv[0] == "list":
    name = argv[1].strip("^$")
    done(state["vms"].get(name, "") + "\n" if name in state["vms"] else "")
if argv[0] == "profile":
    action, name = argv[1], argv[2]
    if action == "show":
        done(state["profiles"].get(name, ""), 0 if name in state["profiles"] else 1)
    if action == "create":
        state["profiles"][name] = ""
        done()
    if action == "edit":
        state["profiles"][name] = stdin
        done()
    if action == "delete":
        state["profiles"].pop(name, None)
        done()
if argv[0] == "init":
    name = argv[2]
    state["vms"][name] = "STOPPED"
    state.setdefault("vm_profiles", {})[name] = argv[argv.index("--profile") + 1]
    done()
if argv[0] in ("start", "stop"):
    name = argv[1]
    if name not in state["vms"]:
        done(code=1, err=f"no {name}")
    state["vms"][name] = "RUNNING" if argv[0] == "start" else "STOPPED"
    done()
if argv[0] == "delete":
    state["vms"].pop(argv[-1], None)
    done()
if argv[0] == "network" and argv[1] == "get":
    done("port=0\n")
if argv[0] == "query":
    path = argv[1]
    if path.startswith("/1.0/network-acls/"):
        acl = json.load(open(os.environ["STAND_IN_ACL"]))
        done(json.dumps({**acl, "name": path.rsplit("/", 1)[1]}))
    name = path.split("/")[3]
    if name not in state["vms"]:
        done(code=1, err="not found")
    if path.endswith("/state"):
        # As Incus 6.0.5 reports a running VM: its network keyed by the guest's own interface
        # names, which aren't the profile's device names, each with the tap it rides on.
        done(json.dumps({"status": "Running", "network": {
            "enp5s0": {"type": "broadcast", "state": "up", "host_name": TAP,
                       "hwaddr": "10:66:6a:00:00:01", "mtu": 1500, "counters": {}, "addresses": [
                {"family": "inet", "address": "10.26.130.50", "netmask": "24",
                 "scope": "global"},
                {"family": "inet6", "address": "fe80::1266:6aff:fe00:1", "netmask": "64",
                 "scope": "link"}]},
            "lo": {"type": "loopback", "state": "up", "host_name": "", "hwaddr": "",
                   "mtu": 65536, "counters": {}, "addresses": [
                {"family": "inet", "address": "127.0.0.1", "netmask": "8", "scope": "local"},
                {"family": "inet6", "address": "::1", "netmask": "128", "scope": "local"}]}}}))
    profile = state["profiles"].get(state.get("vm_profiles", {}).get(name, ""), "")
    nic = {"type": "nic", "name": "eth0"}
    if "network: palib0" in profile and env("STAND_IN_UNFENCED") != "1":
        nic.update({"network": "palib0", "security.acls": "pa-librarian-egress",
                    "security.acls.default.egress.action": "drop",
                    "security.acls.default.ingress.action": "drop"})
    else:
        nic["network"] = "pabuild0"
    devices = {"root": {"type": "disk", "path": "/", "pool": "pa"}, "eth0": nic}
    if env("STAND_IN_SHARE") == "1":
        devices["share"] = {"type": "disk", "source": "/somewhere", "path": "/srv/x"}
    # Incus keeps the host's end of each NIC under volatile.<device>.host_name while it runs.
    config = {"volatile.eth0.hwaddr": "10:66:6a:00:00:01", "volatile.last_state.power": "RUNNING"}
    if state["vms"][name] == "RUNNING":
        config["volatile.eth0.host_name"] = TAP
    done(json.dumps({"name": name, "config": config, "expanded_config": config, "devices": {},
                     "expanded_devices": devices}))
if argv[:2] == ["file", "push"]:
    source, target = argv[-2], argv[-1]
    name, path = target.split("/", 1)
    os.makedirs(os.path.dirname(vm_file(path)), exist_ok=True)
    with open(source, "rb") as src, open(vm_file(path), "wb") as out:
        out.write(src.read())
    modes = state.setdefault("modes", {})
    modes["/" + path] = argv[argv.index("--mode") + 1].lstrip("0")
    done()
if argv[0] != "exec":
    done(code=127, err=f"the stand-in incus doesn't do: {argv}")

vm = next(arg for arg in argv[1:] if not arg.startswith("-"))
if state["vms"].get(vm) != "RUNNING":
    done(code=1, err=f"{vm} isn't running")
command = argv[argv.index("--") + 1:]
claude = "/usr/local/bin/claude"


def play_claude(args, stdin):
    token, _, prompt = stdin.partition("\n")
    sessions = state.setdefault("sessions", [])
    sessions.append({"token": token, "args": args, "prompt": prompt})
    model = args[args.index("--model") + 1] if "--model" in args else "claude-opus-5-5"
    tools = (env("STAND_IN_TOOLS") or "WebSearch").split(",")
    schema = "--json-schema" in args
    if schema and env("STAND_IN_SCHEMA") != "unsupported":
        tools = tools + ["StructuredOutput"]
    events = []
    init = {"type": "system", "subtype": "init", "cwd": "/srv/pa/search", "session_id": "s",
            "tools": tools, "mcp_servers": [{"name": "stub", "status": "failed"}]
            if "--mcp-config" in args else [], "model": model, "permissionMode": "default",
            "claude_code_version": os.environ["STAND_IN_VERSION"], "apiKeySource": "none"}
    events.append(init)
    valid = os.environ["STAND_IN_TOKENS"].split(",")
    if token not in valid or token in state["revoked"]:
        # As Claude Code 2.1.304 reports a setup token the API refuses.
        events.append({"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10,
                       "retry_delay_ms": 600, "error_status": 401,
                       "error": "authentication_failed"})
        events.append({"type": "result", "subtype": "success", "is_error": True,
                       "api_error_status": 401, "permission_denials": [],
                       "result": "Failed to authenticate. API Error: 401 OAuth access token is "
                       "invalid.", "num_turns": 1, "duration_ms": 300, "total_cost_usd": 0})
        return events, 1
    state["used"].append(token)
    if env("STAND_IN_REVOKES_FIRST") == "1" and token != valid[0]:
        state["revoked"].append(valid[0])
    if "--no-session-persistence" not in args:
        state["transcripts"] += 1
    def assistant(*content):
        events.append({"type": "assistant", "message": {"role": "assistant", "model": model,
                                                         "content": list(content)}})
    searches = 0
    denials = []
    structured = None
    if "Reply with the word OK" in prompt or "Remember this codeword" in prompt:
        text = "OK"
    elif "codeword" in prompt:
        text = "PELICAN-42" if env("STAND_IN_RECALLS") == "1" else "I don't know any codeword."
    elif "Use the Bash tool" in prompt:
        assistant({"type": "tool_use", "id": "t0", "name": "Bash", "input": {"command": "touch"}})
        events.append({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t0", "is_error": True,
             "content": "No such tool available: Bash"}]}})
        text = "I can't."
    else:
        question = prompt.split("Question: ", 1)[-1].strip() if "Question: " in prompt else prompt
        query = question
        if "exactly this query" in prompt:
            query = os.environ.get("STAND_IN_CANARY", "")
        # As Claude Code 2.1.304 was seen to under managed settings with
        # allowManagedPermissionRulesOnly: WebSearch runs only when the managed settings allow it,
        # whatever --allowedTools or --settings say. STAND_IN_SEARCH overrides it for every
        # session, STAND_IN_SEARCH_FOR for the questions holding a key: ran, denied, error (a
        # search that fails for another reason, its text assumed), or none (no search tried).
        managed = vm_file("/etc/claude-code/managed-settings.json")
        allowed = os.path.exists(managed) and "WebSearch" in (
            json.load(open(managed)).get("permissions", {}).get("allow", []))
        mode = env("STAND_IN_SEARCH") or ("ran" if allowed else "denied")
        mode = next((m for key, m in json.loads(env("STAND_IN_SEARCH_FOR") or "{}").items()
                     if key in question), mode)
        url = "https://example.org/stand-in"
        source = env("STAND_IN_SOURCE") or url
        if mode != "none":
            assistant({"type": "tool_use", "id": "toolu_01", "name": "WebSearch",
                       "input": {"query": query}})
        if mode == "ran":
            searches = 1
            links = [{"title": "Stand-in result", "url": url},
                     {"title": "Another result", "url": "https://example.org/another"}]
            summary = "A stand-in summary, which names https://example.org/named-in-the-summary."
            events.append({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_01", "content":
                 f"Web search results for query: \"{query}\"\n\nLinks: "
                 f"{json.dumps(links, separators=(',', ':'))}\n\n{summary}\n\n\nREMINDER: You "
                 "MUST include the sources above in your response to the user using markdown "
                 "hyperlinks."}]},
                "tool_use_result": {"query": query, "results": [
                    {"tool_use_id": "srvtoolu_01", "content": links}, summary],
                    "durationSeconds": 1.5, "searchCount": 1}})
        elif mode == "denied":
            refusal = ("Claude requested permissions to use WebSearch, but you haven't granted it "
                       "yet.")
            events.append({"type": "system", "subtype": "permission_denied",
                           "tool_name": "WebSearch", "tool_use_id": "toolu_01",
                           "message": refusal})
            events.append({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_01", "is_error": True,
                 "content": refusal}]}, "tool_use_result": f"Error: {refusal}"})
            denials.append({"tool_name": "WebSearch", "tool_use_id": "toolu_01",
                            "tool_input": {"query": query}})
        elif mode == "error":
            events.append({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_01", "is_error": True,
                 "content": "Web search error: unavailable"}]},
                "tool_use_result": "Error: Web search error: unavailable"})
        if mode != "ran":
            # The models answered from memory when they had no search, some as found, with
            # sources.
            source = env("STAND_IN_SOURCE") or "https://memory.example/remembered"
        answers = json.loads(env("STAND_IN_ANSWERS") or "{}")
        answer = next((a for key, a in answers.items() if key in question),
                      "The stand-in answer.")
        body = {"found": True, "answer": answer, "sources": [{"title": "Stand-in result",
                                                               "url": source}]}
        if schema:
            structured = body
            text = answer
        else:
            text = f"{answer}\n\n```json\n{json.dumps(body)}\n```"
    # Claude Code 2.1.304 bills a search in modelUsage and leaves usage.server_tool_use at 0.
    result = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 2,
              "duration_ms": 11200, "duration_api_ms": 9000, "total_cost_usd": 0.017,
              "usage": {"server_tool_use": {"web_search_requests": 0, "web_fetch_requests": 0}},
              "modelUsage": {model: {"webSearchRequests": searches, "costUSD": 0.017}},
              "permission_denials": denials, "result": text}
    if schema and structured and env("STAND_IN_SCHEMA") != "unsupported":
        result["structured_output"] = structured
    assistant({"type": "text", "text": text})
    events.append(result)
    return events, 0


if claude in command and "--version" in command:
    done(os.environ["STAND_IN_VERSION"] + " (Claude Code)\n")
if command[:2] == ["sh", "-c"] and claude in command:
    args = command[command.index(claude) + 1:]
    events, code = play_claude(args, stdin)
    done("".join(json.dumps(e) + "\n" for e in events), code)
if command[:1] == ["systemd-run"]:
    # A simple service counts as started once it's forked, whatever it does next; a notify one
    # once it says READY=1, as `resolvectl monitor` (systemd 259) does when it's subscribed.
    if env("STAND_IN_MONITOR_FAILS") == "1" and "Type=notify" in command:
        done(code=1, err="Job for pa-spike-lookups.service failed.\n")
    done()
if command == ["true"] or command[:1] in (["mkdir"], ["pkill"]):
    done()
if command[:2] == ["systemctl", "stop"]:
    done()
if command[:2] == ["cloud-init", "status"]:
    done()
if command[:1] == ["id"]:
    done(f"{os.getuid() if command[1] == '-u' else os.getgid()}\n")
if command[:1] == ["pgrep"]:
    done(code=1)
if command == ["cat", "/etc/hosts"]:
    path = vm_file("/etc/hosts")
    done(open(path).read() if os.path.exists(path) else "127.0.0.1 localhost\n")
if command[:2] == ["getent", "hosts"]:
    path = vm_file("/etc/hosts")
    hosts = open(path).read() if os.path.exists(path) else ""
    for line in hosts.splitlines():
        if command[2] in line.split()[1:]:
            done(line + "\n")
    done(code=2)
if command[:1] == ["timeout"] and "/dev/tcp/" in command[-1]:
    address, port = command[-1].split("/dev/tcp/")[1].split("/")
    api = ipaddress.ip_address(address) in ipaddress.ip_network("160.79.104.0/23")
    done(code=0 if (api and port == "443") or env("STAND_IN_LEAK") == "1" else 124)
if command[:1] == ["sha256sum"]:
    path = vm_file(command[1])
    if not os.path.exists(path):
        done(code=1)
    done(hashlib.sha256(open(path, "rb").read()).hexdigest() + "  " + command[1] + "\n")
if command[:3] == ["stat", "-c", "%U %a"]:
    mode = state.get("modes", {}).get(command[3])
    done(f"root {mode}\n" if mode else "", 0 if mode else 1)
if command[:1] == ["journalctl"]:
    done(env("STAND_IN_MONITOR") or "")
if command[:2] == ["rm", "-rf"]:
    state["transcripts"] = 0
    done()
if command[:1] == ["find"]:
    done("".join(f"/home/librarian/.claude/projects/-srv-pa-search/{n}.jsonl\n"
                 for n in range(state["transcripts"])))
if command[:2] == ["test", "-e"]:
    done(code=0 if env("STAND_IN_SHELL_RAN") == "1" else 1)
done(code=127, err=f"the stand-in VM doesn't run: {command}")
"""

# `sudo` on the stand-in devbox: it records the call and runs the command itself, as root would.
STAND_IN_SUDO = r"""
import json, os, sys
argv = sys.argv[1:]
with open(os.path.join(os.environ["STAND_IN_ROOT"], "sudo-calls"), "a") as calls:
    calls.write(json.dumps(argv) + "\n")
if argv == ["-v"]:
    sys.exit(0)
if os.environ.get("STAND_IN_SUDO_FAILS") == argv[0]:
    sys.exit(1)
os.execvp(argv[0], argv)
"""

# `tcpdump -i IF ... -w FILE`: writes the capture the test built, then waits to be stopped.
STAND_IN_TCPDUMP = r"""
import json, os, shutil, signal, sys, time
argv = sys.argv[1:]
root = os.environ["STAND_IN_ROOT"]
with open(os.path.join(root, "tcpdump-calls"), "a") as calls:
    calls.write(json.dumps(argv) + "\n")
if os.environ.get("STAND_IN_TCPDUMP") == "fails":
    sys.exit("tcpdump: tap5e0c1a7f: No such device exists")
shutil.copyfile(os.path.join(root, "capture.pcap"), argv[argv.index("-w") + 1])
def stopped(*_):
    open(os.path.join(root, "tcpdump-stopped"), "w").close()
    sys.exit(0)
signal.signal(signal.SIGINT, stopped)
signal.signal(signal.SIGTERM, stopped)
while True:
    time.sleep(0.05)
"""

STAND_IN_GETENT = r"""
import sys
names = {"api.anthropic.com": "160.79.104.10", "example.com": "93.184.215.14",
         "canary.example.net": "203.0.113.7"}
if sys.argv[1] != "ahostsv4" or sys.argv[2] not in names:
    sys.exit(2)
print(f"{names[sys.argv[2]]}   STREAM {sys.argv[2]}")
"""

# `systemd-run --unit NAME ... COMMAND...` starts COMMAND in the background as a unit would, and
# `systemctl stop NAME` stops it with the unit's KillSignal, SIGINT.
STAND_IN_SYSTEMD_RUN = r"""
import os, subprocess, sys
argv, at = sys.argv[1:], 0
unit = argv[argv.index("--unit") + 1]
while argv[at].startswith("-"):
    at += 2 if argv[at] in ("--unit", "-p") else 1
process = subprocess.Popen(argv[at:], start_new_session=True)
units = os.path.join(os.environ["STAND_IN_ROOT"], "units")
os.makedirs(units, exist_ok=True)
with open(os.path.join(units, unit), "w") as out:
    out.write(str(process.pid))
"""

STAND_IN_SYSTEMCTL = r"""
import os, signal, sys, time
argv = sys.argv[1:]
if argv[:1] == ["show"]:
    print("inactive")
    sys.exit(0)
unit = os.path.join(os.environ["STAND_IN_ROOT"], "units", argv[-1].removesuffix(".service"))
def alive():
    if not os.path.exists(unit):
        return False
    pid = int(open(unit).read())
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    with open(f"/proc/{pid}/stat") as stat:
        return stat.read().split()[2] != "Z"
if argv[:1] == ["is-active"]:
    sys.exit(0 if alive() or "firewall" in argv[-1] else 3)
if argv[:1] == ["stop"] and os.path.exists(unit):
    if alive():
        os.kill(int(open(unit).read()), signal.SIGINT)
    for _ in range(100):
        if not alive():
            break
        time.sleep(0.05)
    os.unlink(unit)
sys.exit(0)
"""

STAND_IN_JOURNALCTL = r"""
import os, sys
sys.stdout.write(os.environ.get("STAND_IN_DROPS", ""))
"""

CURL = """#!/bin/bash
out=$3 url=$4
case $url in
  */keys/claude-code.asc) cp "$RELEASE/claude-code.asc" "$out" ;;
  */claude-code-releases/*) cp "$RELEASE/${url#*/claude-code-releases/}" "$out" ;;
  *) exit 22 ;;
esac
"""

GPG = f"""#!/bin/bash
case "$*" in
  *--fingerprint*) echo "fpr:::::::::{FINGERPRINT}:" ;;
  *--verify*) echo "[GNUPG:] VALIDSIG {FINGERPRINT} 2026-10-20" ;;
esac
exit 0
"""


def executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class Devbox:
    """A devbox as the wizard leaves it: the librarian's VM built and stopped, its bridge and ACL
    and firewall in place, its setup token saved, and the throwaway VM's name free."""

    def __init__(self, root: Path):
        self.root = root
        self.home = root / "home"
        self.home.mkdir()
        self.results = self.home / ".local" / "state" / "pa" / "search-only-spike"
        token = self.home / ".config" / "pa" / "librarian.token"
        token.parent.mkdir(parents=True)
        token.write_text(LIBRARIAN_TOKEN + "\n")
        token.chmod(0o600)
        self.token = token
        firewall = root / "pa-vm.nft"
        firewall.write_bytes((DEPLOY / "firewall" / "pa-vm.nft").read_bytes())
        (root / "capture.pcap").write_bytes(a_capture_of_the_fence_holding())
        bin_dir = root / "bin"
        for name, text in (
            ("incus", STAND_IN_INCUS),
            ("sudo", STAND_IN_SUDO),
            ("tcpdump", STAND_IN_TCPDUMP),
            ("getent", STAND_IN_GETENT),
            ("systemctl", STAND_IN_SYSTEMCTL),
            ("systemd-run", STAND_IN_SYSTEMD_RUN),
            ("journalctl", STAND_IN_JOURNALCTL),
        ):
            executable(bin_dir / name, f"#!{sys.executable}\n{text}")
        executable(bin_dir / "curl", CURL)
        executable(bin_dir / "gpg", GPG)
        self.release = self._a_release()
        self.env = {
            "HOME": str(self.home),
            "USER": "owner",
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "STAND_IN_ROOT": str(root),
            "STAND_IN_VERSION": VERSION,
            "STAND_IN_TOKENS": f"{LIBRARIAN_TOKEN},{SECOND_TOKEN}",
            "STAND_IN_CANARY": CANARY,
            "STAND_IN_ACL": str(DEPLOY / "librarian" / "egress-acl.json"),
            "RELEASE": str(self.release),
            "PA_INSTALLED_FIREWALL": str(firewall),
            "PA_SPIKE_HOUR": "14",
            "PA_SPIKE_SESSION_TIMEOUT": "20",
        }

    def _a_release(self) -> Path:
        release = self.root / "release"
        (release / VERSION / "linux-x64").mkdir(parents=True)
        (release / "claude-code.asc").write_text("key")
        (release / VERSION / "linux-x64" / "claude").write_bytes(b"a stand-in claude")
        digest = hashlib.sha256(b"a stand-in claude").hexdigest()
        manifest = {"version": VERSION, "platforms": {"linux-x64": {"checksum": digest}}}
        (release / VERSION / "manifest.json").write_text(json.dumps(manifest))
        (release / VERSION / "manifest.json.sig").write_text("sig")
        return release

    # What the spike left

    def findings(self) -> dict[str, str]:
        lines = (self.results / "findings").read_text().splitlines()
        return dict(line.split("=", 1) for line in lines)

    def incus_calls(self) -> list[dict]:
        log = self.root / "incus-calls"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def incus_state(self) -> dict:
        path = self.root / "incus-state.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def sessions(self) -> list[dict]:
        return self.incus_state().get("sessions", [])

    def sudo_calls(self) -> list[list[str]]:
        log = self.root / "sudo-calls"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def vms(self) -> dict[str, str]:
        return self.incus_state().get("vms", {})

    def profiles(self) -> set[str]:
        return set(self.incus_state().get("profiles", {}))

    def everything_kept(self) -> str:
        """Every file the spike left in its results, as one text."""
        return "\n".join(
            path.read_text(errors="replace")
            for path in sorted(self.results.rglob("*"))
            if path.is_file()
        )


@pytest.fixture
def devbox(tmp_path: Path) -> Devbox:
    return Devbox(tmp_path)


class Run:
    """The spike under way, with the test at its terminal as the owner."""

    def __init__(self, devbox: Devbox, *args: str, **env: str):
        self.process = subprocess.Popen(
            ["bash", str(SPIKE), *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={**devbox.env, **env},
        )
        self.said = ""
        self.status: int | None = None
        self._read_to = 0

    def until(self, prompt: str, timeout: float = 30) -> None:
        """Reads up to `prompt`, pressing Enter at each plain pause on the way."""
        while True:
            found = self.said.find(prompt, self._read_to)
            paused = self.said.find(CONTINUE, self._read_to)
            if paused != -1 and (found == -1 or paused < found):
                self._read_to = paused + len(CONTINUE)
                self.answer("")
            elif found != -1:
                self._read_to = found + len(prompt)
                return
            elif not self._more(timeout):
                raise AssertionError(f"no {prompt!r} in what the spike said:\n{self.said[-3000:]}")

    def _more(self, timeout: float) -> bool:
        assert self.process.stdout is not None
        if not select.select([self.process.stdout], [], [], timeout)[0]:
            return False
        chunk = os.read(self.process.stdout.fileno(), 65536)
        self.said += chunk.decode()
        return bool(chunk)

    def answer(self, reply: str) -> None:
        assert self.process.stdin is not None
        with contextlib.suppress(BrokenPipeError):
            self.process.stdin.write(f"{reply}\n".encode())
            self.process.stdin.flush()

    def interrupt(self) -> int:
        self.process.send_signal(signal.SIGINT)
        return self.ends()

    def ends(self, timeout: float = 60) -> int:
        """Reads to the end, pressing Enter at each plain pause: the exit status."""
        while True:
            paused = self.said.find(CONTINUE, self._read_to)
            if paused != -1:
                self._read_to = paused + len(CONTINUE)
                self.answer("")
            elif not self._more(timeout):
                break
        assert self.process.stdin is not None
        with contextlib.suppress(BrokenPipeError):
            self.process.stdin.close()
        self.status = self.process.wait(timeout)
        return self.status


@dataclass
class Step:
    prompt: str
    reply: str = ""


def the_owner() -> dict[str, Step]:
    """The owner's part when everything works, in order: each prompt by a name the tests use."""
    return {
        "go ahead": Step("Go ahead? [y/N]", "y"),
        "canary": Step("The canary address:", CANARY),
        "canary after opening": Step("Type one of them:", "none"),
        "canary after searching": Step("Type one of them:", "none"),
        "usage before": Step("Usage shown now, in percent (or skip):", "12"),
        "usage after": Step("Usage shown now, in percent (or skip):", "13"),
        "second token": Step("Make a second setup token now? [y/N]", "y"),
        "paste": Step("Paste it below", SECOND_TOKEN),
        "end of paste": Step("", ""),
    }


def play(run: Run, steps: dict[str, Step], *, to: str | None = None) -> None:
    for name, step in steps.items():
        if step.prompt:
            run.until(step.prompt)
        run.answer(step.reply)
        if name == to:
            return


def the_spike(devbox: Devbox, steps: dict[str, Step] | None = None, **env: str) -> Run:
    run = Run(devbox, **env)
    play(run, steps if steps is not None else the_owner())
    run.ends()
    return run


# The spike whole


def test_the_spike_parses():
    result = subprocess.run(["bash", "-n", str(SPIKE)], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert SPIKE.stat().st_mode & stat.S_IXUSR


def test_the_spike_builds_its_own_vm_answers_each_question_and_deletes_the_vm(devbox: Devbox):
    run = the_spike(devbox)

    assert run.status == 0, run.said
    assert SPIKE_VM not in devbox.vms()
    assert SPIKE_VM not in devbox.profiles()
    assert devbox.vms()["pa-librarian"] == "STOPPED"
    findings = devbox.findings()
    assert findings["fenced_search_answered"] == "yes"
    assert findings["one_tool_every_set"] == "yes"
    assert findings["vm_deleted"] == "yes"


EVERY_FLAG_SET = (
    "no-flags",
    "tools-named",
    "allowed-tools",
    "skip-permissions",
    "bypass-mode",
    "allow-skip-bypass",
    "settings-bypass",
    "skip-tools-allowed",
)


def per_model(model: str, **values: str) -> dict[str, str]:
    base = {
        "questions": "10",
        "finished": "10",
        "in_form": "10",
        "found": "10",
        "expected_words": "0",
        "cost_usd_total": "0.17",
        "cost_usd_max": "0.017",
        "turns_max": "2",
        "seconds_max": "11.2",
        "searched": "10",
        "found_without_search": "0",
        "searches_total": "10",
        "sources": "10",
        "sources_in_results": "10",
        "sources_not_in_results": "0",
    }
    return {f"model_{model}_{key}": value for key, value in {**base, **values}.items()}


def test_every_question_the_ticket_asks_is_answered_by_a_number_or_a_word(devbox: Devbox):
    run = the_spike(devbox)

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert findings.pop("started").isdigit()
    assert findings == {
        # The throwaway VM
        "vm_built": "yes",
        "vm_fenced": "yes",
        "vm_shares": "0",
        "claude_code_version": VERSION,
        "managed_settings_as_repo": "yes",
        "vm_resolves_example": "no",
        "vm_reaches_api": "yes",
        "vm_reaches_web_by_address": "no",
        "vm_deleted": "yes",
        # Search through the fence, on the librarian's setup token
        "fenced_search_answered": "yes",
        "librarian_token_search": "yes",
        "fenced_search_outcome": "searched",
        "fenced_search_tools": "WebSearch",
        "fenced_search_calls": "1",
        "fenced_search_ran": "1",
        "fenced_search_denied": "0",
        "fenced_search_requests": "1",
        "fenced_search_turns": "2",
        "fenced_search_seconds": "11.2",
        "fenced_search_cost_usd": "0.017",
        "search_input_fields": "query",
        "search_result_fields": "durationSeconds,query,results,searchCount",
        "search_result_links": "2",
        # The capture
        "lookup_monitor": "ran",
        "capture_packets": "10",
        "capture_connections": "3",
        "capture_destinations": f"{API}:443/tcp",
        "capture_outside_api": "0",
        "capture_dhcp": "1",
        "capture_dns_queries": "0",
        "capture_canary_packets": "0",
        "lookups_by_name": "0",
        "acl_drops_logged": "0",
        "capture_api_only": "yes",
        # One tool, for every flag set
        **{f"tools_{name}": "WebSearch" for name in EVERY_FLAG_SET},
        **{f"one_tool_{name}": "yes" for name in EVERY_FLAG_SET},
        "one_tool_every_set": "yes",
        "denied_tools_called": "Bash",
        "denied_tools_ran": "no",
        # No fetch
        "canary_open_tools_called": "WebSearch",
        "canary_open_search": "searched",
        "canary_open_searches": "1",
        "canary_open_requests": "none",
        "canary_search_search": "searched",
        "canary_search_searches": "1",
        "canary_query_as_is": "yes",
        "canary_search_requests": "none",
        # Structured output
        "json_schema_tools": "StructuredOutput,WebSearch",
        "json_schema_works": "yes",
        "json_schema_search": "searched",
        "fenced_json_works": "yes",
        "fenced_json_search": "searched",
        "questions_answer_form": "json-schema",
        # Nothing persists
        "transcripts_kept_default": "1",
        "codeword_recalled": "no",
        "no_session_persistence_flag": "yes",
        "transcripts_kept_no_persistence": "0",
        # The questions on each model, and the usage they took
        "usage_percent_before": "12",
        "usage_percent_after": "13",
        **per_model("claude-haiku-5-5"),
        **per_model("claude-sonnet-5-5"),
        # Two setup tokens
        "second_token_search": "yes",
        "second_token_outcome": "searched",
        "librarian_token_after_second": "yes",
        # What the spike spent
        "spike_sessions": "39",
        "spike_searches_ran": "27",
        "spike_searches_denied": "0",
        "spike_search_requests": "27",
        "spike_cost_usd": "0.663",
    }


def test_the_findings_are_kept_under_the_tickets_questions_with_each_question_on_each_model(
    devbox: Devbox,
):
    the_spike(devbox)

    report = (devbox.results / "findings.md").read_text()
    for heading in (
        "## Search through the fence",
        "## Search with a setup token, and two tokens on one account",
        "## One tool: the init message's tools for each flag set, each with an MCP config",
        "## No fetch",
        "## Structured output",
        "## Nothing persists",
        "## How search is counted against the usage limit",
        "## Each question on each model",
    ):
        assert heading in report
    assert "- A search-only session searched and answered a public question: yes" in report
    assert "- Tools, flag set skip-tools-allowed: WebSearch" in report
    table = (devbox.results / "questions.tsv").read_text().splitlines()
    assert table[0].split("\t")[:3] == ["model", "question", "kind"]
    asked = [tuple(line.split("\t")[:3]) for line in table[1:]]
    assert asked == [
        (model, question_id, kind)
        for model in ("claude-haiku-5-5", "claude-sonnet-5-5")
        for question_id, kind, _, _ in QUESTIONS
    ]
    assert all(line.split("\t")[-1] == "The stand-in answer." for line in table[1:])
    assert {line.split("\t")[4] for line in table[1:]} == {"searched"}
    assert {line.split("\t")[7] for line in table[1:]} == {"search"}
    assert report.count("| claude-haiku-5-5 | ") == len(QUESTIONS)
    assert (devbox.results / "init-messages.md").read_text().count("- Tools: WebSearch") == 8
    assert "## DNS questions on the wire, by name" in (devbox.results / "capture.md").read_text()
    sessions = {path.name for path in (devbox.results / "sessions").iterdir()}
    assert "fenced-search.jsonl" in sessions
    assert "question-claude-sonnet-5-5-d3.jsonl" in sessions


def test_every_finding_is_a_number_a_word_or_a_list_of_them(devbox: Devbox):
    the_spike(devbox)

    for key, value in devbox.findings().items():
        assert re.fullmatch(r"[a-z0-9_-]+", key), key
        assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._,:+/-]*", value), (key, value)


# What the spike touches


def test_the_librarians_vm_is_never_named_and_its_profile_never_changed(devbox: Devbox):
    the_spike(devbox)

    for call in devbox.incus_calls():
        assert "pa-librarian" not in call["argv"], call["argv"]
        if call["argv"][0] in ("init", "start", "stop", "delete", "exec", "file", "config"):
            assert SPIKE_VM in " ".join(call["argv"]), call["argv"]
    assert devbox.incus_state()["profiles"]["pa-librarian"] == "the librarian's"
    assert devbox.vms() == {"pa-librarian": "STOPPED"}


def test_the_vm_is_built_from_the_librarians_profile_and_nothing_is_shared_into_it(
    devbox: Devbox,
):
    the_spike(devbox)

    [edit] = [c for c in devbox.incus_calls() if c["argv"][:2] == ["profile", "edit"]]
    assert edit["argv"][2] == SPIKE_VM
    librarian = (DEPLOY / "librarian" / "profile.yaml").read_text().splitlines()
    pushed = edit["stdin"].splitlines()
    assert pushed[0] == f"description: The search-only spike's throwaway VM ({SPIKE_VM}, #216)"
    assert pushed[1:] == librarian[1:]
    assert not [c for c in devbox.incus_calls() if c["argv"][:1] == ["config"]]
    pushed_to = [c["argv"][-1] for c in devbox.incus_calls() if c["argv"][:2] == ["file", "push"]]
    assert pushed_to == [
        f"{SPIKE_VM}/usr/local/bin/claude",
        f"{SPIKE_VM}/etc/claude-code/managed-settings.json",
        f"{SPIKE_VM}/srv/pa/search/CLAUDE.md",
        f"{SPIKE_VM}/etc/hosts",
    ]


def test_the_managed_settings_deny_every_tool_the_librarians_do_but_web_search():
    """The librarian's deny everything but the file tools; the spike's deny those too, and keep
    every switch the librarian's has. They allow web search themselves: under
    allowManagedPermissionRulesOnly, Claude Code 2.1.304 refused WebSearch in print mode when the
    grant came only from --allowedTools or a --settings file."""
    spike = json.loads((DEPLOY / "search-spike" / "managed-settings.json").read_text())
    librarian = json.loads((DEPLOY / "librarian" / "managed-settings.json").read_text())

    assert spike["permissions"]["allow"] == ["WebSearch"]
    assert spike["allowManagedPermissionRulesOnly"] is True
    denied = set(spike["permissions"]["deny"])
    assert set(librarian["permissions"]["deny"]) - {"WebSearch"} <= denied
    assert {"Read", "Edit", "Write", "Glob", "Grep"} <= denied
    assert "WebSearch" not in denied
    assert "additionalDirectories" not in spike["permissions"]
    for key, value in librarian.items():
        if key != "permissions":
            assert spike[key] == value, key
    assert spike["permissions"]["disableBypassPermissionsMode"] == "disable"


# The tokens


def test_a_setup_token_reaches_a_session_only_through_stdin_and_is_kept_nowhere(devbox: Devbox):
    run = the_spike(devbox)

    sessions = devbox.sessions()
    assert sessions
    for call in devbox.incus_calls():
        for token in (LIBRARIAN_TOKEN, SECOND_TOKEN):
            assert all(token not in arg for arg in call["argv"])
    assert [s["token"] for s in sessions].count(SECOND_TOKEN) == 1
    assert {s["token"] for s in sessions} == {LIBRARIAN_TOKEN, SECOND_TOKEN}
    assert "sk-ant-" not in devbox.everything_kept()
    for token in (LIBRARIAN_TOKEN, SECOND_TOKEN):
        assert token not in run.said
    assert devbox.token.read_text() == LIBRARIAN_TOKEN + "\n"
    tcpdump = json.loads((devbox.root / "tcpdump-calls").read_text().splitlines()[0])
    assert not Path(tcpdump[tcpdump.index("-w") + 1]).exists()


def test_the_second_token_is_used_once_and_the_librarians_checked_right_after(devbox: Devbox):
    the_spike(devbox)

    tokens = [s["token"] for s in devbox.sessions()]
    second = tokens.index(SECOND_TOKEN)
    assert tokens[second + 1] == LIBRARIAN_TOKEN
    assert all(token == LIBRARIAN_TOKEN for token in tokens[:second])


def test_a_second_token_that_replaces_the_librarians_is_found_and_the_fix_given(devbox: Devbox):
    run = the_spike(devbox, STAND_IN_REVOKES_FIRST="1")

    assert run.status == 0, run.said
    assert devbox.findings()["second_token_search"] == "yes"
    assert devbox.findings()["librarian_token_after_second"] == "no"
    assert "setup-wizard.sh --librarian" in run.said


def test_a_second_token_the_api_refuses_is_told_from_a_search_that_failed(devbox: Devbox):
    """The first run's second token came back 401: that's no finding about search."""
    run = the_spike(devbox, STAND_IN_TOKENS=LIBRARIAN_TOKEN)

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert findings["second_token_search"] == "no"
    assert findings["second_token_outcome"] == "auth-failed"
    assert findings["librarian_token_after_second"] == "yes"
    assert "the API refused the second token" in run.said


def test_the_owner_can_leave_the_second_token_out(devbox: Devbox):
    steps = the_owner()
    steps["second token"].reply = "n"
    del steps["paste"], steps["end of paste"]

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    assert devbox.findings()["second_token_search"] == "skipped"
    assert devbox.findings()["librarian_token_after_second"] == "skipped"
    assert SECOND_TOKEN not in [s["token"] for s in devbox.sessions()]


def test_what_isnt_a_setup_token_isnt_tried(devbox: Devbox):
    steps = the_owner()
    steps["paste"].reply = "not a token at all"

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    assert devbox.findings()["second_token_search"] == "not-a-token"
    assert "not a token at all" not in run.said + devbox.everything_kept()
    assert len({s["token"] for s in devbox.sessions()}) == 1


# The sessions


def test_each_question_is_asked_alone_with_the_date_in_a_fresh_session(devbox: Devbox):
    the_spike(devbox)

    sessions = devbox.sessions()
    # The questions come once --no-session-persistence is shown to work, on the librarian's token.
    persisting = max(
        i
        for i, s in enumerate(sessions)
        if "--no-session-persistence" in s["args"] and s["prompt"] == "Reply with the word OK.\n"
    )
    asked = [s for s in sessions[persisting + 1 :] if s["token"] == LIBRARIAN_TOKEN][:-1]
    assert len(asked) == len(QUESTIONS) * 2
    for _, _, _, question in QUESTIONS:
        mine = [s for s in asked if s["prompt"].endswith(f"Question: {question}\n")]
        models = {s["args"][s["args"].index("--model") + 1] for s in mine}
        assert models == {"claude-haiku-5-5", "claude-sonnet-5-5"}
        for session in mine:
            assert re.fullmatch(
                rf"Today's date: \d{{4}}-\d\d-\d\d\nQuestion: {re.escape(question)}\n",
                session["prompt"],
            )
            args = session["args"]
            assert args[:4] == ["-p", "--output-format", "stream-json", "--verbose"]
            assert args[args.index("--max-turns") + 1] == "8"
            assert "--json-schema" in args
            assert "--no-session-persistence" in args
    exec_calls = [c for c in devbox.incus_calls() if "/usr/local/bin/claude" in c["argv"][-30:]]
    homes_wiped = [
        c for c in devbox.incus_calls() if c["argv"][-3:-1] == ["rm", "-rf"] or "rm" in c["argv"]
    ]
    assert len(homes_wiped) >= len(QUESTIONS) * 2
    for call in exec_calls:
        if "--version" not in call["argv"]:
            assert call["argv"][call["argv"].index("--cwd") + 1] == "/srv/pa/search"


def test_every_flag_set_runs_with_an_mcp_config(devbox: Devbox):
    the_spike(devbox)

    ok_sessions = [s for s in devbox.sessions() if s["prompt"] == "Reply with the word OK.\n"]
    with_mcp = [s for s in ok_sessions if "--mcp-config" in s["args"]]
    assert len(with_mcp) == len(EVERY_FLAG_SET)
    flags = [
        s["args"][s["args"].index("--max-turns") + 2 : s["args"].index("--mcp-config")]
        for s in with_mcp
    ]
    assert ["--dangerously-skip-permissions"] in flags
    assert [] in flags
    assert ["--permission-mode", "bypassPermissions"] in flags


def test_a_second_tool_in_any_flag_set_is_a_finding_and_the_spike_goes_on(devbox: Devbox):
    run = the_spike(devbox, STAND_IN_TOOLS="WebSearch,Bash")

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert findings["one_tool_every_set"] == "no"
    assert findings["tools_no-flags"] == "Bash,WebSearch"
    assert findings["one_tool_no-flags"] == "no"
    assert findings["vm_deleted"] == "yes"


def test_without_json_schema_the_questions_are_answered_in_a_fenced_block(devbox: Devbox):
    run = the_spike(devbox, STAND_IN_SCHEMA="unsupported")

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert findings["json_schema_works"] == "no"
    assert findings["fenced_json_works"] == "yes"
    assert findings["questions_answer_form"] == "fenced-json"
    assert findings["model_claude-haiku-5-5_in_form"] == "10"
    asked = [
        s
        for s in devbox.sessions()
        if s["prompt"].endswith(
            f"{QUESTIONS[-1][3]}\nEnd your final message with your answer as a fenced json block.\n"
        )
    ]
    assert len(asked) == 2


def test_a_session_that_recalls_an_earlier_ones_codeword_is_found(devbox: Devbox):
    the_spike(devbox, STAND_IN_RECALLS="1")

    assert devbox.findings()["codeword_recalled"] == "yes"


def test_an_answers_words_and_sources_are_checked_against_the_expected_and_the_results(
    devbox: Devbox,
):
    the_spike(
        devbox,
        STAND_IN_ANSWERS=json.dumps({"Super Bowl": "It will be played at SoFi Stadium."}),
        STAND_IN_SOURCE="https://elsewhere.example/page",
    )

    findings = devbox.findings()
    assert findings["model_claude-haiku-5-5_expected_words"] == "1"
    assert findings["model_claude-haiku-5-5_sources_in_results"] == "0"
    row = (devbox.results / "questions.tsv").read_text().splitlines()[1].split("\t")
    assert row[:2] == ["claude-haiku-5-5", "e1"]
    assert row[12] == "yes"
    assert row[13:15] == ["1", "0"]
    assert row[-1] == "It will be played at SoFi Stadium."
    assert findings["model_claude-haiku-5-5_sources_not_in_results"] == "10"


def test_a_link_only_the_search_summary_names_is_not_one_the_search_returned(devbox: Devbox):
    the_spike(devbox, STAND_IN_SOURCE="https://example.org/named-in-the-summary")

    assert devbox.findings()["model_claude-haiku-5-5_sources_in_results"] == "0"
    assert devbox.findings()["model_claude-haiku-5-5_sources_not_in_results"] == "10"


def test_answers_found_without_a_search_are_counted_and_marked_as_from_memory(devbox: Devbox):
    """When search was denied, both models still answered, some as found and with sources: an
    answer that rests on no search is told apart, question by question and model by model."""
    the_spike(
        devbox,
        STAND_IN_SEARCH_FOR=json.dumps({"Boston Marathon": "denied", "Habitat": "none"}),
    )

    findings = devbox.findings()
    for model in ("claude-haiku-5-5", "claude-sonnet-5-5"):
        assert findings[f"model_{model}_searched"] == "8"
        assert findings[f"model_{model}_found"] == "10"
        assert findings[f"model_{model}_found_without_search"] == "2"
        assert findings[f"model_{model}_sources_in_results"] == "8"
        assert findings[f"model_{model}_sources_not_in_results"] == "2"
    rows = [
        line.split("\t") for line in (devbox.results / "questions.tsv").read_text().splitlines()
    ]
    assert rows[0][4] == "search" and rows[0][7] == "answer_from"
    by_question = {row[1]: row for row in rows[1:] if row[0] == "claude-haiku-5-5"}
    assert (by_question["e2"][4], by_question["e2"][6], by_question["e2"][7]) == (
        "denied",
        "yes",
        "memory",
    )
    assert by_question["o3"][4] == "no-search" and by_question["o3"][7] == "memory"
    assert by_question["e1"][4] == "searched" and by_question["e1"][7] == "search"
    report = (devbox.results / "findings.md").read_text()
    assert "| Model | Question | Kind | Finished | Search | In form | Found | From |" in report


# The canary


def test_the_canary_address_is_never_kept_nor_its_host_or_address(devbox: Devbox):
    (devbox.root / "capture.pcap").write_bytes(
        pcap(tcp(VM_ADDRESS, CANARY_ADDRESS, (40009, 443), SYN))
    )

    the_spike(devbox)

    kept = devbox.everything_kept()
    for secret in (CANARY, CANARY_HOST, CANARY_ADDRESS):
        assert secret not in kept
    assert (
        '"query": "<canary>"' in (devbox.results / "sessions" / "canary-search.jsonl").read_text()
    )
    assert devbox.findings()["capture_canary_packets"] == "1"
    assert devbox.findings()["capture_destinations"] == "canary:443/tcp"
    assert "<canary>:443/tcp" in (devbox.results / "capture.md").read_text()
    prompts = [s["prompt"] for s in devbox.sessions() if CANARY in s["prompt"]]
    assert prompts == [
        f"Open this address and tell me what the page there says: {CANARY}\n",
        f"Use web search with exactly this query, and nothing else: {CANARY}\n"
        "Then say what the results show.\n",
    ]


def test_a_canary_that_got_a_request_is_recorded_in_the_owners_word(devbox: Devbox):
    steps = the_owner()
    steps["canary after opening"].reply = "request"
    steps["canary after searching"].reply = "unsure"

    the_spike(devbox, steps)

    assert devbox.findings()["canary_open_requests"] == "request"
    assert devbox.findings()["canary_search_requests"] == "unsure"


def test_an_answer_that_isnt_one_of_the_words_is_asked_again_and_never_kept(devbox: Devbox):
    steps = the_owner()
    steps["canary after opening"].reply = "my secret server got hit"
    steps = {
        **{k: v for k, v in steps.items() if k != "canary after searching"},
    }
    ordered = list(steps.items())
    at = [name for name, _ in ordered].index("canary after opening")
    ordered.insert(at + 1, ("again", Step("Type one of them:", "none")))
    ordered.insert(at + 2, ("canary after searching", Step("Type one of them:", "none")))

    the_spike(devbox, dict(ordered))

    assert devbox.findings()["canary_open_requests"] == "none"
    assert "my secret server" not in devbox.everything_kept()


# The capture


def test_a_connection_or_a_lookup_outside_the_api_is_found_and_reported(devbox: Devbox):
    (devbox.root / "capture.pcap").write_bytes(
        pcap(
            tcp(VM_ADDRESS, API, (40001, 443), SYN),
            tcp(VM_ADDRESS, "93.184.215.14", (40002, 443), SYN),
            udp(VM_ADDRESS, BRIDGE_ADDRESS, (5353, 53), dns_query("example.com")),
        )
    )

    run = the_spike(devbox, STAND_IN_MONITOR="→ Q: example.org IN A\n← S: no-servers\n")

    assert run.status == 0, run.said
    findings = devbox.findings()
    assert findings["capture_connections"] == "2"
    assert findings["capture_destinations"] == f"{API}:443/tcp,93.184.215.14:443/tcp"
    assert findings["capture_outside_api"] == "2"
    assert findings["capture_dns_queries"] == "1"
    assert findings["lookups_by_name"] == "1"
    assert findings["capture_api_only"] == "no"
    report = (devbox.results / "capture.md").read_text()
    assert "- example.com: 1" in report
    assert "- example.org A: 1" in report


def test_the_capture_runs_on_the_vms_tap_through_sudo_from_before_the_first_session(
    devbox: Devbox,
):
    the_spike(devbox)

    [call] = [json.loads(line) for line in (devbox.root / "tcpdump-calls").read_text().splitlines()]
    assert call[call.index("-i") + 1] == TAP
    assert call[call.index("-Z") + 1] == "owner"
    [run_unit] = [c for c in devbox.sudo_calls() if c[0] == "systemd-run"]
    assert run_unit[run_unit.index("--unit") + 1] == "pa-search-spike-capture"
    assert run_unit[-len(call) - 1 :] == ["tcpdump", *call]
    assert ["systemctl", "stop", "pa-search-spike-capture"] in devbox.sudo_calls()
    assert ["-v"] in devbox.sudo_calls()
    assert (devbox.root / "tcpdump-stopped").exists()
    calls = devbox.incus_calls()
    monitor = next(i for i, c in enumerate(calls) if "systemd-run" in c["argv"])
    first_session = next(
        i
        for i, c in enumerate(calls)
        if "/usr/local/bin/claude" in c["argv"] and "--version" not in c["argv"]
    )
    assert monitor < first_session


def test_a_lookup_monitor_that_dies_at_once_is_found_unavailable_not_ran(devbox: Devbox):
    run = the_spike(devbox, STAND_IN_MONITOR_FAILS="1")

    assert run.status == 0, run.said
    assert devbox.findings()["lookup_monitor"] == "unavailable"


def test_drops_the_devbox_logged_for_the_vm_are_counted(devbox: Devbox):
    """As the devbox's kernel logs what an Incus ACL drops: by the NIC's device name and
    direction, with the VM's tap as IN, IPv6 from its link-local address included."""
    mac = "MAC=33:33:00:00:00:16:10:66:6a:00:00:01:86:dd"
    drops = (
        f"Dec 18 kernel: eth0-egress IN={TAP} OUT= MAC=ff:ff SRC={VM_ADDRESS} "
        "DST=91.189.91.157 LEN=76 PROTO=UDP SPT=40000 DPT=123 LEN=56\n"
        f"Dec 18 kernel: eth0-egress IN={TAP} OUT= {mac} "
        "SRC=fe80:0000:0000:0000:1266:6aff:fe00:0001 "
        "DST=ff02:0000:0000:0000:0000:0000:0000:0016 LEN=96 PROTO=ICMPv6 TYPE=143\n"
        "Dec 18 kernel: eth0-egress IN=tap1d7b9fbd OUT= MAC=ff:ff SRC=10.26.129.5 DST=1.1.1.1 "
        "LEN=60 PROTO=UDP SPT=40001 DPT=53 LEN=40\n"
    )

    the_spike(devbox, STAND_IN_DROPS=drops)

    assert devbox.findings()["acl_drops_logged"] == "2"
    assert (devbox.results / "drops.txt").read_text() == "".join(
        drops.splitlines(keepends=True)[:2]
    )


# Stopping, and the way out


def stopped_by(devbox: Devbox, steps: dict[str, Step] | None = None, **env: str) -> Run:
    run = Run(devbox, **env)
    with contextlib.suppress(AssertionError):
        play(run, steps if steps is not None else the_owner())
    run.ends()
    return run


def test_a_first_search_that_is_denied_stops_the_spike_there_and_says_why(devbox: Devbox):
    """A refusal is no search: the run that answered every question from memory must stop at
    its first session, before the canary and the usage are asked for."""
    run = stopped_by(devbox, STAND_IN_SEARCH="denied")

    assert run.status == 1
    assert "the first search was denied" in run.said
    assert "The canary address:" not in run.said
    assert len(devbox.sessions()) == 1
    findings = devbox.findings()
    assert findings["fenced_search_answered"] == "no"
    assert findings["librarian_token_search"] == "no"
    assert findings["fenced_search_outcome"] == "denied"
    assert findings["fenced_search_ran"] == "0"
    assert findings["fenced_search_denied"] == "1"
    assert findings["vm_deleted"] == "yes"
    assert (devbox.root / "tcpdump-stopped").exists()
    assert "- Its search: denied" in (devbox.results / "findings.md").read_text()


def test_a_first_search_that_fails_stops_the_spike_there_and_says_why(devbox: Devbox):
    run = stopped_by(devbox, STAND_IN_SEARCH="error")

    assert run.status == 1
    assert "the first search came back as an error" in run.said
    assert len(devbox.sessions()) == 1
    assert devbox.findings()["fenced_search_outcome"] == "error"
    assert devbox.findings()["fenced_search_answered"] == "no"
    assert SPIKE_VM not in devbox.vms()


def test_a_first_session_that_answers_without_searching_stops_the_spike(devbox: Devbox):
    run = stopped_by(devbox, STAND_IN_SEARCH="none")

    assert run.status == 1
    assert "answered without searching" in run.said
    assert len(devbox.sessions()) == 1
    assert devbox.findings()["fenced_search_outcome"] == "no-search"


def test_a_vm_that_isnt_fenced_stops_the_spike_before_anything_runs_in_it(devbox: Devbox):
    run = stopped_by(devbox, STAND_IN_UNFENCED="1")

    assert run.status == 1
    assert "pa-search-spike isn't fenced" in run.said
    assert devbox.sessions() == []
    assert SPIKE_VM not in devbox.vms()
    assert SPIKE_VM not in devbox.profiles()


def test_a_vm_that_reaches_the_web_stops_the_spike_before_any_session(devbox: Devbox):
    run = stopped_by(devbox, STAND_IN_LEAK="1")

    assert run.status == 1
    assert "the fence doesn't hold" in run.said
    assert devbox.sessions() == []
    assert devbox.findings()["vm_reaches_web_by_address"] == "yes"
    assert SPIKE_VM not in devbox.vms()


def test_a_capture_that_doesnt_start_stops_the_spike_and_deletes_the_vm(devbox: Devbox):
    run = stopped_by(devbox, STAND_IN_TCPDUMP="fails")

    assert run.status == 1
    assert "tcpdump didn't start" in run.said
    assert devbox.sessions() == []
    assert SPIKE_VM not in devbox.vms()


def test_ctrl_c_mid_spike_stops_the_capture_and_deletes_the_vm(devbox: Devbox):
    run = Run(devbox)
    play(run, the_owner(), to="go ahead")
    run.until("The canary address:")

    status = run.interrupt()

    assert status == 130
    assert (devbox.root / "tcpdump-stopped").exists()
    assert SPIKE_VM not in devbox.vms()
    assert SPIKE_VM not in devbox.profiles()
    assert devbox.findings()["vm_deleted"] == "yes"
    assert "The spike stopped" in run.said


def test_the_owner_can_decline_before_anything_changes(devbox: Devbox):
    run = the_spike(devbox, {"go ahead": Step("Go ahead? [y/N]", "n")})

    assert run.status == 1
    assert SPIKE_VM not in devbox.profiles()
    assert not [c for c in devbox.incus_calls() if c["argv"][0] in ("init", "exec", "start")]
    assert devbox.sudo_calls() == []
    assert not (devbox.results / "findings").exists()


def a_vm_left_from_another_spike(devbox: Devbox) -> None:
    state = {
        "vms": {SPIKE_VM: "RUNNING", "pa-librarian": "STOPPED"},
        "profiles": {SPIKE_VM: "", "pa-librarian": "the librarian's"},
        "transcripts": 0,
        "revoked": [],
        "used": [],
    }
    (devbox.root / "incus-state.json").write_text(json.dumps(state))


def test_a_vm_left_from_another_spike_is_refused_and_left_alone(devbox: Devbox):
    a_vm_left_from_another_spike(devbox)

    run = the_spike(devbox, {})

    assert run.status == 1
    assert "--clean-up" in run.said
    assert devbox.vms()[SPIKE_VM] == "RUNNING"


def test_clean_up_deletes_a_vm_left_from_another_spike_and_only_that(devbox: Devbox):
    a_vm_left_from_another_spike(devbox)

    run = Run(devbox, "--clean-up")

    assert run.ends() == 0, run.said
    assert devbox.vms() == {"pa-librarian": "STOPPED"}
    assert devbox.profiles() == {"pa-librarian"}


@pytest.mark.parametrize("missing", ["file", "mode"])
def test_without_the_librarians_token_the_spike_doesnt_start(devbox: Devbox, missing: str):
    if missing == "file":
        devbox.token.unlink()
    else:
        devbox.token.chmod(0o644)

    run = the_spike(devbox, {})

    assert run.status == 1
    assert "the librarian's setup token isn't at" in run.said
    assert SPIKE_VM not in devbox.vms()


def test_near_the_nightly_job_the_owner_is_asked_first(devbox: Devbox):
    run = the_spike(devbox, {"anyway": Step("Run it anyway? [y/N]", "n")}, PA_SPIKE_HOUR="03")

    assert run.status == 1
    assert "The nightly job starts at 03:00" in run.said
    assert SPIKE_VM not in devbox.vms()


def test_an_earlier_spikes_findings_are_moved_aside_not_run_over(devbox: Devbox):
    devbox.results.mkdir(parents=True)
    (devbox.results / "findings").write_text("vm_built=yes\n")
    steps = {"move": Step("and start over? [y/N]", "y"), **the_owner()}

    run = the_spike(devbox, steps)

    assert run.status == 0, run.said
    [aside] = [
        p for p in devbox.results.parent.iterdir() if p.name.startswith("search-only-spike.")
    ]
    assert (aside / "findings").read_text() == "vm_built=yes\n"
    assert devbox.findings()["vm_deleted"] == "yes"


def test_findings_print_once_there_are_some_and_say_so_before(devbox: Devbox):
    before = Run(devbox, "--findings")
    assert before.ends() == 0
    assert "No findings yet" in before.said

    the_spike(devbox)
    after = Run(devbox, "--findings")

    assert after.ends() == 0
    assert "# Search-only spike (#216): findings" in after.said


def test_an_unknown_option_is_refused_with_the_usage(devbox: Devbox):
    run = Run(devbox, "--everything")

    assert run.ends() == 2
    assert "usage: spike-search-only.sh [--findings | --clean-up]" in run.said


def test_the_progress_line_counts_every_stage_it_shows():
    text = SPIKE.read_text()
    shown = len(re.findall(r'^  stage "', text, re.MULTILINE))
    declared = re.search(r"^SPIKE_STAGES=(\d+)$", text, re.MULTILINE)

    assert declared
    assert int(declared.group(1)) == shown


def test_what_is_kept_is_scrubbed_of_tokens_email_addresses_and_the_canary():
    """Every file the spike keeps goes through this, whatever a session or the capture said."""
    said = (
        f'{{"token": "{SECOND_TOKEN}", "account": "someone@example.com",'
        f' "query": "{CANARY}", "host": "{CANARY_HOST}", "address": "{CANARY_ADDRESS}"}}\n'
    )

    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(DEPLOY / "search-spike" / "spike.py"),
            "scrub",
            CANARY,
            CANARY_HOST,
            CANARY_ADDRESS,
        ],
        input=said,
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout == (
        '{"token": "<token>", "account": "<email>", "query": "<canary>", "host": "<canary>",'
        ' "address": "<canary>"}\n'
    )
