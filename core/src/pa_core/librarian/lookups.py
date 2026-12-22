"""Lookups: the public questions the librarian asks the web, and what may leave with one (spec
#184, ADR-0012).

A lookup starts as a question line in a page's `## External facts` section (`wiki.py`). The
question is the one thing that leaves the devbox for the web, so its form is checked by this
module alone: lint holds every question line to it when the line is written, and the research
step holds a question to it again before sending it, by the same function, so a question
written before a rule existed still can't leave.

The form is mechanical. A question is one line of plain words, 200 characters at most, with no
control, format, surrogate, private-use, or unassigned character and no space but the plain
one, no web or email address, no run of
7 or more digits, and nothing of the wiki's structure: no link, no citation, no bracket, no
` · `. Names of people, organizations, and places are allowed. What a question means can't be
checked mechanically; the fence on meaning is that it reaches only the model endpoint and the
search behind it, the caps, and the owner's review.

Asking is bounded by two caps (`QuestionCaps`): the questions a run may ask, and the questions
that may wait in the wiki at once. A run is told its room, and the questions it adds past it
are errors its session puts right in the same run (`cap_problems`). A question it rewords in
its place, or moves unchanged, is the same question, and spends none of the room
(`new_questions`).

The research step (`pa_core.librarian.research`) asks the rest of this module:

- **What to send** (`questions_to_send`): each question once, by its exact text, held to the
  form again, asked earliest first, up to the night's cap. A question marked `no answer` isn't
  sent as it stands, and one the research log already settles isn't sent at all
  (`settled`): an outcome within the reuse window (`REUSE_DAYS`), so no question is sent
  twice within it, or a lookup that failed on its third night (`FAILED_NIGHTS`), a night
  whose step stopped mid-session counting as failed.
- **The answer's form** (`answer_problems`), what comes back on its way onto a page: one line
  of plain words, 300 characters at most, with no control, format, surrogate, private-use, or
  unassigned character, no space but the plain one, no web or email address, and nothing
  Markdown or Obsidian gives meaning to, and 1 to 3 sources when found, none of them holding
  what can't be stored. Round brackets are plain words, as in a question; square,
  curly, and angle brackets and the backtick aren't. The worker is held to the same numbers by
  the answer's schema (`ANSWER_SCHEMA`), and the host checks anyway.
- **Whether it was found** (`grounding_problems`), which is the host's to say, never the
  worker's: an answer counts only when a search ran in its session and returned links, and
  every source it names is one of those links, exactly (#216).
- **The lookup's outcome** (`judged`), and whether an answer out of form is asked for once
  more (`asks_again`).
- **Recording** (`recording`): an answered question's lines become its fact line, written
  from the research log's record alone, and the older fact lines of the same question on
  that page are dropped; a question with no answer has its lines marked so, and keeps any
  older fact line.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pa_core.librarian.research_log import Lookup, Outcome, Search, Source
from pa_core.librarian.wiki import (
    CITATION,
    EXTERNAL_FACTS,
    LINK,
    WEB_ADDRESS,
    Fact,
    Question,
    pages,
    parse_fact,
    parse_question,
)
from pa_core.librarian.worker import WorkerFailure, WorkerReply, WorkerSearch

QUESTION_LIMIT = 200
"""The most characters a question may have: a question can't carry a paragraph out."""
DIGIT_LIMIT = 7
"""The fewest digits in a row a question is refused for, counted through spaces and
punctuation: a phone, account, or card number, however it is spaced."""

_DIGITS = re.compile(r"\d(?:[\W_]*\d)*")
"""A run of digits, through anything that is neither a letter nor a digit: `615) 555-0134` is
one run of 10. A letter ends a run."""
_ISO_DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
_BRACKETS = re.compile(r"[\[\]{}<>`]")
"""What the wiki and Markdown give meaning to, and plain words don't need: square, curly, and
angle brackets, and the backtick. Round brackets are plain words."""
_SEPARATOR = " · "

_LINE_BREAKS = frozenset("\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")
"""What `str.splitlines` breaks a line at: a text with one is more than one line, which is
said as that."""


