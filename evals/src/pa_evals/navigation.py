"""The assistant's navigation: how much of the wiki's index reached a session.

The assistant is told to read `index.md` whole. A session that reads only its head, or
searches it, never sees the pages listed on its other lines, and falls back to searching L0
for the question's own words (#173).
"""

from __future__ import annotations

from collections.abc import Iterable

from pa_core.librarian.index import page_lines
from pa_evals.agent import ToolCall
from pa_evals.results import IndexRead

SHOWN = 200
"""How many characters of a longer page line an output must show for the line to have reached
the session: Read cuts a very long line off."""


def index_read(index: str, tool_calls: Iterable[ToolCall]) -> IndexRead | None:
    """How many of the page lines in `index` (the text of a wiki's `index.md`) reached the
    session that made `tool_calls`, or None for an index that lists no page.

    A line reached the session when some tool's output shows it (its first `SHOWN` characters,
    for a longer line), however the tool came by it: a Read of the index, a `cat` or a `head`
    of it, a search that matched it. So an index read in two parts counts as read whole, a
    line that a `head` cut short doesn't count, and a session whose search of the wiki matched
    one line of the index read it in part. Every tool result in the session's stream counts,
    as for `pa_evals.citations.opened`.
    """
    lines = page_lines(index)
    if not lines:
        return None
    outputs = [call.output for call in tool_calls if call.output]
    seen = sum(any(line[:SHOWN] in output for output in outputs) for line in lines)
    return IndexRead(lines=len(lines), seen=seen)
