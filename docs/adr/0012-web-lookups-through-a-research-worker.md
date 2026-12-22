# Web lookups go through a research worker that holds nothing of the store

The PA knows only what was captured into L0, and the owner's sources often leave out a public detail that matters: when a race starts, what a business is, when a registration window closes. Every component that holds the owner's data is fenced from the web on purpose ([ADR-0007](0007-living-wiki-fenced-librarian.md)), and that stays so. What v0.14.3 adds is one narrow way to ask the web a public question, so that no component that reads the web holds a view of the store, and nothing the web says becomes memory unmarked (#184).

So web lookups go through a **research worker**, and the host stands between it and everything else:

- **The librarian asks.** It writes a lookup as a question line on the page that lacks the answer, in the page's last section, `## External facts`, citing the episodes that raise it. The question is in public form, as a stranger could ask it, with nothing about who is asking or why.
- **The host validates what goes out.** A question is one line of plain words, 200 characters at most, with no email or web address, no hostname, no run of 7 or more digits (dates set aside), and nothing of the wiki's structure. One function in core holds that form. Lint holds every question line to it when the line is written, and the host checks again, by the same function, before a question leaves. At most a few leave a night, oldest first.
- **The worker holds nothing.** It is a headless Claude Code session in a VM of its own, which shares nothing of the data root and reaches only the model endpoint, with DNS off, as the librarian's does. Web search is its only tool. Each question gets a fresh session that knows the question and today's date and nothing else, and keeps no transcript.
- **The host writes what comes back.** It validates the answer's fixed form, keeps it in a research log under the data root, and writes the fact line on the page itself, from the log, with no session in between. Lint holds every fact line to the log.
- **An external fact is never evidence.** It is what a web search said on one day: public, possibly wrong, and kept to its section. It opens and closes no loop, records no decision, names nobody, and leaves Current state, Notes and the summary to rest on episodes. It may support an estimated due date, which can never make anything overdue.

The question is the one way out of the librarian's fence, and it is narrow, mechanical and logged: a bounded line of plain words, checked by code rather than by the librarian's judgment, sent only to the model endpoint and the search behind it, and recorded where the owner can read every question exactly as it was sent.

## What the spike showed

The search-only spike ([findings](../research/search-only-spike.md), #216) ran from a VM on the librarian's bridge and address rule. Its 16 searches ran over 117 connections, all to the API on 443, with no lookup by name and no drop, so search runs behind the model endpoint and the worker's fence is the librarian's. Web search stayed the only tool under every flag set tried. It also showed three things this design has to live with:

- **What leaves is the session's own query, not the question.** The session writes its query, often with its guess at the answer in it. A session told to open an address searched with the address as its query, as did one told to search for it.
- **The search tool takes a domain filter** (`allowed_domains`), a second way for a session to name a site to the provider.
- **The session sees only titles, addresses and a summary** written inside the search call, never a page. A page written to steer the worker reaches it once removed.

## Considered Options

- **Web search for the librarian or the assistant.** Rejected in ADR-0007: each holds private data and reads untrusted content, so either would complete the lethal trifecta.
- **Page fetching for the worker.** Rejected. A fetch goes to an address, and an address can be chosen by whatever the worker just read. Search results are thinner, and the spike found them enough.
- **One session for a night's questions.** Rejected: what one search returned could steer the answer to the next.
- **A recording session** that writes the fact on the page. Rejected. A fact line's text, date and id are all the log's, so there is nothing for a model to decide, and such a session would be a model with write access to memory reading fresh web text at the moment it is told to write it down.
- **Answers as episodes in L0.** Rejected. L0 holds what was captured from the owner's sources, and the assistant cites it as evidence; an answer is a model's summary of pages anyone can write.
- **The inline marker**, `[needs lookup: …]` where the detail is missing, as the librarian's instructions had it until v0.14.3. Retired: replacing it means rewriting the sentence around it, which needs a session, while a line of its own can be replaced by the host. Nothing ever answered one, and no wiki held one.
- **Web facts in Current state or the summary.** Rejected: a page's account of where things stand would then rest on the web, and lint couldn't tell which words did.
- **Source addresses on the fact line.** Rejected. A result's address is text a stranger chose. It stays in the log, and the owner sees it as plain text.
- **The owner approving each question before it is sent.** Rejected as a manual habit (principle 9). The form, the cap and the owner's review of every question are the check.
- **A bridge of the worker's own.** Rejected: the librarian's address rule already drops everything but the API both ways.

## Consequences

- **A steered librarian could word private matter into questions.** Within the form and the cap, a few short lines a night, in public form. They reach Anthropic and the search behind it, not a party an attacker picks, and the owner sees each one as it was sent.
- **The provider sees the session's queries, and what it does with one is unseen.** A query can carry an address the session read in a result, or the model's guess. Nothing reached the spike's canary address while it was watched, but whether the provider logs, indexes or later crawls a queried address is outside what anyone here can see. The question's refusal of addresses and hostnames is the first fence for this; the turn limit bounds how many queries a session can make.
- **A page written to rank for a question can put a false sentence on a wiki page.** It is short, plain, dated, kept to its section, and can move an estimate at most.
- **Questions tell a search provider what the owner is interested in**, names included. Names are allowed in a question, so that "what is Summit Roofing in Franklin" can be asked at all: the owner's choice.
- **What a question means can't be checked mechanically.** The form catches addresses, numbers and structure; the fence on meaning is where a question can go, the cap, and the owner's review.
- **Lookups belong to the live wiki alone.** They never run in a replay, an eval, or over a copy, so no eval wiki has seen the web.
- **The research log is real content**, kept under the data root, backed up with L0, and shared with no VM.

## Departures from the spec

Where v0.14.3 does something other than #184's words, on purpose, and why:

- **No per-session cap on searches** (story 37, "capped in turns, searches, and time"). The worker's managed settings set none: the spike found no setting for one and tried none ([findings](../research/search-only-spike.md), "Turns per session"), so whether Claude Code offers one is unestablished. The session's turn limit (`PA_RESEARCH_MAX_TURNS`, 8) is the only bound: at one search a call, as in the spike, 8 turns allow 6 searches.
- **Disagreeing sources** (#226, "say not found when the results disagree"). The worker goes by the official source, the organization's own or the authority's, when one is among the results, and says it found nothing only when none settles it, as the spike recommended: there one site gave a race another date, and both models went rightly with its organizer.
- **Questions on the lookups page aren't shown exactly as sent** (story 79). The page brackets every dot, colon and at sign that could join an address (`7[:]30`), and a dot after `www` whatever follows it, so no phone or chat app can make a link of a question or a source. `pa research log` shows each question exactly as sent.
- **A recording is discarded only for lint errors it caused** (story 62, "a recording that leaves a lint error discarded whole"). An error the wiki already had when the step began stands, as in a dreaming run, so one bad line committed by another run doesn't stop every answer.
- **A question line dated in the future can be sent on up to five nights.** Its failed nights count from any day until its asked date arrives, and from that date after, so a line dated two days ahead fails on five nights before it is marked no answer. Lint refuses such a line, so only a line that reached the wiki another way is sent so.
- **Re-asks can exceed the night's session count** (against "at most 5 questions sent a night"). An answer out of form is asked for once more, as the spec says, in a second session for the same question, so a night at the cap of 5 may run up to 10 sessions, though it never sends more than 5 questions.
- **The assistant promises no particular night** (story 88, "after tonight's run"). A lookup waits its turn behind the cap and may find nothing, so the assistant says the answer is on its page once a lookup is answered, the night it is asked at the earliest.
- **The worker shares the librarian's setup token** (story 34, a token of its own). The spike found a second setup token on the account refused, and the spec allows the fallback. Revoking the token stops both.
- **`pa research run` by hand isn't held to the deployment's cap** (#220, "0 is off, and the deployment sets it"). Unset, `PA_RESEARCH_QUESTIONS_PER_NIGHT` is 5, so the bare command sends up to 5. The nightly job always runs at the deployment's cap (`PA_QUESTIONS_PER_NIGHT` in `lib.sh`), and `research.sh run` holds a step by hand to it unless the caller sets the variable.