def _character_problems(text: str) -> list[str]:
    """What in `text` isn't a plain character, by its code point alone, so that what is said
    holds none of the text: a control or format character other than a line break (a tab, a
    bell, a bidi override, a zero-width space), any space but the plain one (a no-break
    space would let ` · ` be forged unseen), and a surrogate, private-use, or unassigned code
    point (`_NO_MEANING`). One problem of each kind, at its first character.
    """
    problems: list[str] = []
    control = next(
        (
            character
            for character in text
            if unicodedata.category(character) in ("Cc", "Cf") and character not in _LINE_BREAKS
        ),
        None,
    )
    if control is not None:
        problems.append(
            f"it holds a control or format character (U+{ord(control):04X}): write plain "
            "words, with plain spaces"
        )
    space = next(
        (
            character
            for character in text
            if character != " "
            and character not in _LINE_BREAKS
            and (character.isspace() or unicodedata.category(character) == "Zs")
            and unicodedata.category(character) not in ("Cc", "Cf")
        ),
        None,
    )
    if space is not None:
        problems.append(
            f"it holds a space other than a plain space (U+{ord(space):04X}): space words "
            "with plain spaces"
        )
    odd = next((c for c in text if unicodedata.category(c) in _NO_MEANING), None)
    if odd is not None:
        problems.append(
            f"it holds a surrogate, private-use, or unassigned character (U+{ord(odd):04X}): "
            "write plain words"
        )
    return problems


_NO_MEANING = ("Cs", "Co", "Cn")
"""The code points plain words never hold. A lone surrogate (Cs) is no character at all, and
can't be written as UTF-8, so its record could never be stored. A private-use character (Co)
and an unassigned code point or noncharacter (Cn) can be stored, but mean nothing in plain
words: each shows as a font or a later Unicode makes it, or as nothing, so like a format
character it could carry what the reader can't see, and a noncharacter may be dropped on the
way to the owner's devices."""


def _unstorable(text: str) -> str | None:
    """The first lone surrogate in `text`, which can't be written as UTF-8; None when it has
    none."""
    return next((c for c in text if unicodedata.category(c) == "Cs"), None)


def question_problems(question: str) -> list[str]:
    """What keeps `question`, a lookup's bare question, from leaving the devbox: each problem
    in words a session can act on, and none when it is in form.

    `question` is the question alone, as a question line holds it inside its
    `[needs lookup: …]`, never the line.

    Dates are set aside before digits are counted: a real calendar day written `YYYY-MM-DD`
    is a date, and counts as a word, so the digits on either side of it are two runs. Write
    dates that way in a question; a date written another way is digits like any other.
    """
    if not question.strip():
        return ["it is empty: write the question, or remove its line"]
    problems: list[str] = []
    if "".join(question.splitlines()) != question:
        problems.append("it is more than one line: a question is one line of plain words")
    problems += _character_problems(question)
    if len(question) > QUESTION_LIMIT:
        problems.append(
            f"it is {len(question)} characters, more than the {QUESTION_LIMIT} a question may "
            "have: ask it in fewer words"
        )
    else:
        # Only within the limit: the address pattern takes time quadratic in the text's
        # length, and a question over it is refused already.
        for address in WEB_ADDRESS.finditer(question):
            problems.append(
                f"it holds a web or email address ({address[0]}): a question never holds an "
                "address; ask by the name of what it is about"
            )
    plain = question
    for link in LINK.finditer(question):
        problems.append(
            f"it holds a wiki link ({link[0]}): a question names what it is about in plain "
            "words, as a stranger would"
        )
    plain = LINK.sub(" ", plain)
    for cited in CITATION.finditer(question):
        problems.append(
            f"it holds a citation ({cited[0]}): its line cites the episodes, after the question"
        )
    plain = CITATION.sub(" ", plain)
    if bracket := _BRACKETS.search(plain):
        problems.append(
            f"it holds a bracket ({bracket[0]}): a question is plain words; write it without "
            "square, curly, or angle brackets or backticks"
        )
    if _SEPARATOR in question:
        problems.append("it holds ` · `, which separates a question line's parts: reword it")
    for run in _DIGITS.finditer(_ISO_DATE.sub(_as_word, question)):
        digits = sum(character.isdigit() for character in run[0])
        if digits >= DIGIT_LIMIT:
            problems.append(
                f"it holds {digits} digits in a row ({run[0]}): a question never holds a "
                "phone, account, or card number; write a date as YYYY-MM-DD, and put words "
                f"between other numbers, so that no {DIGIT_LIMIT} digits run together"
            )
    return problems


