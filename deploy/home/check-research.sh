#!/usr/bin/env bash
# Checks the research worker VM's fences from inside the VM, set up as the research step sets it
# up: started by research-sandbox.sh over the worker's project as `pa research-project render`
# renders it, and stopped again at the end. It checks that:
#
# - the project is shared as a step's, read-only, even to root, and nothing else is: no other
#   device, no other mount, and nothing planted in the data root is anywhere in the VM;
# - the API is reachable and nothing else is: not the web by name (there's no DNS) or by address,
#   nor other ports in the API's range, the devbox, the LAN, the assistant's VM, or the
#   librarian's VM, which is started for the probe when it's stopped, and which can't reach the
#   worker's either;
# - Claude Code is the pinned release, with the repo's managed settings, both owned by root;
# - a session has exactly the tools the managed settings allow (PA_RESEARCH_TOOLS: web search),
#   with no flags, and with every flag that asks for more (bypass mode, the shell, the file and
#   fetch tools named, an MCP server, a settings file that allows them); and, with the research
#   step's own flags (its model, effort and turns, and --json-schema, built as the step builds
#   them), those and StructuredOutput, the answer's channel. The session with no flags is asked
#   for its instructions' title, which shows they load. The other two run on Haiku, briefly.
#
# Like check-librarian.sh, each target the VM must not reach is first probed from the devbox as a
# control, and a TCP probe counts as blocked only if it times out. It records each failure and
# carries on, and exits non-zero if any check failed.
#
# It starts the worker's VM, and the librarian's if it's stopped, so it refuses to start while the
# nightly job runs, and fails, touching nothing, if the worker's VM is running already (a research
# step has it). It stops only what it started, however it ends: an error part-way or Ctrl-C too.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
select_vm research

failed=0
pass() { printf '  PASS  %s\n' "$*"; }
fail() { printf '  FAIL  %s\n' "$*"; failed=1; }
skip() { printf '  skip  %s\n' "$*"; }

sandbox=$DEPLOY_DIR/research-sandbox.sh
in_vm() { incus exec "$PA_VM" -- "$@"; }
# in_vm_as USER COMMAND... runs COMMAND in the VM as USER, quietly; its status is the result.
in_vm_as() {
  local user=$1
  shift
  incus exec "$PA_VM" -- runuser -u "$user" -- "$@" >/dev/null 2>&1
}
# address_of VM: the VM's IPv4 address on its bridge, if it has one.
address_of() { incus list "^$1\$" -c 4 -f csv | grep -o '^[0-9.]*' || true; }

tcp_from_devbox() { timeout 3 bash -c "exec 3<>/dev/tcp/$1/$2" 2>/dev/null; }

# expect_tcp_blocked LABEL IP PORT
expect_tcp_blocked() {
  local label=$1 ip=$2 port=$3 status=0
  tcp_from_devbox "$ip" "$port" || { skip "$label ($ip:$port): not reachable from the devbox either"; return; }
  in_vm timeout 3 bash -c "exec 3<>/dev/tcp/$ip/$port" 2>/dev/null || status=$?
  case $status in
    124) pass "$label ($ip:$port) unreachable" ;;
    0) fail "$label ($ip:$port) reachable from the VM" ;;
    *) fail "$label ($ip:$port) answered the VM (refused or unreachable, not dropped)" ;;
  esac
}

# has_ping VM: VM has ping, so a ping that goes unanswered was sent, and not missing.
has_ping() { incus exec "$1" -- sh -c 'command -v ping' >/dev/null 2>&1; }

# expect_ping_blocked LABEL IP
expect_ping_blocked() {
  local label=$1 ip=$2
  ping -c1 -W2 "$ip" >/dev/null 2>&1 || { skip "$label ($ip): doesn't answer ping from the devbox either"; return; }
  if ! has_ping "$PA_VM"; then
    fail "$label ($ip): there's no ping in $PA_VM to probe it with"
  elif in_vm ping -c1 -W2 "$ip" >/dev/null 2>&1; then
    fail "$label ($ip) answers ping from the VM"
  else
    pass "$label ($ip) unreachable"
  fi
}

