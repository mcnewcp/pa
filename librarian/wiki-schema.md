# The wiki schema

The wiki is L1: a Markdown map of what L0 holds about the owner's life, kept by the librarian.
It is built from untrusted mail, so it can be wrong, and its lists are never exhaustive. Every
line cites the episodes it came from, and the episodes are the evidence.

This file defines the wiki's layout, pages, and line formats, for whoever reads or writes the
wiki. Paths here are relative to the wiki's root. Lint checks every rule below on every
librarian run; a run that breaks one is fixed or discarded, never committed.

## Layout

```
index.md               generated from the pages' summaries, by type; never written by hand
proposals.md           what the librarian asks the owner: the open proposals
proposals-answered.md  the proposals the owner has answered, newest first; kept by the host
retired.md             the slugs whose pages were retired, each with the day; kept by the host
own-tasks.md           the owner's own tasks that belong to no topic, as loop lines
days/                  day logs, one per day: YYYY-MM-DD.md
people/                person pages: <slug>.md
orgs/                  organization pages: <slug>.md
topics/                topic pages: <slug>.md
```

Nothing else exists in the wiki: no other files or folders, no subfolders, no dotfiles, no
links, and no `CLAUDE.md`.

## Slugs and links

A slug names a person, organization, or topic: lowercase ASCII words joined by hyphens, such
as `jordan-reyes`, `pinecrest-dental`, or `pergola-build`. People, organizations, and topics
share one namespace, and a page's file name is its slug.

`[[slug]]` links to one, whether or not it has a page yet. `[[slug|text]]` links to it too, but
shows `text` in its place; the text holds no `[`, `]`, or `|`. The owner is always written
`me`, plain: never linked, and never given a page.

After a merge, the host rewrites each link to the merged-away name as a piped link to the page
it was merged into, keeping the name it was written with: `[[okie]] is [[ben-okafor]]` becomes
`[[ben-okafor|okie]] is [[ben-okafor]]`. Wherever a link may stand, a piped link may too, and
it counts as a link to its slug.

## Citations

`[ep:<episode_id>]` cites one episode, such as `[ep:gmail_0123456789abcdef]`. A line's
citations come at its end, separated by spaces. A citation is plain text, never a link, so
the graph view shows only pages and day logs. Every citation names an episode in L0.

## Day logs

`days/YYYY-MM-DD.md` holds one observation for each relevant episode of that day, and nothing
else: no headings and no other text. A page's backlinks from the day logs are its timeline.

**Observation:** one line saying what one episode shows, linking at least one slug:

```
- <what the episode shows, in one line, linking at least one [[slug]]> [ep:<episode_id>]
```

```
- [[jordan-reyes]] asked me by email for the gate code before the [[pergola-build]] starts [ep:gmail_0123456789abcdef]
```

## Pages

A page is about one person (`people/`), organization (`orgs/`), or topic (`topics/`). It has
frontmatter, an optional `# <name>` title line, and its type's sections, in order:

| Type | Sections |
|---|---|
| person | `## Current state`, `## Open loops`, `## Notes` |
| organization | `## Current state`, `## Open loops`, `## Notes` |
| topic | `## Current state`, `## Decisions`, `## Open loops`, `## Notes` |

A page of any type may have one more section after its type's, `## External facts`, while it
holds a line (see External facts below).

### Frontmatter

```
---
type: topic
aliases: [the pergola, backyard shade]
status: active
summary: Pergola for the backyard; waiting on the builder's revised quote.
updated: 2026-10-05
---
```

| Field | Pages | Value |
|---|---|---|
| `type` | all | `person`, `organization`, or `topic`, matching the page's folder |
| `aliases` | all | every other name the episodes use for it (nicknames, abbreviations, model names, former names), as a list; `[]` if none |
| `status` | all | person and organization: `active` or `inactive`; topic: `active`, `settled`, or `dormant` |
| `summary` | all | one line saying what it is to the owner and where it stands; `index.md` shows it |
| `updated` | all | the date the page last changed, YYYY-MM-DD |
| `emails` | person | the person's email addresses, as a list, each one in L0's metadata |
| `domains` | organization | the organization's mail domains, as a list, each one in L0's metadata |

