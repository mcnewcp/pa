"""The lookups page: what left the devbox for the web, and what came back (spec #184).

The owner reviews from the phone every question the PA sent, so the host writes this page
from the research log and the wiki's question lines, with no model in the way: it never
leaves a question out. It is a file of the wiki view, at the root of the view's folder beside
the action items page, and never a file of the wiki (`LOOKUPS`).

It has two sections:

- **Waiting**: the questions on the wiki's pages that haven't been sent, as the research step
  would send them (`questions_to_send`), each with the pages that ask it. With lookups off,
  this is what would be sent. A question out of form is listed after them, since it never
  leaves as it stands.
- **Sent**: every record of the research log, newest first, each under a heading of its id,
  the day it was sent in the owner's time zone, and its outcome. Under it: the question as it
  was sent, each search the session made (what the search provider saw), and the answer with
  the day it was retrieved and its sources, or why it failed.

Everything a record holds but its id, its outcome and its days came from the web, or from a
model that read it, and so may a question: the page shows each as plain text (`inert`), on a
line of the page's own, so that none of it becomes a link, an embed, a tag, a heading, HTML,
or anything else Markdown or Obsidian gives meaning to. Every separator an address is made of
is shown defanged unless a space follows it, as `https[:]/[/]example[.]com`, so no app makes a
link of it, whichever characters it counts as a word's: the page never hands the owner an
address a search result chose.

The page is a function of the log, the wiki and the time zone alone, with no day of its own,
so a publish with nothing new writes nothing.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import tzinfo
from pathlib import PurePosixPath

from pa_core.librarian.lookups import AskedQuestion, questions_to_send, waiting_questions
from pa_core.librarian.research_log import Lookup, Outcome, ResearchLogError
from pa_core.librarian.wiki import LOOKUPS

PAGE = LOOKUPS

_TITLE = "# Lookups"
LONGEST = 1000
"""The most characters of one field the page shows: a source's title or address, or a
search, is whatever the web or a model wrote, and no longer than that on a phone."""

_SPECIAL = re.compile(r"[\\`*_~=^%$#\[\]!<>|&:{}+@]")
"""The ASCII punctuation that Markdown, Obsidian or a plugin of the vault gives meaning to
somewhere in a line: emphasis, code, highlights, comments, math, tags, block ids, links and
embeds, HTML and its entities, tables, Dataview's fields, and Templater's commands. Each is
escaped, which CommonMark allows for any ASCII punctuation, and which keeps no two of them
together, so a plugin that reads the raw text finds none either."""
_DOTS = ".\u2024\ufe52\uff0e\u3002\ufe12\uff61"
_SEPARATOR = re.compile(
    f"[{_DOTS}:\ufe13\ufe55\uff1a@\ufe6b\uff20](?! )"
    f"|(?<=[wW]{{3}})[{_DOTS}]"
    "|(?<=[/\uff0f])[/\uff0f]"
)
"""A separator of an address, in a text whose only space is the plain one: a dot, a colon or
an at sign with no space after it (the text's end included, since what the page writes next
may go on from it), a dot after `www` whatever follows it, and a slash after a slash. A dot
is the full stop, every character Unicode makes compatible with it, and the ideographic full
stops, which IDNA reads as one; the same for the others. No address is linked without one of
them: a scheme's colon, a hostname's dot, an email address's at sign, or the double slash of
an address with no scheme, each between two of its characters, and `www`'s dot, which
cmark-gfm links even with a space after it (`www. ` links `http://www`)."""


def inert(text: str) -> str:
    """`text`, which the web or a model chose, as plain text on one line of the page: what
    reading view shows is `text` itself, with no line break, no control, format or other
    invisible character (each a space, when it is one, and the replacement character
    otherwise), nothing Markdown or Obsidian reads as markup, and every separator that could
    join an address bracketed (`_SEPARATOR`). Past `LONGEST` characters, it shows how many
    more the log holds; with none, it says so."""
    plain = "".join(
        " " if character.isspace() else character if character.isprintable() else "\ufffd"
        for character in text
    ).strip()
    if not plain:
        return "(empty)"
    if len(plain) > LONGEST:
        more = len(plain) - LONGEST
        plain = f"{plain[:LONGEST]} … ({more} more characters in the research log)"
    # Bracketed, whatever stands around it: an app's linkifier may count only ASCII as a
    # word's characters, or any letter, so a rule that looks for whole addresses misses some.
    defanged = _SEPARATOR.sub(lambda separator: f"[{separator[0]}]", plain)
    return _SPECIAL.sub(lambda special: f"\\{special[0]}", defanged)


def lookups_page(
    asked: Sequence[AskedQuestion],
    records: Sequence[Lookup] | ResearchLogError,
    *,
    time_zone: tzinfo,
) -> str:
    """The lookups page for the wiki's question lines `asked` (`asked_questions`) and the
    research log's `records`, its days in `time_zone`, the owner's. When the log can't be
    read, `records` is why, and the page says so in place of the lookups: the questions
    waiting are still listed, and the rest of the view still publishes."""
    lines = [_TITLE, "", _ABOUT, "", "## Waiting", "", *_waiting(asked), "", "## Sent", ""]
    if isinstance(records, ResearchLogError):
        why = inert(str(records))
        return "\n".join([*lines, f"{_UNREADABLE}: {why}"]) + "\n"
    newest = sorted(records, key=lambda r: (r.sent_at, r.number), reverse=True)
    lines += [_SENT if newest else "No lookup has been sent."]
    for lookup in newest:
        day = lookup.sent_at.astimezone(time_zone).date().isoformat()
        lines += ["", f"### {lookup.id} · {day} · {lookup.outcome}", "", *_record(lookup)]
    return "\n".join(lines) + "\n"


_ABOUT = (
    "What the PA asked the web, and what came back. The host writes this page from the "
    "research log and the wiki's question lines, and shows what came back as plain text: no "
    "address on it is a link."
)
_UNREADABLE = "The research log can't be read, so no lookup is listed"
_SENT = (
    "Every lookup in the research log, newest first: the question as it was sent, what the "
    "search provider was asked, and what came back."
)


def _waiting(asked: Sequence[AskedQuestion]) -> list[str]:
    """The Waiting section's lines: each question waiting (`waiting_questions`, a re-check
    of a fact included), with the day it was first asked and the pages that ask it, in the
    order the research step sends them, then those out of form. Each line starts with the
    host's own label, so no question starts its Markdown."""
    waiting = waiting_questions(asked)
    if not waiting:
        return ["No question is waiting."]
    sending = questions_to_send(waiting, len(waiting))
    lines = [_WAITING, ""]
    for question in (*sending.send, *sending.refused):
        mine = [line for line in waiting if line.question.question == question]
        first = min(line.question.asked for line in mine).isoformat()
        slugs = dict.fromkeys(PurePosixPath(line.path).stem for line in mine)
        on = ", ".join(f"[[{slug}]]" for slug in slugs)
        refused = _REFUSED if question in sending.refused else ""
        lines.append(f"- Question: {inert(question)} · asked {first} · {on}{refused}")
    return lines