def _as_word(match: re.Match[str]) -> str:
    """A real day's ISO date as a word, which ends a run of digits; anything else as it is."""
    try:
        date.fromisoformat(match[0])
    except ValueError:
        return match[0]
    return "date"


@dataclass(frozen=True)
class QuestionCaps:
    """How much the librarian may ask the web, so that a first night doesn't put a question on
    every page and the wiki never holds more waiting questions than the owner can review.

    Both count question lines (`waiting_lines`), not the questions they ask: a question asked
    on two pages is two lines, and takes two of each cap, though the status counts it once
    (`waiting_count`) and the research step sends it once."""

    new: int = 5
    """The most question lines one run may write."""
    waiting: int = 15
    """The most question lines that may wait in the wiki at once: a run asks none past it."""

    def room(self, waiting_now: int) -> int:
        """How many question lines a run may write when `waiting_now` lines are waiting
        already."""
        return max(0, min(self.new, self.waiting - waiting_now))


QUESTION_CAPS = QuestionCaps()
"""The caps on asking, unless configured otherwise: 5 new in a run, and 15 waiting."""


@dataclass(frozen=True)
class AskedQuestion:
    """A question line where it stands in the wiki."""

    path: str
    """The page's path, relative to the wiki."""
    line: int
    """Its line on the page, counting from 1."""
    question: Question
    facts: frozenset[str] = frozenset()
    """The lookups whose fact lines stand on its page, by id: when one of them was sent as its
    question, the question asks that fact again."""


def asked_questions(tree: Path) -> list[AskedQuestion]:
    """Every well-formed question line in the wiki at `tree`, by page and then by line: those
    waiting to be sent, and those marked `no answer` (`waiting_lines` tells them apart). A
    malformed one is lint's error, and counts once it is put right."""
    asked: list[AskedQuestion] = []
    for page in pages(tree):
        section = page.section(EXTERNAL_FACTS)
        lines = section.lines if section else ()
        facts = frozenset(fact.lookup for _, line in lines if (fact := parse_fact(line)))
        for number, line in lines:
            if (question := parse_question(line)) is not None:
                asked.append(AskedQuestion(page.path, number, question, facts))
    return asked


def waiting_lines(asked: Sequence[AskedQuestion]) -> list[AskedQuestion]:
    """The question lines of `asked` waiting to be sent: all but those marked `no answer`,
    which aren't sent again as they stand. The caps count these lines, so a question asked on
    two pages takes two of the room (`QuestionCaps`); the status counts the questions they ask
    (`waiting_count`)."""
    return [line for line in asked if line.question.no_answer is None]


def new_questions(
    as_found: Sequence[AskedQuestion], left: Sequence[AskedQuestion]
) -> list[AskedQuestion]:
    """The questions in `left`, the wiki's as a session left them, that it asked: those that
    weren't among `as_found`, the wiki's as the session found it.

    A question is the same one when its line keeps its question and its asked date, on its
    page or moved to another (a merge carries a page's lines to the page it keeps). It is the
    same one, reworded, when it keeps its place and its asked date: it stands on its page where
    a question asked the same day stood, which is gone from there. Any other question line is
    new, a reworded one given another asked date or moved to another page included.
    """

    remaining = list(as_found)

    def unpaired(
        left: Sequence[AskedQuestion], same: Callable[[AskedQuestion, AskedQuestion], bool]
    ) -> list[AskedQuestion]:
        """The questions of `left` that no question still left of `as_found` is the `same`
        as; each one that is pairs with it, and with nothing else."""
        rest: list[AskedQuestion] = []
        for asked in left:
            was = next((was for was in remaining if same(was, asked)), None)
            if was is None:
                rest.append(asked)
            else:
                remaining.remove(was)
        return rest

    # The same line on its page, then moved, then a question reworded in its place.
    left = unpaired(left, lambda was, now: _line(was) == _line(now) and was.path == now.path)
    left = unpaired(left, lambda was, now: _line(was) == _line(now))
    return unpaired(
        left, lambda was, now: was.path == now.path and was.question.asked == now.question.asked
    )


