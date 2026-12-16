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
| 1 | 0 | 0.00 | 1.00 | 0.67 |

## By category

| Category | Questions | Failed | Correctness | Evidence recall | Citation validity |
|---|---|---|---|---|---|
| cross_channel_synthesis | 1 | 0 | 0.00 | 1.00 | 0.67 |

## Efficiency by category

Medians over the answers that report them, and their total cost (n/a: none do).

| Category | Median cost | Median turns | Median duration | Total cost |
|---|---|---|---|---|
| cross_channel_synthesis | $0.110 | 6 | 13.2 s | $0.110 |
| Overall | $0.110 | 6 | 13.2 s | $0.110 |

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
| duluth-friday | cross_channel_synthesis | scored | no | 1.00 | 0.67 | $0.110 | 6 | 13.2 s |

## Answers

### duluth-friday (cross_channel_synthesis)

- Question: Can Mara and I drive up to Duluth on Friday the 23rd for Dave's wedding?
- As of: 2026-10-14T20:00:00-05:00
- Expected: Yes. Mara's Friday Oct 23 late shift was moved to Thursday Oct 22, so she's off that Friday. They're booked at the Harborview Inn from Friday Oct 23 to Sunday Oct 25 (confirmation HV-48213, $169 a night). The wedding is Saturday Oct 24 at 4 pm at North Shore Lodge.
- Required evidence: icloud_calendar_b8d03afb132d9844, gmail_4ce0b5268f61b5e7
- Cited: obsidian_ea104c1898d334ac, gmail_4ce0b5268f61b5e7, gmail_d4f1abefefacfaba, gmail_18662e27111a665e, icloud_calendar_1224d84fd44e8a7b, icloud_calendar_b8d03afb132d9844
- Cost: $0.110, 6 turns, 13.2 s
- Tool calls: 5 (1 errored)
- Judged irrelevant: icloud_calendar_1224d84fd44e8a7b, icloud_calendar_b8d03afb132d9844
- Judge (incorrect): Expected: Yes; Mara's Fri shift moved to Thursday so she's off; hotel Oct 23-25 HV-48213 $169/night; wedding Sat Oct 24 4pm North Shore Lodge.
Answer: says "Probably yes" with a caveat, claiming a conflict because calendar still shows Fri late shift. Shift move stated (from note). Hotel dates and confirmation correct; $169 rate omitted (minor). Wedding details correct. But the answer hedges and raises a conflict that the expected answer doesn't have, and tells them to confirm before leaving. The calendar event is on Friday; this may be a stale entry, but the expected answer is a clear yes. The answer's core is still yes, though hedged. The hedge contradicts the expected confident "she's off that Friday"; it casts doubt on a fact. Also the answer says the Fri shift is 3:00–11:30 pm, which is correct per the calendar. Overall it is a hedged yes with all key facts except rate. I lean toward incorrect due to the contradiction? The answer does state she's off per note and conclude "if she is, you're clear". It doesn't affirm. Expected is a firm yes; the answer undermines it.

Answer:

> **Probably yes, but one thing on Mara's calendar needs checking.**
>
> - **The plan:** Your Oct 5 note says Mara's Fri Oct 23 shift was moved to Thursday, so she's off that Friday. It also says you'd drive up to Duluth Fri Oct 23 and back Sunday [ep:obsidian_ea104c1898d334ac].
> - **The hotel:** Harborview Inn confirmed one king room, Oct 23–25, check-in from 3:00 pm, confirmation HV-48213 [ep:gmail_4ce0b5268f61b5e7].
> - **The wedding:** It's Saturday Oct 24 at 4:00 pm at North Shore Lodge in Duluth. Dave said so in his email [ep:gmail_d4f1abefefacfaba]. You both RSVP'd yes on Sep 20 [ep:gmail_18662e27111a665e].
> - **The conflict:** Mara's work calendar still lists a "Late shift" at St. Luke's on Fri Oct 23, 3:00–11:30 pm [ep:icloud_calendar_1224d84fd44e8a7b]. It also lists one on Thu Oct 22 [ep:icloud_calendar_b8d03afb132d9844]. Her calendar has shifts on every weekday from Oct 19 to 23, with no Friday gap. The calendar doesn't show the move your note describes. It may just not have been updated, but L0 doesn't say.
>
> Before you leave, confirm with Mara or her work that she's off Friday the 23rd. If she is, you're clear to drive up that day.
>
> Calendar is synced through 8:00 pm today. Nothing after that is in L0 yet.
