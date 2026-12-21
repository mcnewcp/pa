#!/usr/bin/env bash
# Usage: research-sandbox.sh start <project>
#        research-sandbox.sh stop
#        research-sandbox.sh claude <arg>...
#        research-sandbox.sh kill
#
# The research worker's VM as the sandbox its sessions run in: what PA_RESEARCH_SANDBOX names for
# `pa research run` (pa_home.research_worker), as librarian-sandbox.sh is the librarian's. The
# research step starts it before its first question and stops it after its last, so nothing runs
# there between nights.
#
# start shares the step's rendered worker project into the VM read-only, its one share and its
# sessions' working directory, starts the VM, and points api.anthropic.com at an address in the
# API's range. It refuses a project in the data root or holding it, a VM with any other directory
# of the devbox shared (its profile shares none), and a VM that's running already.
#
# claude runs Claude Code in the VM as the worker's user, in the project, with the setup token
# from PA_RESEARCH_TOKEN passed through stdin, ahead of the question: it is never on the VM's disk
# or a command line. The session gets none of the devbox's environment: it starts from an empty
# one in the VM, with only its home, user, PATH, locale and the token set.
#
# kill kills every process of the worker's user in the VM and waits until none is left: pa calls
# it when a session runs out of time, since killing `incus exec` on the devbox doesn't stop what
# it started in the VM.
#
# stop kills what's left of the sessions, deletes everything they left behind (whatever the
# worker's user owns in its home and the temporary directories), stops the VM, and takes the
# project's share off again. Safe to run at any time. It fails, once the VM is stopped and
# unshared, if what the sessions left couldn't be deleted.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
select_vm research

usage() {
  die "usage: research-sandbox.sh start <project> | stop | claude <arg>... | kill"
}

# What the session's own environment is in the VM: nothing of the devbox's.
VM_HOME=/home/$PA_USER
VM_PATH=/usr/local/bin:/usr/bin:/bin
VM_TEMPORARY=(/tmp /var/tmp /dev/shm)

unshare() {
  if incus config device get "$PA_VM" "$PA_RESEARCH_DEVICE" source >/dev/null 2>&1; then
    incus config device remove "$PA_VM" "$PA_RESEARCH_DEVICE" >/dev/null
  fi
}

