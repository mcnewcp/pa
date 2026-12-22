#!/usr/bin/env bash
# Usage: research.sh run
#        research.sh log
#
# Runs `pa research` on the devbox over the instance's data root, with this checkout's code and
# the instance's configuration (lib.sh job_environment), as the nightly job's research step runs:
#
# - run sends the questions waiting in the wiki to the research worker, its sessions in the
#   worker's VM (research-sandbox.sh), records what came back, and prints counts only. It sends
#   at most PA_RESEARCH_QUESTIONS_PER_NIGHT questions if the caller sets it, and otherwise the
#   nightly job's PA_QUESTIONS_PER_NIGHT (lib.sh): 0 while lookups are off, so it sends nothing.
#   `pa research run` itself isn't held to the deployment's cap: unset, it sends 5.
# - log prints the research log, every lookup with its question, searches, answer and sources.
#   That is real content: the owner's to read, never a development session's.
set -euo pipefail
source "$(dirname "$0")/lib.sh"

[[ $# == 1 && ($1 == run || $1 == log) ]] || die "usage: research.sh run | log"
job_environment
# Its own sandbox and token: a worker command from the environment could run claude elsewhere,
# and a worker's token (which lib.sh takes from the environment for the setup wizard's trial)
# on another account.
unset PA_RESEARCH_COMMAND PA_RESEARCH_TOKEN
export PA_RESEARCH_SANDBOX=$DEPLOY_DIR/research-sandbox.sh
export PA_RESEARCH_QUESTIONS_PER_NIGHT=${PA_RESEARCH_QUESTIONS_PER_NIGHT:-$PA_QUESTIONS_PER_NIGHT}
exec "$PA_BIN" research "$1"
