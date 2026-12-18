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
| cross_channel_synthesis | $0.102 | 5 | 15.4 s | $0.102 |
| Overall | $0.102 | 5 | 15.4 s | $0.102 |

## Cited episodes opened

Of the episodes the answers cite, the share whose contents reached the session, over the answers whose tool calls were recorded (n/a: none cite anything).

| Category | Cited episodes opened |
|---|---|
| cross_channel_synthesis | 0.50 |
| Overall | 0.50 |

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
| duluth-friday | cross_channel_synthesis | scored | no | 0.50 | 0.67 | $0.102 | 5 | 15.4 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, icloud_calendar_1224d84fd44e8a7b, gmail_d4f1abefefacfaba, gmail_4ce0b5268f61b5e7, obsidian_7867dbb0b6d5077e, icloud_calendar_8cf440f462a30a05
- Cost: $0.102, 5 turns, 15.4 s
- Tool calls: 4 (0 errored)
- Cited but not opened: gmail_4ce0b5268f61b5e7, obsidian_7867dbb0b6d5077e, icloud_calendar_8cf440f462a30a05
- Judged irrelevant: icloud_calendar_1224d84fd44e8a7b, icloud_calendar_b8d03afb132d9844, icloud_calendar_8cf440f462a30a05
- Judge (incorrect): Expected: Yes, Mara's Fri shift moved to Thursday so she's off; hotel Oct 23-25 HV-48213 $169/night; wedding Sat Oct 24 4pm North Shore Lodge. The answer says "Not as planned" and treats the calendar's Friday late shift as a conflict, concluding uncertainty, rather than yes. This contradicts the expected answer's key conclusion. It does include the hotel confirmation and wedding details, but omits the rate and gets the main answer wrong/hedged. The Friday calendar entry is apparently stale; the answer misreads it.

Answer:

> **Not as planned, unless Mara's Friday shift comes off her calendar.** Her calendar still has her working that day, so you should check with her.
>
> - **The plan:** In your Oct 5 daily note, you wrote that Mara's Fri Oct 23 shift "got moved to Thursday, so she's off that Friday." You planned to drive up to Duluth on Fri Oct 23 and back on Sunday [ep:obsidian_ea104c1898d334ac].
> - **The conflict:** Mara's work calendar has a confirmed "Late shift" at St. Luke's Hospital on Fri Oct 23, 3:00–11:30 pm [ep:icloud_calendar_1224d84fd44e8a7b]. That would stop her from leaving Friday afternoon. This calendar entry was captured on Oct 14, after your note, so it's the more recent word.
> - **What I couldn't settle:** L0 doesn't show whether the move to Thursday happened or whether the Friday entry is a leftover. Her calendar also lists late shifts on the other weekdays from Oct 19 to 30, so I didn't see a clear sign of a swap.
> - **What's already set:**
>   - The wedding is Saturday Oct 24 at 4:00 pm at North Shore Lodge in Duluth [ep:gmail_d4f1abefefacfaba].
>   - The Harborview Inn is booked for Oct 23–25, confirmation HV-48213 [ep:gmail_4ce0b5268f61b5e7].
>   - Mara's parents are keeping the kids [ep:obsidian_7867dbb0b6d5077e].
> - **If Friday doesn't work:** Duluth is a drive away, but I don't have a drive time in L0. If Mara can't leave until after her shift ends at 11:30 pm, you could drive up late Friday night or early Saturday morning. The hotel is booked from Friday, and the ceremony isn't until 4 pm Saturday.
> - **Your soccer game:** You have a Riverside FC game on the morning of Oct 24, 8:30–10:00 am at Riverside Park, which also affects the timing [ep:icloud_calendar_8cf440f462a30a05].
>
> My sources are Gmail, calendar and notes, all synced through 8:00 pm tonight.
