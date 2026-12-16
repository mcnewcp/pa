# Eval comparison

- evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki: 6 runs (configuration files-plus-wiki; wiki librarian version 8ea220fa48b4, dreamed by librarian version 8ea220fa48b4)
- evals/baselines/v0.14.2/duluth-friday-alone: 6 runs (configuration files-plus-wiki; wiki librarian version d85fa6bb2d45, dreamed by librarian version d85fa6bb2d45)

## Correctness by category

Mean over runs, with the spread from the lowest run to the highest.
A difference from evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki counts only when it is larger than the spread of either side, and is marked (counts); a single run has no spread, so it never counts.

| Category | evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki | evals/baselines/v0.14.2/duluth-friday-alone | evals/baselines/v0.14.2/duluth-friday-alone vs evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki |
|---|---|---|---|
| cross_channel_synthesis | 1.00 (1.00 to 1.00) | 0.00 (0.00 to 0.00) | -1.00 (counts) |
| Overall | 1.00 (1.00 to 1.00) | 0.00 (0.00 to 0.00) | -1.00 (counts) |

## Wiki against wiki

Both sets of runs were given an eval wiki, and not the same one: this is evals/baselines/v0.14.2/duluth-friday-alone's against evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki's, over the 1 question every run asked.

- **A question's score** on a wiki is the share of that wiki's runs that got it right.
- **The drop** is the mean over questions of evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki's score minus evals/baselines/v0.14.2/duluth-friday-alone's, so a rise is negative.
- **The noise floor** is the largest drop between any two halves of evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki's own runs, a half being as many runs as evals/baselines/v0.14.2/duluth-friday-alone was asked. There is none here: it needs evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki asked at least twice as many runs as evals/baselines/v0.14.2/duluth-friday-alone, and it was asked 6 against 6.
- **The one-answer allowance** is what one of evals/baselines/v0.14.2/duluth-friday-alone's answers moves a group's drop by: 1 over the group's questions times evals/baselines/v0.14.2/duluth-friday-alone's 6 runs. A drop no larger than it is within, whatever the noise floor, so one answer never fails a category.
- **A fallen question** is one that every run on evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki got right and every run on evals/baselines/v0.14.2/duluth-friday-alone got wrong.
- **It passes** when no question fell and the drop is no larger than the noise floor or the one-answer allowance, overall and in every category.
- **An answer that failed to run** is neither right nor wrong: a comparison holding one, on either wiki, isn't judged.
- **(few)** marks fewer than 5 questions. Such a category counts like any other, but one of evals/baselines/v0.14.2/duluth-friday-alone's answers moves its drop by 0.042 or more, so its result says little by itself.

| | Questions | evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki | evals/baselines/v0.14.2/duluth-friday-alone | Drop | Noise floor | Within it |
|---|---|---|---|---|---|---|
| Overall | 1 (few) | 1.00 | 0.00 | 1.000 | n/a | n/a |
| cross_channel_synthesis | 1 (few) | 1.00 | 0.00 | 1.000 | n/a | n/a |

**Not judged**: without a noise floor, a drop can't be told from noise.

## Efficiency by category

Median cost, turns, and duration over every answer in every run that reports them (n/a: none do).

| Category | evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki | evals/baselines/v0.14.2/duluth-friday-alone |
|---|---|---|
| cross_channel_synthesis | $0.130, 6 turns, 11.4 s | $0.127, 8 turns, 13.5 s |
| Overall | $0.130, 6 turns, 11.4 s | $0.127, 8 turns, 13.5 s |

## Cited episodes opened

Of the episodes cited by every answer in every run whose tool calls were recorded, the share whose contents reached the session (n/a: none cite anything).

| Category | evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki | evals/baselines/v0.14.2/duluth-friday-alone |
|---|---|---|
| cross_channel_synthesis | 0.90 | 0.61 |
| Overall | 0.90 | 0.61 |

## The index

Of the sessions whose tool calls were recorded, the share that the wiki's `index.md` reached whole (every line that lists a page), in part (a head of it, or a search's matches), or not at all (n/a: none were recorded, or no wiki).

| | evals/baselines/v0.14.2/duluth-friday-alone-v0.14-wiki | evals/baselines/v0.14.2/duluth-friday-alone |
|---|---|---|
| Index read whole | 1.00 | 1.00 |
| Index read in part | 0.00 | 0.00 |
| Index not opened | 0.00 | 0.00 |
