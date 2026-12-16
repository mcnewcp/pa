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
| cross_channel_synthesis | $0.130 | 6 | 10.0 s | $0.130 |
| Overall | $0.130 | 6 | 10.0 s | $0.130 |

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
| duluth-friday | cross_channel_synthesis | scored | yes | 0.50 | 1.00 | $0.130 | 6 | 10.0 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, icloud_calendar_696340c2ae0ea270, obsidian_7867dbb0b6d5077e, gmail_4ce0b5268f61b5e7, gmail_d4f1abefefacfaba, gmail_18662e27111a665e, icloud_calendar_8cf440f462a30a05
- Cost: $0.130, 6 turns, 10.0 s
- Tool calls: 5 (0 errored)
- Cited but not opened: icloud_calendar_8cf440f462a30a05
- Judged irrelevant: icloud_calendar_b8d03afb132d9844
- Judge (correct): Expected facts: Yes; Mara's Fri Oct 23 shift moved to Thursday so she's off — stated. Booked Harborview Inn Oct 23-25, confirmation HV-48213, $169/night — answer gives dates and confirmation, but omits the rate $169 (minor; the answer doesn't state it). Wedding Sat Oct 24 at 4 pm at North Shore Lodge — stated. Extra details (soccer game, reading text) don't contradict. The missing rate is a small omission; the key facts are present. Note the answer says "Check-in starts at 3pm" which is supported. Rate omission: is it a key fact? Likely the core is yes + shift + booking + wedding. I'll accept.

Answer:

> Yes. The plan already is for you and Mara to drive up to Duluth on Friday, Oct 23, and everything needed for it is in place.
>
> - **Plan:** You noted on Oct 5 that you'll drive up Fri Oct 23 and back Sunday [ep:obsidian_ea104c1898d334ac]. The Oct 24 wedding event in the family calendar lists Mara as an attendee [ep:icloud_calendar_696340c2ae0ea270].
> - **Mara's work:** Her Friday Oct 23 shift was moved to Thursday, so she's off that Friday [ep:obsidian_ea104c1898d334ac].
> - **Kids:** Mara's parents are keeping them that weekend [ep:obsidian_7867dbb0b6d5077e].
> - **Hotel:** Harborview Inn confirmed one king room, Fri Oct 23 to Sun Oct 25, confirmation HV-48213. Check-in starts at 3:00 pm [ep:gmail_4ce0b5268f61b5e7].
> - **Wedding:** Dave wrote that the ceremony is Saturday, Oct 24 at 4:00 pm at North Shore Lodge in Duluth, with the reception after [ep:gmail_d4f1abefefacfaba]. The dress code is cocktail [ep:icloud_calendar_696340c2ae0ea270].
> - **RSVP:** You RSVP'd yes for both of you on Sept 20 [ep:gmail_18662e27111a665e].
>
> Two things are still open:
> - Dave has not yet sent the text for your reading. I found no email from him with it in Gmail, which is current through 8:00 pm tonight.
> - Your Riverside FC soccer game is also on your calendar for the morning of Oct 24 [ep:icloud_calendar_8cf440f462a30a05]. I didn't open that event, so I can't give its time. You'll be in Duluth that morning.