A list is written `[a, b]`, so an item holds no comma or bracket. A page has exactly its
type's fields. `inactive` means no longer part of the owner's dealings; `settled` means the
matter has concluded; `dormant` means it has paused and may resume.

### Sections

- **Current state** is free-form: a few lines saying where things stand now, not a history
  (the day logs are the timeline). It agrees with the decisions and loops below it.
- **Decisions** (topics only) holds decision lines.
- **Open loops** holds loop lines, open and closed.
- **Notes** is free-form: anything else worth keeping, such as how a person is related to an
  organization or what makes two people distinct.
- **External facts**, optional and last, holds question lines and fact lines: the page's
  lookups, and what they found.

Every line in Current state and Notes cites the episodes it rests on.

### Decision lines

Where a choice about the topic stands, who took that stance, and when:

```
- YYYY-MM-DD · <subject>: <proposed|decided|rejected> <choice> (<who>) [ep:<id>]
```

`<who>` is one or more parties (`me` or a link) joined by `, `. The subject holds no
colon. When a later decision replaces one, the earlier line is struck through in place and
says what replaced it, keeping both citations, and the later decision gets its own line:

```
- ~~2026-09-12 · Wood: decided cedar (me) [ep:gmail_1111111111111111]~~ superseded 2026-10-02 by redwood [ep:obsidian_2222222222222222]
- 2026-10-02 · Wood: decided redwood (me, [[jordan-reyes]]) [ep:obsidian_2222222222222222]
```

So a line starting with a date is a current decision, and a line starting `- ~~` is history.

### Loop lines

Something owed by one party to another:

```
- [ ] <owed by> → <owed to>: <what> · <asked|promised> YYYY-MM-DD[ · due YYYY-MM-DD | · due ~YYYY-MM-DD] [ep:<id>]
```