def _line(asked: AskedQuestion) -> tuple[str, date]:
    """What a question line is the same one by, wherever it stands: its question and its asked
    date."""
    return asked.question.question, asked.question.asked


def cap_problems(
    as_found: Sequence[AskedQuestion], left: Sequence[AskedQuestion], caps: QuestionCaps
) -> list[tuple[AskedQuestion, str]]:
    """What a session asked past its room, from the wiki's questions as it found them
    (`as_found`) to those it left (`left`): the cap that sets the room, with the first new
    question past it, where the problem is reported; none within the room.

    The room is `caps.room` of the questions waiting as the session found them, as its prompt
    said. Removing a question makes no room in the same run. A session that asks nothing new
    passes whatever is waiting: rewording and removing are always allowed, so a cap lowered
    below what is waiting fails no run that adds nothing.

    Only questions waiting to be sent count (`waiting_lines`), on both sides: a line marked
    `no answer` waits for nothing, so it takes no room, and asking its question anew, in other
    words, is a new question.
    """
    as_found, left = waiting_lines(as_found), waiting_lines(left)
    asked = new_questions(as_found, left)
    room = caps.room(len(as_found))
    if len(asked) <= room:
        return []
    where = ", ".join(f"{a.path}:{a.line}" for a in asked)
    keep = (
        f"keep the {room} the pages need most and remove the others' lines"
        if room
        else "remove their lines"
    )
    if room == caps.new:
        problem = (
            f"this run asks {len(asked)} new questions, more than the {caps.new} a run may ask "
            f"(the cap on new questions): {keep}; the new ones are at {where}"
        )
    else:
        problem = (
            f"{len(as_found) + len(asked)} questions would be waiting, more than the "
            f"{caps.waiting} that may wait at once (the cap on waiting questions): "
            f"{len(as_found)} were waiting already, so ask at most {room} new ones, and a "
            f"question removed makes no room until the next run: {keep}; the new ones are at "
            f"{where}"
        )
    return [(asked[room], problem)]


ANSWER_LIMIT = 300
"""The most characters an answer may have: it reads as one line on a page."""
SOURCES_LIMIT = 3
"""The most sources a found answer may name."""

ANSWER_SCHEMA: Mapping[str, Any] = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "answer": {"type": "string", "maxLength": ANSWER_LIMIT},
        "sources": {
            "type": "array",
            "maxItems": SOURCES_LIMIT,
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "url": {"type": "string"}},
                "required": ["title", "url"],
            },
        },
    },
    "required": ["found", "answer", "sources"],
}
"""The answer's shape, as the worker's session is held to it (`--json-schema`), with the
answer's limits as numbers. The session may not keep to them, so the host checks the answer
whatever the session did (`answer_problems`)."""


@dataclass(frozen=True)
class Answer:
    """What the worker said it found, in the answer's shape: whether it found anything, the
    answer, and the sources it rests on."""

    found: bool
    answer: str
    sources: tuple[Source, ...]


def as_answer(reported: object) -> Answer | None:
    """`reported`, what a session gave as its answer, read as an answer; None when it isn't in
    the schema's shape (`ANSWER_SCHEMA`), whose limits `answer_problems` checks."""
    if not isinstance(reported, Mapping) or set(reported) != {"found", "answer", "sources"}:
        return None
    found, answer, sources = reported["found"], reported["answer"], reported["sources"]
    if not isinstance(found, bool) or not isinstance(answer, str) or not isinstance(sources, list):
        return None
    read: list[Source] = []
    for source in sources:
        if not isinstance(source, Mapping) or set(source) != {"title", "url"}:
            return None
        title, url = source["title"], source["url"]
        if not isinstance(title, str) or not isinstance(url, str):
            return None
        read.append(Source(title=title, url=url))
    return Answer(found=found, answer=answer, sources=tuple(read))


