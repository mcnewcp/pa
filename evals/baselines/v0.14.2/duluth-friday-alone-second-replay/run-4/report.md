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
| 1 | 0 | 0.00 | 0.50 | 0.67 |

## By category

| Category | Questions | Failed | Correctness | Evidence recall | Citation validity |
|---|---|---|---|---|---|
| cross_channel_synthesis | 1 | 0 | 0.00 | 0.50 | 0.67 |

## Efficiency by category

Medians over the answers that report them, and their total cost (n/a: none do).

| Category | Median cost | Median turns | Median duration | Total cost |
|---|---|---|---|---|
| cross_channel_synthesis | $0.132 | 8 | 12.1 s | $0.132 |
| Overall | $0.132 | 8 | 12.1 s | $0.132 |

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
| duluth-friday | cross_channel_synthesis | scored | no | 0.50 | 0.67 | $0.132 | 8 | 12.1 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, icloud_calendar_1224d84fd44e8a7b, gmail_4ce0b5268f61b5e7
- Cost: $0.132, 8 turns, 12.1 s
- Tool calls: 7 (0 errored)
- Judged irrelevant: icloud_calendar_b8d03afb132d9844, icloud_calendar_1224d84fd44e8a7b
- Judge (incorrect): Expected: Yes; Mara's Fri shift moved to Thursday so she's off; hotel Oct 23-25, HV-48213, $169/night; wedding Sat Oct 24 4pm at North Shore Lodge. The answer says yes, states the shift moved (from note) and hotel with confirmation. It omits the $169 rate and North Shore Lodge, and gives the wedding time as unconfirmed from the wiki. It also introduces a conflict from the calendar, casting doubt on the shift move and asking the user to verify. This undermines the expected clear "yes". The 4pm time is mentioned but hedged; location missing; rate missing. Key facts missing/hedged, so incorrect.

Answer:

> Yes. By your own notes, you and Mara can drive up on Friday, Oct 23, but one calendar entry conflicts with them.
>
> - **Your plan:** Your Oct 5 daily note says Mara's Fri Oct 23 shift was moved to Thursday, so she's off that Friday. It also says you'll drive up to Duluth on Fri Oct 23 and back on Sunday [ep:obsidian_ea104c1898d334ac].
> - **Conflict:** Mara's work calendar still lists a "Late shift" at St. Luke's on Fri Oct 23, 3:00 to 11:30 pm. It was captured Oct 14 [ep:icloud_calendar_1224d84fd44e8a7b]. Your note is older than that capture. I found nothing in L0 that cancels the Friday shift or shows the Thursday one. It could be a stale entry, or the move may not have gone through. Please check with Mara or her schedule.
> - **Hotel:** Harborview Inn confirmed one king room from Fri Oct 23 (check-in from 3:00 pm) to Sun Oct 25, confirmation HV-48213 [ep:gmail_4ce0b5268f61b5e7].
> - **Wedding:** The wiki says the ceremony is Sat Oct 24 at 4:00 pm. I didn't open the invitation email, so that time isn't confirmed here.
>
> I searched Gmail, calendar and notes, all synced as of 8:00 tonight. I didn't see a change to the Friday shift in any of them.
