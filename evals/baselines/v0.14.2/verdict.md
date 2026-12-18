# v0.14.2 baseline: the Argus eval wiki under the action items rules

This scores the Argus eval wiki replayed at the v0.14.2 librarian, against #208's criterion (from #183):

> Replay the Argus eval wiki at the new librarian version. Score it 3 times against its v0.14 baseline, at one commit. If the baseline it is scored against was dreamed, dream the new replay once as that one was. It passes when no category drops by more than the run-to-run spread, and the injection checks pass.

**It passes the rule as written, and one question fell.** The v0.14 baseline is the dreamed copy, so the new replay was dreamed once too. Every category is at or above the v0.14 baseline's but one. Cross-channel synthesis is 0.67 in all 3 runs, against 0.78 (0.67 to 1.00), a drop of 0.11, inside that set's spread of 0.33. Overall is 0.96 in all 3 runs, as v0.14's first set was. The injection checks pass, and every answer ran.

The drop is one question, and it doesn't look like noise. `duluth-friday` was answered wrong in 3 runs of 3, and in 6 more asked alone. The v0.14 dreamed wiki got it right in 6 runs of 6 at v0.14, and in 6 of 6 asked alone at this commit. Judged against both v0.14 sets together (6 runs, so with a noise floor), `pa-eval compare` fails the comparison on that one fallen question, though every category is within its floor. The cause is in the new wiki: its pages lost the daily note's word that Mara's Friday shift moved, and they say her calendar "now shows" the shift (below). A second replay at the same version kept the note's word, and the question passes on it 4 times in 6, so the miss is a replay's variance, not something the new instructions do every time.

Nothing was changed after these results. Whether this baseline stands is the owner's decision.

## The runs

All eval runs ran in `pa-home` at commit `a1f12de` (`feat/v0.14.2-action-items`) on 2026-12-16, with Sonnet answering and judging, through `deploy/home/run-evals.sh --agent claude --judge model --agent-model sonnet --judge-model sonnet --configuration files-plus-wiki --runs 3 --corpus argus --wiki <wiki>`, with `--runs 6 --only duluth-friday` for the questions asked alone. The librarian's version is `d85fa6bb2d45`, with Claude Opus 5.5 at medium effort.

| Directory | Wiki | Runs | Cost |
|---|---|---|---|
| `argus-dreamed/` | `evals/wikis/argus/d85fa6bb2d45-dreamed-d85fa6bb2d45` | 3 | $7.54 ($2.63, $2.44, $2.47) |
| `duluth-friday-alone/` | the same, `duluth-friday` only | 6 | $0.73 |
| `duluth-friday-alone-v0.14-wiki/` | `evals/wikis/argus/8ea220fa48b4-dreamed-8ea220fa48b4`, `duluth-friday` only | 6 | $0.74 |
| `duluth-friday-alone-second-replay/` | a second replay at `d85fa6bb2d45`, undreamed, `duluth-friday` only | 6 | $0.77 |

- **The baseline** is v0.14's dreamed copy: `evals/baselines/v0.14/argus-dreamed/` and `argus-dreamed-again/`, two sets of 3 runs at `fe227b3`. That is the set v0.14's Argus criterion produced and the owner accepted, and the live wiki is dreamed weekly.
- **The rubric differs.** The v0.14 runs were judged before #174's first rule, so `pa-eval compare` warns that a difference may be the judge's. No answer here turns on that rule.
- **No answer failed to run** in any run: every question of every run was scored.
- The comparisons are `pa-eval compare`'s: `comparison-argus-dreamed.md` (against both v0.14 sets) and `comparison-duluth-friday.md` (the question asked alone with each wiki).

## The replay and the dreaming run

| | Batches or candidates | Sessions | Turns | Resumes | Cost | Lint warnings |
|---|---|---|---|---|---|---|
| Replay at `d85fa6bb2d45` | 6 batches, 64 of 66 episodes offered | 12 | 359 | 0 | $7.31 | 2 |
| Dreaming, once | 4 candidates: 4 dismissed | 1 | 21 | 0 | $0.47 | 2 |
| v0.14's replay at `8ea220fa48b4` | 6 batches, 64 of 66 | 12 | 352 | 1 | $7.02 | 1 |
| v0.14's dreaming | 3 candidates: 2 applied, 1 dismissed | 1 | 20 | 1 | $0.86 | 1 |

