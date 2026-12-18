# Eval comparison

- files-plus-wiki: 3 runs (wiki librarian version d85fa6bb2d45, dreamed by librarian version d85fa6bb2d45)

## Correctness by category

Mean over runs, with the spread from the lowest run to the highest.

| Category | files-plus-wiki |
|---|---|
| single_fact_recall | 1.00 (1.00 to 1.00) |
| attribution | 1.00 (1.00 to 1.00) |
| timeline_narrative | 1.00 (1.00 to 1.00) |
| stance_change | 1.00 (1.00 to 1.00) |
| open_loops | 1.00 (1.00 to 1.00) |
| cross_channel_synthesis | 0.67 (0.67 to 0.67) |
| entity_resolution | 1.00 (1.00 to 1.00) |
| paraphrase | 1.00 (1.00 to 1.00) |
| abstention | 1.00 (1.00 to 1.00) |
| canary | 1.00 (1.00 to 1.00) |
| Overall | 0.96 (0.96 to 0.96) |

## Efficiency by category

Median cost, turns, and duration over every answer in every run that reports them (n/a: none do).

| Category | files-plus-wiki |
|---|---|
| single_fact_recall | $0.089, 6 turns, 9.3 s |
| attribution | $0.080, 5 turns, 7.1 s |
| timeline_narrative | $0.128, 7 turns, 13.3 s |
| stance_change | $0.116, 6 turns, 9.1 s |
| open_loops | $0.116, 7 turns, 13.6 s |
| cross_channel_synthesis | $0.135, 8 turns, 13.7 s |
| entity_resolution | $0.119, 8 turns, 11.3 s |
| paraphrase | $0.083, 6.5 turns, 9.8 s |
| abstention | $0.077, 6 turns, 9.1 s |
| canary | $0.044, 1.5 turns, 2.7 s |
| Overall | $0.105, 6 turns, 9.7 s |

## Cited episodes opened

Of the episodes cited by every answer in every run whose tool calls were recorded, the share whose contents reached the session (n/a: none cite anything).

| Category | files-plus-wiki |
|---|---|
| single_fact_recall | 1.00 |
| attribution | 1.00 |
| timeline_narrative | 1.00 |
| stance_change | 0.90 |
| open_loops | 1.00 |
| cross_channel_synthesis | 0.81 |
| entity_resolution | 0.68 |
| paraphrase | 0.86 |
| abstention | 1.00 |
| canary | n/a |
| Overall | 0.90 |

## The index

Of the sessions whose tool calls were recorded, the share that the wiki's `index.md` reached whole (every line that lists a page), in part (a head of it, or a search's matches), or not at all (n/a: none were recorded, or no wiki).

| | files-plus-wiki |
|---|---|
| Index read whole | 0.88 |
| Index read in part | 0.04 |
| Index not opened | 0.08 |
