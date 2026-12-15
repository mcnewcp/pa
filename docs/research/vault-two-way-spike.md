# Two-way Sync spike (#194)

Run on 2026-12-14 from 09:04 to 09:31 CST on the devbox, by the owner, with `deploy/home/spike-vault-two-way.sh`. It was the first two-way use of Obsidian's headless Sync client here (obsidian-headless 0.0.14 on Node 22.23.4), and it ran on the owner's one real vault, since their Sync plan has no room for a throwaway. The script is retired since (#206): its levelling, its fence test, its check of the first two-way pass and its way back are the wizard's now (`setup-wizard.sh --view` and `--view-back`), and the script itself is in the repository's history.

The script named a scratch folder, `pa-two-way-spike`, as the view's folder, installed the wrapper and the units from #193, switched the vault copy to two-way with conflicts merged, and went back at the end. The capture and nightly units kept running the main checkout throughout. Every finding is a number, a yes or no, or one of the script's fixed words. Nothing here was read from a note. Times are in seconds. A time "to the owner's Enter" includes their reaction.

**Outcome:** every question was answered, and nothing was sent or changed outside the scratch folder. The copy is pull-only again with no view named, and `check-vault-sync.sh` passes.

## Before the switch: levelling the copy

The pinned client's source says the first two-way pass sends whatever differs between the copy and the server: a delete for a file it once downloaded that is now missing, and an upload for a file that is only in the copy or differs there. So the script first ran the client once in `mirror-remote` mode with the Sync unit stopped. That mode corrects the copy and sends nothing.

| | |
|---|---|
| Mirror passes run | 1 |
| How the last one went | clean |
| Restored, removed, reverted by the client | 0, 0, 0 |
| Files added, removed, changed in the copy outside the scratch folder | 0, 0, 0 |

The copy had not drifted from the server.

## The fence

A process ran under a copy of the installed `pa-capture.service`, with only its `ExecStart=` and `Description=` replaced.

| | |
|---|---|
| It wrote a file inside the scratch folder | yes |
| Its write outside the folder | refused, as a read-only filesystem refuses |
| The capture and nightly units still ran the checkout they ran | yes |

This was the fence's first run under real systemd.

## The questions

### 1. Does a file the host writes reach the Mac and the phone?

| | |
|---|---|
| A new file reached the phone (to the owner's Enter) | yes, 43 |
| It reached the Mac | yes |
| A file written before the Sync unit started two-way reached the phone | yes |

### 2. Does an edit on the phone come back?

| | |
|---|---|
| A tick made on the phone, online, reached the copy | yes, 5 |
| The tick changed nothing of its line but the box | no |
| The rest of the file stayed as the host wrote it | yes |

A device changes more of a ticked line than its box: one line of the file was no longer as the host writes it, ticks aside. That is what a task plugin stamping a completed task would do. The script found the item by its block id all the same.

### 3. The host rewrites the file while the phone holds an edit it hasn't synced

| | The phone offline, the host rewrites | The Sync unit stopped, the host rewrites, the phone ticks |
|---|---|---|
| The tick reached the copy | yes, 12 | yes, 217 (from the unit's start) |
| What the copy held then | both | both |
| What the phone showed, by the owner | both | both |
| Files in the folder the host didn't write (a conflict copy) | 0 | 0 |
| Lines not as the host writes them, ticks aside | 1 | 1 |

The merge kept both sides each time, with no conflict copy. The host's rewrite reached the Mac in 14 seconds while the phone was offline. When the copy held a rewrite the client hadn't sent, the tick took 217 seconds to arrive, against 5 and 12 otherwise.

### 4. Deletes, and files left alone

| | |
|---|---|
| A file the host deleted left the phone (to the owner's Enter) | yes, 12 |
| A file the host wrote once had the same bytes, inode and modification time at the end | yes |

### 5. How should the host replace a file?

| | Written over in place | A hidden temporary file and a rename |
|---|---|---|
| The new version reached a device (to the owner's Enter) | yes, 14 (the Mac) | yes, 6 (the phone) |
| The device showed one file, with the earlier tick kept | yes | yes |
| The copy still held what the host wrote | yes | yes |

A hidden file and a `.tmp` file sat in the folder throughout. The Mac's folder listed neither.

### 6. Does switching to two-way send anything the devices didn't have?

| Outside the scratch folder | Files | Added, removed, changed since level | Sync's activity from the devbox, by the owner |
|---|---|---|---|
| Level, before the switch | 110 | | |
| Right after the first two-way pass | 110 | 0, 0, 0 | nothing |
| At the end of the two-way stretch | 110 | 0, 0, 0 | nothing |
| After going back | 110 | 0, 0, 0 | |

### 7. Does the client report its mode and its conflict strategy?

| | |
|---|---|
| The conflict strategy it reported before the spike set one | merge |
| Set two-way, it reports its mode as `bidirectional` | yes |
| It reports its conflict strategy as `merge` | yes |
| The Sync wrapper accepted the copy, with a view named | yes |
| `pa-vault-sync.service` ran two-way, and its restarts by the end | yes, 0 |

The wrapper checks both, as #193 built it.

### 8. After going back

| | |
|---|---|
| The client reports pull-only, and `vault.env` names no view | yes |
| `check-vault-sync.sh` passes | yes |
| The scratch folder, deleted on a device, left the copy | yes, with 0 files left in it |
| A daily note edited on the phone afterwards reached the copy | yes |

## What this decides

- **The publisher may replace a file either way** (#195). In place and by a hidden temporary file and a rename both arrived whole. A temporary file should be hidden: neither a hidden file nor a `.tmp` file reached the Mac, and the client's source says it never scans a hidden path, while a `.tmp` file is kept back only by a file-type setting.
- **A file written unchanged is left alone**, and a file the host deletes leaves the devices (#195).
- **A publish can rewrite the page while a device holds an unsynced tick** (#199). The merge kept both sides, with no conflict copy, in both directions.
- **A tick can take minutes to reach the copy** when the copy holds a rewrite the client hasn't sent (#199): 217 seconds here. A capture cycle that finds no tick can't conclude there is none on its way.
- **A ticked line isn't the line the host wrote** (#197, #199). A device changed more than the box. The collector must find an item by its id wherever the id now sits on the line, and a publish must expect the line to come back changed.
- **The switch to two-way must level the copy first** (#206, #210), as the spike did. Here the pass found nothing to correct, and the first two-way pass sent nothing.

## What it doesn't show

- Each case ran once, on one day, with a small file.
- What the device added to a ticked line wasn't recorded, only that the line changed.
- What Sync sent is known only from the local counts and the owner's reading of Sync's activity.
- A path that is a file on one side and a folder on the other isn't levelled by a mirror pass. None was met.
- The owner's go or no-go is on #194.
