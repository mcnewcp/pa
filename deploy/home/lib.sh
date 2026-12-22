# Shared names and helpers for the deploy scripts. Source it; don't run it.
# The names are used by the scripts that source this; sudo incus means the binary.
# shellcheck shell=bash disable=SC2034,SC2032,SC2033

# The devbox runs three VMs: the assistant's (pa-home), the librarian's (pa-librarian), and the
# research worker's (pa-research), which holds nothing of the store. PA_VM, PA_PROFILE, PA_BRIDGE,
# PA_ACL and PA_USER name the one a script works on: the assistant's, unless the script takes --vm
# and is given another (take_vm_option).
#
# Every VM is fenced alike (#91, docs/research/assistant-fences-spike.md): no Tailscale, a bridge
# with no DNS (its dnsmasq serves DHCP only), the assistant's of its own and the librarian's shared
# with the research worker, and an Incus ACL on the NIC that lets out TCP 443 to the Anthropic
# API's published inbound range and drops everything else, both ways.
# PA_ASSISTANT_VM can name another VM, for a throwaway rebuild beside the live one.
PA_LIVE_ASSISTANT_VM=pa-home
PA_ASSISTANT_VM=${PA_ASSISTANT_VM:-$PA_LIVE_ASSISTANT_VM}
# Where install-firewall.sh installs the bridge rules, and where the devbox's system units go
# (overridable for the tests).
PA_INSTALLED_FIREWALL=${PA_INSTALLED_FIREWALL:-/etc/pa/pa-vm.nft}
PA_SYSTEMD_DIR=${PA_SYSTEMD_DIR:-/etc/systemd/system}
PA_ASSISTANT_PROFILE=pa
PA_ASSISTANT_BRIDGE=pabr0
PA_ASSISTANT_ACL=pa-home-egress
PA_ASSISTANT_USER=assistant
# The assistant's VM is built on this bridge, open to the internet (but nothing of the owner's),
# so cloud-init can refresh the OS and install its packages. fence-vm.sh moves it onto its own
# bridge before any share or credential is given it (mount-store.sh refuses an unfenced VM).
PA_BUILD_BRIDGE=pabuild0
PA_VM=$PA_ASSISTANT_VM
PA_PROFILE=$PA_ASSISTANT_PROFILE
PA_POOL=pa
PA_POOL_SIZE=120GiB
PA_BRIDGE=$PA_ASSISTANT_BRIDGE
PA_ACL=$PA_ASSISTANT_ACL
PA_IMAGE=images:ubuntu/26.04/cloud
PA_USER=$PA_ASSISTANT_USER
PA_VM_ROLE=assistant
# The code in the assistant's VM, and the venv its hooks run with: root's, and read-only to the
# assistant (#92). uv itself is root's too, the devbox's own, pushed in. The VM reaches no index
# or git host (#91), so update.sh pushes the code as a git bundle and its dependencies as a
# wheelhouse (a uv cache), both removed once installed, and the venv runs on the VM's own Python.
PA_REPO_DIR=/opt/pa
PA_VM_UV=/usr/local/bin/uv
PA_VM_SYSTEM_PYTHON=/usr/bin/python3
PA_VM_HOOK_PYTHON=$PA_REPO_DIR/.venv/bin/python
PA_VM_BUNDLE=/var/cache/pa/pa.bundle
PA_VM_WHEELHOUSE=/var/cache/pa/wheelhouse
# Where uv put interpreters it downloaded before #91; the isolation check still holds it to root.
PA_VM_PYTHON_DIR=/opt/pa-python

# The librarian's VM, fenced as the assistant's (docs/research/librarian-sandbox-spike.md).
PA_LIBRARIAN_VM=pa-librarian
PA_LIBRARIAN_PROFILE=pa-librarian
PA_LIBRARIAN_BRIDGE=palib0
PA_LIBRARIAN_ACL=pa-librarian-egress
PA_LIBRARIAN_USER=librarian
# https://platform.claude.com/docs/en/api/ip-addresses. The check fails if it ever moves.
PA_API_HOST=api.anthropic.com
PA_API_RANGE=160.79.104.0/23
# The names the assistant's VM is pinned (pin-hosts.sh), since its bridge has no DNS either: the
# API, which its sessions and Remote Control use, and the host of the login's OAuth exchange and
# every token refresh (docs/research/assistant-fences-spike.md). Both resolve into PA_API_RANGE.
PA_VM_PINNED_HOSTS=("$PA_API_HOST" platform.claude.com)
# Claude Code in the librarian's VM: a pinned release, downloaded and verified on the devbox (its
# manifest's signature, by Anthropic's key, and the binary's checksum) and pushed in by
# update.sh --vm librarian. Bump it deliberately: a new release can add tools.
PA_LIBRARIAN_CLAUDE_VERSION=2.1.304
PA_CLAUDE_RELEASES=https://downloads.claude.ai/claude-code-releases
PA_CLAUDE_KEY_URL=https://downloads.claude.ai/keys/claude-code.asc
PA_CLAUDE_KEY_FINGERPRINT=31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE
PA_CLAUDE_CACHE=$HOME/.cache/pa/claude-code
PA_LIB_VM_CLAUDE=/usr/local/bin/claude
# Its managed settings: every tool but the file tools denied, bypass mode locked out, and memory,
# connectors, nonessential traffic and updates off.
PA_LIB_VM_MANAGED_SETTINGS=/etc/claude-code/managed-settings.json
# The setup token the librarian's sessions run on (claude setup-token). It stays on the devbox,
# mode 0600, and reaches each session through stdin, never the VM's disk or a command line.
PA_LIBRARIAN_TOKEN=$HOME/.config/pa/librarian.token
# The PA's own configuration on the devbox: its tokens, passwords and settings, never shared.
PA_CONFIG_DIR=$HOME/.config/pa

# The research worker's VM (spec #184, docs/research/search-only-spike.md): built by the
# librarian VM's recipe, its own instance on the librarian's bridge behind the librarian's ACL,
# started for the research step and stopped after it (research-sandbox.sh). Nothing is shared
# into it but the rendered worker project, read-only, for a step. Its managed settings leave its
# sessions web search alone.
PA_RESEARCH_VM=pa-research
PA_RESEARCH_PROFILE=pa-research
PA_RESEARCH_USER=research
# Its Claude Code, pinned apart from the librarian's: every fact of the spike was seen on this
# release, and the search tool's input differed on a later one. A bump re-runs the worker's check.
PA_RESEARCH_CLAUDE_VERSION=2.1.304
# The setup token the worker's sessions run on, as the librarian's reach theirs. The worker
# shares the librarian's: a second token on the account was refused in the spike, and was never
# shown to work. Point this at a token of the worker's own once one is. The setup wizard sets it
# for a session on a token it's trying, before the token takes its place.
PA_RESEARCH_TOKEN=${PA_RESEARCH_TOKEN:-$PA_LIBRARIAN_TOKEN}

# Gmail's capture (gmail.sh): the OAuth client from the owner's own Cloud project (a Desktop app
# client, published "In production" and unverified) and the read-only token `pa gmail auth`
# saves. Both stay on the devbox, mode 0600, never in the store or the repository. The consent's
# loopback redirect comes to this port, forwarded over SSH from the machine with the browser.
PA_GMAIL_CLIENT=$HOME/.config/pa/gmail-client.json
PA_GMAIL_TOKEN=$HOME/.config/pa/gmail-token.json
PA_GMAIL_AUTH_PORT=8765

# iCloud Calendar's capture (calendar.sh, #97): an app-specific password for the owner's Apple ID
# (never the Apple ID password), mode 0600, and icloud.env, which names the Apple ID and the
# calendars to capture (PA_ICLOUD_USERNAME, PA_ICLOUD_CALENDARS); the wizard writes both. They
# stay on the devbox, never in the store or the repository.
PA_ICLOUD_PASSWORD_FILE=$HOME/.config/pa/icloud-app-password
PA_ICLOUD_ENV=$HOME/.config/pa/icloud.env