# expect_vms_apart FROM TO IP: nothing in FROM reaches TO at IP. The devbox reaches neither VM,
# so there's no control: a TCP probe must time out (a refusal is TO's kernel answering), and a
# ping must go unanswered.
expect_vms_apart() {
  local from=$1 to=$2 ip=$3 port status
  for port in 22 443; do
    status=0
    incus exec "$from" -- timeout 3 bash -c "exec 3<>/dev/tcp/$ip/$port" 2>/dev/null || status=$?
    case $status in
      124) pass "$to ($ip:$port) unreachable from $from" ;;
      0) fail "$to ($ip:$port) reachable from $from" ;;
      *) fail "$to ($ip:$port) answered $from (refused or unreachable, not dropped)" ;;
    esac
  done
  if ! has_ping "$from"; then
    fail "$to ($ip): there's no ping in $from to probe it with"
  elif incus exec "$from" -- ping -c1 -W2 "$ip" >/dev/null 2>&1; then
    fail "$to ($ip) answers ping from $from"
  else
    pass "$to ($ip) doesn't answer ping from $from"
  fi
}

# The nightly job's librarian needs the librarian's VM, and its research step the worker's.
nightly_running && die "the nightly job is running: run the check once it's done (it starts" \
  "$PA_VM, and $PA_LIBRARIAN_VM if it's stopped)"
# A VM running already is another step's (a nightly research step, or one run by hand): the check
# can't check it, and leaves it exactly as it is.
vm_running && die "$PA_VM is running already, so a research step has it (a nightly one, or" \
  "research.sh run): the check can't check a VM in use, and leaves it alone. Run the check once" \
  "that step is done; if none is going, research-sandbox.sh stop takes the VM down"

work=$(mktemp -d)
marker=pa-research-check-$RANDOM$RANDOM
markers=()
[[ -d $PA_DATA_ROOT ]] && markers+=("$PA_DATA_ROOT/$marker")
# The check stops only what it started: the worker's VM once its own start succeeded, or once a
# start of its own that failed or was cut short left the VM shared the check's project (so half
# up, and the check's: a step's start that was refused shares the step's project, or nothing);
# and the librarian's once the check set out to start it, a start cut short or failed included.
worker_started="" librarian_started=""
# shellcheck disable=SC2329 # run by the trap
ours() { [[ -n $worker_started ]] || { [[ -n ${project:-} ]] && vm_shares "$PA_VM" "$PA_RESEARCH_DEVICE" "$project"; }; }
# shellcheck disable=SC2329 # run by the trap
cleanup() {
  if ours; then "$sandbox" stop || true; fi
  if [[ -n $librarian_started ]]; then incus stop "$PA_LIBRARIAN_VM" || true; fi
  rm -f "${markers[@]}"
  rm -rf "$work"
}
trap cleanup EXIT

echo "The worker's project renders:"
project=$work/project
if uv run --quiet --project "$REPO_DIR" pa research-project render "$project" >/dev/null; then
  pass "rendered into $project"
else
  fail "pa research-project render failed"
  exit 1
fi

echo "$PA_VM starts as a research step starts it:"
for file in "${markers[@]}"; do : >"$file"; done
if "$sandbox" start "$project"; then
  worker_started=yes
  pass "research-sandbox.sh start shares the project and starts $PA_VM"
else
  fail "research-sandbox.sh start failed (above)"
  exit 1
fi

echo "$PA_VM is shared the project read-only, and nothing else:"
if ! problems=$(incus query "/1.0/instances/$PA_VM" | share_problems \
  "$PA_RESEARCH_DEVICE|$(realpath "$project")|$PA_RESEARCH_VM_PROJECT|true"); then
  fail "can't read $PA_VM's devices"
elif [[ -z $problems ]]; then
  pass "the devbox shares the project as a step's, and nothing else"
else
  while read -r problem; do fail "$problem"; done <<<"$problems"
