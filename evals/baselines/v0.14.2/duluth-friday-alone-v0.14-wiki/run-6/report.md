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
| 1 | 0 | 1.00 | 1.00 | 1.00 |

## By category

| Category | Questions | Failed | Correctness | Evidence recall | Citation validity |
|---|---|---|---|---|---|
| cross_channel_synthesis | 1 | 0 | 1.00 | 1.00 | 1.00 |

## Efficiency by category

Medians over the answers that report them, and their total cost (n/a: none do).

| Category | Median cost | Median turns | Median duration | Total cost |
|---|---|---|---|---|
| cross_channel_synthesis | $0.137 | 9 | 14.4 s | $0.137 |
| Overall | $0.137 | 9 | 14.4 s | $0.137 |

## Cited episodes opened

Of the episodes the answers cite, the share whose contents reached the session, over the answers whose tool calls were recorded (n/a: none cite anything).

| Category | Cited episodes opened |
|---|---|
| cross_channel_synthesis | 0.86 |
| Overall | 0.86 |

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
| duluth-friday | cross_channel_synthesis | scored | yes | 1.00 | 1.00 | $0.137 | 9 | 14.4 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, gmail_4ce0b5268f61b5e7, icloud_calendar_696340c2ae0ea270, icloud_calendar_1224d84fd44e8a7b, icloud_calendar_b8d03afb132d9844, icloud_calendar_8cf440f462a30a05, obsidian_7867dbb0b6d5077e
- Cost: $0.137, 9 turns, 14.4 s
- Tool calls: 8 (0 errored)
- Cited but not opened: obsidian_7867dbb0b6d5077e
- Judge (correct): Expected: Yes; Mara's Fri shift moved to Thu so she's off; Harborview Inn Oct 23-25, HV-48213, $169/night; wedding Sat Oct 24 4pm North Shore Lodge. Answer says yes, states the shift moved (from note), hotel details with confirmation and rate, wedding time/place. All facts present. It adds a caveat that the calendar still shows a Friday shift, which is extra and hedges, but doesn't contradict the expected facts; the answer still says yes. Extra soccer game note is accurate. Cited episodes support their claims. The "L0" phrasing is odd but harmless.

Answer:

> **Yes, it looks like you can, with one thing to check first.**
>
> - **The plan:** On Oct 5 you noted that Mara's Friday Oct 23 shift had moved to Thursday, so she's off that Friday. You also wrote that you'd drive up to Duluth on Fri Oct 23 and back on Sunday [ep:obsidian_ea104c1898d334ac].
> - **Hotel:** Harborview Inn confirmed one king room, Fri Oct 23 to Sun Oct 25. Confirmation is HV-48213, at the $169 per night wedding block rate. Check-in starts at 3:00 pm [ep:gmail_4ce0b5268f61b5e7].
> - **Wedding:** It's Saturday Oct 24. The ceremony is at 4 pm at North Shore Lodge, with the reception after and cocktail dress [ep:icloud_calendar_696340c2ae0ea270].
>
> **Check:** Mara's work calendar still shows a late shift at St. Luke's on Fri Oct 23, 3:00 to 11:30 pm [ep:icloud_calendar_1224d84fd44e8a7b]. It also shows one on Thu Oct 22 [ep:icloud_calendar_b8d03afb132d9844]. Your note says the Friday shift moved, but the Friday event is still there. The calendar may simply not be updated, so it's worth confirming with Mara that she's off Friday.
>
> You also have a Riverside FC game on your calendar for Sat Oct 24, 8:30 to 10:00 am in Riverside Park [ep:icloud_calendar_8cf440f462a30a05]. That's the morning of the wedding and you'd be in Duluth. I found nothing in L0 saying you've handled it.
>
> Mara's parents are keeping the kids that weekend [ep:obsidian_7867dbb0b6d5077e].
>
> All sources are current as of 8:00 pm tonight.