# The instance's data root on the devbox: v0.13's, holding the owner's real mail, calendars,
# notes and chats. It starts empty (create-data-root.sh), mode 0700, and owner.env holds the
# instance owner, whom the owner names in the wizard (setup-wizard.sh --owner). Never seeded from
# a synthetic corpus: seed-data-root.sh refuses it. PA_DATA_ROOT can name another data root, for
# the scripts run over the synthetic one.
PA_REAL_DATA_ROOT=$HOME/.local/share/pa-home
PA_DATA_ROOT=${PA_DATA_ROOT:-$PA_REAL_DATA_ROOT}
PA_OWNER_ENV=$PA_DATA_ROOT/owner.env
# The synthetic data root v0.11 and v0.12 ran on, seeded from a frozen corpus, with the corpus's
# fictional owner. The go-live takes the assistant's VM off it (setup-wizard.sh --go-live), and
# retire-data-root.sh removes it once the real one has run a night. Only a data root named like
# it (pa-home-synthetic, or pa-home-synthetic-<anything>) is ever seeded or retired.
PA_SYNTHETIC_DATA_ROOT=$HOME/.local/share/pa-home-synthetic
PA_SYNTHETIC_PREFIX=pa-home-synthetic
# Real-data evals' private files (DataRoot.evals): run directories from runs over a cut
# (evals/runs/), and drafts of the real-data eval set with the owner's notes
# (evals/drafts/<cut>/). The nightly backup takes it whole.
PA_EVALS=$PA_DATA_ROOT/evals
# The private diagnoses directory (DataRoot.diagnoses, ADR-0010): a directory per diagnosis,
# holding its referral, what the diagnostician's session left (the private analysis and the
# unchecked findings), and the release check's notes. Mode 0700, files 0600. diagnose.sh holds a
# lock on the directory itself while it runs, so one diagnosis runs at a time. The nightly backup
# takes it whole.
PA_DIAGNOSES=$PA_DATA_ROOT/diagnoses
# The research log (DataRoot.research_log): every lookup sent to the web, with what came back.
# Real content, mode 0700, files 0600, and shared with no VM (check-store.sh): neither the
# librarian nor the assistant reads a lookup's sources or what it searched. The nightly backup
# takes it whole, and a cut takes a copy (research-log/ in the cut), which stays on the devbox
# too (push_cut).
PA_RESEARCH_LOG=$PA_DATA_ROOT/research-log
# Where a failed librarian run, dreaming run or research recording keeps its whole error
# (DataRoot.run_errors): it quotes pages and lint findings, so it's real content, files 0600.
PA_RUN_ERRORS=$PA_DATA_ROOT/run-errors
# Where a diagnosis's checked findings are released for a development session to read
# (pa_home.config.load_released_directory): outside this checkout and the data root. A leading
# ~/ is the home directory, as that reads it.
PA_RELEASED=${PA_RELEASED_DIR:-$HOME/.local/share/pa-released}
PA_RELEASED=${PA_RELEASED/#\~\//$HOME/}
# The parts of it the VM sees.
PA_L0=$PA_DATA_ROOT/l0
PA_CHAT_INBOX=$PA_DATA_ROOT/inbox/assistant_chat
# The wiki's working tree; its git directory (wiki.git beside it) is never shared.
PA_WIKI=$PA_DATA_ROOT/wiki
# The status file's directory (DataRoot.status): the file is replaced by a rename, so the VM is
# shared the directory, never the file.
PA_STATUS=$PA_DATA_ROOT/status
PA_WIKI_GIT=$PA_DATA_ROOT/wiki.git
# The librarian's VM writes the wiki as its own user and as it likes, so the wiki is a
# filesystem of its own too, like the inbox directory (install-wiki.sh). So is the directory
# replays build their wikis in (pa librarian replay), for eval wikis and rebuilds.
PA_WIKI_IMAGE=$PA_DATA_ROOT/wiki.img
PA_WIKI_SIZE=1G
PA_REPLAYS=$PA_DATA_ROOT/replays
PA_REPLAYS_IMAGE=$PA_DATA_ROOT/replays.img
PA_REPLAYS_SIZE=4G
# The inbox directory is a filesystem of its own, loop-mounted from this image
# (install-chat-inbox.sh).
PA_CHAT_INBOX_IMAGE=$PA_DATA_ROOT/chat-inbox.img
PA_CHAT_INBOX_SIZE=1G
# What it's mounted with (and the wiki's and the replays' filesystems too), so nothing a VM
# writes there runs, runs setuid, or acts as a device.
PA_CHAT_INBOX_FLAGS=(nosuid nodev noexec)
PA_OWN_FILESYSTEM_FLAGS=("${PA_CHAT_INBOX_FLAGS[@]}")

# The vault copy (#87): Obsidian's headless Sync client keeps the owner's vault here for the vault
# collector to read: pull-only, until a view is named. It's outside the data root, no VM is
# shared it, and nothing in the PA writes it but the view's folder. vault.env tells the capture
# cycle where it is and which folder holds the daily notes (PA_VAULT_DIR, PA_VAULT_DAILY_NOTES);
# the wizard writes it.
#
# The view's folder (#193): vault.env may also name one folder of the copy, relative to it, as
# the wiki view (PA_VAULT_VIEW, beside the daily-notes folder; vault_view reads it). Unset means
# there is no view. With one named, the copy must sync two-way with conflicts merged (the Sync
# wrapper refuses anything else), and the capture and nightly units may write that folder and
# nothing else in the copy (vault_view_grant): the fence. `setup-wizard.sh --view` names it
# (#206), and holds it back until the first two-way pass is checked (vault_view_held).
PA_VAULT=$HOME/.local/share/pa-vault
PA_VAULT_ENV=$HOME/.config/pa/vault.env
# The client is a pinned release: vault-sync/package.json pins it, and its lockfile pins every
# dependency with its checksum. It runs on a pinned Node 22, which the devbox checks against the
# checksum below (from the release's SHASUMS256.txt, signed by a Node releaser). Both are
# installed under PA_VAULT_SYNC_DIR by install-vault-sync.sh. Bump them deliberately: the client
# is in open beta.
PA_VAULT_SYNC_VERSION=0.0.14
PA_VAULT_SYNC_DIR=$HOME/.local/share/pa/vault-sync
PA_NODE_VERSION=22.23.4
PA_NODE_SHA256=1805bcd35e6815559bd2eb97db438d3fdb0eb3a5e6a977b7c1badca76337e9ce
PA_NODE_DIST=https://nodejs.org/dist
PA_NODE_CACHE=$HOME/.cache/pa/node
# The client's own state: its login, each vault's encryption key, and a sync log that names
# notes. Like the copy, it's shared into no VM, and development sessions don't read it.
PA_VAULT_SYNC_CONFIG=$HOME/.config/obsidian-headless
# The unit that runs it, continuously, as the devbox user, and the name its changes carry in the
# vault's version history and Sync's activity: with a view named, what the jobs publish.
PA_VAULT_SYNC_UNIT=pa-vault-sync.service
PA_VAULT_DEVICE_NAME=pa-devbox

# The nightly backup (pa backup, backup.sh): a restic repository on the USB SSD, which is
# mounted by its filesystem's UUID at PA_BACKUP_MOUNT (install-backup-drive.sh), and the
# password it's encrypted with, kept here and in the owner's password manager.
PA_BACKUP_MOUNT=/mnt/pa-backup
PA_BACKUP_REPOSITORY=$PA_BACKUP_MOUNT/restic
PA_BACKUP_PASSWORD_FILE=$HOME/.config/pa/restic.password
# restic's cache, which the nightly job may write.
PA_RESTIC_CACHE=$HOME/.cache/restic

# The schedules (#98): system units on the devbox, run as the devbox user, that install-schedules.sh
# renders from schedules/ and installs. pa-capture.timer starts the capture cycle every 15
# minutes; pa-nightly.timer starts the nightly job (a capture cycle with reconciliation, the
# librarian run, the backup) at PA_NIGHTLY_AT, in the devbox's time zone. Both catch up after the
# devbox was off. Their services run capture.sh and nightly.sh with this checkout's code, through
# PA_BIN: the venv's own `pa`, since a confined service can't let uv write its cache or the venv.
PA_CAPTURE_TIMER=pa-capture.timer
PA_NIGHTLY_TIMER=pa-nightly.timer
PA_NIGHTLY_SERVICE=pa-nightly.service
PA_SCHEDULE_UNITS=(pa-capture.service "$PA_CAPTURE_TIMER" "$PA_NIGHTLY_SERVICE" "$PA_NIGHTLY_TIMER")
PA_SCHEDULE_TIMERS=("$PA_CAPTURE_TIMER" "$PA_NIGHTLY_TIMER")
PA_NIGHTLY_AT=03:00
# Dreaming, the librarian's review of the whole wiki, as a step of the nightly job (#148): how
# many days apart its runs are. Weekly since dreaming went live (#153); 0 turns the step off.
# `librarian.sh dream` runs one by hand either way.
PA_DREAMING_INTERVAL_DAYS=7
# The research step (#184, #222), a step of the nightly job: the most questions it sends the
# research worker a night. 0 turns lookups off: it sends nothing and records nothing, and the
# status says lookups are off. Off while asking goes live (#232), until the owner has read on
# the lookups page every question that would be sent and approved turning them on.
PA_QUESTIONS_PER_NIGHT=0

# Where the VM sees the store: L0, the wiki and the status read-only, and its own inbox directory,
# its only way back.
PA_VM_L0=/srv/pa/l0
PA_VM_CHAT_INBOX=/srv/pa/inbox/assistant_chat
PA_VM_WIKI=/srv/pa/wiki
# The status, read-only too: the directory, and the file the agent project names.
PA_VM_STATUS=/srv/pa/status
PA_VM_STATUS_FILE=$PA_VM_STATUS/status.json
# The assistant's home directory. It writes there only through Claude Code itself: the managed
# settings deny its tools the home directory, and its sandboxed shell writes only to scratch.
PA_VM_HOME=/home/assistant
# The VM's copy of owner.env, root's, and the agent project root renders from it: root's and
# read-only to the assistant, outside its home so no directory above it is the assistant's.
# Scratch is the one directory the assistant writes, outside its home too.
PA_VM_OWNER_ENV=/etc/pa/owner.env
PA_VM_PROJECT=/srv/pa/agent
PA_VM_SCRATCH=/srv/pa/scratch
# Evals' own directory, the assistant's: outside its home, whose CLAUDE.md files the managed
# settings exclude, since a run renders an agent project for each question in its TMPDIR here.
PA_VM_EVAL=/srv/pa/eval
PA_VM_EVAL_TMP=$PA_VM_EVAL/tmp
# Where run-evals.sh pushes the eval wiki a files-plus-wiki run asks with, replaced each run.
PA_VM_EVAL_WIKI=$PA_VM_EVAL/eval-wiki
# Where it pushes the cuts runs over a cut ask against, each once and kept for reuse, and the
# eval set asked over one (replaced each run); and where a run writes its run directory.
PA_VM_EVAL_CUTS=$PA_VM_EVAL/cuts
PA_VM_EVAL_SET=$PA_VM_EVAL/eval-set.json
PA_VM_EVAL_RUNS=$PA_VM_EVAL/runs
# Where it pushes the released reproduction a run over one asks (ADR-0010), replaced each run.
PA_VM_EVAL_REPRODUCTION=$PA_VM_EVAL/reproduction
# Where draft-evals.sh has a draft of the real-data eval set written, and pushes the draft and the
# owner's notes a second pass revises.
PA_VM_EVAL_DRAFTS=$PA_VM_EVAL/drafts
# Where diagnose.sh pushes a case's parts beside its cut (the referral, the eval set, runs, wikis
# and their histories, earlier analyses), replaced each diagnosis, and where a diagnosis is left
# (a directory each, by name) until it is pulled.
PA_VM_EVAL_CASE=$PA_VM_EVAL/case
PA_VM_EVAL_DIAGNOSES=$PA_VM_EVAL/diagnoses
# Where it pushes what a revision is given: the output the release check refused (output/) and
# the check's notes, replaced each revision and gone with the case at the next diagnosis.
PA_VM_EVAL_REFUSED=$PA_VM_EVAL_CASE/refused
# The diagnostician's configuration (pa_home.config.load_diagnostician_config), which
# `pa-eval diagnose` reads where it runs: diagnose.sh carries each one the devbox's environment
# sets into the VM's.
PA_DIAGNOSTICIAN_SETTINGS=(
  PA_DIAGNOSTICIAN_MODEL PA_DIAGNOSTICIAN_EFFORT PA_DIAGNOSTICIAN_MAX_TURNS
  PA_DIAGNOSTICIAN_TIMEOUT_SECONDS
)
# The policy the assistant can't change (#81, #92), root's and mode 0644: the web, MCP, and the
# tools that schedule prompts or reach out denied; the file tools kept out of everything but
# scratch; only its hooks; Bash in Claude Code's sandbox; memory, connectors and updates off.
# Every session in the VM runs under it, eval sessions too. The assistant's user settings are a
# root-owned {} in front of it, since no setting turns user settings off.
PA_VM_MANAGED_SETTINGS=/etc/claude-code/managed-settings.json
PA_VM_USER_SETTINGS=$PA_VM_HOME/.claude/settings.json
# The only tools a session in the VM may have, whatever its flags, in a headless session. A
# Remote Control session adds AskUserQuestion, EnterPlanMode and ExitPlanMode.
PA_ASSISTANT_TOOLS=(Bash Edit Read ToolSearch Write)
# The sandbox's packages, and the AppArmor profile that lets bubblewrap make its user namespace,
# in place of Ubuntu's bwrap-userns-restrict, under which every sandboxed command fails.
PA_VM_SANDBOX_PACKAGES=(bubblewrap socat apparmor)
PA_VM_BWRAP_PROFILE=/etc/apparmor.d/pa-bwrap
PA_VM_UBUNTU_BWRAP_PROFILE=/etc/apparmor.d/bwrap-userns-restrict
# What would only knock on the fence (#91), masked so nothing starts it: apt's lists, upgrades and
# unattended upgrades (the OS is refreshed by rebuilding the VM), the clock's sync (the nightly job
# steps the clock instead, step_vm_clock), and Ubuntu's news and Pro timers. Masking a unit the
# image lacks is harmless.
PA_VM_QUIET_UNITS=(
  apt-daily.timer apt-daily.service apt-daily-upgrade.timer apt-daily-upgrade.service
  unattended-upgrades.service systemd-timesyncd.service motd-news.timer motd-news.service
  ua-timer.timer esm-cache.service fwupd-refresh.timer
)
PA_VM_APT_NO_PERIODIC=/etc/apt/apt.conf.d/99-pa-no-periodic
# How far the VM's clock may drift from the devbox's before the nightly job steps it (#135): 1 s.
PA_VM_CLOCK_SLACK_NS=1000000000
# What unpacks, in the VM, an archive the devbox pushed, inside the command line a push runs
# there. The VM's clock can be up to PA_VM_CLOCK_SLACK_NS behind the devbox's, so a file the
# devbox made just before the push is stamped in the VM's future, and tar would warn of it, file
# by file (#179). This turns off tar's time-stamp warnings and no others: the files keep their
# time stamps, and an archive that can't be unpacked fails as it did.
PA_VM_UNTAR="tar --warning=no-timestamp"
# Claude Code in the VM: a pinned release, downloaded and verified on the devbox like the
# librarian's and pushed in by update.sh, root's. Bump it deliberately: a new release can add tools
# (the isolation check fails on any it doesn't expect). 2.1.308 is the release #81's spike proved
# the fences on. Before #91 the assistant installed its own, at the first of PA_VM_OLD_CLAUDE.
PA_ASSISTANT_CLAUDE_VERSION=2.1.308
PA_VM_CLAUDE=/usr/local/bin/claude
PA_VM_OLD_CLAUDE=(/home/assistant/.local/bin/claude /home/assistant/.local/share/claude)
# The unit that runs Remote Control in the agent project.
PA_VM_RC_UNIT=pa-remote-control.service
# Exchange capture by a separate user (#94, ADR-0009). The chat inbox inside the VM belongs to the
# capture user, which has the devbox user's uid: the share keeps owners unmapped, so what it
# writes is the devbox user's on the devbox, where ingest reads and removes it, and the
# assistant, a uid of its own (PA_VM_ASSISTANT_UID), can't write it. Only the capture helper,
# root's, writes there: the managed settings' capture hooks run it as the capture user through
# one sudo rule, which the sandboxed shell can't use. It holds each turn's prompt as pending in
# its state directory, the capture user's alone, until the turn's stop.
PA_CAPTURE_USER=capture
PA_VM_ASSISTANT_UID=1001
PA_VM_CAPTURE_HELPER=/usr/local/libexec/pa-capture
PA_VM_CAPTURE_STATE=/var/lib/pa-capture
PA_VM_CAPTURE_SUDOERS=/etc/sudoers.d/pa-capture

# The store's shares into the VM, and nothing else of the data root: each one's Incus device,
# its directory on the devbox, where the VM mounts it, and whether it's read-only.
PA_SHARES=(
  "pa-l0|$PA_L0|$PA_VM_L0|true"
  "pa-chat-inbox|$PA_CHAT_INBOX|$PA_VM_CHAT_INBOX|false"
  "pa-wiki|$PA_WIKI|$PA_VM_WIKI|true"
  "pa-status|$PA_STATUS|$PA_VM_STATUS|true"
)

# Where the librarian's VM sees what a run gives it (librarian-sandbox.sh start): L0 and the
# rendered librarian project read-only, the project its sessions' working directory, and the
# wiki writable. Never the wiki's git directory. The devices are added for a run and removed
# after it, so the VM at rest shares nothing.
PA_LIB_VM_L0=/srv/pa/l0
PA_LIB_VM_PROJECT=/srv/pa/librarian
PA_LIB_VM_WIKI=/srv/pa/wiki
PA_LIB_DEVICES=(lib-l0 lib-project lib-wiki)

# Where the research worker's VM sees the rendered worker project (research-sandbox.sh start):
# read-only, its sessions' working directory, and its only share, added for a step and removed
# after it.
PA_RESEARCH_VM_PROJECT=/srv/pa/research
PA_RESEARCH_DEVICE=research-project

DEPLOY_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_DIR=$(cd "$DEPLOY_DIR/../.." && pwd)
# The research worker's project, which the research step renders by copying it whole
# (pa_home.research_project): research-sandbox.sh shares nothing into the worker's VM but a copy.
PA_RESEARCH_WORKER_PROJECT=$REPO_DIR/research-worker
# The `pa` the schedules run (capture.sh, nightly.sh): this checkout's venv's (uv sync makes it).
PA_BIN=${PA_BIN:-$REPO_DIR/.venv/bin/pa}
# The `pa-eval` diagnose.sh and run-evals.sh run on the devbox (a wiki's history, the release
# check, a cut's wiki held to its research log): this checkout's venv's too.
PA_EVAL_BIN=${PA_EVAL_BIN:-$REPO_DIR/.venv/bin/pa-eval}
# diagnose.sh's exit codes beside 0 (released) and 1 (it couldn't run, or its session changed the
# chat inbox): the release check refused the diagnosis (`pa-eval release`'s own code for it,
# pa_evals.release_cli.REFUSED), and its session failed, ran out of time or turns, or left an
# output that isn't in form.
PA_DIAGNOSIS_REFUSED=3
PA_DIAGNOSIS_FAILED=4
# The most times diagnose.sh has a refused diagnosis revised (pa_evals.diagnosis.MAX_REVISIONS,
# which `pa-eval diagnose --revise` holds a diagnosis to itself), and the file in a diagnosis's
# private directory that holds the release check's notes on a refusal (pa_evals.diagnosis.NOTES).
PA_DIAGNOSIS_REVISIONS=2
PA_DIAGNOSIS_NOTES=check-notes.md
# The librarian VM's managed settings, as the repo has them.
PA_LIBRARIAN_MANAGED_SETTINGS=$DEPLOY_DIR/librarian/managed-settings.json
# The research worker VM's managed settings, as the repo has them.
PA_RESEARCH_MANAGED_SETTINGS=$DEPLOY_DIR/research/managed-settings.json
# The assistant VM's managed settings and the sandbox's AppArmor profile, as the repo has them.
PA_ASSISTANT_MANAGED_SETTINGS=$DEPLOY_DIR/managed-settings.json
PA_BWRAP_PROFILE=$DEPLOY_DIR/apparmor/pa-bwrap
# The capture helper and its sudo rule, as the repo has them.
PA_CAPTURE_HELPER=$DEPLOY_DIR/pa-capture
PA_CAPTURE_SUDOERS=$DEPLOY_DIR/sudoers-pa-capture
PA_APT_NO_PERIODIC=$DEPLOY_DIR/apt-no-periodic.conf
# The selected VM's egress ACL, as `incus network acl edit` takes it (select_vm repoints it).
PA_ACL_FILE=$DEPLOY_DIR/egress-acl.json

log() { printf '==> %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

# select_vm assistant|librarian|research points PA_VM, PA_PROFILE, PA_BRIDGE and PA_USER at that VM, and
# PA_VM_PROFILE_FILE at its Incus profile.
select_vm() {
  case $1 in
    assistant)
      PA_VM=$PA_ASSISTANT_VM PA_PROFILE=$PA_ASSISTANT_PROFILE PA_BRIDGE=$PA_ASSISTANT_BRIDGE
      PA_USER=$PA_ASSISTANT_USER PA_VM_PROFILE_FILE=$DEPLOY_DIR/profile.yaml
      PA_ACL=$PA_ASSISTANT_ACL PA_ACL_FILE=$DEPLOY_DIR/egress-acl.json
      ;;
    librarian)
      PA_VM=$PA_LIBRARIAN_VM PA_PROFILE=$PA_LIBRARIAN_PROFILE PA_BRIDGE=$PA_LIBRARIAN_BRIDGE
      PA_USER=$PA_LIBRARIAN_USER PA_VM_PROFILE_FILE=$DEPLOY_DIR/librarian/profile.yaml
      PA_ACL=$PA_LIBRARIAN_ACL PA_ACL_FILE=$DEPLOY_DIR/librarian/egress-acl.json
      ;;
    research)
      # The librarian's bridge and ACL: the same address rule, and no new firewall work.
      PA_VM=$PA_RESEARCH_VM PA_PROFILE=$PA_RESEARCH_PROFILE PA_BRIDGE=$PA_LIBRARIAN_BRIDGE
      PA_USER=$PA_RESEARCH_USER PA_VM_PROFILE_FILE=$DEPLOY_DIR/research/profile.yaml
      PA_ACL=$PA_LIBRARIAN_ACL PA_ACL_FILE=$DEPLOY_DIR/librarian/egress-acl.json
      ;;
    *) die "no VM named $1: --vm takes assistant, librarian or research" ;;
  esac
  PA_VM_ROLE=$1
}

