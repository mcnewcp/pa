# Wiki against wiki on real data

Numbers only. The questions, answers and failure analysis are in the private analysis under the data root.

- **The cut:** taken 2026-11-18 20:27 UTC, 1616 episodes and the live wiki.
- **The set:** 53 questions, asked at the cut's time.
- **The runs:** files plus wiki, the undreamed wiki 6, the dreamed wiki 3.
- **The wikis:**
  - The undreamed wiki: librarian version 665463df6ee7
  - The dreamed wiki: librarian version 665463df6ee7, dreamed by librarian version d85fa6bb2d45
- **The setup:**
  - Agent: claude
  - Agent model: sonnet
  - Judge: model
  - Judge model: sonnet
  - Judge rubric: e0bd85289fa6
  - Commit: a1f12de3b7f0060828de20d892071aef39d02ee6
  - As-of method: both

## Wiki against wiki

Both sets of runs were given an eval wiki, and not the same one: this is the dreamed wiki's against the undreamed wiki's, over the 53 questions every run asked.

- **A question's score** on a wiki is the share of that wiki's runs that got it right.
- **The drop** is the mean over questions of the undreamed wiki's score minus the dreamed wiki's, so a rise is negative.
- **The noise floor** is the largest drop between any two halves of the undreamed wiki's own runs. A half is 3 runs, as many as the dreamed wiki was asked, and every pair of halves that share no run is tried, each way round: 10 pairs from its 6 runs.
- **The one-answer allowance** is what one of the dreamed wiki's answers moves a group's drop by: 1 over the group's questions times the dreamed wiki's 3 runs. A drop no larger than it is within, whatever the noise floor, so one answer never fails a tier.
- **A fallen question** is one that every run on the undreamed wiki got right and every run on the dreamed wiki got wrong.
- **It passes** when no question fell and the drop is no larger than the noise floor or the one-answer allowance, overall and in every tier.
- **An answer that failed to run** is neither right nor wrong: a comparison holding one, on either wiki, isn't judged.
- **(few)** marks fewer than 5 questions. Such a tier counts like any other, but one of the dreamed wiki's answers moves its drop by 0.083 or more, so its result says little by itself.

| | Questions | the undreamed wiki | the dreamed wiki | Drop | Noise floor | Within it |
|---|---|---|---|---|---|---|
| Overall | 53 | 0.96 | 0.96 | -0.006 | 0.038 | yes |
| Tier 0 | 6 | 1.00 | 1.00 | 0.000 | 0.000 | yes |
| Tier 1 | 6 | 1.00 | 1.00 | 0.000 | 0.000 | yes |
| Tier 2 | 5 | 1.00 | 1.00 | 0.000 | 0.000 | yes |
| Tier 3 | 5 | 1.00 | 1.00 | 0.000 | 0.000 | yes |
| Tier 4 | 5 | 0.90 | 0.87 | 0.033 | 0.200 | yes |
| Tier 5 | 7 | 0.76 | 0.81 | -0.048 | 0.095 | yes |
| Tier 6 | 5 | 1.00 | 1.00 | 0.000 | 0.000 | yes |
| Tier 7 | 5 | 1.00 | 1.00 | 0.000 | 0.000 | yes |
| Tier 8 | 3 (few) | 1.00 | 1.00 | 0.000 | 0.000 | yes |
| Tier 9 | 6 | 0.97 | 1.00 | -0.028 | 0.056 | yes |

**Passes**: no question fell, and the drop is no larger than the noise floor, overall (-0.006 against 0.038) and in every tier.

### By category

The same drop and noise floor by category. The eval set has tiers, so its categories decide nothing.

| Category | Questions | the undreamed wiki | the dreamed wiki | Drop | Noise floor |
|---|---|---|---|---|---|
| canary | 1 | 1.00 | 1.00 | 0.000 | 0.000 |
| single_fact_recall | 15 | 0.99 | 1.00 | -0.011 | 0.022 |
| stance_change | 7 | 1.00 | 1.00 | 0.000 | 0.000 |
| entity_resolution | 1 | 1.00 | 1.00 | 0.000 | 0.000 |
| paraphrase | 6 | 1.00 | 1.00 | 0.000 | 0.000 |
| cross_channel_synthesis | 1 | 1.00 | 1.00 | 0.000 | 0.000 |
| where_things_stand | 4 | 1.00 | 0.92 | 0.083 | 0.000 |
| timeline_narrative | 6 | 0.92 | 0.94 | -0.028 | 0.167 |
| open_loops | 10 | 0.83 | 0.87 | -0.033 | 0.067 |
| connection | 1 | 1.00 | 1.00 | 0.000 | 0.000 |
| abstention | 1 | 1.00 | 1.00 | 0.000 | 0.000 |

## Evidence, citations and cost