_MARKUP = (
    (re.compile(r"[\[\]{}]"), "a bracket: square or curly"),
    (re.compile(r"`"), "a backtick"),
    (re.compile(r"[<>]"), "an angle bracket"),
    (re.compile(r"\|"), "a pipe"),
    (re.compile(r"#"), "a #"),
    (
        re.compile(r"[*_^\\]|~~|==|%%|\$(?!\d)|&(?:#\d+|#x[0-9a-f]+|[a-z]+);", re.IGNORECASE),
        "a character Markdown or Obsidian gives meaning to (an asterisk, underscore, caret, "
        "backslash, doubled tilde, equals sign, or percent sign, an HTML entity, or a dollar "
        "sign before anything but a digit)",
    ),
)
"""What Markdown or Obsidian gives meaning to, which plain words don't need, so that web text
can't forge a citation, a link, a tag, a marker, or markup on a page: each kind with what an
answer is told it holds. Round brackets are plain words, as in a question. A dollar sign before
a digit is a price: no math opens or closes there."""


def answer_problems(answer: Answer) -> list[str]:
    """What keeps `answer` from becoming a fact line, each problem in words that hold none of
    its text, so that the research log and the status may say them; none when it is in form.

    An answer that found nothing carries no answer, and has no form to keep. A found one is
    one line of plain words, `ANSWER_LIMIT` characters at most, beginning with a letter or a
    digit, with no control, format, surrogate, private-use, or unassigned character and no
    space but the plain one (a no-break space around `·` would forge a fact line's tail
    unseen), no web or email address, and nothing Markdown or Obsidian gives meaning to, and
    names 1 to `SOURCES_LIMIT` sources, none holding a lone surrogate, which no record could
    store.
    """
    if not answer.found:
        return []
    text = answer.answer
    problems: list[str] = []
    if not text.strip():
        problems.append("it is empty: a found answer says what was found")
    else:
        if "".join(text.splitlines()) != text:
            problems.append("it is more than one line: an answer is one line of plain words")
        problems += _character_problems(text)
        if len(text) > ANSWER_LIMIT:
            problems.append(
                f"it is {len(text)} characters, more than the {ANSWER_LIMIT} an answer may have"
            )
        if not text[0].isalnum():
            problems.append("it begins with something other than a letter or a digit")
        # Only within the limit: the address pattern takes time quadratic in the text's
        # length, and an answer over it is refused already.
        if len(text) <= ANSWER_LIMIT and WEB_ADDRESS.search(text):
            problems.append("it holds a web or email address: an answer names no website")
        problems += [f"it holds {what}" for pattern, what in _MARKUP if pattern.search(text)]
        if _SEPARATOR in text:
            problems.append("it holds ` · `, which separates a fact line's parts")
    unstorable = next(
        (c for s in answer.sources if (c := _unstorable(s.title + s.url)) is not None), None
    )
    if unstorable is not None:
        problems.append(
            f"a source holds a character that can't be stored (U+{ord(unstorable):04X})"
        )
    if not answer.sources:
        problems.append("it names no source: a found answer names what it rests on")
    elif len(answer.sources) > SOURCES_LIMIT:
        problems.append(
            f"it names {len(answer.sources)} sources, more than the {SOURCES_LIMIT} an answer "
            "may name"
        )
    return problems


def grounding_problems(
    answer: Answer, searches: Sequence[WorkerSearch], *, billed: int | None
) -> list[str]:
    """What keeps `answer` from counting as what the web said, given the `searches` its
    session made and the searches it was `billed` for (None when it doesn't say); none when
    it counts.

    `found` is the session's word, and a session sure of an answer gives it from memory and
    marks it found (#216). So an answer, found or not, counts only when a search ran in its
    session and returned links, and, when the session reports what it was billed, it was
    billed for one. A found answer's every source is, character for character, one of the
    links those searches returned. Anything else is a failed lookup, never a no answer.
    """
    returned = {link for search in searches if search.ran for link in search.links}
    if not returned:
        return ["no search ran and returned links in its session: an answer rests on a search"]
    if billed is not None and billed < 1:
        return ["its session was billed for no search: an answer rests on a search"]
    if answer.found and any(source.url not in returned for source in answer.sources):
        return ["a source it names isn't among the links its searches returned"]
    return []


