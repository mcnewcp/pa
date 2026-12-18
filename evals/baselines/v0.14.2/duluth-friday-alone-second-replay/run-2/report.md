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
| cross_channel_synthesis | $0.141 | 9 | 12.5 s | $0.141 |
| Overall | $0.141 | 9 | 12.5 s | $0.141 |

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
| duluth-friday | cross_channel_synthesis | scored | yes | 0.50 | 1.00 | $0.141 | 9 | 12.5 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, gmail_4ce0b5268f61b5e7, icloud_calendar_696340c2ae0ea270, icloud_calendar_1224d84fd44e8a7b
- Cost: $0.141, 9 turns, 12.5 s
- Tool calls: 8 (0 errored)
- Judged irrelevant: icloud_calendar_b8d03afb132d9844
- Judge (correct): Expected: Yes; Mara's Fri Oct 23 shift moved to Thursday so she's off; hotel HV-48213 Oct 23-25 at $169/night; wedding Sat Oct 24, 4 pm, North Shore Lodge. The answer says yes, states the shift moved per notes, the hotel details with confirmation and rate, and the wedding details. It adds a caveat about a calendar still showing the late shift, which is real in the episodes (stale calendar entry) but doesn't contradict the expected facts; it hedges but still says yes. All key facts present. Citations support their claims.

Answer:

> Yes, as far as your notes go. One calendar conflict is still open.
>
> - **The plan:** On Oct 5 you wrote that Mara's Friday Oct 23 shift "got moved to Thursday, so she's off that Friday." You also wrote that you'd drive up to Duluth Fri Oct 23 and drive back Sunday [ep:obsidian_ea104c1898d334ac].
> - **The hotel:** Harborview Inn confirmed one king room on Oct 6. Check-in is Fri Oct 23 (from 3:00 pm) and check-out is Sun Oct 25, at the Kim-Shah wedding block rate of $169 a night. The confirmation number is HV-48213 [ep:gmail_4ce0b5268f61b5e7].
> - **The wedding:** Dave and Priya's ceremony is Sat Oct 24 at 4 pm at North Shore Lodge, with the reception after. The dress is cocktail [ep:icloud_calendar_696340c2ae0ea270].
> - **The conflict:** Mara's work calendar still shows a late shift at St. Luke's on Fri Oct 23, 3:00 to 11:30 pm [ep:icloud_calendar_1224d84fd44e8a7b]. I found no later calendar update that moves or cancels it. Your note says the shift moved, but the calendar doesn't show that yet. It's worth checking with Mara or her work calendar before Friday.
>
> L0 (Gmail, calendar and notes) is current as of 8:00 pm tonight.