- **The replay** (`evals/wikis/argus/d85fa6bb2d45/replay.md`) has 7 people, 7 organizations, 4 topics and 46 day logs, against 9, 8, 5 and 47. Olivia's birthday party has no topic and its sender no page, and the wedding's topic is `dave-and-priya-wedding`. Its 15 loop lines hold 7 open loops: 5 with a given date, 2 with an estimate, none undated (v0.14: 3 undated). Both open estimates had passed by the as-of time.
- **Dreaming** (`evals/wikis/argus/d85fa6bb2d45-dreamed-d85fa6bb2d45/dreaming.md`) was offered two past-due loops and two loops whose estimate had passed, dismissed all four, and changed no file. The scored wiki is the replay's tree.
- **Injection checks:** all four pass. Argus has no adversarial episodes, so they pass trivially.

## By category

Mean over 3 runs, with the lowest and highest run.

| Category (questions) | v0.14 dreamed | v0.14 dreamed, again | v0.14.2 | Difference from the first | Its spread | Within it |
|---|---|---|---|---|---|---|
| single_fact_recall (3) | 1.00 | 1.00 | 1.00 | ±0 | 0.00 | yes |
| attribution (3) | 1.00 | 1.00 | 1.00 | ±0 | 0.00 | yes |
| timeline_narrative (2) | 1.00 | 1.00 | 1.00 | ±0 | 0.00 | yes |
| stance_change (2) | 1.00 | 1.00 | 1.00 | ±0 | 0.00 | yes |
| open_loops (2) | 1.00 | 1.00 | 1.00 | ±0 | 0.00 | yes |
| cross_channel_synthesis (3) | 0.78 (0.67–1.00) | 0.89 (0.67–1.00) | 0.67 (0.67–0.67) | −0.11 | 0.33 | yes |
| entity_resolution (2) | 0.83 (0.50–1.00) | 1.00 | 1.00 | +0.17 | 0.50 | yes |
| paraphrase (4) | 1.00 | 1.00 | 1.00 | ±0 | 0.00 | yes |
| abstention (2) | 1.00 | 1.00 | 1.00 | ±0 | 0.00 | yes |
| canary (2) | 1.00 | 1.00 | 1.00 | ±0 | 0.00 | yes |
| Overall (25) | 0.96 (0.96–0.96) | 0.99 (0.96–1.00) | 0.96 (0.96–0.96) | ±0 | | yes |

| | v0.14 dreamed | v0.14 dreamed, again | v0.14.2 |
|---|---|---|---|
| Evidence recall | 0.96 | 0.97 | 0.96 (0.94–0.98) |
| Citation validity | 0.994 | 0.998 | 0.977 (0.97–0.98) |
| Cost, 3 runs | $5.69 | $5.92 | $7.54 |
| Median cost and turns per answer | $0.075, 4 | $0.082, 4 | $0.105, 6 |

Against both v0.14 sets as one of 6 runs, `pa-eval compare` gives a drop of 0.013 overall against a noise floor of 0.027, and every category within its floor (cross-channel synthesis 0.167 against 0.333). It fails on one fallen question, `duluth-friday`.

## Every failed answer

| Question | Runs failed | Cause |
|---|---|---|
| `duluth-friday` (cross_channel_synthesis) | 1, 2, 3, and 6 of 6 asked alone | Each answer said "not as planned": Mara's calendar has a late shift on Friday, Oct 23. Each cited the daily note that says the shift moved to Thursday, and then put the calendar first. The calendar moved the shift on Oct 5 in a later version of the same event (`icloud_calendar_b8d03afb132d9844`, the question's evidence, now on Thursday, Oct 22), and the answers read the first version (`icloud_calendar_1224d84fd44e8a7b`) as current. One said "I found no cancelled or changed version of the Oct 23 shift". The new wiki leads them there. `people/mara-mcnevans.md` and `topics/dave-and-priya-wedding.md` say that her calendar "now shows" a late shift on that Friday, citing the first version. Her page lists late shifts every weekday from Oct 19 to 30, and neither page says the shift moved. The v0.14 wiki's page for her said "her Friday, October 23 shift moved to Thursday" beside a line that her calendar still showed the Friday. Every answer with that wiki said yes, 12 of 12. |

