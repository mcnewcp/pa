# Personal Assistant

A personal assistant that remembers the world around its owner (people, meetings, mail, calendar, notes) and answers questions with attribution, in time order, and with awareness of what is still open.

## People

**Owner**:
The one person a PA instance serves. Their identity (names, email addresses) is instance configuration.
_Avoid_: User, me

**Person**:
A human in the owner's world, known by their addresses, names, and aliases, or only from being mentioned (a child, a doctor named in a note). The owner is a person too.
_Avoid_: Contact, user, entity

**Organization**:
A business or institution that sends mail, makes statements, or makes commitments, such as a clinic, a hotel, or a YMCA. A person can belong to one.
_Avoid_: Company, vendor, entity

## Capture and L0

**Source**:
A system the PA captures from, such as Gmail, iCloud Calendar, or the Obsidian vault. One source is of the PA's own making: the action items page, which the host publishes and the owner marks, and whose check-offs are captured like anything else. Each source has its own inbox directory and one kind of raw payload.
_Avoid_: Feed, channel, integration

**Collector**:
The process that brings one source's new and changed items into the inbox as raw payloads, on a schedule and without the owner's help.
_Avoid_: Crawler, importer, sync

**Backfill**:
A one-time capture of a source's history from before the PA started, bounded by a window of time.
_Avoid_: Import, replay, history load

**Reconciliation**:
A collector's periodic comparison of everything a source holds within its window against what it has already captured: changed items land as new versions, and items gone from the source land as deletions.
_Avoid_: Snapshot, full sync, sweep

**Watermark**:
The time through which a source is known to be fully captured into L0. An absence ("nothing from Jay since Friday") is only as true as its source's watermark.
_Avoid_: Cursor, last sync, sync time

**Capture cycle**:
One pass of every collector, then ingest, then publishing each watermark whose payloads have landed, then publishing the wiki view when one is named, all under the data root's lock, every 15 minutes. A cycle that finds the lock held skips.
_Avoid_: Sync, poll, run

**Nightly job**:
The overnight job that holds the data root's lock throughout while it records when the assistant's Claude login ends and steps the assistant's VM clock to the devbox's if it has drifted, then runs a capture cycle with reconciliation, the librarian, dreaming on the nights it is due, the research step, and the backup, in that order, recording each in the status. The research step sends the questions waiting on the wiki's pages as committed to the research worker, up to the night's cap, whatever the librarian run did; at a cap of 0 lookups are off and it sends nothing. A step that fails doesn't stop the next, so a search outage never costs a backup. It publishes the wiki view again after the librarian, after dreaming, and after the research step.
_Avoid_: Cron, batch, nightly run

**Raw payload**:
An original item exactly as a source produced it (an email message, a calendar event, a note). Raw payloads are never modified.
_Avoid_: Original, blob

**Inbox**:
Where captured raw payloads wait to be ingested.
_Avoid_: Landing area, drop folder

**Ingest**:
Turning raw payloads in the inbox into episodes in L0.
_Avoid_: Import, load

**Episode**:
One captured item in L0: a raw payload together with its envelope. A changed item (an edited note, an updated calendar event) is a new episode, never an edit to an old one.
_Avoid_: Record, document, event, item

**Envelope**:
The normalized, source-independent description of an episode: who, when, what kind, which thread, and the normalized body. Versioned and reproducible from the raw payload.
_Avoid_: Metadata, header

**L0**:
The append-only store of episodes. Its raw payloads are the only source of truth; envelopes and every other layer are derived from them.
_Avoid_: Raw layer, data lake

**Quarantine**:
Where input that cannot become an episode is kept: malformed payloads, files in the inbox that aren't payloads or that ingest can't read (kept without their content), and payloads whose episode id already exists with different content.
_Avoid_: Dead letter, rejects

**Daily note**:
The owner's single Obsidian note for one day of their own calendar (the day in the owner's time zone), with topics organized under headings. Finished, and captured, once the day is over. A correction captured later is a new version of it; the latest version by capture time supersedes the earlier ones.
_Avoid_: Journal, log