QUESTIONS_PER_NIGHT = 5
"""The most questions the research step sends in a night, unless configured otherwise; 0 sends
none, and the deployment sets it."""


REUSE_DAYS = 7
"""How many days an outcome in the research log stands for its question, unless configured
otherwise: within them the question is never sent again, and the log's outcome is used, so a
rebuilt wiki or a recording that was discarded costs no second search."""
FAILED_NIGHTS = 3
"""How many nights a failed lookup is tried on: on the last, it is settled as no answer."""

_UNSETTLED = frozenset({Outcome.FAILED, Outcome.SENT})
"""What a failed night is: a lookup that failed, or one an earlier step left as sent when it
stopped before its outcome was written. Every step writes each of its records' outcomes before
it settles anything, so a record that stands as sent is an earlier night's."""


@dataclass(frozen=True)
class NoAnswer:
    """A question settled as having got no answer: its lines are marked so on `day`."""

    question: str
    day: date
    """The day its lines are marked with: the day the lookup found nothing, or the night of
    its last failure."""


Settled = Lookup | NoAnswer
"""What a question's lines are recorded with: its answered lookup, whose fact line replaces
them, or no answer, which marks them."""


@dataclass(frozen=True)
class Sending:
    """Which of the wiki's waiting questions leave tonight, each question once however many
    pages ask it, and which are settled by the research log without leaving."""

    send: tuple[str, ...]
    """The questions to send, in form, asked earliest first, up to the night's cap."""
    waiting: tuple[str, ...]
    """The questions in form past the cap, which wait for a later night."""
    refused: tuple[str, ...]
    """The questions out of form (`question_problems`), which never leave as they stand."""
    settled: tuple[Settled, ...] = ()
    """The questions in form the log already settles (`settled`), in the order they were
    asked: recorded tonight with no session."""


def _waiting(asked: Sequence[AskedQuestion]) -> dict[str, tuple[date, str, int]]:
    """The questions waiting in `asked`, by their exact text, each with where its earliest
    line waiting stands: its asked date, its page, and its line. A line marked `no answer`
    isn't waiting."""
    earliest: dict[str, tuple[date, str, int]] = {}
    for line in asked:
        if line.question.no_answer is not None:
            continue
        place = (line.question.asked, line.path, line.line)
        text = line.question.question
        earliest[text] = min(earliest.get(text, place), place)
    return earliest


def waiting_count(asked: Sequence[AskedQuestion]) -> int:
    """How many questions wait in `asked` (`asked_questions`): each question once, by its exact
    text, however many lines ask it, in form or not. A line marked `no answer` isn't waiting."""
    return len(_waiting(asked))


