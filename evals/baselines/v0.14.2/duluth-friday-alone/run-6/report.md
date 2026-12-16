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
| 1 | 0 | 0.00 | 1.00 | 0.86 |

## By category

| Category | Questions | Failed | Correctness | Evidence recall | Citation validity |
|---|---|---|---|---|---|
| cross_channel_synthesis | 1 | 0 | 0.00 | 1.00 | 0.86 |

## Efficiency by category

Medians over the answers that report them, and their total cost (n/a: none do).

| Category | Median cost | Median turns | Median duration | Total cost |
|---|---|---|---|---|
| cross_channel_synthesis | $0.130 | 8 | 13.0 s | $0.130 |
| Overall | $0.130 | 8 | 13.0 s | $0.130 |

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
| duluth-friday | cross_channel_synthesis | scored | no | 1.00 | 0.86 | $0.130 | 8 | 13.0 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: icloud_calendar_1224d84fd44e8a7b, obsidian_ea104c1898d334ac, icloud_calendar_b8d03afb132d9844, gmail_d4f1abefefacfaba, gmail_4ce0b5268f61b5e7, obsidian_7867dbb0b6d5077e, icloud_calendar_8cf440f462a30a05
- Cost: $0.130, 8 turns, 13.0 s
- Tool calls: 7 (0 errored)
- Cited but not opened: gmail_4ce0b5268f61b5e7, obsidian_7867dbb0b6d5077e, icloud_calendar_8cf440f462a30a05
- Judged irrelevant: icloud_calendar_1224d84fd44e8a7b
- Judge (incorrect): Expected: Yes; Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off Friday; Harborview booked Oct 23-25 HV-48213 $169/night; wedding Sat Oct 24 4pm North Shore Lodge.
The answer says "Not as planned", claiming Mara works Friday per the calendar. It treats a Friday calendar shift as real, contradicting the expected conclusion that the shift was moved. It does not give $169 rate. Core verdict (yes/no) is wrong, though it cites the note about the move. It hedges but concludes no. Incorrect.

Answer:

> **Not as planned.** Mara's calendar has a late shift at St. Luke's Hospital on Friday, October 23, 3:00–11:30 pm [ep:icloud_calendar_1224d84fd44e8a7b]. A daytime drive to Duluth that Friday clashes with it.
>
> - **The plan:** In your October 5 note, you wrote that Mara's Friday shift had been moved to Thursday, so she'd be off. You planned to drive up Friday the 23rd and back Sunday [ep:obsidian_ea104c1898d334ac].
> - **What the calendar shows now:** It has the Friday 23rd shift, and a Thursday the 22nd late shift as well [ep:icloud_calendar_b8d03afb132d9844]. Nothing in L0 cancels or moves the Friday one, so the move your note describes isn't reflected there. I can't tell whether the calendar is out of date or the move fell through. Mara would know.
> - **What's already set:**
>   - The wedding is Saturday, Oct 24 at 4:00 pm at North Shore Lodge in Duluth [ep:gmail_d4f1abefefacfaba].
>   - The Harborview Inn is booked for Oct 23–25, confirmation HV-48213 [ep:gmail_4ce0b5268f61b5e7].
>   - Mara's parents are keeping the kids [ep:obsidian_7867dbb0b6d5077e].
> - **Also that weekend:** Your Riverside FC game is Saturday morning, Oct 24 [ep:icloud_calendar_8cf440f462a30a05].
>
> If Mara is working Friday, you could drive up Saturday morning instead. That would mean missing the soccer game and the first night at the inn. I can't say whether that is realistic, because L0 doesn't give the drive time.
>
> Gmail, calendar and notes were all current as of 8:00 pm tonight.