- Each party is `me` or one link. Both parties may be `me`: an own task (see Own tasks).
- A loop is one thing one party owes another: a reply, a document, a payment, a visit, a
  result, or something the owner said they'd do. An offer's expiry ("the estimate is good
  for 30 days"), a deadline nobody owes anything by, and an instruction ("bring your
  insurance card") belong in Current state or Notes, not in loops.
- `asked` means the party owed asked for it; `promised` means the party owing promised it. A
  wait nobody promised in words ("X-rays are emailed within a week") is a loop too, promised
  by whoever said it, and its `<what>` ends with `(implied)`, as below.
- The date after `asked` or `promised` is the day the loop opened.
- `due` is a given date: one someone gave, or one that follows from what was said ("within a
  week" is due seven days later). A loop is overdue once its given date has passed.
- `due ~` is an estimated due date: the librarian's reading of when the thing will need
  doing, written when no date was given. It is a reading, not a deadline, so no loop is
  overdue by an estimate. It cites nothing of its own, unless the owner gave the horizon in
  chat ("that one is long term"), when the chat's citation joins the line's. An estimate may
  rest on an external fact on the same page, such as a public deadline a lookup found (see
  External facts); a given date never does.
- A loop has a given date, an estimate, or neither, never both. A loop with neither is one
  the episodes gave nothing to place by. A given date replaces an estimate.
- `<what>` holds no ` · `.

```
- [ ] [[pinecrest-dental]] → me: X-rays by email (implied) · promised 2026-10-01 · due 2026-10-08 [ep:obsidian_5555555555555555]
- [ ] me → [[summit-roofing]]: book the gutter cleaning · promised 2026-12-05 · due ~2026-12-12 [ep:obsidian_9999999999999999]
```

A closed loop stays in place, checked, with the day it closed and the episode that settled
it; it keeps its opening citation, and its due date or estimate:

```
- [x] [[pinecrest-dental]] → me: email the X-rays · promised 2026-10-01 · due 2026-10-08 [ep:gmail_3333333333333333] · closed 2026-10-04 [ep:gmail_4444444444444444]
```

The episode that settled it may be the owner's check-off of the loop: their tick of its item
on the action items page of their copy of the wiki, an episode like any other. The loop then
closed on the day the owner ticked it, whoever owed it:

```
- [x] me → [[summit-roofing]]: pay the deposit · asked 2026-11-30 · due 2026-12-03 [ep:gmail_cccccccccccccccc] · closed 2026-12-08 [ep:action_items_dddddddddddddddd]
```

Each loop lives on one page: its topic's page, or else the page of its party other than `me`.
An own task with no topic has no such page, and lives in `own-tasks.md`.

### External facts

A page may end with an External facts section, after its type's sections, on a page of any
type. It holds the page's lookups: public questions to ask the web about a detail the page
lacks and L0 doesn't hold, such as when a race starts or what a business is, and what each
one found. The section is there only while it holds a line: a page that asks nothing and was
told nothing has none.

Each line is a question line or a fact line. A question line is a lookup waiting to be sent:

```
- [needs lookup: <question>] · asked YYYY-MM-DD [ep:<id>]
```

- The question is all that is sent to the web: nothing else about the page goes with it. It
  is one line of plain words, 200 characters at most, with no email address, web address, or
  hostname; no run of 7 or more digits, counted through spaces and punctuation (a date
  written YYYY-MM-DD is set aside first, so write dates that way); and no link, citation,
  square, curly, or angle bracket, backtick, or ` · `. Names of people, organizations, and
  places are allowed.
- The date after `asked` is the day the question was asked, never a day after the run's.
- The line cites the episodes that raise it, one or more.

```
- [needs lookup: What time does the Harvest 10K in Asheville start on 2027-04-17?] · asked 2027-03-30 [ep:obsidian_1111111111111111]
- [needs lookup: What kind of business is Summit Roofing in Franklin, Tennessee?] · asked 2027-03-28 [ep:gmail_2222222222222222]
```

When a lookup finds nothing, or fails on three nights, the host marks its question line with
the day, and the question isn't sent again as it stands:

```
- [needs lookup: <question>] · asked YYYY-MM-DD · no answer YYYY-MM-DD [ep:<id>]
- [needs lookup: Is the Elm Street pool in Franklin open in winter?] · asked 2027-03-28 · no answer 2027-03-31 [ep:gmail_2222222222222222]
```

A session never writes or removes ` · no answer`: it may reword the question, which asks it
anew, or remove its line. Lint warns of a marked line, and dreaming judges it.

`[needs lookup: ` stands at the start of a question line and nowhere else in the wiki: never
inside another line, and never in a day log.

A fact line is what a lookup found, an **external fact**. The host writes it in place of the
question's line, from the research log, where it keeps every lookup:

```
- <answer> · retrieved YYYY-MM-DD [web:W<number>]
```

- The answer is what a web search said on one day, as the host validated it: plain words,
  public, and possibly wrong. Its sources stay in the research log and never come into the
  wiki.
- The date after `retrieved` is the day the answer came back.
- The line cites only its lookup, `[web:W<number>]`: the research log's id for that one
  answer, never used for another. One lookup may stand on two pages, when both asked it.
- Lint holds every fact line to the research log: its lookup is there, with that answer and
  that date. A fact line is never written or reworded by a session: one may be removed, or
  carried line for line in a merge, and nothing else.
- A fact is asked again by a question line on the line under it, asking its lookup's question
  in the same words, asked that day. Its next answer replaces the fact line; when the lookup
  finds nothing, the question line is marked and the fact stays.

```
- Summit Roofing is a residential roofing contractor based in Franklin, Tennessee · retrieved 2027-03-28 [web:W12]
```

`[web:` stands at the end of a fact line in a page's External facts section and nowhere else
in the wiki: never in another section, never on a loop or any other line, and never in a
day log. An external fact supports nothing outside its section but an estimated due date on a
loop of the same page.

## Own tasks

An own task is a loop the owner owes themselves: something they mean to do that involves
nobody else, such as cleaning the gutters. Both its parties are `me`. It is a loop line, held
to every rule a loop line has:

```
- [ ] me → me: clean the gutters · promised 2026-12-05 · due 2026-12-12 [ep:obsidian_9999999999999999]
```

An own task that is part of a topic lives on that topic's page, under Open loops. One that
belongs to no topic is a line of `own-tasks.md` at the wiki's root. That file has an optional
title line, exactly `# Own tasks`, and own tasks, open and closed, and nothing else: no
sections, no other text, and no loop with another party, which has a page to live on. A wiki
with no such task has no such file:

```
# Own tasks

- [ ] me → me: schedule my next eye exam · promised 2026-12-05 [ep:obsidian_9999999999999999]
- [x] me → me: renew the car registration · promised 2026-11-20 · due 2026-12-04 [ep:obsidian_aaaaaaaaaaaaaaaa] · closed 2026-12-04 [ep:obsidian_bbbbbbbbbbbbbbbb]
```

A closed own task stays where it is, checked, as any closed loop does. On a topic's page it
stays for good. From `own-tasks.md` the host drops its line 30 days after the day it closed,
so the file doesn't grow with everything the owner has finished; the day logs still say what
happened. The host changes nothing else in the file.

`own-tasks.md` is where the wiki keeps these tasks, not a list to work from: the owner's
copy of the wiki lists every open loop on its action items page, own tasks among them.

## Proposals

A proposal is what the librarian asks the owner: what L0 can't settle and the owner can. Two
files at the wiki's root hold them, each with an optional title line and proposal lines, and
nothing else: no sections and no other text.

`proposals.md` holds the open proposals, the ones waiting for the owner. Its title is exactly
`# Proposals`. A wiki the librarian has asked nothing has no such file, and one whose every
proposal is answered keeps it, with no proposal in it:

```
# Proposals

- [ ] P12 · change · Are [[jr]] and [[jordan-reyes]] the same person? · proposed 2026-11-22 [ep:gmail_6666666666666666]
```

`proposals-answered.md` holds the answered proposals, the latest answer first. Its title is
exactly `# Answered proposals`. The host writes it, and nothing else does. A wiki with no
answered proposal has no such file:

```
# Answered proposals

- [x] P9 · question · Did [[birchwood-remodeling]] send the revised quote? · proposed 2026-11-15 · answered 2026-11-17 [ep:gmail_7777777777777777] [ep:assistant_chat_8888888888888888]
```

**Open proposal:** one line asking one thing, in `proposals.md`:

```
- [ ] P<number> · <change|question> · <text> · proposed YYYY-MM-DD [ep:<id>]
```

- The id is `P` and a number, and is never reused: a new proposal takes the number after the
  highest in both files, answered proposals included.
- The kind is `change` (a change the owner can accept or decline) or `question` (something
  only the owner knows).
- `<text>` is one short question in plain words: at most 200 characters (a link
  `[[slug|name]]` counts as `[[name]]`), with no URL, no
  bare hostname (`example.com`), no email address, and no ` · `. It links the pages it is about, and every link of an open proposal goes to a page.
- The citations are the episodes that raise the question.

**Answered proposal:** the owner answers in chat, and the line is checked where it stands,
saying how and when it was answered. It keeps its citations, and cites the owner's answer
last:

```
- [x] P<number> · <change|question> · <text> · proposed YYYY-MM-DD · <accepted|declined|answered> YYYY-MM-DD [ep:<id>] [ep:<the owner's answer>]
```

A `change` is `accepted` or `declined`; a `question` is `answered`. The last citation of an
answered proposal is one of the owner's chat exchanges: nothing but the owner's word answers
one.

The host then moves the answered line to `proposals-answered.md`, to its place by the day it
was answered, the latest first, and within a day the highest id first. So `proposals.md`
holds an answered line only until the run that answered it ends. Every answered proposal
stays on the answered page, a declined one included, so the same thing isn't asked again and
its id isn't given out again.

A wiki written before the answered page may hold both kinds in `proposals.md`, under two
sections, `## Open` and `## Answered`. The host moves it to the two files the next time it
runs, and both read the same until then.

A proposal is a question, never evidence: it shows what is unsettled, and the episodes it
cites are what to open. `index.md` opens with the number of open proposals.

## Retired slugs

`retired.md` lists the slugs whose pages the librarian retired in a review of the whole wiki:
pages for people and organizations the owner never engaged with, with nothing owed either
way. A wiki with nothing retired has no such file. The host writes it, and nothing else does.
It has an optional `# <title>` line, then one line for each retired slug, with the day it was
retired:

```
- <slug> · retired YYYY-MM-DD
```

```
- shipping-updates · retired 2026-11-22
```

A retired slug has no page. What its page held is in the day logs, which are never rewritten:
the slug's timeline is still there. A link to a retired slug is still good, like a link to any
slug without a page. The slug gets a page again once the owner engages with it on or after
that day, a decision or loop names it, or the owner asks for one, and it then leaves this
file.

No page is named `index`, `proposals`, `proposals-answered`, `retired`, or `own-tasks`: a
link by one of those names goes to the file at the wiki's root. No page is named
`action-items` or `lookups` either: the owner's copy of the wiki has a page of each name,
which the host writes.

## Searching the wiki

Every format above is one line, so one grep finds it. Patterns are extended regular
expressions (`grep -E`, `rg`, or the Grep tool), run from the wiki's root, in the places
"Where" names.

| To find | Pattern | Where |
|---|---|---|
| what the owner is waiting on | `^- \[ \] \[\[[^]]*\]\] → me: ` | `people/ orgs/ topics/` |
| what the owner has promised | `^- \[ \] me → .*· promised ` | `people/ orgs/ topics/ own-tasks.md` |
| every own task, open or closed | `^- \[[ x]\] me → me: ` | `people/ orgs/ topics/ own-tasks.md` |
| waits nobody promised in words | `^- \[ \] .*\(implied\) · ` | `people/ orgs/ topics/ own-tasks.md` |
| every open loop, or every closed one | `^- \[ \] `, `^- \[x\] ` | `people/ orgs/ topics/ own-tasks.md` |
| open loops with a given due date (overdue is due before now) | `^- \[ \] .*· due [0-9-]{10} ` | `people/ orgs/ topics/ own-tasks.md` |
| open loops with an estimated due date (never overdue) | `^- \[ \] .*· due ~[0-9-]{10} ` | `people/ orgs/ topics/ own-tasks.md` |
| open loops with no due date, given or estimated | `^- \[ \] .*ed [0-9-]{10} \[ep:` | `people/ orgs/ topics/ own-tasks.md` |
| decisions still only proposed | `^- [0-9-]{10} · [^:]+: proposed ` | `topics/` |
| what the librarian is waiting on the owner for | `^- \[ \] P[0-9]+ · ` | `proposals.md` |
| what the owner has answered, and how | `^- \[x\] P[0-9]+ · ` | `proposals-answered.md` |
| whether a slug's page was retired, and when | `^- <slug> · retired ` | `retired.md` |
| who has an address, or a mail domain | the address or domain | `people/ orgs/` |
| a page by another name | `^aliases: .*<name>`, ignoring case | `people/ orgs/ topics/` |
| a slug's timeline (file names are the days) | `\[\[<slug>(\|[^]]*)?\]\]` | `days/` |
| every line resting on an episode | `\[ep:<episode_id>\]` | everywhere |
| every lookup the wiki is waiting on | `^- \[needs lookup: ` | `people/ orgs/ topics/` |
| every question that got no answer | `^- \[needs lookup: .* · no answer ` | `people/ orgs/ topics/` |
| every external fact, and the lookup it came from | `· retrieved [0-9-]{10} \[web:W[0-9]+\]$` | `people/ orgs/ topics/` |

Start from `index.md` to see every page and its summary: under each type, the active pages
come first, the most recently updated at the top, then the rest by slug.