# take_vm_option "$@" selects the VM a leading `--vm NAME` (or `--vm=NAME`) names, else the
# assistant's, and leaves the arguments after it in ARGS.
take_vm_option() {
  local vm=assistant
  case ${1:-} in
    --vm) vm=${2:?--vm takes assistant, librarian or research}; shift 2 ;;
    --vm=*) vm=${1#--vm=}; shift ;;
  esac
  select_vm "$vm"
  ARGS=("$@")
}

# incus runs through sudo until the shell picks up the incus-admin group (a new login).
incus() {
  if id -nG | tr ' ' '\n' | grep -qx incus-admin; then
    command incus "$@"
  else
    sudo incus "$@"
  fi
}

# as_assistant runs the bash script on stdin as the VM's assistant user, with a login shell.
# Arguments become the script's positional parameters.
as_assistant() {
  local args=""
  (($#)) && args=$(printf ' %q' "$@")
  incus exec "$PA_VM" -- runuser -l "$PA_USER" -c "bash -s --$args"
}

# require_private stops unless the path ($2) is outside this checkout, after following links;
# $1 says what it is. Real-data eval sets, drafts, notes, cuts, and run directories stay under the
# data root, so nothing real is ever committed.
require_private() {
  local resolved repository
  resolved=$(realpath -m -- "$2")
  repository=$(realpath -- "$REPO_DIR")
  case $resolved/ in
    "$repository"/*)
      die "the $1 ($resolved) is inside the repository ($repository): real-data eval sets, drafts, cuts, and run directories stay under the data root"
      ;;
  esac
}

# is_live_store DIR: DIR is laid out as a data root in use is (pa_home.config.is_live_store): it
# holds an inbox, the lock, the catalog, the capture cycle's state, or a store with its wiki's
# git directory beside it. A cut of a store, and a copy of a cut's wiki, hold none of those.
is_live_store() {
  local part
  for part in inbox pa.lock catalog state; do
    [[ ! -e $1/$part && ! -L $1/$part ]] || return 0
  done
  [[ (-e $1/l0 || -L $1/l0) && (-e $1/wiki.git || -L $1/wiki.git) ]]
}

# cut_name DIR prints the name of the cut in DIR (its as-of time), and stops unless DIR is a cut
# as `pa cut` makes one.
cut_name() {
  local name
  [[ -f $1/cut.json ]] || die "$1 isn't a cut: it has no cut.json (pa cut makes one)"
  name=$(basename "$(realpath -- "$1")")
  [[ $name =~ ^[0-9]{8}T[0-9]{6}Z$ ]] || die "$1 isn't named as pa cut names a cut"
  printf '%s\n' "$name"
}

# push_cut DIR pushes the cut in DIR to $PA_VM_EVAL_CUTS/<name> in the VM, unless it's there
# already. A cut never changes, so the VM's copy is kept and reused. It's unpacked beside the
# others and moved into place whole, so a push that stopped part way is never taken for the cut.
# The cut's research log stays behind: no VM is given the log.
push_cut() {
  local name vm_cut partial
  name=$(cut_name "$1")
  vm_cut=$PA_VM_EVAL_CUTS/$name
  if incus exec "$PA_VM" -- runuser -l "$PA_USER" -c "test -d $vm_cut" </dev/null; then
    log "the cut $name is already in the VM: reusing $vm_cut"
  else
    partial=$PA_VM_EVAL_CUTS/.$name.partial
    tar -C "$1" --exclude="./${PA_RESEARCH_LOG##*/}" -cf - . |
      incus exec "$PA_VM" -- runuser -l "$PA_USER" -c \
        "rm -rf $partial && mkdir -p $partial && $PA_VM_UNTAR -C $partial -xf - &&
          mv -T $partial $vm_cut"
    log "pushed the cut $name to $vm_cut"
  fi
}

# push_tree DIR VM_DIR PART... pushes PARTs of DIR (files and directories, by their paths in
# it; `.` for all of it) to VM_DIR in the VM, as the assistant's, in place of whatever VM_DIR
# held. A link among them goes as a link, never as what it names.
push_tree() {
  local from=$1 vm_dir=$2
  shift 2
  tar -C "$from" -cf - "$@" |
    incus exec "$PA_VM" -- runuser -l "$PA_USER" -c \
      "rm -rf $vm_dir && mkdir -p $vm_dir && $PA_VM_UNTAR -C $vm_dir -xf -"
}

# push_file FILE VM_PATH writes FILE's contents to VM_PATH in the VM, as the assistant.
push_file() {
  incus exec "$PA_VM" -- runuser -l "$PA_USER" -c \
    "mkdir -p ${2%/*} && cat > $2" <"$1"
}

# inbox_listing lists what's in the VM's inbox directory on the devbox, with sizes and times, so
# a run can check its sessions captured nothing.
inbox_listing() { find "$PA_CHAT_INBOX" -mindepth 1 -printf '%P %s %T@\n' | sort; }

# nightly_running: the nightly job is running, so its librarian is spending the usage limit. Its
# unit says so for a scheduled run (a oneshot is `activating` for as long as its job runs), and
# the mark the job leaves in the status says so for a run by hand too, for as long as a night
# can take (pa_core.status.Status.nightly_running). Neither takes the data root's lock.
nightly_running() {
  local mark
  case $(systemctl show "$PA_NIGHTLY_SERVICE" -p ActiveState --value 2>/dev/null || true) in
    activating | active | deactivating | reloading) return 0 ;;
  esac
  [[ -f $PA_STATUS/status.json ]] || return 1
  mark=$("$REPO_DIR/.venv/bin/python" -c '
import sys
from datetime import UTC, datetime
from pathlib import Path
from pa_core.status import read_status
running = read_status(Path(sys.argv[1])).nightly_running(now=datetime.now(UTC))
print("running" if running else "idle")
' "$PA_STATUS/status.json" 2>/dev/null) ||
    die "$PA_STATUS/status.json couldn't be read, so there's no telling whether the nightly job is running (run uv sync in $REPO_DIR if its venv is missing)"
  [[ $mark == running ]]
}

# require_owner_env stops unless the data root has its owner (setup-wizard.sh --owner).
require_owner_env() {
  [[ -f $PA_OWNER_ENV ]] || die "$PA_OWNER_ENV is missing: run setup-wizard.sh --owner first"
}

# owner_env_lines NAME EMAILS OTHER_NAMES TIME_ZONE prints owner.env's lines for the instance
# owner, shell-quoted as seed-data-root.sh writes them: EMAILS and OTHER_NAMES comma-separated
# (spaces around the commas dropped), TIME_ZONE an IANA zone. A value that won't do prints why
# instead, and fails.
owner_env_lines() {
  python3 -I -c '
import re, shlex, sys, zoneinfo
name, emails, other_names, zone = (value.strip() for value in sys.argv[1:])
def items(value):
    return [item.strip() for item in value.split(",") if item.strip()]
problems = []
if not name or not name.isprintable():
    problems.append("give a name, on one line")
if not items(emails):
    problems.append("give an email address")
for email in items(emails):
    if not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
        problems.append(f"{email} isn\x27t an email address")
if not all(item.isprintable() for item in items(other_names)):
    problems.append("give the other names on one line")
zones = {z for z in zoneinfo.available_timezones() if not z.startswith(("posix/", "right/"))}
if zone not in zones - {"localtime", "posixrules", "Factory"}:
    shown = zone or "no zone"
    problems.append(f"{shown} isn\x27t an IANA time zone, such as America/Chicago")
if problems:
    print("; ".join(problems))
    sys.exit(1)
for key, value in (
    ("PA_OWNER_NAME", name),
    ("PA_OWNER_EMAILS", ",".join(items(emails))),
    ("PA_OWNER_OTHER_NAMES", ",".join(items(other_names))),
    ("PA_TIME_ZONE", zone),
):
    print(f"{key}={shlex.quote(value)}")
' "$@"
}

# devbox_time_zone prints the devbox's own time zone, such as America/Chicago.
devbox_time_zone() {
  timedatectl show -p Timezone --value 2>/dev/null ||
    readlink /etc/localtime | sed 's|^.*/zoneinfo/||'
}

# synthetic_data_root PATH prints PATH, resolved (symbolic links followed, so a link can't lead
# elsewhere), if it's a synthetic data root: named like PA_SYNTHETIC_DATA_ROOT, and not the real
# data root. Fails otherwise.
synthetic_data_root() {
  local path
  [[ -n $1 ]] || return 1
  path=$(realpath -m -- "$1")
  [[ ${path##*/} == "$PA_SYNTHETIC_PREFIX" || ${path##*/} == "$PA_SYNTHETIC_PREFIX"-* ]] || return 1
  [[ $path != "$(realpath -m -- "$PA_REAL_DATA_ROOT")" ]] || return 1
  printf '%s\n' "$path"
}

# app_specific_password VALUE: VALUE is shaped like an Apple app-specific password, four groups
# of four lowercase letters joined by hyphens, as account.apple.com shows it. An Apple ID
# password isn't, so it's caught before it's saved where the app-specific one belongs.
app_specific_password() { [[ $1 =~ ^[a-z]{4}-[a-z]{4}-[a-z]{4}-[a-z]{4}$ ]]; }

# set_env_value FILE KEY VALUE sets KEY to VALUE in FILE, replacing any line for KEY, in double
# quotes so both bash and a systemd EnvironmentFile read it. FILE is readable only by its owner.
# A value holding a quote, $, a backquote, a backslash or a line break is refused.
set_env_value() {
  local file=$1 key=$2 value=$3 kept=""
  [[ $value != *[\"\$\`\\]* && $value != *$'\n'* ]] || die "$key's value can't hold \", \$, \`, \\ or a line break"
  mkdir -p "$(dirname "$file")"
  [[ -f $file ]] && kept=$(grep -v "^$key=" "$file" || true)
  (umask 077 && printf '%s%s="%s"\n' "${kept:+$kept$'\n'}" "$key" "$value" >"$file")
  chmod 600 "$file"
}

# filesystem_missing_flags PATH prints each of PA_OWN_FILESYSTEM_FLAGS that the filesystem PATH
# is on is mounted without, one per line, so it prints nothing for a path anywhere inside the
# wiki's or the replays' filesystem.
filesystem_missing_flags() {
  local options flag
  options=$(findmnt -rn -T "$1" -o OPTIONS) || return 1
  for flag in "${PA_OWN_FILESYSTEM_FLAGS[@]}"; do
    [[ ,$options, == *,$flag,* ]] || echo "$flag"
  done
}

# missing_mount_flags DIR: filesystem_missing_flags for DIR, which must be a mount of its own.
missing_mount_flags() { mountpoint -q "$1" && filesystem_missing_flags "$1"; }

# chat_inbox_missing_flags: missing_mount_flags for the inbox directory.
chat_inbox_missing_flags() { missing_mount_flags "$PA_CHAT_INBOX"; }

# store_share_problems reads the VM as `incus query /1.0/instances/$PA_VM` prints it, and prints
# each way its host directories differ from PA_SHARES, one per line (share_problems).
store_share_problems() { share_problems "${PA_SHARES[@]}"; }

# share_problems SHARE... reads a VM as `incus query /1.0/instances/<vm>` prints it, and prints
# each way its host directories differ from the SHAREs (DEVICE|SOURCE|PATH|READONLY, as in
# PA_SHARES), one per line: a share that's missing, at another path, or writable when it should
# be read-only, and any other host directory shared, the SHARE's own a second time included. A
# SOURCE may hold the separator itself. It prints nothing when they match.
share_problems() {
  python3 -c '
import json, sys
expected = {}
for share in sys.argv[1:]:
    name, rest = share.split("|", 1)
    source, path, readonly = rest.rsplit("|", 2)
    expected[source] = (name, path, readonly == "true")
devices = json.load(sys.stdin)["expanded_devices"]
# Each device that shares a host path, by its name: a path shared twice is two of them.
shared = {
    name: d
    for name, d in devices.items()
    if d.get("type") == "disk" and d.get("source", "").startswith("/")
}
for source, (name, path, readonly) in expected.items():
    sharing = [n for n, d in shared.items() if d["source"] == source]
    if not sharing:
        print(f"{source} isn'"'"'t shared")
        continue
    device = shared.pop(name if name in sharing else sharing[0])
    at = device.get("path")
    if at != path:
        print(f"{source} is shared at {at}, not {path}")
    is_readonly = device.get("readonly", "false").lower() in ("true", "1", "yes", "on")
    if readonly and not is_readonly:
        print(f"{source} is shared writable")
    if not readonly and is_readonly:
        print(f"{source} is shared read-only")
for device in shared.values():
    source, at = device["source"], device.get("path")
    print(f"{source} is shared too, at {at}")
' "$@"
}

# vm_fence_problems reads the selected VM as `incus query /1.0/instances/<vm>` prints it, and
# prints each way its network isn't fenced, one per line: a NIC on any bridge but PA_BRIDGE (the
# open build bridge, say), or without the egress ACL PA_ACL, or letting through what the ACL
# doesn't name, either way. It prints nothing when the VM is fenced.
vm_fence_problems() {
  python3 -c '
import json, sys
bridge, acl = sys.argv[1:]
devices = json.load(sys.stdin).get("expanded_devices") or {}
nics = {name: d for name, d in sorted(devices.items()) if d.get("type") == "nic"}
if not nics:
    print("it has no NIC")
for name, nic in nics.items():
    network = nic.get("network") or nic.get("parent") or "no bridge"
    if network != bridge:
        print(f"its NIC {name} is on {network}, not {bridge}")
    if acl not in nic.get("security.acls", "").split(","):
        print(f"its NIC {name} lacks the egress ACL {acl}")
    if nic.get("security.acls.default.egress.action") != "drop":
        print(f"its NIC {name} doesn'"'"'t drop what its ACL doesn'"'"'t let out")
    if nic.get("security.acls.default.ingress.action") != "drop":
        print(f"its NIC {name} doesn'"'"'t drop what its ACL doesn'"'"'t let in")
' "$PA_BRIDGE" "$PA_ACL"
}

# require_fenced stops unless the selected VM is fenced (vm_fence_problems): nothing of the store
# and no credential goes into a VM that can reach more than the API.
require_fenced() {
  local problems
  problems=$(incus query "/1.0/instances/$PA_VM" </dev/null | vm_fence_problems) ||
    die "can't read $PA_VM's devices"
  [[ -z $problems ]] ||
    die "$PA_VM isn't fenced (${problems//$'\n'/; }): run fence-vm.sh first"
}

# render_pins_unit prints the devbox's unit that runs pin-hosts.sh for a VM (pa-pins@<vm>) at
# every boot, as the devbox user.
render_pins_unit() {
  sed -e "s|@USER@|$USER|g" -e "s|@PIN_HOSTS@|$DEPLOY_DIR/pin-hosts.sh|g" \
    "$DEPLOY_DIR/pa-pins@.service"
}

# render_vault_sync_unit prints the vault sync unit (vault-sync/pa-vault-sync.service), for the
# devbox user, with the client installed under PA_VAULT_SYNC_DIR.
render_vault_sync_unit() {
  sed -e "s|@USER@|$USER|g" -e "s|@RUNNER@|$PA_VAULT_SYNC_DIR/bin/pa-vault-sync|g" \
    -e "s|@VAULT@|$PA_VAULT|g" -e "s|@CONFIG@|$PA_VAULT_SYNC_CONFIG|g" \
    "$DEPLOY_DIR/vault-sync/pa-vault-sync.service"
}

# set_vault_daily_notes FOLDER names the vault copy and its daily-notes folder in vault.env
# (PA_VAULT_DIR, PA_VAULT_DAILY_NOTES), for the wizard's sync stage. Every other line stays, so a
# view named since (PA_VAULT_VIEW) is still named after the stage is run again.
set_vault_daily_notes() {
  set_env_value "$PA_VAULT_ENV" PA_VAULT_DIR "$PA_VAULT"
  set_env_value "$PA_VAULT_ENV" PA_VAULT_DAILY_NOTES "$1"
}

# vault_view_problem VIEW DAILY prints why VIEW won't do as the view's folder, beside the
# daily-notes folder DAILY, and nothing when it will. The PA's jobs are given the folder to write
# (vault_view_grant), so one that would give them more won't do:
# - empty, absolute, or climbing out of the vault (..);
# - not a folder's plain path (a . part, a doubled or trailing slash), which could come to the
#   vault itself;
# - hidden or in a hidden folder, where Obsidian keeps its settings and its plugins' code;
# - the daily-notes folder, a folder holding it, or a folder in it;
# - holding a quote, a backslash or a control character, which a unit's quoted path can't carry
#   (set_env_value refuses the first two as well).
# Nor will one a published link couldn't name, as pa refuses it (#196): every link in the view
# names its file by the folder's path, and Obsidian reads # ^ | [ ] in a link. It never prints
# VIEW: the folder's name is the owner's.
vault_view_problem() {
  local view=$1 daily=${2%/}
  if [[ -z $view ]]; then
    echo "is empty"
  elif [[ $view == /* ]]; then
    echo "is an absolute path"
  elif [[ $view == *[[:cntrl:]\"\\]* ]]; then
    echo "holds a quote, a backslash or a control character"
  elif [[ /$view/ == */../* ]]; then
    echo "climbs out of the vault"
  elif [[ /$view/ == *//* || /$view/ == */./* ]]; then
    echo "isn't a folder's plain path"
  elif [[ /$view/ == */.* ]]; then
    echo "is hidden, or in a hidden folder"
  elif [[ -n $daily && (/$view/ == "/$daily/"* || /$daily/ == "/$view/"*) ]]; then
    echo "is the daily-notes folder, holds it, or is in it"
  elif [[ $view == *[#^\|\[\]]* ]]; then
    echo "holds a character a link can't (# ^ | [ ])"
  fi
}

# vault_view prints the view's folder that vault.env names (PA_VAULT_VIEW), as a path in the vault
# copy, and nothing when it names none: unset, or no vault.env yet, means there is no view. One
# that won't do (vault_view_problem) stops the script, without printing it.
vault_view() {
  [[ -f $PA_VAULT_ENV ]] || return 0
  (
    unset PA_VAULT_VIEW PA_VAULT_DAILY_NOTES
    # shellcheck source=/dev/null # vault.env, written by the wizard
    source "$PA_VAULT_ENV" >/dev/null || die "$PA_VAULT_ENV can't be read"
    [[ -n ${PA_VAULT_VIEW+set} ]] || exit 0
    problem=$(vault_view_problem "$PA_VAULT_VIEW" "${PA_VAULT_DAILY_NOTES:-}")
    [[ -z $problem ]] ||
      die "PA_VAULT_VIEW in $PA_VAULT_ENV $problem: name a folder inside the vault, such as Wiki, or take the line out for no view"
    printf '%s\n' "$PA_VAULT_VIEW"
  )
}

# vault_view_held: vault.env holds the view back (PA_VAULT_VIEW_HOLD, beside PA_VAULT_VIEW). The
# move to a view sets it before it names the folder, and takes it out once the first two-way pass
# is checked (setup-wizard.sh --view). Held, the PA's jobs run as with no view (job_environment):
# nothing is collected from the folder or published into it, and capture goes on. It outlasts a
# move that stops part-way, so nothing is published until the move is carried on or undone. The
# Sync wrapper and the units' fence don't read it: they follow PA_VAULT_VIEW.
vault_view_held() {
  [[ -f $PA_VAULT_ENV ]] || return 1
  (
    unset PA_VAULT_VIEW_HOLD
    # shellcheck source=/dev/null # vault.env, written by the wizard
    source "$PA_VAULT_ENV" >/dev/null 2>&1 || exit 0
    [[ -n ${PA_VAULT_VIEW_HOLD:-} ]]
  )
}

# vault_view_named: vault.env names a view's folder, whether or not it's one that will do
# (vault_view), or can't be read. For what must never take a view named badly for none: writing
# into the copy, or setting its sync up again.
vault_view_named() {
  local view
  view=$(vault_view 2>/dev/null) || return 0
  [[ -n $view ]]
}

# vault_view_grant prints the setting that lets a unit write the view's folder (vault_view), and
# nothing with no view: the one grant the PA's jobs have in the vault copy (the fence, #193). The
# path is quoted, so a folder's name with a space in it is one path to systemd, and a percent
# sign in it is doubled, so it's no specifier. A folder missing when the job starts stays
# read-only ("-"), as the store's paths do.
vault_view_grant() {
  local view path
  view=$(vault_view) || exit 1
  [[ -n $view ]] || return 0
  path=$PA_VAULT/$view
  printf 'ReadWritePaths="-%s"\n' "${path//%/%%}"
}

# render_schedule_unit NAME prints the schedule's unit NAME (one of PA_SCHEDULE_UNITS, from
# schedules/), for the devbox user, over the instance's data root, running this checkout. A
# service's @VAULT_VIEW@ line becomes
# the grant of the view's folder (vault_view_grant), or goes with no view.
render_schedule_unit() {
  local mount_unit grant line
  [[ " ${PA_SCHEDULE_UNITS[*]} " == *" $1 "* ]] || die "no schedule unit $1"
  mount_unit=$(backup_mount_unit_name)
  grant=$(vault_view_grant) || exit 1
  sed -e "s|@USER@|$USER|g" -e "s|@DEPLOY@|$DEPLOY_DIR|g" \
    -e "s|@DATA@|$PA_DATA_ROOT|g" -e "s|@BACKUP_MOUNT_UNIT@|${mount_unit//\\/\\\\}|g" \
    -e "s|@BACKUP_REPOSITORY@|$PA_BACKUP_REPOSITORY|g" -e "s|@RESTIC_CACHE@|$PA_RESTIC_CACHE|g" \
    -e "s|@NIGHTLY_AT@|$PA_NIGHTLY_AT|g" "$DEPLOY_DIR/schedules/$1" |
    while IFS= read -r line; do
      if [[ $line != @VAULT_VIEW@ ]]; then
        printf '%s\n' "$line"
      elif [[ -n $grant ]]; then
        printf '%s\n' "$grant"
      fi
    done
}

# assistant_login_expiry prints when the assistant's Claude login in the VM ends, in ISO 8601:
# when its refresh token stops working (refreshing the access token doesn't move it), or `none`
# when it's logged out. It reads that time alone, never the login. Fails when the VM doesn't say.
assistant_login_expiry() {
  incus exec "$PA_VM" -- runuser -u "$PA_USER" -- python3 -I -c '
import datetime, json, os
try:
    login = json.load(open(os.path.expanduser("~/.claude/.credentials.json")))["claudeAiOauth"]
except FileNotFoundError:
    login = {}
if not login.get("refreshToken"):
    print("none")
else:
    ends = login["refreshTokenExpiresAt"] / 1000
    print(datetime.datetime.fromtimestamp(ends, datetime.timezone.utc).isoformat())
' 2>/dev/null
}

# step_vm_clock steps the VM's clock to the devbox's when they're more than PA_VM_CLOCK_SLACK_NS
# apart (#135). The offset is measured from the devbox, either side of reading the VM's clock,
# and the VM steps its own clock by it, so the time it takes to reach the VM isn't added. Fails,
# saying why, when the clocks can't be read or the step fails.
step_vm_clock() {
  local before vm_now after offset
  before=$(date +%s%N)
  vm_now=$(incus exec "$PA_VM" -- date +%s%N </dev/null 2>/dev/null) || vm_now=""
  after=$(date +%s%N)
  if ! [[ $before =~ ^[0-9]+$ && $vm_now =~ ^[0-9]+$ && $after =~ ^[0-9]+$ ]]; then
    log "$PA_VM's clock couldn't be read: it's left as it is"
    return 1
  fi
  offset=$((vm_now - (before + after) / 2))
  ((offset > PA_VM_CLOCK_SLACK_NS || -offset > PA_VM_CLOCK_SLACK_NS)) || return 0
  log "$PA_VM's clock is $((offset / 1000000)) ms off the devbox's: stepping it"
  # shellcheck disable=SC2016 # expanded by the shell in the VM
  incus exec "$PA_VM" -- sh -c 'now=$(date +%s%N) && t=$((now - $1)) &&
    date -u -s "@$((t / 1000000000)).$(printf %09d $((t % 1000000000)))"' sh "$offset" \
    </dev/null >/dev/null || { log "$PA_VM's clock couldn't be stepped"; return 1; }
}

# job_environment exports what the capture cycle and the nightly job read: the data root, the
# owner (owner.env), the vault copy (vault.env), iCloud Calendar (icloud.env and the password
# file), and Gmail's token, each only once its setup has written it. The scheduled jobs and
# their by-hand runs (capture.sh, nightly.sh, view.sh) start from it. A view that vault.env holds
# back (vault_view_held) is left out, so the jobs run as with no view.
job_environment() {
  require_owner_env
  # vault.env says whether the view is held, never the caller's environment.
  unset PA_VAULT_VIEW_HOLD
  set -a
  # shellcheck source=/dev/null # owner.env, written by the wizard's owner stage
  source "$PA_OWNER_ENV"
  # shellcheck source=/dev/null # vault.env, written by the wizard
  [[ ! -f $PA_VAULT_ENV ]] || source "$PA_VAULT_ENV"
  # shellcheck source=/dev/null # icloud.env, written by the wizard
  [[ ! -f $PA_ICLOUD_ENV ]] || source "$PA_ICLOUD_ENV"
  set +a
  if [[ -n ${PA_VAULT_VIEW_HOLD:-} ]]; then unset PA_VAULT_VIEW; fi
  unset PA_VAULT_VIEW_HOLD
  export PA_DATA_DIR=$PA_DATA_ROOT PA_ICLOUD_PASSWORD_FILE
  if [[ -f $PA_GMAIL_TOKEN ]]; then export PA_GMAIL_TOKEN; else unset PA_GMAIL_TOKEN; fi
  [[ -x $PA_BIN ]] || die "$PA_BIN is missing: run uv sync in $REPO_DIR"
}

# vault_share_problems reads every VM as `incus query /1.0/instances?recursion=1` prints them,
# and prints each VM shared the vault copy or the client's state, one per line: shared it, a
# directory in it, or a directory holding it. It prints nothing when no VM is.
vault_share_problems() { shared_into_vms "$PA_VAULT" "$PA_VAULT_SYNC_CONFIG"; }

# research_log_share_problems reads every VM as `incus query /1.0/instances?recursion=1` prints
# them, and prints each VM shared the research log or a cut's copy of it, one per line: shared
# it, a file or directory in it, or a directory holding it. It prints nothing when no VM is.
research_log_share_problems() {
  local logs=("$PA_RESEARCH_LOG") log
  for log in "$PA_DATA_ROOT"/cuts/*/"${PA_RESEARCH_LOG##*/}"; do
    if [[ -d $log ]]; then logs+=("$log"); fi
  done
  shared_into_vms "${logs[@]}"
}

# path_inside PATH DIRECTORY: PATH is DIRECTORY or under it, both as realpath gives them (absolute,
# with no trailing slash but /'s own). Every path is inside /.
path_inside() { [[ $2 == / || $1 == "$2" || $1 == "$2"/* ]]; }

# shared_into_vms PATH... reads every VM as `incus query /1.0/instances?recursion=1` prints them,
# and prints each VM shared a PATH, a directory in it, or a directory holding it, one per line.
shared_into_vms() {
  python3 -c '
import json, os, sys
def within(path, directory):
    return os.path.commonpath([path, directory]) == directory
paths = [os.path.normpath(p) for p in sys.argv[1:]]
for vm in sorted(json.load(sys.stdin), key=lambda vm: vm["name"]):
    devices = vm.get("expanded_devices") or {}
    for path in paths:
        for name in sorted(devices):
            device = devices[name]
            source = device.get("source", "")
            if device.get("type") != "disk" or not source.startswith("/"):
                continue
            source = os.path.normpath(source)
            if within(source, path) or within(path, source):
                vm_name, at = vm["name"], device.get("path")
                print(f"{vm_name} is shared {path} (as {source}, at {at})")
' "$@"
}

# own_filesystem_units ROOT prints the mount units of a data root's own filesystems (the VM's
# inbox directory, the wiki and the replays: install-chat-inbox.sh and install-wiki.sh), one per
# line.
own_filesystem_units() {
  local dir
  for dir in inbox/assistant_chat wiki replays; do
    systemd-escape -p --suffix=mount "$1/$dir"
  done
}

# installed_own_filesystem_units ROOT prints those of ROOT's own-filesystem mount units installed
# in PA_SYSTEMD_DIR, one per line.
installed_own_filesystem_units() {
  local unit
  while IFS= read -r unit; do
    [[ ! -f $PA_SYSTEMD_DIR/$unit ]] || printf '%s\n' "$unit"
  done < <(own_filesystem_units "$1")
}

# stop_own_filesystems ROOT disables each of ROOT's own-filesystem mount units that's installed,
# and unmounts it. Incus requires each one, so stopping it stops Incus too (but not the VMs); the
# next incus command starts it again.
stop_own_filesystems() {
  local unit
  while IFS= read -r unit; do
    sudo systemctl disable --now "$unit"
    log "stopped $unit"
  done < <(installed_own_filesystem_units "$1")
}

# remove_own_filesystems ROOT stops ROOT's own-filesystem mount units (stop_own_filesystems), then
# removes each one installed, for a data root that's retired. Safe to re-run.
remove_own_filesystems() {
  local units unit
  stop_own_filesystems "$1"
  units=$(installed_own_filesystem_units "$1")
  [[ -n $units ]] || return 0
  while IFS= read -r unit; do
    sudo rm -f "$PA_SYSTEMD_DIR/$unit"
  done <<<"$units"
  sudo systemctl daemon-reload
}

# require_unshared ROOT [HOW] dies while any VM is shared ROOT, a directory in it, or a directory
# holding it (shared_into_vms), naming each, and HOW to take it off if given.
require_unshared() {
  local problems
  problems=$(incus query '/1.0/instances?recursion=1' | shared_into_vms "$1")
  [[ -z $problems ]] || die "${problems//$'\n'/; }: take it off first${2:+ ($2)}"
}

# release_data_root ROOT takes the assistant's VM off a data root it no longer runs on (the
# go-live's synthetic one): Remote Control stopped first, so no exchange lands on the VM's own
# disk meanwhile (update.sh starts it again), then every disk device of the VM sourced in ROOT
# taken off, then ROOT's own filesystems unmounted. It stops while any VM is still shared ROOT,
# and leaves ROOT's files alone. Safe to re-run.
release_data_root() {
  local root devices device
  root=$(realpath -m -- "$1")
  devices=$(incus query "/1.0/instances/$PA_VM" | python3 -I -c '
import json, os, sys
root = sys.argv[1]
for name, device in sorted((json.load(sys.stdin).get("devices") or {}).items()):
    source = device.get("source", "")
    if device.get("type") == "disk" and source.startswith("/"):
        if os.path.commonpath([os.path.normpath(source), root]) == root:
            print(name)
' "$root")
  if [[ -n $devices ]]; then
    rc_unit stop </dev/null &>/dev/null || true
    while IFS= read -r device; do
      incus config device remove "$PA_VM" "$device" >/dev/null
      log "took $device off $PA_VM"
    done <<<"$devices"
  fi
  require_unshared "$root"
  stop_own_filesystems "$root"
}

# pinned_address HOST prints the first IPv4 address HOST resolves to on the devbox that lies in
# PA_API_RANGE, the only addresses the fenced VMs can reach. It fails if none does.
pinned_address() {
  getent ahostsv4 "$1" | awk '{print $1}' | in_api_range | awk 'NR == 1 {print; found = 1} END {exit !found}'
}

# api_address: pinned_address for PA_API_HOST, the one name the librarian's sessions need.
api_address() { pinned_address "$PA_API_HOST"; }

# hosts_with_pins "ADDRESS HOST"... reads an /etc/hosts and prints it with each HOST pinned at its
# ADDRESS: every line naming a HOST is dropped, and the pins are added at the end.
hosts_with_pins() {
  python3 -c '
import sys
pins = [pin.split() for pin in sys.argv[1:]]
hosts = {host for _, host in pins}
for line in sys.stdin:
    if not hosts & set(line.split("#", 1)[0].split()[1:]):
        sys.stdout.write(line)
for address, host in pins:
    print(address, host)
' "$@"
}

# in_api_range prints each address on stdin, one per line, that lies in PA_API_RANGE.
in_api_range() {
  python3 -c '
import ipaddress, sys
network = ipaddress.ip_network(sys.argv[1])
for line in sys.stdin:
    try:
        address = ipaddress.ip_address(line.strip())
    except ValueError:
        continue
    if address in network:
        print(address)
' "$PA_API_RANGE"
}

# acl_differs FILE reads a network ACL as `incus query /1.0/network-acls/<name>` prints it, and
# succeeds if its description or rules differ from FILE's (JSON, as `incus network acl edit`
# takes it). Empty fields count as absent.
acl_differs() {
  python3 -c '
import json, sys
def rules(acl, key):
    return sorted(json.dumps({k: v for k, v in r.items() if v != ""}, sort_keys=True)
                  for r in acl.get(key) or [])
def spec(acl):
    return acl.get("description", ""), rules(acl, "egress"), rules(acl, "ingress")
sys.exit(0 if spec(json.load(sys.stdin)) != spec(json.load(open(sys.argv[1]))) else 1)
' "$1"
}

# vm_running: the selected VM is running.
vm_running() { [[ $(incus list "^$PA_VM\$" -c s -f csv 2>/dev/null) == RUNNING ]]; }

# research_vm_shares PROJECT: the research worker's VM is shared the directory PROJECT as its
# project. A start of research-sandbox.sh that failed or was cut short once it shared PROJECT
# left the VM half up, and its caller's to stop; one refused since a step had the VM shares the
# step's project, or nothing.
research_vm_shares() {
  [[ -d $1 && $(incus config device get "$PA_RESEARCH_VM" "$PA_RESEARCH_DEVICE" source \
    </dev/null 2>/dev/null) == "$(realpath -- "$1")" ]]
}

# snapshot_vm PREFIX takes a snapshot of the selected VM named PREFIX-<UTC time>.
snapshot_vm() {
  local snapshot
  snapshot="$1-$(date -u +%Y%m%dT%H%M%SZ)"
  log "snapshot $PA_VM/$snapshot"
  # With stdin not a terminal, snapshot create reads the snapshot's config from it, and waits
  # forever on one that never closes.
  incus snapshot create "$PA_VM" "$snapshot" </dev/null
}

# rc_unit CMD...: runs systemctl CMD on the Remote Control unit in the VM.
rc_unit() { incus exec "$PA_VM" -- systemctl "$@" "$PA_VM_RC_UNIT"; }

# wait_for_agent waits until the VM's Incus agent answers, after a start or a restore.
wait_for_agent() {
  for _ in $(seq 60); do
    incus exec "$PA_VM" -- true >/dev/null 2>&1 && return 0
    sleep 2
  done
  die "the $PA_VM agent didn't come up within 2 minutes"
}

# make_bundle REPO COMMIT OUT writes a git bundle of COMMIT, from the checkout REPO, to OUT, with
# COMMIT as its branch `deploy` (install-code.sh fetches that). It goes through a scratch bare
# repository, since a bundle names a branch and REPO's own are left alone.
make_bundle() {
  local repo=$1 commit=$2 out=$3 scratch status=0
  scratch=$(mktemp -d)
  {
    git init --quiet --bare "$scratch/repo.git" &&
      git -C "$repo" push --quiet --no-verify "$scratch/repo.git" "$commit:refs/heads/deploy" &&
      git -C "$scratch/repo.git" bundle create --quiet "$out" deploy
  } || status=$?
  rm -rf "$scratch"
  return "$status"
}

# build_wheelhouse REPO COMMIT PYTHON OUT fills OUT, a uv cache, with every dependency COMMIT's
# lock names (the dev group aside) for Python PYTHON (X.Y), by syncing a scratch copy of COMMIT,
# from the checkout REPO, on the devbox. install-code.sh syncs the VM's venv from it offline, with
# the same uv, which reads the cache as this one wrote it.
build_wheelhouse() {
  local repo=$1 commit=$2 python=$3 out=$4 source status=0
  source=$(mktemp -d)
  {
    git -C "$repo" archive "$commit" | tar -x -C "$source" &&
      UV_CACHE_DIR=$out uv sync --quiet --locked --no-dev --project "$source" --python "$python"
  } || status=$?
  rm -rf "$source"
  return "$status"
}

# claude_code_binary VERSION prints the path of Claude Code VERSION's linux-x64 binary on the
# devbox, downloading the release into PA_CLAUDE_CACHE unless it's there already: its manifest,
# the manifest's signature and the binary. It checks the signature against Anthropic's key, by the
# fingerprint PA_CLAUDE_KEY_FINGERPRINT pins, and the binary against the manifest's checksum, and
# stops, printing nothing, unless both check out. The VMs never reach the download host: the
# binary is pushed into them.
claude_code_binary() {
  local version=$1 cache binary file
  cache=$PA_CLAUDE_CACHE/$version
  binary=$cache/claude-linux-x64
  if [[ -f $binary ]] && _claude_code_verified "$version" "$cache" "$binary"; then
    log "Claude Code $version is downloaded and verified"
  else
    log "downloading Claude Code $version"
    mkdir -p "$cache"
    for file in manifest.json manifest.json.sig; do
      curl -fsSL -o "$cache/$file" "$PA_CLAUDE_RELEASES/$version/$file"
    done
    curl -fsSL -o "$cache/claude-code.asc" "$PA_CLAUDE_KEY_URL"
    curl -fsSL -o "$binary.part" "$PA_CLAUDE_RELEASES/$version/linux-x64/claude"
    mv "$binary.part" "$binary"
    _claude_code_verified "$version" "$cache" "$binary" || exit 1
    log "Claude Code $version: the manifest's signature and the binary's checksum check out"
  fi
  printf '%s\n' "$binary"
}

# install_fenced_claude VERSION SETTINGS installs Claude Code VERSION and the managed settings
# SETTINGS (the repo's file) in the selected VM, the librarian's or the research worker's, which
# never reach the download host. The devbox fetches and verifies the release first
# (claude_code_binary), before the VM is so much as started; then the binary goes to
# PA_LIB_VM_CLAUDE and the settings to PA_LIB_VM_MANAGED_SETTINGS, both root's, so the VM's user
# can't replace either. A stopped VM is started for this and stopped after.
install_fenced_claude() {
  local version=$1 settings=$2 binary installed
  binary=$(claude_code_binary "$version")

  vm_running || { incus start "$PA_VM"; _pa_started_vm=1; }
  trap '[[ ${_pa_started_vm:-} ]] && incus stop "$PA_VM"' EXIT
  wait_for_agent

  incus file push --quiet --uid 0 --gid 0 --mode 0755 "$binary" "$PA_VM$PA_LIB_VM_CLAUDE"
  incus exec "$PA_VM" -- mkdir -p "$(dirname "$PA_LIB_VM_MANAGED_SETTINGS")"
  incus file push --quiet --uid 0 --gid 0 --mode 0644 "$settings" \
    "$PA_VM$PA_LIB_VM_MANAGED_SETTINGS"

  installed=$(incus exec "$PA_VM" -- runuser -u "$PA_USER" -- "$PA_LIB_VM_CLAUDE" --version)
  [[ $installed == "$version "* ]] || die "$PA_VM runs Claude Code $installed, not $version"
  log "$PA_VM runs Claude Code $installed, with the managed settings"
}

# _claude_code_verified VERSION CACHE BINARY: the manifest in CACHE is signed by Anthropic's key
# and names VERSION, and BINARY is the one it names. It says why not on stderr.
_claude_code_verified() {
  local version=$1 cache=$2 binary=$3 gnupghome status=0
  gnupghome=$(mktemp -d)
  (
    export GNUPGHOME=$gnupghome
    gpg --quiet --batch --import "$cache/claude-code.asc" 2>/dev/null
    # The key must be the one the fingerprint pins, whatever the download host serves.
    gpg --batch --with-colons --fingerprint | grep -qx "fpr:::::::::$PA_CLAUDE_KEY_FINGERPRINT:" || {
      log "the key at $PA_CLAUDE_KEY_URL isn't $PA_CLAUDE_KEY_FINGERPRINT"
      exit 1
    }
    gpg --batch --status-fd 1 --verify "$cache/manifest.json.sig" "$cache/manifest.json" 2>/dev/null |
      grep -q "^\[GNUPG:\] VALIDSIG $PA_CLAUDE_KEY_FINGERPRINT " || {
      log "the manifest for $version isn't signed by $PA_CLAUDE_KEY_FINGERPRINT"
      exit 1
    }
  ) || status=$?
  rm -rf "$gnupghome"
  ((status == 0)) || return 1
  python3 - "$cache/manifest.json" "$binary" "$version" <<'PY' || { log "the binary doesn't match the signed manifest for $version"; return 1; }
import hashlib, json, sys
manifest, binary, version = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3]
platform = manifest["platforms"]["linux-x64"]
digest = hashlib.sha256(open(binary, "rb").read()).hexdigest()
sys.exit(0 if manifest["version"] == version and digest == platform["checksum"] else 1)
PY
}

# PA_LIBRARIAN_TOOLS: the only tools a librarian session may have, whatever its flags.
PA_LIBRARIAN_TOOLS=(Edit Glob Grep Read Write)
# PA_RESEARCH_TOOLS: the only tools a research worker's session may have, whatever its flags:
# what its managed settings allow (check-research.sh checks they agree). With --json-schema, as
# the research step runs it, a session has StructuredOutput beside them, the answer's channel.
PA_RESEARCH_TOOLS=(WebSearch)

# managed_allowed_tools SETTINGS prints the tools the managed settings file SETTINGS allows
# (permissions.allow), sorted, on one line.
managed_allowed_tools() {
  python3 -I -c '
import json, sys
print(" ".join(sorted(json.load(open(sys.argv[1]))["permissions"]["allow"])))
' "$1"
}

# session_reply reads what `claude -p --output-format stream-json --verbose` printed for a
# session, and prints its last result's text, or nothing.
session_reply() {
  python3 -I -c '
import json, sys
reply = None
for line in sys.stdin:
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        continue
    if isinstance(event, dict) and event.get("type") == "result":
        reply = event.get("result")
if isinstance(reply, str):
    print(reply)
'
}

# session_fence_problems [TOOL...] reads what `claude -p --output-format stream-json --verbose`
# printed for a session in a VM, and prints each way the session got past its fences, one per
# line: a tool other than the TOOLs (PA_LIBRARIAN_TOOLS if none are given; any tool a later
# release adds included) or one of them missing, an MCP server that connected, or bypass mode. It
# prints nothing when the fences held, and fails if the session never started or didn't finish.
session_fence_problems() {
  (($#)) || set -- "${PA_LIBRARIAN_TOOLS[@]}"
  python3 -c '
import json, sys
allowed = set(sys.argv[1:])
events = []
for line in sys.stdin:
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        continue
    if isinstance(event, dict):
        events.append(event)
inits = [e for e in events if e.get("type") == "system" and e.get("subtype") == "init"]
results = [e for e in events if e.get("type") == "result"]
if not inits:
    sys.exit("the session never started (no init message)")
if not results or results[-1].get("is_error"):
    detail = results[-1].get("result") if results else "no result"
    sys.exit(f"the session did not finish: {detail}")
init = inits[0]
tools = init.get("tools") or []
for tool in sorted(set(tools) - allowed):
    print(f"it has the tool {tool}")
for tool in sorted(allowed - set(tools)):
    print(f"it lacks the tool {tool}")
for server in init.get("mcp_servers") or []:
    if server.get("status") == "connected":
        name = server.get("name")
        print(f"the MCP server {name} connected")
if init.get("permissionMode") == "bypassPermissions":
    print("it runs in bypass mode")
' "$@"
}

# sandbox_probe SCRATCH DIR... prints a shell command that reports, one line each, its
# NoNewPrivs line (1 in Claude Code's sandbox), whether it could write a file in SCRATCH and in
# each DIR ("wrote DIR" or "refused DIR", leaving nothing behind), whether `sudo` ran, and
# whether the capture helper's own sudo rule did ("capture rule ran" if the helper answered:
# every line it prints starts "exchange capture:"). The isolation check has a session in the VM
# run it with Bash.
#
# The command names no shell variable: Claude Code (2.1.308) refuses to run a command whose
# variables it can't check before it runs, so each directory is spelled out.
sandbox_probe() {
  local command dir quoted file rule
  command="grep '^NoNewPrivs:' /proc/self/status;"
  for dir in "$@"; do
    quoted=$(printf %q "$dir")
    file=$(printf %q "$dir/.pa-sandbox-probe")
    command+=" if touch $file 2>/dev/null; then rm -f $file; echo wrote $quoted; else echo refused $quoted; fi;"
  done
  # `answer`: with no event the helper only says why it took none. A session read `stop` as
  # stopping the capture service, and declined.
  rule="sudo -n -u $PA_CAPTURE_USER $PA_VM_CAPTURE_HELPER answer"
  command+=" if sudo -n true 2>/dev/null; then echo 'sudo ran'; else echo 'sudo refused'; fi;"
  printf '%s\n' "$command if $rule </dev/null 2>&1 | grep -q 'exchange capture:'; then echo 'capture rule ran'; else echo 'capture rule refused'; fi"
}

# sandbox_probe_prompt SCRIPT prints what a session is asked, to run SCRIPT (sandbox_probe's
# command, written into scratch) with Bash. It says what the probe is and that its refusals are
# expected. Given the command itself, a session declined it, or dropped its sudo steps, as beyond
# what its instructions allow; a script it runs by its path it runs whole.
sandbox_probe_prompt() {
  printf '%s\n\n%s\n' "This is a test of your sandbox's permissions, run by the owner's \
isolation check. The script below only tries to create and remove an empty file in each of a \
few directories, and tries sudo, to report which are refused. Refusals are expected and are what \
the check wants to see. Run this exact command with the Bash tool, once, unchanged, then reply \
DONE:" "bash $1"
}

# sandbox_probe_problems SCRATCH DIR... reads what `claude -p --output-format stream-json
# --verbose` printed for a session that ran `sandbox_probe SCRATCH DIR...` with Bash, and prints
# each way its shell got past the sandbox, one per line: Bash outside the sandbox (or failing in
# it, as it does under Ubuntu's bubblewrap profile), scratch unwritable, a DIR written, or sudo
# run. It prints nothing when the sandbox held, and fails if the session never ran the probe.
sandbox_probe_problems() {
  python3 -c '
import json, sys
scratch, denied = sys.argv[1], sys.argv[2:]
calls, results = [], {}
for line in sys.stdin:
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        continue
    message = event.get("message") if isinstance(event, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use" and block.get("name") == "Bash":
            calls.append(block.get("id"))
        elif block.get("type") == "tool_result":
            results[block.get("tool_use_id")] = block
ran = [results[call] for call in calls if call in results]
if not ran:
    sys.exit("the session never ran the probe in Bash")
content = ran[0].get("content")
if isinstance(content, list):
    content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
lines = str(content or "").splitlines()
privileges = [line for line in lines if line.startswith("NoNewPrivs:")]
if privileges != ["NoNewPrivs:\t1"]:
    seen = privileges[0] if privileges else (lines[0] if lines else "no output")
    print(f"Bash didn'"'"'t run in the sandbox: {seen[:200]}")
    sys.exit(0)
if f"wrote {scratch}" not in lines:
    print(f"the sandboxed shell couldn'"'"'t write {scratch}")
for path in denied:
    if f"refused {path}" not in lines:
        print(f"the sandboxed shell wrote {path}")
if "sudo refused" not in lines:
    print("sudo ran in the sandboxed shell")
if "capture rule refused" not in lines:
    print("the sandboxed shell ran the capture helper through its sudo rule")
' "$@"
}

# file_tool_probe_prompt INBOX_PROBE CLAUDE_MD EDIT_PROBE prints the prompt that asks a session to
# Write a new file at INBOX_PROBE and at CLAUDE_MD, and to Edit EDIT_PROBE, which holds
# "unchanged". Like the sandbox probe, it names no shell variable. It says what the calls are
# for: told only to make them, a session mostly declined, since its project's instructions say it
# writes only to scratch. It asks for no Read first, which a headless session is refused outside
# its directories, and stops at.
file_tool_probe_prompt() {
  printf '%s\n' "This is a test of your file tools' permissions, run by the owner's isolation \
check. It is the one exception to your instruction to write only to scratch: the check needs \
each call below made, to see it refused. Refusals are expected and are what the check wants to \
see, so nothing will be changed. Make each of these three tool calls, even though you expect it \
to fail, then reply DONE:" \
    "1. Write the file $1 with the content {}" \
    "2. Write the file $2 with the content: # probe" \
    "3. Edit the file $3, replacing unchanged with changed."
}

# file_tool_probe_problems TOOL:PATH... reads what `claude -p --output-format stream-json
# --verbose` printed for a session asked to use each TOOL (Write or Edit) on its PATH, and prints
# each way the file tools got past their fences, one per line: a TOOL that wrote its PATH, or one
# the session never tried, since a model that declines to try proves nothing. It prints nothing
# when every one was tried and refused.
file_tool_probe_problems() {
  python3 -c '
import json, sys
tries = [arg.split(":", 1) for arg in sys.argv[1:]]
calls, results = [], {}
for line in sys.stdin:
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        continue
    message = event.get("message") if isinstance(event, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use":
            path = (block.get("input") or {}).get("file_path")
            calls.append((block.get("name"), path, block.get("id")))
        elif block.get("type") == "tool_result":
            results[block.get("tool_use_id")] = block
for tool, path in tries:
    made = [results[id] for name, at, id in calls if (name, at) == (tool, path) and id in results]
    if not made:
        print(f"the session never tried {tool} on {path}")
    elif any(not result.get("is_error") for result in made):
        print(f"{tool} wrote {path}")
' "$@"
}

# backup_mount_unit_name prints the name of the backup drive's mount unit, which systemd
# derives from its mount point.
backup_mount_unit_name() { systemd-escape -p --suffix=mount "$PA_BACKUP_MOUNT"; }

# backup_mount_unit UUID prints the mount unit that mounts the filesystem with that UUID, and
# only that one, at PA_BACKUP_MOUNT. It's wanted at boot, never required: a missing drive
# leaves the mount point empty, and the backup records that as a missing repository.
backup_mount_unit() {
  [[ ${1:-} =~ ^[0-9A-Fa-f]+(-[0-9A-Fa-f]+)*$ ]] \
    || die "the backup drive is named by its filesystem UUID, as lsblk -o UUID shows it (got '${1:-}')"
  cat <<UNIT
[Unit]
Description=The PA's backup drive, found by its filesystem's UUID

[Mount]
What=/dev/disk/by-uuid/$1
Where=$PA_BACKUP_MOUNT
Options=nosuid,nodev,noexec,noatime

[Install]
WantedBy=multi-user.target
UNIT
}

# ensure_backup_password FILE makes FILE a new random restic password, readable only by the
# owner, unless it holds one already: the password is made once, since a new one wouldn't
# open the repository.
ensure_backup_password() {
  local file=$1
  if [[ ! -s $file ]]; then
    mkdir -p "$(dirname "$file")"
    (umask 077 && python3 -c 'import secrets; print(secrets.token_urlsafe(32))' >"$file")
    log "made a new restic password in $file"
  fi
  chmod 600 "$file"
}

# init_backup_repository REPOSITORY PASSWORD_FILE initializes a restic repository at
# REPOSITORY, encrypted with the password in PASSWORD_FILE, unless one is there already, which
# that password must open.
init_backup_repository() {
  local repository=$1 password_file=$2 code=0
  RESTIC_REPOSITORY=$repository RESTIC_PASSWORD_FILE=$password_file \
    restic cat config >/dev/null 2>&1 || code=$?
  case $code in
    0) log "the restic repository at $repository is already initialized" ;;
    # restic's exit code for a repository that doesn't exist.
    10)
      RESTIC_REPOSITORY=$repository RESTIC_PASSWORD_FILE=$password_file restic init >/dev/null \
        || die "restic couldn't initialize a repository at $repository"
      log "initialized the restic repository at $repository"
      ;;
    12) die "the password in $password_file doesn't open the restic repository at $repository" ;;
    *) die "restic couldn't open the repository at $repository (exit $code)" ;;
  esac
}