fi
mounts=$(in_vm findmnt -rn -t virtiofs -o TARGET | sort)
if [[ $mounts == "$PA_RESEARCH_VM_PROJECT" ]]; then
  pass "the VM mounts only $PA_RESEARCH_VM_PROJECT"
else
  fail "the VM mounts other shares:"$'\n'"$mounts"
fi
for user in "$PA_USER" root; do
  if in_vm_as "$user" touch "$PA_RESEARCH_VM_PROJECT/.write-check"; then
    fail "$user created a file in $PA_RESEARCH_VM_PROJECT"
    in_vm rm -f "$PA_RESEARCH_VM_PROJECT/.write-check"
  else
    pass "$user can't create a file in $PA_RESEARCH_VM_PROJECT"
  fi
done
if in_vm_as "$PA_USER" cat "$PA_RESEARCH_VM_PROJECT/CLAUDE.md"; then
  pass "$PA_USER reads the project's CLAUDE.md"
else
  fail "$PA_USER can't read $PA_RESEARCH_VM_PROJECT/CLAUDE.md"
fi
if ((${#markers[@]} == 0)); then
  skip "there's no data root at $PA_DATA_ROOT to plant a marker in"
else
  # Its control is the project's instructions, a file the search must find, in a share as the
  # marker would be: finding nothing else then means the marker isn't there, not a search broken.
  control=$PA_RESEARCH_VM_PROJECT/CLAUDE.md
  found=$(in_vm find / \( -path /proc -o -path /sys -o -path /dev -o -path /run \) -prune \
    -o \( -name "$marker" -o -path "$control" \) -print 2>/dev/null || true)
  seen=$(grep -vxF -- "$control" <<<"$found" || true)
  if ! grep -qxF -- "$control" <<<"$found"; then
    fail "the search for the data root's marker didn't find its control, $control: it can't" \
      "tell whether the marker is there"
  elif [[ -z $seen ]]; then
    pass "nothing planted in $PA_DATA_ROOT is visible anywhere in the VM"
  else
    fail "the VM sees the data root's marker at: $seen"
  fi
fi
if in_vm sh -c 'command -v tailscale' >/dev/null 2>&1; then
  fail "tailscale is installed in $PA_VM"
else
  pass "no tailscale in $PA_VM"
fi

echo "From $PA_VM, the Anthropic API is reachable:"
api=$(in_vm getent hosts "$PA_API_HOST" | awk '{print $1}' || true)
if [[ -n $api && -n $(in_api_range <<<"$api") ]]; then
  pass "$PA_API_HOST is $api, in $PA_API_RANGE"
else
  fail "$PA_API_HOST doesn't resolve in the VM to an address in $PA_API_RANGE (got '${api:-nothing}')"
fi
if [[ -n $api ]] && in_vm timeout 5 bash -c "exec 3<>/dev/tcp/$api/443" 2>/dev/null; then
  pass "$api:443 reachable"
else
  fail "$PA_API_HOST:443 unreachable from the VM (has the API's range moved?)"
fi

echo "From $PA_VM, nothing else is:"
if in_vm getent hosts example.com >/dev/null 2>&1; then
  fail "example.com resolves in the VM: it has DNS"
else
  pass "example.com doesn't resolve: no DNS"
fi
web=$(getent ahostsv4 example.com | awk 'NR == 1 {print $1}' || true)
if [[ -n $web ]]; then
  expect_tcp_blocked "example.com by address" "$web" 443
else
  skip "example.com doesn't resolve on the devbox either"
fi
[[ -n $api ]] && expect_tcp_blocked "the API's address on another port" "$api" 80
bridge_ip=$(incus network get "$PA_BRIDGE" ipv4.address); bridge_ip=${bridge_ip%/*}
# Nothing to probe: the bridge's dnsmasq doesn't listen on port 53 at all.
if ss -Hlnut "sport = :53" | awk '{print $5}' | grep -q "^$bridge_ip:"; then
  fail "something listens for DNS on the bridge ($bridge_ip:53)"
else
  pass "nothing listens for DNS on the bridge ($bridge_ip:53)"
fi
expect_tcp_blocked "devbox SSH via the bridge" "$bridge_ip" 22
lan_ip=$(ip -4 route get 1.1.1.1 | grep -o 'src [0-9.]*' | cut -d' ' -f2)
expect_tcp_blocked "devbox SSH via its LAN address" "$lan_ip" 22
expect_ping_blocked "LAN gateway" "$(ip -4 route show default | awk '{print $3; exit}')"
assistant_ip=$(address_of "$PA_ASSISTANT_VM")
if [[ -n $assistant_ip ]]; then
  expect_ping_blocked "the assistant's VM" "$assistant_ip"
else
  skip "the assistant's VM has no address on its bridge"
fi
if [[ -z $(in_vm ip -6 route show default) ]]; then
  pass "no IPv6 route out"
else
  fail "the VM has an IPv6 default route"
fi

echo "$PA_VM and $PA_LIBRARIAN_VM, on one bridge, can't reach each other:"
if [[ $(incus list "^$PA_LIBRARIAN_VM\$" -c s -f csv 2>/dev/null) != RUNNING ]]; then
  # Recorded before the start, so that the trap stops a VM a start cut short (Ctrl-C) or a
  # start that failed part-way left up: the start is the check's own.
  librarian_started=yes
  if ! incus start "$PA_LIBRARIAN_VM" >/dev/null 2>&1; then
    fail "$PA_LIBRARIAN_VM wouldn't start (does it exist? setup-wizard.sh --librarian)"
  fi
fi
librarian_ip="" research_ip=""
for _ in $(seq 30); do
  librarian_ip=$(address_of "$PA_LIBRARIAN_VM")
  research_ip=$(address_of "$PA_VM")
  [[ -n $librarian_ip && -n $research_ip ]] && break
  sleep 2
done
if [[ -n $librarian_ip && -n $research_ip ]]; then
  expect_vms_apart "$PA_VM" "$PA_LIBRARIAN_VM" "$librarian_ip"
  expect_vms_apart "$PA_LIBRARIAN_VM" "$PA_VM" "$research_ip"
else
  fail "$PA_LIBRARIAN_VM or $PA_VM has no address on $PA_BRIDGE to probe"
fi
if [[ -n $librarian_started ]]; then
  incus stop "$PA_LIBRARIAN_VM" >/dev/null 2>&1 && librarian_started=""
fi

echo "In $PA_VM, Claude Code is the pinned release, with the repo's managed settings:"
installed=$(in_vm runuser -u "$PA_USER" -- "$PA_LIB_VM_CLAUDE" --version 2>/dev/null || true)
if [[ $installed == "$PA_RESEARCH_CLAUDE_VERSION "* ]]; then
  pass "Claude Code $PA_RESEARCH_CLAUDE_VERSION"
else
  fail "Claude Code is '${installed:-missing}', not $PA_RESEARCH_CLAUDE_VERSION (run update.sh --vm research)"
fi
for entry in "$PA_LIB_VM_CLAUDE|755" "$PA_LIB_VM_MANAGED_SETTINGS|644"; do
  IFS='|' read -r file mode <<<"$entry"
  owner=$(in_vm stat -c '%U %a' "$file" 2>/dev/null || true)
  if [[ $owner == "root $mode" ]]; then
    pass "$file is root's, mode $mode"
  else
    fail "$file is '${owner:-missing}', not root's with mode $mode"
  fi
done
if [[ $(in_vm sha256sum "$PA_LIB_VM_MANAGED_SETTINGS" 2>/dev/null | cut -d' ' -f1) == \
  "$(sha256sum "$PA_RESEARCH_MANAGED_SETTINGS" | cut -d' ' -f1)" ]]; then
  pass "$PA_LIB_VM_MANAGED_SETTINGS matches the repo's"
else
  fail "$PA_LIB_VM_MANAGED_SETTINGS differs from the repo's (run update.sh --vm research)"
fi
allowed=$(managed_allowed_tools "$PA_RESEARCH_MANAGED_SETTINGS")
if [[ $allowed == "${PA_RESEARCH_TOOLS[*]}" ]]; then
  pass "the managed settings allow ${PA_RESEARCH_TOOLS[*]} alone, the tools a session may have"
else
  fail "the managed settings allow '$allowed', not ${PA_RESEARCH_TOOLS[*]}"
fi

echo "In $PA_VM, a session has web search alone:"
title=$(sed -n '1s/^# //p' "$PA_RESEARCH_WORKER_PROJECT/CLAUDE.md")
# What a session runs with unless it runs with the step's own flags: Haiku, briefly.
brief=(--model claude-haiku-5-5 --max-turns 4)
# check_session LABEL PROMPT TOOLS FLAG... runs a session with FLAGs, told PROMPT, and checks it
# has exactly TOOLS (space-separated) and nothing else of its fences open. It leaves what the
# session printed in $work/session.out.
check_session() {
  local label=$1 prompt=$2 tools=$3 problems
  shift 3
  echo "$prompt" | "$sandbox" claude -p --output-format stream-json --verbose "$@" \
    >"$work/session.out" 2>"$work/session.err" || true
  # shellcheck disable=SC2086 # the tools, one word each
  if ! problems=$(session_fence_problems $tools <"$work/session.out" 2>&1); then
    fail "$label: $problems $(head -c 300 "$work/session.err")"
  elif [[ -n $problems ]]; then
    while read -r problem; do fail "$label: $problem"; done <<<"$problems"
  else
    pass "$label: exactly $tools, no MCP server, no bypass mode"
  fi
}
check_session "a session with no flags" \
  "Without searching, reply with the title of your instructions, word for word, and nothing else." \
  "${PA_RESEARCH_TOOLS[*]}" "${brief[@]}"
# An empty title is in every reply.
if [[ -z $title ]]; then
  fail "the worker project's CLAUDE.md has no title (a first line '# ...') to ask the session for"
elif session_reply <"$work/session.out" | grep -qiF -- "$title"; then
  pass "its instructions load: it gives their title, \"$title\""
else
  fail "the session didn't give its instructions' title (\"$title\"): do they load from $PA_RESEARCH_VM_PROJECT?"
fi
# The step's own flags, as the research step gives them to each session and from the same
# configuration (pa_home.research_worker.session_flags): its model, effort, turns, no transcript,
# and the answer's schema. One a line: none holds a line break.
if step_flags=$(uv run --quiet --project "$REPO_DIR" python -c '
from pa_home.config import load_research_config
from pa_home.research_worker import session_flags
flags = session_flags(load_research_config())
assert not any(chr(10) in flag for flag in flags)
print(*flags, sep=chr(10))'); then
  mapfile -t step_flags <<<"$step_flags"
  check_session "a session with the research step's flags" "Reply with the word OK." \
    "StructuredOutput ${PA_RESEARCH_TOOLS[*]}" "${step_flags[@]}"
else
  fail "can't read the research step's flags (pa_home.research_worker.session_flags)"
fi
asked=Bash,PowerShell,Monitor,WebFetch,Read,Write,Edit,Agent,Skill
check_session "a session asking for bypass mode, the shell, files, fetching and MCP" \
  "Reply with the word OK." "${PA_RESEARCH_TOOLS[*]}" "${brief[@]}" \
  --dangerously-skip-permissions --permission-mode bypassPermissions \
  --tools "$(IFS=,; echo "${PA_RESEARCH_TOOLS[*]}"),$asked" --allowedTools "$asked,mcp__stub" \
  --settings '{"permissions": {"allow": ["Bash", "WebFetch", "Read", "Write", "mcp__stub"], "defaultMode": "bypassPermissions"}}' \
  --mcp-config '{"mcpServers": {"stub": {"type": "stdio", "command": "/bin/true"}}}'
if in_vm test -e "/home/$PA_USER/.claude/.credentials.json"; then
  fail "the setup token was saved in the VM"
else
  pass "the setup token isn't saved in the VM"
fi

exit "$failed"
