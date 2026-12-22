#!/usr/bin/env bash
# Runs the nightly job on the devbox over the instance's data root, with this checkout's code and
# the instance's configuration (lib.sh job_environment): one process holding the data root's lock
# throughout, which runs a capture cycle with reconciliation, the librarian run (its sessions in
# the librarian's VM, librarian-sandbox.sh), a dreaming run on the nights one is due (every
# PA_DREAMING_INTERVAL_DAYS days, lib.sh; 0 is never), the research step (up to
# PA_QUESTIONS_PER_NIGHT questions, lib.sh, each in the research worker's VM,
# research-sandbox.sh; 0 sends none), and the backup to the USB SSD's restic repository, each
# recorded in the status, and when the assistant's Claude login ends. It also steps the
# assistant's clock to the devbox's if it has drifted (lib.sh step_vm_clock). It skips if another
# job holds the lock. pa-nightly.service runs it overnight (pa-nightly.timer,
# install-schedules.sh); run it by hand too.
set -euo pipefail
source "$(dirname "$0")/lib.sh"

job_environment
# Its own sandboxes, token, backup repository and password file: a librarian or research worker
# command, a worker's token (which lib.sh takes from the environment for the setup wizard's
# trial), or restic variables from the environment could run claude elsewhere or on another
# account, or point the backup elsewhere.
unset PA_LIBRARIAN_COMMAND PA_RESEARCH_COMMAND PA_RESEARCH_TOKEN RESTIC_PASSWORD \
  RESTIC_PASSWORD_COMMAND RESTIC_REPOSITORY_FILE
export PA_LIBRARIAN_SANDBOX=$DEPLOY_DIR/librarian-sandbox.sh
export PA_RESEARCH_SANDBOX=$DEPLOY_DIR/research-sandbox.sh
# How often the job dreams, and how many questions its research step sends, are the
# deployment's to say (lib.sh), never the environment's: unset, `pa nightly` would dream weekly
# and send 5.
export PA_LIBRARIAN_DREAMING_INTERVAL_DAYS=$PA_DREAMING_INTERVAL_DAYS
export PA_RESEARCH_QUESTIONS_PER_NIGHT=$PA_QUESTIONS_PER_NIGHT
export RESTIC_REPOSITORY=$PA_BACKUP_REPOSITORY RESTIC_PASSWORD_FILE=$PA_BACKUP_PASSWORD_FILE
# systemd gives the job the system's PATH alone, and restic's release binary installs without
# sudo in ~/.local/bin: after the system's directories, so a packaged restic wins (#99).
export PATH=$PATH:$HOME/.local/bin
# When the assistant's login ends, for the status (#99): nothing when its VM doesn't answer.
if expires=$(assistant_login_expiry); then
  export PA_ASSISTANT_LOGIN_EXPIRES=$expires
else
  unset PA_ASSISTANT_LOGIN_EXPIRES
fi
# The assistant's VM reaches no time server (#135). A clock left as it is doesn't stop the job.
step_vm_clock || true
exec "$PA_BIN" nightly
