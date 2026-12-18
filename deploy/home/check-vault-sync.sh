#!/usr/bin/env bash
# Checks the vault copy on the devbox (#87, #193): the headless Sync client is at its pinned
# version on the pinned Node, running as a service, and set up in the mode vault.env expects
# (pull-only with no view named; two-way with conflicts merged with one); no VM is shared the copy
# or the client's state; the PA's jobs may write the view's folder and nothing else in the copy,
# as their units are installed; and the daily notes are arriving. It reports the copy and the
# view's folder by file counts and times only, never a name or a line of a file, nor the view's
# folder's own name, and never reads the client's log or the journal, which name notes. Exits
# non-zero if any check fails.
set -euo pipefail
source "$(dirname "$0")/lib.sh"

failed=0
pass() { printf '  PASS  %s\n' "$*"; }
fail() { printf '  FAIL  %s\n' "$*"; failed=1; }
skip() { printf '  SKIP  %s\n' "$*"; }

node=$PA_VAULT_SYNC_DIR/node/bin/node
client=$PA_VAULT_SYNC_DIR/node_modules/obsidian-headless/cli.js
runner=$PA_VAULT_SYNC_DIR/bin/pa-vault-sync

# counted DIR prints how many files DIR holds and when the newest changed (seconds since the
# epoch; 0 with none). Hidden files and folders are skipped by their own names: the copy itself
# sits under ~/.local. A folder the devbox user can't read is left out, unnamed.
counted() {
  find "$1" -mindepth 1 -name '.*' -prune -o -type f -printf '%T@\n' 2>/dev/null |
    sort -n | awk '{n++; last=$1} END {printf "%d %d\n", n, last}' || true
}

# changed SECONDS says when that was, and how long ago.
changed() { printf '%s, %d minutes ago' "$(date -d "@$1" '+%F %T %Z')" $((($(date +%s) - $1) / 60)); }

