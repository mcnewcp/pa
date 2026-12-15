#!/usr/bin/env bash
# Usage: view.sh publish
#        view.sh probe-fence
#
# The wiki view in the owner's vault (ADR-0011), by hand, with this checkout's code.
#
# publish publishes the wiki into the view's folder of the vault copy once, with the instance's
# configuration (lib.sh job_environment), as the end of a capture cycle does: `pa view publish`,
# under the data root's lock. It prints counts only, and skips if another job holds the lock. It
# refuses while vault.env holds the view back (a move under way: setup-wizard.sh --view).
#
# Run from a terminal it is NOT fenced: it runs as the devbox user, who can write the whole vault
# copy, and the copy syncs two-way. The fence is the units' (install-schedules.sh). A fenced
# publish is the end of a capture cycle: sudo systemctl start pa-capture.service.
#
# probe-fence is what the wizard's fenced unit runs to prove the fence before the copy goes
# two-way: confined as the capture unit is installed, it writes one file in the view's folder
# and tries one outside it, at the root of the copy. Both are hidden, which the Sync client
# carries nowhere, and neither is left behind. It prints nothing. Its exit status is 0 when it
# wrote inside and was refused outside as a read-only filesystem refuses, and otherwise 64 plus
# 1 (it couldn't write inside), 2 (it wrote outside: no fence), 4 (it was stopped outside by
# something else, which proves nothing of the fence). Run from a terminal it shows no fence (66).
set -euo pipefail
source "$(dirname "$0")/lib.sh"

usage() { printf 'usage: view.sh publish | view.sh probe-fence\n' >&2; exit 2; }

(($# == 1)) || usage
case $1 in
  publish)
    ! vault_view_held ||
      die "the view is held: the move to it isn't finished (setup-wizard.sh --view carries it on, --view-back undoes it)"
    job_environment
    exec "$PA_BIN" view publish
    ;;
  probe-fence)
    view=$(vault_view)
    [[ -n $view ]] || die "$PA_VAULT_ENV names no view: there is no fence to probe"
    exec python3 -I -c '
import errno
import os
import sys

vault, view = sys.argv[1:3]
NAME = ".pa-fence-probe"
WROTE_NOTHING_INSIDE, WROTE_OUTSIDE, FAILED_OUTSIDE_OTHERWISE = 1, 2, 4
wrong = 0
inside = os.path.join(vault, view, NAME)
try:
    with open(inside, "w", encoding="utf-8") as out:
        out.write("Written on the devbox by the PA to test its fence. Safe to delete.\n")
    os.unlink(inside)
except OSError:
    wrong |= WROTE_NOTHING_INSIDE
outside = os.path.join(vault, NAME)
try:
    os.close(os.open(outside, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
except OSError as error:
    # The fence makes the copy a read-only filesystem. Any other refusal is not the fence.
    if error.errno != errno.EROFS:
        wrong |= FAILED_OUTSIDE_OTHERWISE
else:
    os.unlink(outside)
    wrong |= WROTE_OUTSIDE
sys.exit(64 + wrong if wrong else 0)
' "$PA_VAULT" "$view"
    ;;
  *) usage ;;
esac
