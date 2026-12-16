# Eval run

- Configuration: files-plus-wiki
- Wiki: librarian version 8ea220fa48b4, dreamed by librarian version 8ea220fa48b4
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
| cross_channel_synthesis | $0.100 | 6 | 14.4 s | $0.100 |
| Overall | $0.100 | 6 | 14.4 s | $0.100 |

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
| duluth-friday | cross_channel_synthesis | scored | yes | 0.50 | 1.00 | $0.100 | 6 | 14.4 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, obsidian_2cc5e7ac0ebbf1d6, gmail_4ce0b5268f61b5e7, icloud_calendar_696340c2ae0ea270, icloud_calendar_1224d84fd44e8a7b
- Cost: $0.100, 6 turns, 14.4 s
- Tool calls: 5 (1 errored)
- Judged irrelevant: icloud_calendar_b8d03afb132d9844
- Judge (correct): Expected: Yes; Mara's Fri shift moved to Thursday so she's off; hotel Harborview Inn Oct 23-25, HV-48213, $169/night; wedding Sat Oct 24, 4 pm, North Shore Lodge. Answer: says yes; shift moved per note (states it); hotel with HV-48213, dates stated, but omits $169 rate (minor); wedding details correct. It adds a caveat that the calendar still shows the late shift, which is accurate to the episode (stale calendar) and doesn't contradict the expected answer, though it hedges. Core facts all present except the rate. The rate omission is a small detail; the main conclusion is yes. I judge it correct, though the rate is missing.

Answer:

> Yes, as far as L0 shows, you and Mara can drive up Friday, Oct 23. One calendar item doesn't match your note, so check it.
>
> - **Your plan:** In your Oct 5 note, Mara's Friday Oct 23 shift "got moved to Thursday, so she's off that Friday." You wrote that you'll drive up Friday and back Sunday [ep:obsidian_ea104c1898d334ac]. An earlier version of the same note says the same thing about the shift and the drive [ep:obsidian_2cc5e7ac0ebbf1d6].
> - **Hotel:** Harborview Inn confirmed one king room, confirmation HV-48213. Check-in is Friday Oct 23 (from 3:00 pm) and check-out is Sunday Oct 25 [ep:gmail_4ce0b5268f61b5e7].
> - **Wedding:** It's Saturday Oct 24 in Duluth. The ceremony is at 4 pm at North Shore Lodge, with the reception after and a cocktail dress code [ep:icloud_calendar_696340c2ae0ea270].
>
> **Check this:** Mara's work calendar still lists a "Late shift" at St. Luke's Hospital on Fri Oct 23, 3:00–11:30 pm [ep:icloud_calendar_1224d84fd44e8a7b]. I found no cancellation or Thursday replacement in the calendar. Your note says it was moved, so the calendar may just not have been updated. It's worth confirming with Mara.
>
> I searched Gmail, calendar and notes, all synced as of 8:00 pm tonight.
