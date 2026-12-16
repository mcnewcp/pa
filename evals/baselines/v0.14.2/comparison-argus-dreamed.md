# Eval comparison

- evals/baselines/v0.14/argus-dreamed: 3 runs (configuration files-plus-wiki; wiki librarian version 8ea220fa48b4, dreamed by librarian version 8ea220fa48b4)
- evals/baselines/v0.14/argus-dreamed-again: 3 runs (configuration files-plus-wiki; wiki librarian version 8ea220fa48b4, dreamed by librarian version 8ea220fa48b4)
- evals/baselines/v0.14.2/argus-dreamed: 3 runs (configuration files-plus-wiki; wiki librarian version d85fa6bb2d45, dreamed by librarian version d85fa6bb2d45)

These runs were judged by different rubrics (e0bd85289fa6, one not recorded), so a difference between them may be the judge's: scores differ on the answers a changed rule covers.

## Correctness by category

Mean over runs, with the spread from the lowest run to the highest.
A difference from evals/baselines/v0.14/argus-dreamed counts only when it is larger than the spread of either side, and is marked (counts); a single run has no spread, so it never counts.

| Category | evals/baselines/v0.14/argus-dreamed | evals/baselines/v0.14/argus-dreamed-again | evals/baselines/v0.14.2/argus-dreamed | evals/baselines/v0.14/argus-dreamed-again vs evals/baselines/v0.14/argus-dreamed | evals/baselines/v0.14.2/argus-dreamed vs evals/baselines/v0.14/argus-dreamed |
|---|---|---|---|---|---|
| single_fact_recall | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | +0.00 | +0.00 |
| attribution | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | +0.00 | +0.00 |
| timeline_narrative | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | +0.00 | +0.00 |
| stance_change | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | +0.00 | +0.00 |
| open_loops | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | +0.00 | +0.00 |
| cross_channel_synthesis | 0.78 (0.67 to 1.00) | 0.89 (0.67 to 1.00) | 0.67 (0.67 to 0.67) | +0.11 | -0.11 |
| entity_resolution | 0.83 (0.50 to 1.00) | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | +0.17 | +0.17 |
| paraphrase | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | +0.00 | +0.00 |
| abstention | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | +0.00 | +0.00 |
| canary | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | 1.00 (1.00 to 1.00) | +0.00 | +0.00 |
| Overall | 0.96 (0.96 to 0.96) | 0.99 (0.96 to 1.00) | 0.96 (0.96 to 0.96) | +0.03 | +0.00 |

## Efficiency by category

Median cost, turns, and duration over every answer in every run that reports them (n/a: none do).

| Category | evals/baselines/v0.14/argus-dreamed | evals/baselines/v0.14/argus-dreamed-again | evals/baselines/v0.14.2/argus-dreamed |
|---|---|---|---|
| single_fact_recall | $0.062, 3 turns, 6.7 s | $0.077, 4 turns, 7.9 s | $0.089, 6 turns, 9.3 s |
| attribution | $0.063, 4 turns, 6.7 s | $0.061, 4 turns, 6.7 s | $0.080, 5 turns, 7.1 s |
| timeline_narrative | $0.082, 4.5 turns, 12.0 s | $0.103, 7 turns, 11.3 s | $0.128, 7 turns, 13.3 s |
| stance_change | $0.091, 4.5 turns, 8.7 s | $0.073, 4 turns, 8.9 s | $0.116, 6 turns, 9.1 s |
| open_loops | $0.098, 6 turns, 14.5 s | $0.102, 6 turns, 15.3 s | $0.116, 7 turns, 13.6 s |
| cross_channel_synthesis | $0.105, 6 turns, 15.1 s | $0.104, 7 turns, 15.1 s | $0.135, 8 turns, 13.7 s |
| entity_resolution | $0.072, 5 turns, 9.9 s | $0.084, 6.5 turns, 10.1 s | $0.119, 8 turns, 11.3 s |
| paraphrase | $0.068, 4.5 turns, 8.6 s | $0.072, 4 turns, 8.7 s | $0.083, 6.5 turns, 9.8 s |
| abstention | $0.065, 5 turns, 8.8 s | $0.056, 4 turns, 7.5 s | $0.077, 6 turns, 9.1 s |
| canary | $0.029, 1 turns, 1.0 s | $0.032, 1.5 turns, 1.8 s | $0.044, 1.5 turns, 2.7 s |
| Overall | $0.075, 4 turns, 8.7 s | $0.082, 4 turns, 8.8 s | $0.105, 6 turns, 9.7 s |

## Cited episodes opened

Of the episodes cited by every answer in every run whose tool calls were recorded, the share whose contents reached the session (n/a: none cite anything).

| Category | evals/baselines/v0.14/argus-dreamed | evals/baselines/v0.14/argus-dreamed-again | evals/baselines/v0.14.2/argus-dreamed |
|---|---|---|---|
| single_fact_recall | 1.00 | 1.00 | 1.00 |
| attribution | 1.00 | 1.00 | 1.00 |
| timeline_narrative | 1.00 | 1.00 | 1.00 |
| stance_change | 0.73 | 0.82 | 0.90 |
| open_loops | 0.96 | 0.88 | 1.00 |
| cross_channel_synthesis | 0.85 | 0.83 | 0.81 |
| entity_resolution | 0.41 | 0.77 | 0.68 |
| paraphrase | 0.91 | 0.88 | 0.86 |
| abstention | 0.86 | 0.88 | 1.00 |
| canary | n/a | n/a | n/a |
| Overall | 0.87 | 0.89 | 0.90 |

## The index

Of the sessions whose tool calls were recorded, the share that the wiki's `index.md` reached whole (every line that lists a page), in part (a head of it, or a search's matches), or not at all (n/a: none were recorded, or no wiki).

| | evals/baselines/v0.14/argus-dreamed | evals/baselines/v0.14/argus-dreamed-again | evals/baselines/v0.14.2/argus-dreamed |
|---|---|---|---|
| Index read whole | n/a | n/a | 0.88 |
| Index read in part | n/a | n/a | 0.04 |
| Index not opened | n/a | n/a | 0.08 |
