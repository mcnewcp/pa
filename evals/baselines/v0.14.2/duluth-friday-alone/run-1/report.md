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
| 1 | 0 | 0.00 | 1.00 | 0.50 |

## By category

| Category | Questions | Failed | Correctness | Evidence recall | Citation validity |
|---|---|---|---|---|---|
| cross_channel_synthesis | 1 | 0 | 0.00 | 1.00 | 0.50 |

## Efficiency by category

Medians over the answers that report them, and their total cost (n/a: none do).

| Category | Median cost | Median turns | Median duration | Total cost |
|---|---|---|---|---|
| cross_channel_synthesis | $0.126 | 8 | 12.5 s | $0.126 |
| Overall | $0.126 | 8 | 12.5 s | $0.126 |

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
| duluth-friday | cross_channel_synthesis | scored | no | 1.00 | 0.50 | $0.126 | 8 | 12.5 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, icloud_calendar_1224d84fd44e8a7b, icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7, gmail_d4f1abefefacfaba, icloud_calendar_8cf440f462a30a05
- Cost: $0.126, 8 turns, 12.5 s
- Tool calls: 7 (0 errored)
- Cited but not opened: gmail_4ce0b5268f61b5e7, icloud_calendar_8cf440f462a30a05
- Judged irrelevant: icloud_calendar_1224d84fd44e8a7b, icloud_calendar_b8d03afb132d9844, icloud_calendar_8cf440f462a30a05
- Judge (incorrect): Expected: Yes, can go. Mara's Friday Oct 23 shift moved to Thursday so she's off Friday; Harborview booked Oct 23-25 HV-48213 $169/night; wedding Sat Oct 24 4pm North Shore Lodge.

Answer says "Probably not as planned", claiming Mara's calendar shows a Friday shift conflict. Concludes the shift didn't move. This contradicts the expected answer's key fact (Friday off). Hotel and wedding details are correct, but the main verdict is wrong. Also does not state $169 rate (minor). The verdict is wrong.

Answer:

> **Probably not as planned.** Mara's calendar now shows a shift on Friday the 23rd. That conflicts with your plan to drive up that day.
>
> - **The plan:** In your Oct 5 daily note, you wrote that Mara's Friday Oct 23 shift had been moved to Thursday, so she'd be off. You wrote that you'd drive up Friday and back Sunday [ep:obsidian_ea104c1898d334ac].
> - **The conflict:** Mara's work calendar has a confirmed "Late shift" at St. Luke's Hospital on Friday, Oct 23, 3:00–11:30 pm [ep:icloud_calendar_1224d84fd44e8a7b]. It also has a late shift on Thursday, Oct 22, 3:00–11:30 pm [ep:icloud_calendar_b8d03afb132d9844]. So the shift doesn't look like it moved. Her calendar shows both days.
> - **Other bookings:** The Harborview Inn is booked for Oct 23–25 (confirmation HV-48213) [ep:gmail_4ce0b5268f61b5e7]. The wedding is Saturday, Oct 24 at 4:00 pm at North Shore Lodge [ep:gmail_d4f1abefefacfaba].
>
> I can't tell from L0 whether she can swap or drop the Friday shift. Her calendar may also be out of date. If she can't get Friday off, you could drive up Saturday morning, but I haven't checked drive times. Your Riverside FC game that morning would also be a problem. It's on your calendar for Oct 24, 8:30–10:00 am at Riverside Park [ep:icloud_calendar_8cf440f462a30a05].
>
> Gmail, calendar and notes were all synced as of 8:00 pm tonight.
