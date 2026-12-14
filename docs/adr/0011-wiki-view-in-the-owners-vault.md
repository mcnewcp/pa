# The wiki view is a folder of the owner's vault that the host publishes

The owner reads the wiki in Obsidian. Until v0.14.2 that view was a git clone on the Mac, which iCloud Drive carried to the phone: one-way by design, a pull behind, and dependent on the Mac. Nothing the owner did in it reached the PA. v0.14.2 gives the owner an action items page with a checkbox on each open loop (#183), so a tick made on the phone has to come back to the devbox, and both devices have to see a publish without the Mac in between.

So the wiki view becomes one folder of the vault the owner already syncs with Obsidian Sync, and three things change together:

- **The host publishes the wiki into that folder** of the devbox's vault copy. The view is derived: the wiki and L0 hold everything in it.
- **The vault copy syncs two-way**, where it was pull-only, with conflicts merged. The headless Sync client carries the folder to the Mac and the phone, and carries the owner's marks back.
- **The owner's marks on the view come back as episodes.** A tick or a note on the action items page is captured by a collector, as a source of its own, and the librarian applies it as a correction (principle 1). Nothing else typed into the view is read.

The folder is the one place the PA writes outside its own store.

## What holds it

- **The fence.** The units that run the PA's jobs may write the view's folder and nothing else in the vault copy. The rest stays read-only to them, as the whole copy was. Only the Sync client's unit writes the rest, and it writes only what the owner's devices changed. A bug in the PA can't change or delete a note of the owner's.
- **The folder is the host's alone.** A publish mirrors the wiki's layout into it: it writes what changed, puts back an edit made there, and removes what the wiki doesn't have, hidden files aside. So configuration refuses a folder that is, holds, or is in the daily-notes folder, or that is hidden, and the publisher refuses one that is a link.
- **Publishing is host code, not a session.** No session gains a mount or a destination (principle 7). It copies and never links, so nothing a device or the Sync client writes lands in the wiki's working tree, which is the librarian's writable mount. The wiki's tree, its git directory and one commit per run are as before.
- **A file is replaced whole.** Its new bytes are written under a hidden directory of the folder and renamed into place. The two-way spike showed a rename and a write in place both reach a device as one file, and that the client carries no hidden path ([findings](../research/vault-two-way-spike.md)). A file that would be written unchanged is left alone, so the client has nothing to send.
- **A published file is safe beside the owner's notes.** The publisher changes two things in a file's text, by rule, and leaves the wiki's own files as they are.
  - **Links carry the folder's path.** A link to a page, a day log or a file at the wiki's root names its file by its path in the vault, and shows what it showed. A link to a slug with no page names a path in the folder where no file is. Any other link that could open a note is shown as text: a wiki link that isn't one of the wiki's, and a Markdown link that doesn't go to the web or a mail address.
  - **Text is inert.** A fenced block loses its language, so no plugin claims it. HTML, embeds, images, Templater's commands and Dataview's inline queries are escaped and shown as text.
  - **It reads no code.** The publisher keeps no track of where a code block or span starts and ends, so nothing rests on reading Markdown as Obsidian does. A construct is escaped wherever it stands.
- **The action items page belongs to the view, not the wiki.** The host generates it at the folder's root at every publish, from the wiki's loop lines, and publishes it as it does every file: its links inside the folder, its text inert. The wiki never holds it. It isn't committed, linted as a wiki file, or mounted for the assistant, and lint keeps its name from every wiki page. Each item carries an id, a digest of what names its loop, and the host keeps the ids it published in its state under the data root, for the collector that reads the owner's ticks.
- **A failed publish leaves the view as it was.** It is recorded in the status as a reason without content and tried again at the next capture cycle. A wiki that is missing publishes nothing, so the view is never emptied.
- **No VM is shared the vault copy**, and the store check fails if one is. Neither the assistant nor the librarian can reach the way back to the owner's devices.
- **The view is real content.** A development session never reads the vault copy, and checks the view by counts and times alone.

## Considered Options

- **A relay script on the Mac**, sending ticks to the devbox before each pull of the clone. Rejected. A tick made on the phone would wait for iCloud and an awake Mac, and iCloud can leave conflict copies. The owner chose Sync.
- **A vault of its own for the view.** It keeps the owner's vault copy pull-only, and keeps mail-derived text out of the vault the owner's plugins run in. The owner chose it first. Rejected: it needs a Sync plan with more than one vault, which the owner won't pay for. The fence and inert published text stand in for it.
- **Publishing by linking the folder to the wiki's tree.** Rejected. The Sync client and the owner's devices would then write the librarian's writable mount.
- **The action items page committed in the wiki.** Rejected. It changes with the date and with every tick, which would mean a commit every capture cycle in a history that is one commit per run, and a generated list in every eval wiki.
- **Publishing from a session.** Rejected. The assistant has no write path to the store by design, and the librarian's only writable mount is the wiki ([ADR-0007](0007-living-wiki-fenced-librarian.md)).

## Consequences

- **What two-way costs.** Under pull-only, nothing done on the devbox could reach the owner's notes. Now a change made in the vault copy by hand, outside the units, syncs to their devices, and so does whatever differs between the copy and the server when the client first runs two-way. The fence covers the PA's jobs, the development session's rules cover a session, the switch levels the copy first, and Sync's version history is the way back.
- **Wiki text leaves the devbox through the owner's Sync vault**, where it left through iCloud Drive. The destination is the owner's own, end-to-end encrypted, and principle 7's rule stands: no component combines private data, untrusted content, and external communication.
- **Mail-derived text now sits where the owner's plugins run.** The wiki is derived from untrusted content (ADR-0007), and the view used to be a vault with no plugins. So published links carry the folder's path, and published text is inert: no code block a plugin runs, no HTML, no embed, no remote image.
  - An escape shows inside code, which shows a backslash as it is. Ordinary prose, citations, and decision, loop and task lines are published as the wiki has them, their links aside.
  - The rules cover Obsidian and the Dataview, Tasks and Templater plugins as they ship. A plugin set to act on other text, such as an inline query prefix the owner chose, isn't covered. Neither is what only clutters: a tag, a task line in the owner's task queries, or a page's aliases in link suggestions. The owner can leave the folder out of those in Obsidian's own settings.
  - The folder's name is in every link, so configuration refuses one a link can't carry (`# ^ | [ ]`).
- **A wiki file can share a name with a note of the owner's.** A day log is named for its day, as a daily note is. The folder keeps them apart on disk, and links that carry the folder's path keep them apart in Obsidian.
- **What can write the view is what can already write the owner's vault**: their devices and their Obsidian account. A forged daily note is already the owner's word ([ADR-0002](0002-daily-note-capture-header.md)), so a forged check-off adds no new authority.
- **An edit the owner makes to a published wiki file is lost at the next publish.** The librarian stays the wiki's only writer, and the owner corrects the wiki in chat, or by a check-off.
- **The owner's marks on the action items page are kept, and a note is published as they wrote it** (#199). A publish writes each item's latest check-off in L0 onto the page, with any tick or note the page holds that L0 doesn't yet, since a mark can be minutes on its way from a device ([findings](../research/vault-two-way-spike.md)): a page that shows no tick never unticks an item. The note is the one text of the view that isn't made inert or relinked. It is the owner's own word, typed into that file on their device, so the host puts nothing in their vault that a device of theirs didn't. A line that holds an item's id is never read as a note, so mail-derived text can't take that way in.
- **Direction is set for a whole vault, never for a folder.** The client can't sync the view two-way and the rest pull-only, which is why the fence, not the client, keeps the PA out of the owner's notes.
- **The client is in open beta**, and this is its first two-way use here. Its pin is bumped deliberately, and the Sync unit refuses to run unless the vault is set up as the configuration expects.
- **The roadmap's two rules are replaced**: that the vault copy is pull-only, and that nothing flows back from the view.
