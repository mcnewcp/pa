#!/usr/bin/env bash
# Installs Claude Code and its managed settings in the research worker's VM, which never reaches
# the download host, as install-librarian-claude.sh does in the librarian's: the devbox fetches the
# release PA_RESEARCH_CLAUDE_VERSION pins into PA_CLAUDE_CACHE, checks the manifest's signature
# against Anthropic's key by its fingerprint and the binary against the manifest's checksum, and
# only then pushes the binary to /usr/local/bin/claude and the worker's managed settings
# (research/managed-settings.json: web search alone) to /etc/claude-code/, both owned by root. The
# VM is started for this and stopped after. update.sh --vm research snapshots the VM first, then
# runs this.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
select_vm research

install_fenced_claude "$PA_RESEARCH_CLAUDE_VERSION" "$PA_RESEARCH_MANAGED_SETTINGS"