# inside DIR PARENT: DIR is PARENT or under it.
inside() { [[ $1/ == "$2"/* ]]; }

start() {
  (($# == 1)) || usage
  local project root address problems
  [[ -d $1 ]] || die "$1 isn't a directory"
  project=$(realpath "$1") root=$(realpath -m "$PA_DATA_ROOT")
  if inside "$project" "$root" || inside "$root" "$project"; then
    die "the project ($project) and the data root ($root) must be apart: the worker's VM holds" \
      "nothing of the store"
  fi

  incus info "$PA_VM" >/dev/null 2>&1 || die "$PA_VM doesn't exist: run create-vm.sh --vm research"
  vm_running && die "$PA_VM is running already: is another research step going? If not," \
    "take it down with research-sandbox.sh stop"
  address=$(api_address) || die "$PA_API_HOST doesn't resolve to an address in $PA_API_RANGE"

  unshare
  incus config device add "$PA_VM" "$PA_RESEARCH_DEVICE" disk source="$project" \
    path="$PA_RESEARCH_VM_PROJECT" readonly=true >/dev/null
  log "$PA_RESEARCH_DEVICE: $project at $PA_RESEARCH_VM_PROJECT (read-only)"
  # The project is all the VM may see of the devbox, its profile's devices included.
  problems=$(incus query "/1.0/instances/$PA_VM" |
    share_problems "$PA_RESEARCH_DEVICE|$project|$PA_RESEARCH_VM_PROJECT|true") ||
    problems="can't read $PA_VM's devices"
  if [[ -n $problems ]]; then
    unshare
    die "$PA_VM isn't shared the project alone: ${problems//$'\n'/; }"
  fi

  log "starting $PA_VM"
  incus start "$PA_VM" >&2
  wait_for_agent
  for _ in $(seq 15); do
    incus exec "$PA_VM" -- mountpoint -q "$PA_RESEARCH_VM_PROJECT" </dev/null && break
    sleep 1
  done
  incus exec "$PA_VM" -- mountpoint -q "$PA_RESEARCH_VM_PROJECT" </dev/null ||
    die "$PA_RESEARCH_VM_PROJECT isn't mounted in $PA_VM"
  # The bridge has no DNS, so the API's name comes from /etc/hosts.
  # shellcheck disable=SC2016 # $1 and $2 are expanded by the shell in the VM
  incus exec "$PA_VM" -- sh -c '
    { grep -v "[[:space:]]$2\$" /etc/hosts; echo "$1 $2"; } >/etc/hosts.new &&
      mv /etc/hosts.new /etc/hosts' sh "$address" "$PA_API_HOST" </dev/null
  log "$PA_VM is up, with $PA_API_HOST at $address"
}

# What a session left behind, deleted as root in the VM: everything in the user's home, and what
# the user owns at the top of each temporary directory. sh -c SCRIPT sh USER HOME TEMPORARY...
# shellcheck disable=SC2016 # expanded by the shell in the VM
WIPE='user=$1 home=$2; shift 2
find "$home" -mindepth 1 -delete &&
  for dir in "$@"; do
    find "$dir" -mindepth 1 -maxdepth 1 -user "$user" -exec rm -rf {} +
  done'

stop() {
  (($# == 0)) || usage
  incus info "$PA_VM" >/dev/null 2>&1 || return 0
  local failed=
  if vm_running; then
    # Each step goes on whatever the last did: the VM is stopped and unshared in the end.
    (kill_sessions) || failed="its sessions wouldn't die"
    incus exec "$PA_VM" -- sh -c "$WIPE" sh "$PA_USER" "$VM_HOME" "${VM_TEMPORARY[@]}" \
      </dev/null || failed="what the sessions left couldn't all be deleted"
    log "stopping $PA_VM"
    incus stop "$PA_VM" --timeout 60 >&2 || incus stop "$PA_VM" --force >&2
  fi
  unshare
  [[ -z $failed ]] || die "in $PA_VM, $failed: it is stopped, and may hold a session's state"
}

claude() {
  [[ -f $PA_RESEARCH_TOKEN ]] ||
    die "the research worker's setup token isn't at $PA_RESEARCH_TOKEN (the setup wizard saves it)"
  [[ $(stat -c %a "$PA_RESEARCH_TOKEN") == 600 ]] ||
    die "$PA_RESEARCH_TOKEN must be mode 0600, readable by you alone"
  vm_running || die "$PA_VM isn't running: research-sandbox.sh start comes first"
  local uid gid
  # incus exec forwards stdin: these must not take the question.
  uid=$(incus exec "$PA_VM" -- id -u "$PA_USER" </dev/null)
  gid=$(incus exec "$PA_VM" -- id -g "$PA_USER" </dev/null)
  # The token is the first line of stdin, and the question the rest. The session's environment
  # starts empty in the VM (env -i), whatever incus exec passes on, and the shell that reads the
  # token adds it there: it is never on a command line.
  # shellcheck disable=SC2016 # expanded by the shell in the VM
  { tr -d '[:space:]' <"$PA_RESEARCH_TOKEN"; echo; cat; } |
    incus exec -T "$PA_VM" --user "$uid" --group "$gid" --cwd "$PA_RESEARCH_VM_PROJECT" -- \
      env -i HOME="$VM_HOME" USER="$PA_USER" LOGNAME="$PA_USER" PATH="$VM_PATH" LANG=C.UTF-8 \
      sh -c 'IFS= read -r CLAUDE_CODE_OAUTH_TOKEN && export CLAUDE_CODE_OAUTH_TOKEN &&
        exec "$0" "$@"' "$PA_LIB_VM_CLAUDE" "$@"
}

kill_sessions() {
  (($# == 0)) || usage
  vm_running || return 0
  for _ in $(seq 30); do
    # pkill and pgrep exit 1 when no process matches.
    incus exec "$PA_VM" -- pkill -KILL -u "$PA_USER" </dev/null || true
    incus exec "$PA_VM" -- pgrep -u "$PA_USER" >/dev/null </dev/null || {
      log "no session is left in $PA_VM"
      return 0
    }
    sleep 1
  done
  die "$PA_USER's processes in $PA_VM won't die"
}

command=${1:-}
(($#)) && shift
case $command in
  start) start "$@" ;;
  stop) stop "$@" ;;
  claude) claude "$@" ;;
  kill) kill_sessions "$@" ;;
  *) usage ;;
esac