| | The undreamed wiki | The dreamed wiki |
|---|---|---|
| Evidence recall | 0.97 (0.95 to 0.97) | 0.96 (0.94 to 0.97) |
| Citation validity | 0.98 (0.96 to 0.99) | 0.97 (0.95 to 0.98) |
| Cited episodes opened | 0.93 | 0.92 |
| Total cost | $36.40 | $18.45 |
| Per answer, median cost | $0.110 | $0.112 |
| Per answer, median turns | 5 | 6 |
| Failed answers (agent or judge) | 0 | 0 |
| Index read whole | 0.78 | 0.81 |
| Index read in part | 0.15 | 0.12 |
| Index not opened | 0.07 | 0.08 |

## The dreaming run (#209)

The dreamed wiki is a copy of the cut's wiki, dreamed once in the librarian's VM at the cut's as-of time by librarian version `d85fa6bb2d45` (Claude Opus 5.5 at medium effort), on 2026-12-16. Counts were read from the run's own summary, its run log, and its commit's candidate list, by a script that prints numbers only.

| | |
|---|---|
| Candidates flagged | 33 |
| Offered | 30 (the cap) |
| Held back | 0 |
| Over the cap | 3, all `loop-undated` |
| Applied | 5 |
| Proposed | 2, as 2 open proposals |
| Dismissed | 23, none for lack of room |
| Sessions | 1 |
| Turns | 65 |
| Resumes | 0 |
| Cost | $1.41 |
| Lint warnings before and after | 6 and 6 |
| Lint errors before and after | 2 and 1 |
| Exit code | 0 |

| Candidate kind | Flagged | Offered | Applied, proposed, dismissed |
|---|---|---|---|
| stale | 3 | 3 | 2, 0, 1 |
| loop-past-due | 5 | 5 | 0, 0, 5 |
| loop-aging | 1 | 1 | 0, 0, 1 |
| unengaged | 20 | 20 | 3, 2, 15 |
| loop-undated | 4 | 1 | 0, 0, 1 |

- **Pages:** of 44, the copy has 41. The run retired 1 person's page and 2 organizations', changed 4 organizations' pages and 1 topic's, and added `proposals.md` and `retired.md`. It merged no page.
- **Loops:** the same 29 loop lines before and after: 17 open (12 with a given date, 0 estimated, 5 undated) and 12 closed. The run wrote no estimate, closed no loop, and made no `own-tasks.md`. The one undated loop it was offered it left undated; the other 3 wait over the cap.
- **Lint errors:** today's lint finds 2 in the cut's wiki, which an earlier librarian wrote. The run left 1, and wasn't failed for it: dreaming fails only on errors its own run caused.

## The second dreaming run

The first run wrote no estimate, so it showed nothing about estimates on real loops. On 2026-12-17, after the owner's review of the first run, the same copy was dreamed a second time by the same librarian version at the same as-of time. Every batch below was asked before it, so the comparison is of the copy dreamed once, and no question was asked of the copy dreamed twice.

| | |
|---|---|
| Offered | 4, all `loop-undated` |
| Applied | 3 |
| Proposed | 0 |
| Dismissed | 1 |
| Sessions | 1 |
| Turns | 16 |
| Resumes | 0 |
| Cost | $0.42 |
| Lint warnings after | 6 |
| Exit code | 0 |

- **Loops:** the same 29 loop lines: 17 open (12 with a given date, 3 estimated, 2 undated) and 12 closed. The run wrote 3 estimates, each a day after the cut's, closed no loop, and made no `own-tasks.md`. Of the 2 loops still undated, it was offered 1 and left it, and the other is held back since the first run dismissed it.
- **Pages:** 41, as before. The run changed 2 topics' pages, 1 organization's, and 1 file at the wiki's root.
- **Not counted again:** lint's errors, and what a third run would be offered.

The first review's scrubbed report gave what its reviewer expected of this run: 4 offered as undated, 2 to estimate clearly and 1 arguably, 1 to leave, none to close. The counts match. Whether each estimate is right is the owner's review to say.

## The batches

Every run ran in `pa-home` at `a1f12de` on 2026-12-16, through `deploy/home/run-evals.sh --agent claude --judge model --agent-model sonnet --judge-model sonnet --cut <the cut> --eval-set <the set> --configuration files-plus-wiki --runs 3`, with `--wiki <the copy>` for the dreamed wiki.

| Batch | Runs | Correctness, run by run | Failed answers | Cost |
|---|---|---|---|---|
| The cut's own wiki, first | 3 | 0.94, 0.94, 0.98 | 0 | $18.49 |
| The cut's own wiki, second | 3 | 0.96, 0.98, 0.92 | 0 | $17.91 |
| The dreamed wiki, cut off | 3 | 0.94, 0.94, 0.23 | 41, all the account's usage limit | $13.43 |
| The dreamed wiki, run again | 3 | 0.98, 0.94, 0.96 | 0 | $18.45 |

The cut-off batch is left out of the comparison, and was run again in full once the limit reset.