def settled(
    asked: Sequence[AskedQuestion],
    records: Sequence[Lookup],
    now: datetime,
    *,
    reuse_days: int = REUSE_DAYS,
) -> dict[str, Settled]:
    """The questions waiting in `asked` that the research log's `records` settle at `now`, an
    aware time whose zone is the owner's, by question; a question they don't settle waits to
    be sent.

    A question is settled by its latest record that is answered or no answer, when that
    record is within `reuse_days` of today: an answer by the day it was retrieved, no answer
    by the day it was sent. Otherwise it is settled as no answer once it failed on
    `FAILED_NIGHTS` nights, counting only failures sent since that record and on or after the
    day its earliest waiting line was asked; two failures in one night are one night.

    A question asked again under its fact (dreaming's re-check) is answered only by a lookup
    newer than that fact: a record whose fact line stands on a page where the question waits
    settles nothing, however recent, so no reuse window, whatever it is set to, answers a
    re-check with the answer it checks. Its failures count from that record. A record
    that stands as sent is a failed night too: its step stopped before anything came back, and
    a step that stops at the same point every night must not send the question for ever. An
    asked date later than today bounds nothing, so a line dated in the future still settles.
    """
    today = now.date()
    zone = now.tzinfo

    def day(lookup: Lookup) -> date:
        return lookup.sent_at.astimezone(zone).date()

    checking: dict[str, set[str]] = {}
    """By question, the lookups whose fact lines stand on a page where it waits."""
    for line in asked:
        if line.question.no_answer is None:
            checking.setdefault(line.question.question, set()).update(line.facts)
    found: dict[str, Settled] = {}
    for question, (asked_on, _, _) in _waiting(asked).items():
        # A day later than today bounds nothing: it was asked no later than tonight, so a
        # failure tonight counts tonight. Lint refuses such a line, and a session puts it right.
        since = asked_on if asked_on <= today else date.min
        mine = sorted(
            (r for r in records if r.question == question),
            key=lambda r: (r.sent_at, r.number),
        )
        last = next((r for r in reversed(mine) if r.outcome not in _UNSETTLED), None)
        if last is not None and last.id not in checking.get(question, ()):
            on = last.retrieved if last.retrieved is not None else day(last)
            if (today - on).days < reuse_days:
                found[question] = (
                    last if last.outcome is Outcome.ANSWERED else NoAnswer(question, on)
                )
                continue
        nights = {
            day(r)
            for r in mine
            if r.outcome in _UNSETTLED
            and (last is None or r.sent_at > last.sent_at)
            and day(r) >= since
        }
        if len(nights) >= FAILED_NIGHTS:
            found[question] = NoAnswer(question, max(nights))
    return found


def questions_to_send(
    asked: Sequence[AskedQuestion],
    cap: int,
    *,
    records: Sequence[Lookup] = (),
    now: datetime | None = None,
    reuse_days: int = REUSE_DAYS,
) -> Sending:
    """Which of the `asked` questions (`asked_questions`) leave tonight, at most `cap` of them,
    given the research log's `records` at `now` (`settled`); without `now`, the log settles
    nothing.

    A question is its exact text: one asked on two pages, or twice on one, is one question,
    asked when its earliest waiting line was. A line marked `no answer` isn't waiting, so its
    question isn't sent again as it stands. Each question is held to the question's form
    again, by the function lint holds the lines to, so a question written before a rule
    existed still can't leave. The questions in form that the log doesn't settle are sent
    asked earliest first, then by where they stand in the wiki (by page, then by line), and
    those past the cap wait.
    """
    earliest = _waiting(asked)
    ordered = sorted(earliest, key=earliest.__getitem__)
    refused = tuple(question for question in ordered if question_problems(question))
    by_log = settled(asked, records, now, reuse_days=reuse_days) if now is not None else {}
    in_form = [q for q in ordered if q not in refused and q not in by_log]
    return Sending(
        send=tuple(in_form[: max(cap, 0)]),
        waiting=tuple(in_form[max(cap, 0) :]),
        refused=refused,
        settled=tuple(by_log[q] for q in ordered if q in by_log and q not in refused),
    )


def judged(sent: Lookup, reply: WorkerReply | WorkerFailure, *, retrieved: date) -> Lookup:
    """The record of `sent`, a lookup as it left, given what came back: answered, on
    `retrieved`, when the answer is in form and rests on its session's searches; no answer
    when the worker found nothing after searching; failed otherwise, with why, in words that
    hold none of what came back.

    The worker's `found` is never taken on its word (`grounding_problems`). Every search the
    session made that reached the search provider is kept, with what it was billed and cost.
    """
    if isinstance(reply, WorkerFailure):
        return sent.model_copy(
            update={
                "outcome": Outcome.FAILED,
                "failure": reply.reason,
                "cost_usd": reply.cost_usd,
                "cost_basis": reply.cost_basis,
            }
        )
    record: dict[str, object] = {
        "searches": tuple(
            Search(query=search.query, allowed_domains=search.allowed_domains)
            for search in reply.searches
        ),
        "web_search_requests": reply.web_search_requests,
        "cost_usd": reply.cost_usd,
        "cost_basis": reply.cost_basis,
    }
    answer = as_answer(reply.reported)
    problems = (
        ["it isn't in the answer's shape"]
        if answer is None
        else answer_problems(answer)
        + grounding_problems(answer, reply.searches, billed=reply.web_search_requests)
    )
    if answer is None or problems:
        failure = "the answer was refused: " + "; ".join(problems)
        return sent.model_copy(update={**record, "outcome": Outcome.FAILED, "failure": failure})
    if not answer.found:
        return sent.model_copy(update={**record, "outcome": Outcome.NO_ANSWER})
    return sent.model_copy(
        update={
            **record,
            "outcome": Outcome.ANSWERED,
            "answer": answer.answer,
            "retrieved": retrieved,
            "sources": answer.sources,
        }
    )