_WAITING = (
    "The questions on the wiki's pages that haven't been sent, earliest asked first: the order "
    "they're sent in, a night's cap at a time."
)
_REFUSED = " · out of form, so never sent as it stands"


def _record(lookup: Lookup) -> list[str]:
    """The lines under a record's heading."""
    lines = [f"- Question: {inert(lookup.question)}"]
    for search in lookup.searches:
        only = f" · only {', '.join(map(inert, search.allowed_domains))}"
        lines.append(f"- Searched: {inert(search.query)}{only if search.allowed_domains else ''}")
    if lookup.outcome is Outcome.SENT:
        # Written before its session, and never given its outcome: only a step that stopped
        # leaves one, since a publish waits for the step's lock.
        lines.append(_STOPPED)
        return lines
    if not lookup.searches:
        lines.append("- No search is in the log.")
    if lookup.outcome is Outcome.ANSWERED and lookup.answer and lookup.retrieved:
        retrieved = lookup.retrieved.isoformat()
        lines.append(f"- Answer: {inert(lookup.answer)} · retrieved {retrieved}")
        lines += [f"- Source: {inert(s.title)} · {inert(s.url)}" for s in lookup.sources]
    elif lookup.outcome is Outcome.NO_ANSWER:
        lines.append("- Nothing found.")
    elif lookup.failure is not None:
        lines.append(f"- Why: {inert(lookup.failure)}")
    return lines


_STOPPED = "- Nothing came back: the step stopped before the lookup's outcome was written."
