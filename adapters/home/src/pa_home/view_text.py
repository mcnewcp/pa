"""What a publish changes in a file's text (#196).

The wiki view sits in the vault the owner's plugins run in, beside notes of their own
(ADR-0011), and the wiki is derived from untrusted content. `published_text` is the one function
every file of the view goes through.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import PurePosixPath

from pa_core.librarian.wiki import DAYS, FOLDERS, SLUG, day_of

_PART = r"[^\[\]|#\n]"
"""A character of the text a link shows, or of the heading or block it names."""
_LINK = re.compile(
    rf"\[\[(?:(?P<folder>{'|'.join(FOLDERS)})/)?(?P<name>{SLUG.pattern})"
    rf"(?P<within>(?:#{_PART}*)*)(?:\|(?P<shown>{_PART}+))?\]\]"
)
"""A link of the wiki's: to a slug or a day, which may say its folder, a heading or block there,
and the text to show in its place."""


def published_text(text: str, *, folder: str, files: Iterable[PurePosixPath]) -> str:
    """`text` as a file of the view holds it, where `folder` is the view's folder as a path in
    the vault and `files` are the files the view holds, each by its path in the folder."""
    by_name = {file.stem: file.with_suffix("") for file in sorted(files, reverse=True)}

    def link(match: re.Match[str]) -> str:
        name, within = match["name"], match["within"]
        if match["folder"]:
            path = PurePosixPath(match["folder"], name)
        elif name in by_name:
            path = by_name[name]
        else:
            path = PurePosixPath(DAYS, name) if day_of(f"{name}.md") else PurePosixPath(name)
        # What Obsidian showed for the link as it was written.
        shown = match["shown"] or match[0][2:-2].replace("#", " > ")
        return f"[[{folder}/{path}{within}|{shown}]]"

    return _LINK.sub(link, text)
