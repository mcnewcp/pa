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
| cross_channel_synthesis | $0.107 | 5 | 11.2 s | $0.107 |
| Overall | $0.107 | 5 | 11.2 s | $0.107 |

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
| duluth-friday | cross_channel_synthesis | scored | yes | 0.50 | 1.00 | $0.107 | 5 | 11.2 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, gmail_4ce0b5268f61b5e7, obsidian_7867dbb0b6d5077e, gmail_d4f1abefefacfaba, icloud_calendar_696340c2ae0ea270, gmail_18662e27111a665e, icloud_calendar_8cf440f462a30a05
- Cost: $0.107, 5 turns, 11.2 s
- Tool calls: 4 (0 errored)
- Judged irrelevant: icloud_calendar_b8d03afb132d9844
- Judge (correct): Expected facts: Yes; Mara's Fri shift moved to Thursday so she's off — stated. Harborview Inn Oct 23-25, HV-48213, $169/night — stated. Wedding Sat Oct 24 at 4 pm at North Shore Lodge — stated. Extra soccer detail is accurate and doesn't contradict. All key facts present.

Answer:

> Yes, that works. Friday, Oct 23 is the plan, and everything is lined up.
>
> - **Plan:** You wrote on Oct 5 that you'd drive up to Duluth on Fri Oct 23 and back on Sunday. Mara's Friday shift moved to Thursday, so she's off that day [ep:obsidian_ea104c1898d334ac].
> - **Hotel:** Harborview Inn confirmed one king room, Fri Oct 23 to Sun Oct 25, confirmation HV-48213. Check-in starts at 3:00 pm, and the rate is $169 a night at the Kim-Shah wedding block rate [ep:gmail_4ce0b5268f61b5e7].
> - **Kids:** Mara's parents are keeping them that weekend [ep:obsidian_7867dbb0b6d5077e].
> - **Wedding:** Dave's email says it's Sat Oct 24 at 4:00 pm at North Shore Lodge, with the reception after [ep:gmail_d4f1abefefacfaba]. Your calendar lists the dress as cocktail [ep:icloud_calendar_696340c2ae0ea270]. You RSVP'd yes for both of you on Sept 20 [ep:gmail_18662e27111a665e].
>
> **Soccer:** Your calendar has a Riverside FC game on Sat Oct 24 from 8:30 to 10:00 am at Riverside Park [ep:icloud_calendar_8cf440f462a30a05]. You'll be in Duluth then, so you'll miss it. I found nothing in L0 saying you've told the team.
>
> I looked in Gmail, the calendar and your notes, all synced as of 8:00 pm tonight.
