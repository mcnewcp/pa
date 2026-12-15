#!/usr/bin/env bash
# Installs the schedules on the devbox (#98): pa-capture.service and its timer, every 15 minutes,
# and pa-nightly.service and its timer, overnight, as system units run as the devbox user
# (schedules/, rendered by lib.sh render_schedule_unit):
#
#   install-schedules.sh            install or update the units; enabled timers carry on with them
#   install-schedules.sh --enable   then enable and start both timers
#
# The services run this checkout's code (PA_BIN, the venv uv sync makes), so install from the
# checkout the devbox keeps. To install another checkout's units and keep the jobs on the code
# the devbox keeps, name that one: PA_JOBS_CHECKOUT=/path/to/kept/checkout install-schedules.sh.
# --enable refuses until the wiki is seeded: a capture cycle between the go-live backfill and the
# seed would be both replayed and offered again. Safe to re-run.
#
# The fence (#193): once vault.env names a view (PA_VAULT_VIEW), both services may write its
# folder of the vault copy, and nothing else there. Run this again after naming a view, renaming
# it, or taking it out: the units follow vault.env only when they're rendered.
set -euo pipefail
source "$(dirname "$0")/lib.sh"

enable=false
case ${1:-} in
  "") ;;
  --enable) enable=true ;;
  *) die "usage: install-schedules.sh [--enable]" ;;
esac
require_owner_env
# The checkout whose code the jobs run: this one, or the one PA_JOBS_CHECKOUT names, which runs
# its own venv's `pa`.
jobs_bin=$PA_BIN
if [[ $PA_JOBS_CHECKOUT != "$REPO_DIR" ]]; then
  [[ $PA_JOBS_CHECKOUT == /* ]] || die "PA_JOBS_CHECKOUT ($PA_JOBS_CHECKOUT) isn't an absolute path"
  for script in capture.sh nightly.sh; do
    [[ -x $PA_JOBS_CHECKOUT/deploy/home/$script ]] ||
      die "PA_JOBS_CHECKOUT ($PA_JOBS_CHECKOUT) isn't a checkout: it has no deploy/home/$script"
  done
  jobs_bin=$PA_JOBS_CHECKOUT/.venv/bin/pa
  log "the jobs run $PA_JOBS_CHECKOUT's code, confined as this checkout ($REPO_DIR) renders them"
fi
[[ -x $jobs_bin ]] || die "$jobs_bin is missing: run uv sync in $PA_JOBS_CHECKOUT"

# What the services may write must exist before they start: a missing path stays read-only.
mkdir -p "$PA_DATA_ROOT"/{inbox,l0,catalog,state,status} "$PA_RESTIC_CACHE"
touch "$PA_DATA_ROOT/pa.lock"
# The view's folder too, once vault.env names one (the fence, #193): the jobs can't make a folder
# in the vault copy themselves. A folder that won't do stops here, before anything is installed.
view=$(vault_view)
if [[ -n $view ]]; then
  [[ -d $PA_VAULT ]] ||
    die "vault.env names a view, and the vault copy ($PA_VAULT) is missing: run install-vault-sync.sh first"
  # Its own words if it fails: mkdir's would name the folder.
  mkdir -p "$PA_VAULT/$view" 2>/dev/null ||
    die "the view's folder can't be made in the vault copy ($PA_VAULT): is the copy the devbox user's to write?"
fi

changed=false
rendered=$(mktemp)
trap 'rm -f "$rendered"' EXIT
for unit in "${PA_SCHEDULE_UNITS[@]}"; do
  render_schedule_unit "$unit" >"$rendered"
  if ! cmp -s "$rendered" "$PA_SYSTEMD_DIR/$unit"; then
    sudo install -m 0644 "$rendered" "$PA_SYSTEMD_DIR/$unit"
    log "installed $PA_SYSTEMD_DIR/$unit"
    changed=true
  fi
done
if $changed; then sudo systemctl daemon-reload; fi

if $enable; then
  [[ -d $PA_WIKI_GIT ]] ||
    die "the wiki isn't seeded yet ($PA_WIKI_GIT is missing): backfill and seed it first"
  sudo systemctl enable --now "${PA_SCHEDULE_TIMERS[@]}"
fi
for timer in "${PA_SCHEDULE_TIMERS[@]}"; do
  if systemctl is-enabled --quiet "$timer"; then
    log "$timer is enabled"
  else
    log "$timer is installed but not enabled: install-schedules.sh --enable starts it"
  fi
done
