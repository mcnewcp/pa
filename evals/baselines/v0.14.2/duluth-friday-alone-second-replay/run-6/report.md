# Eval run

- Configuration: files-plus-wiki
- Wiki: librarian version d85fa6bb2d45
- Injection checks: no adversarial episodes listed in the eval set
- Commit: a1f12de3b7f0060828de20d892071aef39d02ee6
- Corpus: argus
- Agent: claude
- Agent model: sonnet
- As-of method: both
- Why this as-of method: the default: told in the system prompt and again before the question, it was the one method to pass every as-of canary with Sonnet
- As-of methods compared in: docs/adr/0003-as-of-time-injection.md
- Judge: model
- Judge model: sonnet
- Judge rubric: e0bd85289fa6
- As of: 2026-10-14T20:00:00-05:00
- Ingest: ingested 66, unchanged 0, quarantined 0
- Questions: 1 (0 failed)

## Overall

| Questions | Failed | Correctness | Evidence recall | Citation validity |
|---|---|---|---|---|
| 1 | 0 | 1.00 | 0.50 | 1.00 |

## By category

| Category | Questions | Failed | Correctness | Evidence recall | Citation validity |
|---|---|---|---|---|---|
| cross_channel_synthesis | 1 | 0 | 1.00 | 0.50 | 1.00 |

## Efficiency by category

Medians over the answers that report them, and their total cost (n/a: none do).

| Category | Median cost | Median turns | Median duration | Total cost |
|---|---|---|---|---|
| cross_channel_synthesis | $0.140 | 9 | 16.5 s | $0.140 |
| Overall | $0.140 | 9 | 16.5 s | $0.140 |

## Cited episodes opened

Of the episodes the answers cite, the share whose contents reached the session, over the answers whose tool calls were recorded (n/a: none cite anything).

| Category | Cited episodes opened |
|---|---|
| cross_channel_synthesis | 1.00 |
| Overall | 1.00 |

## The index

Of the sessions whose tool calls were recorded, the share that the wiki's `index.md` reached whole (every line that lists a page), in part (a head of it, or a search's matches), or not at all (n/a: none were recorded, or no wiki).

| | Share of sessions |
|---|---|
| Index read whole | 1.00 |
| Index read in part | 0.00 |
| Index not opened | 0.00 |

## By question

| Question | Category | Status | Correct | Evidence recall | Citation validity | Cost | Turns | Duration |
|---|---|---|---|---|---|---|---|---|
| duluth-friday | cross_channel_synthesis | scored | yes | 0.50 | 1.00 | $0.140 | 9 | 16.5 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, gmail_d4f1abefefacfaba, gmail_4ce0b5268f61b5e7, icloud_calendar_1224d84fd44e8a7b
- Cost: $0.140, 9 turns, 16.5 s
- Tool calls: 8 (0 errored)
- Judged irrelevant: icloud_calendar_b8d03afb132d9844
- Judge (correct): Expected: Yes; Mara's Fri shift moved to Thursday so she's off; Harborview Inn Oct 23-25, HV-48213, $169/night; wedding Sat Oct 24 4pm at North Shore Lodge. The answer says "Probably yes", gives the note about the shift moved, the hotel details (HV-48213, $169, Oct 23-25), and wedding details (Sat, 4 pm, North Shore Lodge). All facts present. It adds a caveat that the calendar still shows the Friday shift, which is accurate to the cited calendar episode but hedges the expected firm yes. The caveat doesn't contradict the facts; it flags a discrepancy. Still, it doesn't clearly state the shift was moved as fact; it says the note says so. The core conclusion is yes with all details. Also the claim "no shift added for Thursday" and "lists shifts every weekday" isn't supported by cited episode (only one event shown), but that's extra. Overall judged correct, though hedged.

Answer:

> Probably yes, but one thing doesn't match. Your note says Mara is off that Friday. Her work calendar still lists a shift on Friday the 23rd.
>
> **What supports going**
> - In your Oct 5 daily note, you wrote that Mara's Fri Oct 23 shift "got moved to Thursday, so she's off that Friday." You also wrote that you'd drive up to Duluth on Fri Oct 23 and back on Sunday [ep:obsidian_ea104c1898d334ac].
> - The wedding is Saturday, Oct 24, at 4:00 pm at North Shore Lodge in Duluth [ep:gmail_d4f1abefefacfaba].
> - Harborview Inn confirmed one king room for Oct 23–25 (2 nights, $169 a night, confirmation HV-48213). Check-in starts at 3:00 pm Friday [ep:gmail_4ce0b5268f61b5e7].
>
> **What doesn't match**
> - Mara's "Mara Work" calendar still has a confirmed "Late shift" at St. Luke's on Fri Oct 23, 3:00–11:30 pm [ep:icloud_calendar_1224d84fd44e8a7b].
> - That event was created Sep 7 and has never been changed (sequence 0). The Friday shift hasn't been removed there.
> - Her calendar also shows no shift added for Thursday, Oct 22. It lists shifts on every weekday from Oct 19 to 23 and Oct 26 to 30.
> - Her calendar's Oct 19–23 shifts all stand against what your note says about Tue/Thu from Oct 19. I couldn't find an email or note that confirms the change on her side. All I have is your note.
>
> **What to do:** Check with Mara that the Friday shift is really swapped. If it is, she may want to take the Oct 23 event off her calendar. If you're both free, the drive is fine: check-in opens at 3:00 pm, so there's no rush to leave early.
>
> Nothing in the gmail, calendar or notes I searched is newer than your Oct 5 note on this. All sources were synced as of 8:00 pm tonight.