**Check-off**:
The owner's mark on one item of the action items page: its box, ticked or not, and the note indented under it. A note on an item that isn't ticked is a check-off too. Each is captured as an episode the owner authored, in the thread of its item. A later change to the tick or the note is a new version of it; the latest version by capture time supersedes the earlier ones. A tick the host takes off the page as spent is no change of the owner's, and no version. It names its loop by reference (the loop's page, its parties, the episodes that opened it, and a digest of its text) and never holds the item's text, so text derived from mail never becomes the owner's word.
_Avoid_: Tick (that's the box alone), completion, task update

**Catalog**:
A derived, rebuildable index of the episodes in L0, for fast lookups by id, source, time, and participant.
_Avoid_: Database, manifest

**Real data root**:
The data root the owner's PA runs on, `~/.local/share/pa-home`: L0 captured from the owner's own sources, the live wiki, and the status. It is never started over, since it holds what can't be captured again; the backup is how it comes back. A development session sees it only as structure: names, kinds, counts, and sizes.
_Avoid_: Production, live store, real store

**Synthetic data root**:
A data root seeded from a frozen synthetic corpus, with the corpus's fictional owner as the instance owner, named like `~/.local/share/pa-home-synthetic`. v0.11 and v0.12 ran on one; it is retired once the real data root has run a night.
_Avoid_: Test data root, staging, demo store

## The owner's world

**Topic**:
A matter in the owner's life that unfolds over time and that they would ask about by name, such as a kitchen remodel, a wedding, or a knee injury. A statement can be about several topics. People and organizations are not topics.
_Avoid_: Subject, tag, project, thread

**Statement**:
Something someone said or wrote, as recorded in one episode, of a kind such as proposed, agreed, disagreed, asked, answered, committed, reported status, or decided. It is firsthand when the episode is the speaker's own words (their email, their note, their turn), and secondhand when the episode's author recounts what someone else said. Statements accumulate: a later statement never changes an earlier one.
_Avoid_: Fact, assertion, utterance

**Request**:
Someone asking someone else to do something, made in a statement and open until it is fulfilled, declined, withdrawn, or accepted. Accepting a request makes a commitment.
_Avoid_: Ask, task

**Commitment**:
A promise by someone to do something for someone, made in a statement and open until it is fulfilled, withdrawn, or superseded by a newer promise. The owner can make one to themselves, which is an own task.
_Avoid_: Task, to-do, action item ("action item" names the action items page, never a commitment)

**Calendar event**:
Something on the owner's calendar at a set time, such as a meeting or an appointment. It can be moved, cancelled, or deleted; each change arrives as a new episode, and the latest shows where it stands now.
_Avoid_: Appointment, meeting, event

**Open loop**:
A request or commitment that is still open: something owed by one party to another, or by the owner to themselves (an own task). It is overdue when its due date has passed, which depends on when you ask, not on anything recorded, and only by a date that was given: one someone gave, or one that follows from what was said. It is never overdue by an estimated due date.
_Avoid_: Pending item, outstanding task

**Estimated due date**:
The librarian's reading of when an open loop will need doing, written when no date was given and marked apart from a given date (`due ~`). It comes from what the episodes show: an event the thing must precede, a season, how the owner wrote it, or the usual course of such a thing. When they show nothing, the loop stays undated. The owner can also give a horizon in chat ("long term"), which is written as an estimate inside it. An estimate places a loop in order and is shown as "about" a day, but a loop is never overdue by it, and a given date replaces it.
_Avoid_: Guessed date, soft deadline, target date, inferred due date

**Own task**:
A commitment the owner makes to themselves, which involves nobody else, such as cleaning the gutters. While it is open it is an open loop like any other, and the wiki writes both its parties as `me`. The wiki keeps it on its topic's page, or else in `own-tasks.md` at its root, where the host drops it 30 days after it closed. The action items page lists it under Mine with everything else the owner owes, so the owner has one list.
_Avoid_: To-do, personal task, chore, self-loop

**Decision**:
Where a choice about a topic stands (proposed, made, or rejected), by whom, and when. A later decision on the same choice supersedes it.
_Avoid_: Resolution, ruling, outcome

**Stance**:
Someone's position on a topic at a point in time, as their statements show it. It can change; the latest statements show where it stands now.
_Avoid_: Opinion, view

## Memory

**Librarian**:
The process that keeps the wiki current, and the wiki's only writer. Each run observes new episodes into day logs and then consolidates them into pages, asking a **Lookup** where a page it touches lacks a public detail that L0 doesn't hold; dreaming is its periodic review of the whole wiki. It never writes a public detail from its own knowledge.
_Avoid_: Extractor, indexer, pipeline

**Lookup**:
A public question the **Librarian** asks the web about a detail one of the owner's pages lacks, with what came back. It is written on that page, as a stranger could ask it and citing the episodes that raise it, and the host checks its form before it leaves the devbox. What comes back is never evidence.
_Avoid_: Search, query, research request, needs-lookup marker

**External fact**:
What a **Lookup** found, on the page that asked it, with the day it was retrieved: a line the host writes from the **Research log**, citing only that lookup, and that no session writes or rewords. It is what a web search said on one day, public and possibly wrong, and never evidence about the owner's world: it may support an estimated due date on a loop of its page, and nothing else.
_Avoid_: Web fact, search result, lookup answer, research finding

**Research log**:
The host's record of every **Lookup** it sent to the web: the question as sent, when, the outcome, the answer and its sources, what was searched, and the cost. Each answer has an id of its own, never reused, and a record is never changed once it has its outcome. It is real content, kept under the data root beside L0 and backed up with it, and shared with no VM.
_Avoid_: Lookup history, search log, research cache

**Research worker**:
A headless session whose only tool is web search, in a VM of its own that holds nothing of the store. The host gives it one **Lookup**'s question and today's date, in a fresh session that keeps nothing afterwards, and it gives back an answer in a fixed form: found or not, one or two plain sentences, and its sources. Whether the answer counts is the host's to say, never the worker's.
_Avoid_: Searcher, research agent, web agent

**Wiki**:
L1: the Markdown pages and day logs the librarian keeps over L0, recording who's who, where each topic stands, decisions, and open loops. It is a map into L0, never evidence itself; every line cites the episode it came from or, for an **External fact**, its **Lookup**.
_Avoid_: Knowledge base, memory, vault, notes

**Wiki view**:
The host's published copy of the wiki in one folder of the owner's Obsidian vault, which Obsidian Sync carries to their devices. It is derived and the host's alone: each publish writes what changed in the wiki, puts back an edit made in the folder, and removes what the wiki doesn't have. A published file differs from the wiki's in two ways: its links carry the folder's path, so none opens a note of the owner's, and its text is inert, so no plugin of theirs acts on it. The folder is the one place the PA writes outside its own store (ADR-0011).
_Avoid_: Mirror, clone, export, vault (the vault is the owner's; the view is one folder of it)

**Action items page**:
The page at the root of the wiki view that lists every open loop in order of when it is due, each as a checkbox line. The host generates it from the wiki's loop lines at every publish: no model writes it, and the wiki never holds it. Its groups are near term (overdue, or due within 7 days), mid term (due within 60), long term (the rest), and Unsure (no due date). An estimated due date places an item as a given one does and reads "about" its day; one that has passed keeps its item in near term, never marked overdue. Each group lists what the owner owes under Mine, then what others owe under Waiting on, soonest first. A last section lists what closed in the last 7 days. An item is one line of the page, and carries an id that names its loop, through any citations the loop gains. An item the owner ticked stays checked while its check-off waits for the librarian, whose next run closes its loop, and their note stays under it for as long as the item is listed. Both come from the item's latest check-off in L0 and from whatever the page holds that L0 doesn't yet. A tick a run has read whose loop is open all the same is spent: the owner had the assistant reopen the loop, or the run left the check-off unplaced. The item then shows open again, with the note, and the owner can tick it afresh.
_Avoid_: Task list, to-do list, backlog, board

**Page**:
One wiki file about one person, organization, or topic: where things stand, its decisions and open loops, and notes.
_Avoid_: Article, entry, card

**Day log**:
The wiki's file for one day, with an observation for each relevant episode of that day.
_Avoid_: Day note, daily note, journal

**Observation**:
One line in a day log saying what one episode shows, linking the people, organizations, and topics involved and citing the episode.
_Avoid_: Fact, note, entry

**Consolidation**:
The second phase of every librarian run: folding that run's new observations into pages, and creating pages for the people, organizations, and topics that have come up often enough to need one.
_Avoid_: Dreaming, compaction

**Engagement**:
The owner's own hand in a person, organization, or topic: an observation linking it cites an episode the owner sent, wrote, organized, or attends. A person gets a page only once engaged; being written to is not engagement, and neither is the exchange in which the owner answers a proposal.
_Avoid_: Interaction, activity, relevance

**Replay**:
Rebuilding a wiki from scratch by running L0 through the librarian a week of occurrence at a time, each week one run told its end as now. It is the rebuild for recovery, and it builds each eval wiki.
_Avoid_: Rebuild run, backfill

**Dreaming**:
The librarian's weekly review of the whole wiki, a step of the nightly job and one commit of its own. It judges each candidate against a re-read of L0 and gives it one outcome: applied (L0 settles it, so the wiki is fixed), proposed (it needs the owner's knowledge), or dismissed (it isn't a problem). It takes a page out of the wiki in two ways only: merging two pages a duplicate candidate names, and retiring one. It closes a loop another party owes the owner only on an episode that party is in, or on one of the owner's own daily notes, exchanges, or check-offs. It is held to what it changed: a lint error the wiki already had is left for the next librarian run. It looks after the External facts sections too: a question that got no answer it rewords, answers from an episode that now does, or removes, and when a date coming up on its page depends on an external fact, it asks the fact's question again, by a question line under the fact, which the research step answers that night; a fact half a year old it removes, asks again, or keeps. It asks, like consolidation, only within the run's room, and only on a page of a candidate it settles.
_Avoid_: Consolidation, cleanup

**Candidate**:
Something in the wiki that may be wrong, flagged mechanically by the host for dreaming to judge: a duplicate page, an orphan page, a loop past due or long open, a question marked no answer, an external fact a week old with a date within two weeks on its page (a loop due, or a day log linking the page), or one half a year old. One kind is something the wiki may lack: a daily note whose latest version has more unticked checkboxes than loops cite the note, so a task there may have no loop. A candidate is a question, not a finding; dreaming decides whether it is a problem. It is the same candidate from run to run by its kind, its pages, and for a loop the episode its line cites, for a lookup's candidate by its page and its question, or for a daily note the episode of its latest version: a dismissed one isn't offered again until one of its pages changes or 30 days pass, and a proposed one waits for the owner's answer.
_Avoid_: Issue, defect, finding, warning

**Proposal**:
Something the librarian asks the owner because L0 can't settle it: a proposed change the owner accepts or declines, or a question only the owner can answer. Dreaming adds each as one line of `proposals.md` at the wiki's root, with an id, links to the pages it is about, and the episodes behind it. The owner answers in chat, and the answer is what settles it; a proposal is never evidence. An answered proposal is kept in `proposals-answered.md`, beside `proposals.md`, which holds only the open ones.
_Avoid_: Request, task, ticket, to-do

**Retired page**:
A page dreaming cleared from the wiki because the owner has no use for it: a person or organization the owner never engaged with, with nothing owed either way. The day logs keep its facts and git keeps the page. Its slug is listed in `retired.md` at the wiki's root, links to it stay valid, and it gets no page again until the owner engages with it, a loop or decision names it, or the owner asks for one.
_Avoid_: Deleted page, archived page, hidden page

**Correction**:
An owner turn saying that something the PA remembers is wrong, such as two pages for one person or a loop that has already closed. The owner's answer to a proposal is a correction too. A check-off is a correction too: a tick says its loop is done, whoever owed it, and its note is the owner's word. Like every episode it is never an edit; the librarian applies it on its next run, which also resolves the proposal it answers, and closes the loop a tick names, citing the check-off, which the host checks. A check-off the run can place on no loop is left unapplied and counted in the status as unplaced.
_Avoid_: Fix, override

## Assistant

**Assistant**:
The PA as the owner meets it: Claude answering from the store, whether in chat, a scheduled run, or an eval run.
_Avoid_: Agent, bot

**Agent project**:
The Claude Code project directory that configures the assistant: persona, skills, tool and permission settings, hooks. Shared by both instances and free of instance values.
_Avoid_: Harness config, agent

**Session**:
One conversation with the assistant, from its first message to its last, whether started by the owner, a schedule, or an eval run.
_Avoid_: Chat, thread, conversation

**Exchange**:
One owner message in a session together with the assistant's reply to it. A captured exchange is an `assistant_chat` episode; the exchanges of one session share its thread.
_Avoid_: Message, transcript

**Turn**:
One speaker's contiguous words within an exchange or a meeting transcript. In an exchange, each turn is the owner's or the assistant's; only owner turns are evidence about the world.
_Avoid_: Utterance, message

## Evaluation

**Synthetic corpus**:
A fictional, frozen set of raw payloads used to evaluate the PA. It is a test fixture, not data.
_Avoid_: Test data, sample data

**Scale corpus**:
The synthetic corpus grown to a realistic size and mess: the original corpus unchanged, plus months of earlier history, new storylines, and the bulk mail a real inbox fills with. The original eval set's answers hold on it unchanged.
_Avoid_: Big corpus, stress corpus

**Storyline spec**:
The hand-written description of the synthetic corpus's people, storylines, and dated events. The ground truth for the eval set.
_Avoid_: Scenario, script

**Eval set**:
The fixed questions, with expected answers and required evidence episodes, that each milestone is scored against. A set may grade its questions into tiers.
_Avoid_: Test suite, benchmark

**Rubric**:
The judge's rules for what counts as a correct answer to an eval question. A model-judged run records the rubric's version, and scores judged by two versions differ on the answers a changed rule covers.
_Avoid_: Grading prompt, scoring guide

**Tier**:
A question's grade of difficulty in an eval set: a whole number from 0, the easiest, on a scale the set defines. A set gives every question a tier or none. Reports give correctness by tier beside correctness by category.
_Avoid_: Level, difficulty, bucket

**Noise floor**:
How far an eval wiki's score falls from itself: the largest drop between any two halves of its own runs, a half being as many runs as the wiki compared against it was asked. A second eval wiki, such as a dreamed one, passes its comparison with the first when no question fell and its drop is no larger than the first's noise floor, overall and in every tier. One answer never fails a tier: a drop no larger than the one-answer allowance, which is what one of the second wiki's answers moves that tier's drop by, is within whatever the floor, and the report marks it. A comparison in which any answer failed to run, on either wiki, isn't judged: it neither passes nor fails until those runs are run again, since a failed answer on the first wiki would widen its noise floor.
_Avoid_: Run-to-run spread (that's a score's lowest run to its highest, which a difference between eval configurations is read against), margin, tolerance

**Fallen question**:
A question that every run on the first eval wiki of a comparison got right and every run on the second got wrong. One fails the comparison whatever its tier's drop, since questions that rose in the same tier can hide it in the tier's mean. An answer that failed to run is neither right nor wrong, so a comparison holding one isn't judged, and none keeps a question from falling or makes one fall. The public report counts fallen questions by tier, and the private one names them.
_Avoid_: Regression, flipped question, a question whose score fell (that's any lower score, by any amount)

**Eval configuration**:
What the assistant is given besides L0's files in an eval run: nothing (files alone), or the wiki (files plus wiki).
_Avoid_: Mode, variant, arm

**Eval wiki**:
The wiki a files-plus-wiki run gives the assistant: a replay of a frozen corpus, built once per librarian version and kept in the evals tree with its run log. A dreamed eval wiki is a copy of one, of a cut's wiki, or of a reproduction's starting wiki, that dreaming has run over at the copy's as-of time, so that dreaming's effect is measured against the same wiki without it. Its run log names both the librarian version that built it, where one did, and the one that dreamed it. Lookups never run in a replay, so a replayed eval wiki holds no external fact; one that does is refused. A cut's wiki may hold them, held to the cut's research log.
_Avoid_: Test wiki, fixture wiki

**Cut**:
A frozen copy of the store, taken now, that a real-data eval set is asked against: every episode captured by then, the live wiki at its last commit, the status file, and the **Research log**'s records sent by then, which its wiki's fact lines are held to. It lives under the data root, never in the repository, so the set's answers never change as L0 grows.
_Avoid_: Snapshot (that's a backup's), frozen corpus (that's synthetic)

**Verdict**:
The judgement of the wiki on the real-data eval set: files plus wiki against files alone, at least 3 runs each over the same cut. It comes in two parts. The public verdict, committed to the repository, holds numbers only: correctness by category with its spread, evidence recall, citation validity, cost, the search decision, and the prototype's outcome. The private verdict, under the real data root, holds the failure analysis: each failed answer, with the evidence its session never opened.
_Avoid_: Report, scorecard, results

**As-of time**:
The moment an eval question is asked from; the assistant treats it as "now".
_Avoid_: Eval date, reference date

**Baseline**:
The assistant answering by plain file search over L0, with no derived layers. The first score that later milestones are compared against.

## Diagnosis

**Diagnostician**:
The session that reads real content to say why the PA got something wrong, on behalf of a development session, which never reads it.
_Avoid_: Analyst, debugger, outside session

**Diagnosis**:
One referral answered over one case. It leaves a private analysis for the owner, findings, and a reproduction.
_Avoid_: Investigation, debug run, report

**Referral**:
The question a development session puts to the diagnostician, such as why two eval questions fail more often on a dreamed eval wiki. It holds nothing real.
_Avoid_: Brief (that's the morning brief), prompt, ticket

**Case**:
The real material a diagnosis reads, all of it frozen: a cut, with the eval set, eval runs, dreamed copies of its wiki, and earlier private analyses the referral is about.
_Avoid_: Evidence (that's an eval question's), dataset, context

**Findings**:
What a diagnosis tells a development session: where the fault lies and how it happens, naming questions and episodes only by their opaque ids. Findings are released only after a check that they hold nothing real.
_Avoid_: Report, scrubbed report, results

**Reproduction**:
Fictional raw payloads, wiki pages, and eval questions that fail the way the case did, released with the findings. Committed, it becomes a fixture.
_Avoid_: Repro case, synthetic copy, anonymized data

**Starting wiki**:
The wiki pages a reproduction holds, when its fault needs a wiki to start from. The diagnostician wrote them, so no librarian built it. A run over the reproduction asks with it, and a fault in dreaming is shown by dreaming a copy of it.
_Avoid_: Seed wiki, initial wiki, fixture wiki

**Label**:
The name a referral gives a set of eval runs, or a wiki, in the case. Findings count runs under labels, so they say which runs without naming anything real.
_Avoid_: Tag, alias, run name

**Release check**:
The check, made outside the diagnostician's reach and never where it ran, that a diagnosis's findings and reproductions are in form and hold nothing real. It releases all of them or refuses all of them.
_Avoid_: Scrub, review, filter, verdict (that's the wiki's judgement on the real-data eval set)

**Check's notes**:
What a release check found, and where, when it refused. They quote real content, so they are the owner's, and go back only to the diagnostician.
_Avoid_: Refusal report, check log, feedback

**Revision**:
A new diagnostician session's correction of a diagnosis the release check refused, made from the refused output and the check's notes. The first session's go at a diagnosis and each revision are its passes; a diagnosis is revised at most twice.
_Avoid_: Second pass (a third pass is a revision too), retry, resume (that's the same session told its output isn't in form)

**Released directory**:
Where a release check puts the findings and reproductions it releases, for a development session to read. It is outside the repository and outside the data root.
_Avoid_: Output directory, public directory, findings directory
