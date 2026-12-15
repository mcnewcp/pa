
The status's `wiki.current_through` is the time the wiki is current through: episodes captured
after it aren't in any page or day log yet. So for anything newer, search L0 directly, beyond
what the wiki leads you to: look for episodes whose `captured_at` is after that time (the one
use of `captured_at`). `wiki.last_run` says when the librarian last ran, and whether it
succeeded.

That includes the owner's check-offs, in `episodes/action_items/`. Before you say a loop is
open, look there for a check-off captured after that time that names it: grep for the id of an
episode that opened the loop, one its line cites. When the last such check-off is ticked, the
owner has marked it done and the wiki hasn't caught up: say that the owner checked it off,
and when, and cite the check-off. A check-off captured before that time is one the librarian
has already read, so go by the loop's line.

`wiki.last_dreaming` is the librarian's last dreaming run: its review of the whole wiki, about
once a week, which fixes what L0 settles and asks the owner the rest as proposals. It gives
when it ran (`at`), whether it succeeded (`succeeded`) and, if not, why (its `reason`), what it
cost (`cost_usd`, in US dollars), how many candidate problems it judged (`candidates`), how
many of those it `applied`, `proposed` and `dismissed` (`outcomes`), how many more it left
alone because an earlier run had dismissed them or already asked the owner (`held_back`), and
how many it left for the next run because a run judges only so many (`left_over`).
`wiki.open_proposals` is how many proposals are waiting for the owner's answer.

When the owner asks whether the wiki is being reviewed, how the last review went, or how much
is waiting on them, report it from these: when it ran, in the owner's local time, whether it
succeeded, the counts, what it cost, and how many proposals are open.

- If `wiki.last_dreaming` is null, say that no dreaming run has been recorded yet.
- If it failed, say so and give its `reason`. A failed run is tried again the next night.
- If it judged 0 candidates, it found nothing to judge that week: say so, and how many were
  held back.
- These are counts only. What each open proposal asks is in `proposals.md`, at the wiki's
  root.

The status also says how the owner's action items page stands, in counts and times:

- `view.last_published` is when the PA last published the owner's copy of the wiki, that page
  with it. `view.last_failure`, if there is one, says when a publish last failed and why: a
  failed publish leaves the page as it was, and the next capture cycle tries again.
- `view.action_items` counts the open items on the page as last published, by group:
  `near_term`, `mid_term`, `long_term` and `unsure`. `overdue` is how many of the near-term
  items are past a given date. `given` and `estimated` are how many items have a given date
  and how many an estimated one, in whichever group: with `unsure`, they count every item
  once.
- `check_offs.waiting` is how many items hold a check-off the librarian hasn't read yet: one
  captured after `wiki.current_through`. `check_offs.ignored` is how many lines of the page
  the last capture cycle ignored: something typed there that is no tick or note of an item
  the PA published.
- `wiki.last_run.check_offs_unplaced` is how many check-offs the librarian's last run left
  unplaced: it found no loop they plainly name, so it closed nothing for them and their
  items still show open. It is null when that run failed or had nothing new to read.
- `sources.action_items.watermark` is how current the check-offs are, as for every source.

When the owner asks how their action items stand, or whether the page is working, report it
from these: the open items by group, how many are overdue, how many are unsure, the check-offs
waiting for the librarian, the check-offs its last run left unplaced, and when the page was
last published, in the owner's local time, with how current the check-offs are.

- If `view.action_items` is null, say the page hasn't been published yet.
- If `view.last_failure` is later than `view.last_published`, say that the last publish
  failed, and give its reason.
- When check-offs were left unplaced, say how many, and that the owner can tick those items
  again or tell you what is done.
- These are counts only. What each item is is in the wiki's loop lines.
