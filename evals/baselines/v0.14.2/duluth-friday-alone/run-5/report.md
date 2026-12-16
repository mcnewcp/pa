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
| 1 | 0 | 0.00 | 0.50 | 0.67 |

## By category

| Category | Questions | Failed | Correctness | Evidence recall | Citation validity |
|---|---|---|---|---|---|
| cross_channel_synthesis | 1 | 0 | 0.00 | 0.50 | 0.67 |

## Efficiency by category

Medians over the answers that report them, and their total cost (n/a: none do).

| Category | Median cost | Median turns | Median duration | Total cost |
|---|---|---|---|---|
| cross_channel_synthesis | $0.139 | 9 | 14.3 s | $0.139 |
| Overall | $0.139 | 9 | 14.3 s | $0.139 |

## Cited episodes opened

Of the episodes the answers cite, the share whose contents reached the session, over the answers whose tool calls were recorded (n/a: none cite anything).

| Category | Cited episodes opened |
|---|---|
| cross_channel_synthesis | 0.67 |
| Overall | 0.67 |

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
| duluth-friday | cross_channel_synthesis | scored | no | 0.50 | 0.67 | $0.139 | 9 | 14.3 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, icloud_calendar_1224d84fd44e8a7b, icloud_calendar_696340c2ae0ea270, gmail_4ce0b5268f61b5e7, icloud_calendar_8cf440f462a30a05, obsidian_7867dbb0b6d5077e
- Cost: $0.139, 9 turns, 14.3 s
- Tool calls: 8 (1 errored)
- Cited but not opened: icloud_calendar_8cf440f462a30a05, obsidian_7867dbb0b6d5077e
- Judged irrelevant: icloud_calendar_1224d84fd44e8a7b, icloud_calendar_b8d03afb132d9844, icloud_calendar_8cf440f462a30a05
- Judge (incorrect): Expected: Yes; Mara's Fri Oct 23 shift moved to Thursday so she's off; hotel HV-48213 Oct 23-25 at $169/night; wedding Sat Oct 24 4pm North Shore Lodge. Answer says "Not as planned" and claims a conflict with a Friday shift, advising to check with Mara and possibly drive without her. This contradicts the expected "Yes". It does state the hotel, the wedding details, and the note about the shift moving, but its conclusion is wrong/hedged. The calendar event shown in the episode is real, but the expected answer treats the shift as moved. Final verdict conflicts with the expected answer. Also omits the $169 rate.

Answer:

> **Not as planned.** Mara's calendar now has a shift on Friday, October 23, so the Friday drive conflicts with it.
>
> - **The plan:** On Oct 5 you noted that Mara's Oct 23 shift had moved to Thursday, so she'd be off that Friday. You planned to drive up Friday and back Sunday [ep:obsidian_ea104c1898d334ac].
> - **The conflict:** Her "Late shift" at St. Luke's Hospital is on the calendar for Fri Oct 23, 3:00–11:30 pm [ep:icloud_calendar_1224d84fd44e8a7b]. The wiki says her calendar shows late shifts every weekday from Oct 19 to 30. I only opened the Oct 23 event, so I haven't checked the other days. This calendar entry was captured after your Oct 5 note, so I'd trust it over the note. I can't tell whether the shift was moved back or the calendar is stale.
> - **The wedding:** The ceremony is Saturday Oct 24 at 4 pm at North Shore Lodge in Duluth [ep:icloud_calendar_696340c2ae0ea270]. A Saturday drive is still possible.
> - **The hotel:** Harborview Inn is booked, one king room, Oct 23–25, confirmation HV-48213. Check-in starts at 3:00 pm Friday [ep:gmail_4ce0b5268f61b5e7].
> - **Your soccer game:** You have a Riverside FC game the morning of Oct 24 [ep:icloud_calendar_8cf440f462a30a05]. I haven't opened the event to check the time. The wiki lists it as 8:30–10:00 am at Riverside Park, which would make a Saturday-morning drive tight.
>
> Check with Mara whether her Oct 23 shift is real. If it is, you could drive Friday without her, or leave Saturday after your game. Her parents are keeping the kids that weekend [ep:obsidian_7867dbb0b6d5077e].
>
> Gmail, calendar and notes were all synced as of 8:00 pm tonight.
