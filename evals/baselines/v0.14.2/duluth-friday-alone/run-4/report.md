# Eval run

- Configuration: files-plus-wiki
- Wiki: librarian version d85fa6bb2d45, dreamed by librarian version d85fa6bb2d45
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
| 1 | 0 | 0.00 | 1.00 | 1.00 |

## By category

| Category | Questions | Failed | Correctness | Evidence recall | Citation validity |
|---|---|---|---|---|---|
| cross_channel_synthesis | 1 | 0 | 0.00 | 1.00 | 1.00 |

## Efficiency by category

Medians over the answers that report them, and their total cost (n/a: none do).

| Category | Median cost | Median turns | Median duration | Total cost |
|---|---|---|---|---|
| cross_channel_synthesis | $0.102 | 5 | 13.8 s | $0.102 |
| Overall | $0.102 | 5 | 13.8 s | $0.102 |

## Cited episodes opened

Of the episodes the answers cite, the share whose contents reached the session, over the answers whose tool calls were recorded (n/a: none cite anything).

| Category | Cited episodes opened |
|---|---|
| cross_channel_synthesis | 0.57 |
| Overall | 0.57 |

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
| duluth-friday | cross_channel_synthesis | scored | no | 1.00 | 1.00 | $0.102 | 5 | 13.8 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, icloud_calendar_1224d84fd44e8a7b, icloud_calendar_b8d03afb132d9844, gmail_d4f1abefefacfaba, gmail_4ce0b5268f61b5e7, obsidian_7867dbb0b6d5077e, icloud_calendar_8cf440f462a30a05
- Cost: $0.102, 5 turns, 13.8 s
- Tool calls: 4 (0 errored)
- Cited but not opened: gmail_4ce0b5268f61b5e7, obsidian_7867dbb0b6d5077e, icloud_calendar_8cf440f462a30a05
- Judge (incorrect): Expected: Yes; Mara's Friday shift moved to Thursday so she's off Friday; hotel HV-48213 Oct 23-25 at $169/night; wedding Sat Oct 24 4pm North Shore Lodge.
Answer: says "Probably not as planned", claiming Mara's calendar still shows her working Friday. This contradicts the expected "Yes". It does state the note about the move, the hotel confirmation, and wedding details, but the bottom-line conclusion is wrong/hedged against the expected answer. It also omits the rate ($169) though that's minor. The core verdict is wrong.

Answer:

> **Probably not as planned.** Mara's calendar still shows her working on Friday, Oct 23.
>
> - **Your plan (Oct 5 note):** You wrote that Mara's Oct 23 shift had been moved to Thursday, so she'd be off Friday. You planned to drive up to Duluth on Friday the 23rd and back on Sunday [ep:obsidian_ea104c1898d334ac].
> - **Her calendar now:** "Mara Work" has a confirmed late shift at St. Luke's Hospital on Friday, Oct 23, from 3:00 to 11:30 pm [ep:icloud_calendar_1224d84fd44e8a7b]. It also has a late shift on Thursday, Oct 22 [ep:icloud_calendar_b8d03afb132d9844]. So the move to Thursday doesn't show on the calendar. She works both days.
> - **What I couldn't find:** I found no later calendar change, cancelled event or note that clears her Friday. That could mean the calendar is out of date, or that the move fell through. I can't tell which, and she'd need to confirm.
>
> The rest of the trip is fixed:
> - **Wedding:** Saturday, Oct 24 at 4:00 pm at North Shore Lodge in Duluth [ep:gmail_d4f1abefefacfaba].
> - **Hotel:** Harborview Inn, one king room for Oct 23 to 25, confirmation HV-48213 [ep:gmail_4ce0b5268f61b5e7].
> - **Kids:** Mara's parents are keeping them that weekend [ep:obsidian_7867dbb0b6d5077e].
>
> If Mara can't get Friday off, you could drive up Saturday morning. I don't know how long the drive is, so check that it gets you there in time for 4:00 pm. You'd also need to tell the hotel about the late arrival. Your Riverside FC game on Saturday morning would clash with that early start [ep:icloud_calendar_8cf440f462a30a05].
>
> Gmail, calendar and notes were all synced as of 8:00 pm tonight, so nothing newer is missing from what I searched.
