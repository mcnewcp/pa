"""`pa-eval check-cut-wiki`: hold a cut's wiki, or a dreamed copy of it, to the cut's research
log, on the devbox where the log is (`pa_evals.eval_wiki.cut_wiki`, `dreamed_cut_wiki`).

A run over a cut is made in the assistant's VM, which is given the cut without its research
log (no VM is given the log), so it can't hold the wiki's external facts to it there.
run-evals.sh runs this first, and pushes nothing when it fails. It fails too over a cut whose
manifest names a research log the cut doesn't hold: here the log is required, since this is
the only place the wiki is held to it. The cut and the copy are real data: both are refused
inside the repository, and what the command prints is a count.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from pa_evals.eval_wiki import cut_wiki, dreamed_cut_wiki, lines_citing_the_web
from pa_evals.real_data import require_private
from pa_home.cut import load_cut


def add_check_cut_wiki_command(commands: Any) -> None:
    command = commands.add_parser(
        "check-cut-wiki",
        help="Hold a cut's wiki, or a dreamed copy of it, to the cut's research log, before a "
        "run over the cut in the VM, which is given no log.",
    )
    command.add_argument(
        "--cut", type=Path, required=True, metavar="DIR", help="The cut (`pa cut`)."
    )
    command.add_argument(
        "--wiki",
        type=Path,
        metavar="DIR",
        help="A dreamed copy of the cut's wiki (pa librarian dream DIR --cut …), held in place "
        "of the cut's own, as `pa-eval run --cut … --wiki DIR` asks with it.",
    )
    command.set_defaults(handler=_check_cut_wiki)


def _check_cut_wiki(args: argparse.Namespace) -> int:
    # Every path is checked before any is read.
    cut_dir = require_private(args.cut, "--cut")
    copy = None if args.wiki is None else require_private(args.wiki, "--wiki")
    cut = load_cut(cut_dir)
    if copy is not None:
        wiki, which = dreamed_cut_wiki(cut, copy), f"the dreamed copy in {copy}"
    elif cut.manifest.wiki is None:
        print(f"the cut {cut.name} holds no wiki: nothing to hold")
        return 0
    else:
        wiki, which = cut_wiki(cut), f"the cut {cut.name}'s wiki"
    citing = len(lines_citing_the_web(wiki.tree))
    lines = "1 line" if citing == 1 else f"{citing} lines"
    print(f"held to the cut's research log: {which}, {lines} citing a lookup")
    return 0