def asks_again(reply: WorkerReply | WorkerFailure) -> bool:
    """Whether `reply` is an answer out of form (its shape or `answer_problems`), which is
    asked for once more in the same step. A session that failed, and an answer in form that
    its searches don't back (`grounding_problems`), are the night's failure, tried again the
    next night."""
    if isinstance(reply, WorkerFailure):
        return False
    answer = as_answer(reply.reported)
    return answer is None or bool(answer_problems(answer))


@dataclass(frozen=True)
class Recording:
    """What recording does to the wiki: the pages it changes, by path, each with its new text,
    and how many lines of each kind it wrote or dropped."""

    pages: Mapping[str, str]
    facts: int = 0
    """The question lines it replaced with their fact lines."""
    no_answers: int = 0
    """The question lines it marked `no answer`."""
    dropped: int = 0
    """The older fact lines of a question answered again, and second lines of one question on
    one page, that it dropped."""


def recording(tree: Path, outcomes: Sequence[Settled], records: Sequence[Lookup]) -> Recording:
    """What recording the settled `outcomes` does to the wiki at `tree`, given the research
    log's `records`: each waiting question line of an answered question becomes its fact line,
    written from the lookup alone (`Lookup.fact`), and each of a question with no answer is
    marked `no answer` with its day. A line already marked is left as it is, and a question
    on no page is recorded nowhere.

    Where an answer is recorded, every other fact line on that page whose lookup asked the
    same question is dropped (git and the log keep it), as is any second waiting line of the
    question there; a question with no answer leaves its page's older fact line as it was.
    Nothing else on a page changes, its `updated` date included: that says when the librarian
    last brought the page in line with its episodes.
    """
    facts = {o.question: fact for o in outcomes if isinstance(o, Lookup) and (fact := o.fact)}
    nothing = {o.question: o.day for o in outcomes if isinstance(o, NoAnswer)}
    asked_by = {r.id: r.question for r in records}
    edits: dict[str, dict[int, tuple[str, Fact | None, str]]] = {}
    """By page and line: the question of each waiting line recorded, its fact line when it
    was answered, and its new line."""
    for asked in asked_questions(tree):
        question = asked.question
        if question.no_answer is not None:
            continue
        if (fact := facts.get(question.question)) is not None:
            new = (question.question, fact, fact.line)
        elif (day := nothing.get(question.question)) is not None:
            new = (question.question, None, replace(question, no_answer=day).line)
        else:
            continue
        edits.setdefault(asked.path, {})[asked.line] = new
    written = marked = dropped = 0
    edited: dict[str, str] = {}
    for path, replaced in edits.items():
        answered = {question for question, fact, _ in replaced.values() if fact is not None}
        seen: set[str] = set()
        kept: list[str] = []
        lines = (tree / path).read_text(encoding="utf-8").splitlines(keepends=True)
        for number, line in enumerate(lines, start=1):
            text = line.rstrip("\r\n")
            if number not in replaced:
                fact = parse_fact(text)
                if fact is not None and asked_by.get(fact.lookup) in answered:
                    dropped += 1
                else:
                    kept.append(line)
                continue
            question, fact, new = replaced[number]
            if fact is not None and question in seen:
                dropped += 1
                continue
            seen.add(question)
            written, marked = (written + 1, marked) if fact else (written, marked + 1)
            kept.append(new + line[len(text) :])
        edited[path] = "".join(kept)
    return Recording(edited, facts=written, no_answers=marked, dropped=dropped)
