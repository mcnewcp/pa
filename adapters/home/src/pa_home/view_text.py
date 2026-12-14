"""What a publish changes in a file's text (#196).

The wiki view sits in the vault the owner's plugins run in, beside notes of their own
(ADR-0011), and the wiki is derived from untrusted content. So every file of the view goes
through `published_text`, which makes two changes:

- **Links carry the folder's path.** A wiki link names a slug, and a day log is named for its
  day, so either could open a note of the owner's. Each is written with its file's path in the
  view's folder, showing what it showed. Any other link that could open a note is shown as text.
- **Text is inert.** A fenced block loses its language, and HTML, embeds, images, template
  commands and inline queries are escaped, so no plugin runs anything and a device fetches
  nothing.

It keeps no track of where code starts and ends, so nothing rests on reading Markdown as
Obsidian does: a construct is escaped wherever it stands. The price is that an escape shows
inside code, which shows a backslash as it is.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterable
from pathlib import PurePosixPath

from pa_core.librarian.wiki import DAYS, FOLDERS, SLUG, day_of

_SHOWN = r"[^\[\]|\n\\<`]"
"""A character of the text a link shows. One that could start something else makes it no link
of the wiki's."""
_PIPE = r"\\?\|"
"""What comes before a link's shown text. In a table it is escaped, or it would end the cell."""
_WITHIN = r"#[^\[\]|#\n\\<`]*"
"""A heading or block that a link names in its file."""
_OUTSIDE = r"(?!\s*(?i:https?://|mailto:))"
"""What a link's target doesn't start with when it could be a note or an app's own address."""
_BLANK = r"(?:[^\S\n]|\ufeff)"
"""A character that may count as a space, short of a new line: what code is trimmed of, and
what may indent a line."""
_QUERY = rf"{_BLANK}*(?:\n(?:{_BLANK}|>)*)?\$?="
"""What makes an inline query of the code it starts: a query plugin's prefix, on the same line
as the code's backticks or the next."""
_QUERY_FOLLOWS = re.compile(_QUERY)

_TOKEN = re.compile(
    # A backslash and what it escapes. Brackets after that are escaped with it, so no link or
    # image starts there, whether or not what reads the file knows the escape. Backticks after
    # that are taken with it, so each run of them is read once, however long.
    r"(?P<escaped>\\(?:!?\[+|`+|[\s\S]))"
    # An embed or an image.
    r"|(?P<embed>!\[+)"
    # A link of the wiki's: to a slug or a day, which may say its folder, a heading or block
    # there, and the text to show in its place.
    rf"|\[\[(?:(?P<folder>{'|'.join(FOLDERS)})/)?(?P<name>{SLUG.pattern})"
    rf"(?P<within>(?:{_WITHIN})*)(?:{_PIPE}(?P<shown>{_SHOWN}+))?\]\]"
    # A link to a heading or block of the file itself.
    rf"|(?P<same_file>\[\[(?:{_WITHIN})+(?:{_PIPE}{_SHOWN}+)?\]\])"
    # Any other brackets that would start a link, each of them: no two are left together.
    r"|(?P<brackets>\[{2,})"
    # A footnote's text, which is no link's target.
    r"|(?P<footnote>\[\^[\w-]+\]:)"
    # The target of a link written Markdown's way, unless it is on the web or an address:
    # after the link's text, after a link of the wiki's, whose own brackets Markdown would
    # take for that text, and on a line of its own (`[label]: target`), which would make a
    # link of any `[label]`, a citation included.
    rf"|(?P<target>\](?=\({_OUTSIDE}|:))"
    rf"|(?P<target_after_link>(?<=\]\])\({_OUTSIDE})"
    # What starts a tag, a comment or a template command.
    r"|(?P<html><(?=[A-Za-z/!?%]))"
    # A run of backticks that an inline query's prefix follows.
    rf"|(?P<query>(?<!`)`++(?={_QUERY}))"
)
"""Each thing in a file's text that a publish changes or that settles what follows it. Text is
read once, left to right, and the first of these that fits at a place is taken."""

_FENCE = re.compile(
    # What may stand before a block that starts on a line: indentation, and the markers of a
    # quote, a list item, a task and a footnote.
    rf"^(?P<fence>(?:{_BLANK}|>|[-+*]{_BLANK}|\d{{1,9}}[.)]{_BLANK}|\[.\]{_BLANK}|\[\^[^\]\n]*\]:)*+"
    r"(?:`{3,}+(?=[^`\n]*$)|~{3,}))[^\n]*$",
    re.MULTILINE,
)
"""A line that opens or closes a fenced block, with whatever follows its fence: the block's
language. Backticks that others follow on the line are inline code, as Markdown has it."""
_TABLE_RULE = re.compile(r"[ \t>]*+\|?(?:[ \t]*+:?-++:?[ \t]*+\|?+)++")
"""The line under a table's first: dashes, split into cells."""


def published_text(text: str, *, folder: str, files: Iterable[PurePosixPath]) -> str:
    """`text` as a file of the view holds it: its links carrying the folder's path, and its
    text inert.

    `folder` is the view's folder as a path in the vault, and `files` are the files the view
    holds, each by its path in the folder: a link goes to the one named for its slug or day.
    A link to a slug or day that has none goes where no file is, in the folder still. The same
    text, folder and files give the same text.
    """
    by_name = {file.stem: file.with_suffix("") for file in sorted(files, reverse=True)}
    # Obsidian starts a line at a carriage return too.
    text = re.sub(r"\r\n?", "\n", text)
    text = _FENCE.sub(lambda match: match["fence"], text)
    lines, table = [0, *(found.end() for found in re.finditer("\n", text))], _table_lines(text)

    def published(match: re.Match[str]) -> str:
        kind, found = match.lastgroup, match[0]
        if kind == "escaped":
            # The backticks after an escaped one could start code of their own.
            query = found[2:3] == "`" and _QUERY_FOLLOWS.match(text, match.end())
            return found[:2] + found[2:].replace("[", "\\[").replace("`", "\\`" if query else "`")
        if kind in ("same_file", "footnote"):
            return found
        if kind in ("embed", "brackets"):
            return found.replace("[", "\\[")
        if kind in ("target", "target_after_link", "html"):
            return f"\\{found}"
        if kind == "query":
            return found.replace("`", "\\`")
        name, within = match["name"], match["within"]
        if match["folder"]:
            path = PurePosixPath(match["folder"], name)
        elif name in by_name:
            path = by_name[name]
        else:
            path = PurePosixPath(DAYS, name) if day_of(f"{name}.md") else PurePosixPath(name)
        # What Obsidian showed for the link as it was written.
        written = f"{match['folder']}/{name}" if match["folder"] else name
        shown = match["shown"] or written + within.replace("#", " > ")
        pipe = "\\|" if bisect_right(lines, match.start()) - 1 in table else "|"
        return f"[[{folder}/{path}{within}{pipe}{shown}]]"

    # Templater reads a file's characters, whatever Markdown makes of them.
    return _TOKEN.sub(published, text).replace("<%", "<\\%")


def _table_lines(text: str) -> set[int]:
    """Which lines of `text` are a table's, counted from 0: from the line above a line of
    dashes split into cells, to the next blank line."""
    lines, found, inside = text.split("\n"), set[int](), False
    for number, line in enumerate(lines):
        below = lines[number + 1] if number + 1 < len(lines) else ""
        if not line.strip():
            inside = False
        elif "|" in line and "|" in below and _TABLE_RULE.fullmatch(below):
            inside = True
        if inside:
            found.add(number)
    return found