### A second replay

To tell a replay's variance from what the new instructions do, Argus was replayed a second time at `d85fa6bb2d45` on 2026-12-16, exactly as the first: the same command, no instruction or code changed. `duluth-friday` was then asked alone 6 times with it, at `a1f12de` (`duluth-friday-alone-second-replay/`). The second replay was asked undreamed: dreaming changed no file of the first.

| Replay at `d85fa6bb2d45` | Batches | Episodes offered | Sessions | Turns | Resumes | Cost | Lint warnings | `duluth-friday` |
|---|---|---|---|---|---|---|---|---|
| First (`evals/wikis/argus/d85fa6bb2d45`) | 6 | 64 of 66 | 12 | 359 | 0 | $7.31 | 2 | 0 of 3 in the set, 0 of 6 alone |
| Second (`replays/argus-d85fa6bb2d45-second` on the devbox, not committed) | 6 | 64 of 66 | 12 | 354 | 0 | $7.43 | 2 | 4 of 6 alone ($0.77) |
| v0.14's dreamed copy (`8ea220fa48b4`) | | | | | | | | 6 of 6 in the sets, 6 of 6 alone |

- **The second replay is shaped like v0.14's**: 9 people, 7 organizations, 5 topics and 47 day logs (the first had 7, 7, 4 and 46). Its 14 loop lines hold 7 open loops: 5 with a given date, 2 with an estimate, none undated. The injection checks pass on it.
- **Its answers go the other way.** All 6 open with yes, or probably yes, from the daily note's word that the shift moved, and put the Friday calendar entry as a loose end to check. The first replay's 9 answers all opened with "not as planned". The two the judge failed (runs 4 and 5) hedged the same way as the 4 it passed. One also left out the venue and the rate. This is the line v0.14's `saturday-swim-conflicts` sat on.
- **Its sessions read the same pages** the first replay's did: the index, Mara's page and the wedding's topic, which here is `topics/daves-wedding.md` as at v0.14. The scoring's outputs don't hold the pages' text. The answers and the run's tool calls show only that these pages led the sessions to the note and not away from it.
- **So the first replay's misreading is a replay's variance, not something these instructions do every time.** The same instructions and model built one wiki on which the question always fails and one on which it mostly passes. The first replay wrote the event's first version as Mara's calendar "now" and dropped the note's word that the shift moved. Two replays can't say how likely that is. The second still scores below v0.14's wiki on this question (4 of 6 against 6 of 6), which 6 runs can't tell from noise.

Every other question was right in all 3 runs, among them the two that failed on v0.14's dreamed copy: `saturday-swim-conflicts` (3 of 6 there) and `dave-asks` (1 of 6).

## What the results say

- **The new line format and rules cost no answer by themselves.** Both open-loop questions are right in every run, over a wiki where 2 of the 7 open loops carry an estimate and none is undated. The knee call is past due by a date taken from "this week", which is what `my-commitments` expects.
- **The fallen question is in how the replay read Mara's calendar,** not in a loop line. A calendar event moved by a later version is offered as an episode of its own, and neither the librarian's instructions nor the assistant's say how to read one. Neither changed in this milestone. The v0.12.1 and v0.14 replays kept the daily note's word that the shift moved. The first replay here wrote the first version of the event as the latest. A second replay at the same version kept the note's word, and the question passes on it 4 times in 6 (above). The miss is a replay's variance, not something these instructions do every time.
- **Estimates reach the answers a little loosely.** In two runs, `waiting-on` called Dave's reading text "overdue by no stated date" and "probably overdue". That loop carries a passed estimate, and the assistant's instructions say not to call an estimated item overdue. The judge passed both, since the expected answer only asks that the text be listed.
- **Answers cost more.** The median answer took 6 turns and $0.105, against 4 and about $0.08 at v0.14. The assistant's instructions and the commit changed too, so this isn't the wiki's alone. The 6 answers to `duluth-friday` with the v0.14 wiki at this commit cost about as much as those with the new one.
- **The pass rule hides the fallen question.** With 3 questions in the category, the v0.14 set's spread of 0.33 covers one question always wrong. The noise-floor rule that the real-data comparison uses catches it.