# The view's folder vault.env names: none, one, or one that won't do (lib.sh vault_view, which
# says why without printing it).
view="" view_problem=""
if ! view=$(vault_view 2>&1); then
  view_problem=${view#error: } view=""
fi

echo "The client is pinned:"
if [[ $("$node" --version 2>/dev/null || true) == "v$PA_NODE_VERSION" ]]; then
  pass "Node $PA_NODE_VERSION"
else
  fail "Node in $PA_VAULT_SYNC_DIR isn't $PA_NODE_VERSION (run install-vault-sync.sh)"
fi
if [[ $("$node" "$client" --version 2>/dev/null || true) == "$PA_VAULT_SYNC_VERSION" ]]; then
  pass "obsidian-headless $PA_VAULT_SYNC_VERSION"
else
  fail "the client isn't obsidian-headless $PA_VAULT_SYNC_VERSION (run install-vault-sync.sh)"
fi

echo "The vault copy syncs in the mode vault.env expects, as a service:"
[[ -z $view_problem ]] || fail "$view_problem"
# A move to a view that stopped part-way (lib.sh vault_view_held): the jobs publish nothing yet.
if vault_view_held; then
  fail "the view is held: the move to it isn't finished, so the jobs publish nothing (setup-wizard.sh --view carries it on, --view-back undoes it)"
fi
if [[ ! -x $runner ]]; then
  fail "$runner isn't installed (run install-vault-sync.sh)"
elif ! mode=$("$runner" check "$PA_VAULT" 2>&1); then
  # Why it's refused: the mode it syncs in, and the one expected.
  fail "$mode"
elif [[ -n $view ]]; then
  pass "$mode, as expected with a view named: what the jobs write in the view's folder reaches the owner's devices, and their marks on it come back"
elif [[ -z $view_problem ]]; then
  pass "$mode, as expected with no view named: nothing written here reaches the owner's devices"
else
  skip "$mode: whether that's the mode expected waits on a view's folder that will do"
fi
if systemctl is-enabled --quiet "$PA_VAULT_SYNC_UNIT"; then
  pass "$PA_VAULT_SYNC_UNIT starts at boot"
else
  fail "$PA_VAULT_SYNC_UNIT isn't enabled (install-vault-sync.sh --enable)"
fi
state=$(systemctl show "$PA_VAULT_SYNC_UNIT" -p ActiveState --value)
since=$(systemctl show "$PA_VAULT_SYNC_UNIT" -p ActiveEnterTimestamp --value)
restarts=$(systemctl show "$PA_VAULT_SYNC_UNIT" -p NRestarts --value)
if [[ $state == active ]]; then
  pass "$PA_VAULT_SYNC_UNIT is running, since $since, after $restarts restarts"
else
  fail "$PA_VAULT_SYNC_UNIT is $state, after $restarts restarts (the owner reads journalctl -u $PA_VAULT_SYNC_UNIT)"
fi
expected="$runner run $PA_VAULT"
if systemctl show "$PA_VAULT_SYNC_UNIT" -p ExecStart --value | grep -F "argv[]=$expected ;" >/dev/null; then
  pass "it runs $expected"
else
  fail "it doesn't run $expected (run install-vault-sync.sh)"
fi

echo "The copy and the client's state are the devbox user's, and no VM is shared them:"
for dir in "$PA_VAULT" "$PA_VAULT_SYNC_CONFIG"; do
  if [[ $(stat -c '%U %a' "$dir" 2>/dev/null) == "$USER 700" ]]; then
    pass "$dir is $USER's, mode 0700"
  else
    fail "$dir isn't $USER's with mode 0700 (run install-vault-sync.sh)"
  fi
done
if ! problems=$(incus query '/1.0/instances?recursion=1' | vault_share_problems); then
  fail "can't read the VMs' devices"
elif [[ -z $problems ]]; then
  pass "no VM is shared $PA_VAULT or $PA_VAULT_SYNC_CONFIG"
else
  while read -r problem; do fail "$problem"; done <<<"$problems"
fi

echo "The PA's jobs write the view's folder and nothing else in the vault copy:"
# Each service as installed: what it's granted in the copy must be what vault.env says, which is
# what install-schedules.sh would render now. A view named, renamed or taken out since the units
# were installed shows here.
if [[ -n $view_problem ]]; then
  skip "the view's folder vault.env names won't do: nothing to hold the units to"
else
  grant=$(vault_view_grant)
  for service in "${PA_SCHEDULE_UNITS[@]}"; do
    [[ $service == *.service ]] || continue
    if [[ ! -f $PA_SYSTEMD_DIR/$service ]]; then
      skip "$service isn't installed yet (install-schedules.sh)"
    elif [[ $(grep '^ReadWritePaths=' "$PA_SYSTEMD_DIR/$service" | grep -F -- "$PA_VAULT" || true) != "$grant" ]]; then
      fail "$service isn't fenced as vault.env says (run install-schedules.sh)"
    elif [[ -n $grant ]]; then
      pass "$service may write the view's folder and nothing else in the vault copy"
    else
      pass "$service may write nothing in the vault copy"
    fi
  done
fi

echo "The daily notes are arriving (counts and times only):"
read -r total newest_in_copy < <(counted "$PA_VAULT")
if [[ ! -f $PA_VAULT_ENV ]]; then
  fail "$PA_VAULT_ENV is missing (the wizard's sync stage writes it)"
else
  # shellcheck source=/dev/null # vault.env, written by the wizard
  source "$PA_VAULT_ENV"
  if [[ ${PA_VAULT_DIR:-} != "$PA_VAULT" ]]; then
    fail "$PA_VAULT_ENV doesn't point PA_VAULT_DIR at $PA_VAULT"
  fi
  daily=$PA_VAULT/${PA_VAULT_DAILY_NOTES:-}
  if [[ -z ${PA_VAULT_DAILY_NOTES:-} || ! -d $daily ]]; then
    fail "the daily-notes folder PA_VAULT_DAILY_NOTES names isn't in the copy (yet?)"
  else
    # The newest note's change time, and the note count, as the vault collector reads them.
    read -r count newest < <(find "$daily" -mindepth 1 -name '.*' -prune -o -type f -name '*.md' -printf '%T@\n' 2>/dev/null |
      sort -n | awk '{n++; last=$1} END {printf "%d %d\n", n, last}')
    if ((count > 0)); then
      pass "$count daily notes of $total files; the newest changed $(changed "$newest")"
    else
      fail "no daily notes in the daily-notes folder ($total files in the copy)"
    fi
  fi
fi

echo "The copy and the view's folder (counts and times only):"
if ((total > 0)); then
  pass "the copy holds $total files; the newest changed $(changed "$newest_in_copy")"
else
  fail "the copy holds no files"
fi
if [[ -n $view_problem ]]; then
  skip "the view's folder vault.env names won't do: nothing to count"
elif [[ -z $view ]]; then
  skip "no view is named"
elif [[ ! -d $PA_VAULT/$view ]]; then
  fail "the view's folder isn't in the copy (install-schedules.sh makes it)"
else
  read -r count newest < <(counted "$PA_VAULT/$view")
  if ((count > 0)); then
    pass "the view's folder holds $count files; the newest changed $(changed "$newest")"
  else
    pass "the view's folder holds no files yet"
  fi
fi

exit "$failed"
