# Eval comparison

- evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki: 6 runs (configuration files-plus-wiki; wiki librarian version 8ea220fa48b4, dreamed by librarian version 8ea220fa48b4)
- evals/baselines/v0.14.2/duluth-friday-alone: 6 runs (configuration files-plus-wiki; wiki librarian version d85fa6bb2d45, dreamed by librarian version d85fa6bb2d45)
- evals/baselines/v0.14.2/duluth-friday-alone-second-replay: 6 runs (configuration files-plus-wiki; wiki librarian version d85fa6bb2d45)

## Correctness by category

Mean over runs, with the spread from the lowest run to the highest.
A difference from evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki counts only when it is larger than the spread of either side, and is marked (counts); a single run has no spread, so it never counts.

| Category | evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki | evals/baselines/v0.14.2/duluth-friday-alone | evals/baselines/v0.14.2/duluth-friday-alone-second-replay | evals/baselines/v0.14.2/duluth-friday-alone vs evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki | evals/baselines/v0.14.2/duluth-friday-alone-second-replay vs evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki |
|---|---|---|---|---|---|
| cross_channel_synthesis | 1.00 (1.00 to 1.00) | 0.00 (0.00 to 0.00) | 0.67 (0.00 to 1.00) | -1.00 (counts) | -0.33 |
| Overall | 1.00 (1.00 to 1.00) | 0.00 (0.00 to 0.00) | 0.67 (0.00 to 1.00) | -1.00 (counts) | -0.33 |

## Efficiency by category

Median cost, turns, and duration over every answer in every run that reports them (n/a: none do).

| Category | evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki | evals/baselines/v0.14.2/duluth-friday-alone | evals/baselines/v0.14.2/duluth-friday-alone-second-replay |
|---|---|---|---|
| cross_channel_synthesis | $0.130, 6 turns, 11.4 s | $0.127, 8 turns, 13.5 s | $0.132, 8.5 turns, 12.8 s |
| Overall | $0.130, 6 turns, 11.4 s | $0.127, 8 turns, 13.5 s | $0.132, 8.5 turns, 12.8 s |

## Cited episodes opened

Of the episodes cited by every answer in every run whose tool calls were recorded, the share whose contents reached the session (n/a: none cite anything).

| Category | evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki | evals/baselines/v0.14.2/duluth-friday-alone | evals/baselines/v0.14.2/duluth-friday-alone-second-replay |
|---|---|---|---|
| cross_channel_synthesis | 0.90 | 0.61 | 0.96 |
| Overall | 0.90 | 0.61 | 0.96 |

## The index

Of the sessions whose tool calls were recorded, the share that the wiki's `index.md` reached whole (every line that lists a page), in part (a head of it, or a search's matches), or not at all (n/a: none were recorded, or no wiki).

| | evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki | evals/baselines/v0.14.2/duluth-friday-alone | evals/baselines/v0.14.2/duluth-friday-alone-second-replay |
|---|---|---|---|
| Index read whole | 1.00 | 1.00 | 1.00 |
| Index read in part | 0.00 | 0.00 | 0.00 |
| Index not opened | 0.00 | 0.00 | 0.00 |
