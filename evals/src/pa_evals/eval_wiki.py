"""Eval wikis: the wiki a files-plus-wiki run gives the assistant, built by a replay on the host.

An eval wiki is a directory holding a replay's final tree and its run log, as
`pa librarian replay TARGET` leaves them in TARGET (`pa_core.librarian.replay.ReplayTarget`):

    wiki/            the wiki's tree: index.md, days/, people/, orgs/, topics/
    run-log.jsonl    one entry per librarian run (`pa_core.librarian.replay.RunLogEntry`)

The replay's git directory (`wiki.git/` beside them) is not part of it, and is never committed.
Eval wikis are built once per librarian version and kept in the evals tree by corpus and
librarian version (`frozen.eval_wiki`): `evals/wikis/<corpus>/<librarian version>/`. One is
committed when a reported result uses it, so a failure can be diagnosed from the repository.

The run log names the librarian version that built the wiki; the results record it. Lookups
never run in a replay, so a replayed wiki that cites one, `[web:…]`, saw the web somehow and is
refused (`NO_LOOKUP_IN_A_REPLAY`).

A dreamed eval wiki is a copy of one that dreaming has run over
(`pa librarian dream TARGET --corpus DIR`), so that dreaming's effect can be measured against
the same wiki without it. Its run log holds the replay's runs, then the copy's dreaming runs,
which name the librarian version that dreamed it; the results record both. Any other mix is
refused (`pa_core.librarian.replay.run_history`). Its tree may also hold what dreaming leaves
at a wiki's root: `proposals.md`, what it asked the owner, and `retired.md`, the slugs of the
pages it retired. With them it may hold `proposals-answered.md`, the proposals the owner has
answered, which the host files there. The assistant is given all three with the rest of the
tree. An eval wiki written before the answered page keeps its answered proposals in
`proposals.md`: it is kept and asked with as it is, and a copy of it starts with them filed
(`pa_core.librarian.dream_copy`).

A run over a cut (`pa_home.cut`) is given the cut's own wiki instead: the live wiki at its last
commit when the cut was taken (`cut_wiki`). Its librarian version is the one that commit names.
Or it is given a dreamed copy of the cut's wiki (`dreamed_cut_wiki`,
`pa librarian dream TARGET --cut DIR`), whose run log holds the copy's dreaming runs alone. The
copy is the owner's data, as the cut is, and is kept under the data root. Either may hold
external facts, written from the live research log, and is held to the log the cut carries
(`_held_to_the_cuts_log`).

A run over a released reproduction (`pa_evals.reproduction`) is given the reproduction's
starting wiki (`reproduction_wiki`). The diagnostician wrote it, so it has no run log, and the
results name no librarian version for it (`NO_VERSION`). Or it is given a dreamed copy of that
wiki (`dreamed_reproduction_wiki`, `pa-eval reproduction dream DIR COPY`), which carries the
reproduction's record, and whose run log holds the copy's dreaming runs alone, as of the
reproduction's eval set's as-of time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pa_core.errors import PaError
from pa_core.librarian.lint import external_fact_findings
from pa_core.librarian.replay import ReplayTarget, RunHistory, RunLogError, run_history
from pa_core.librarian.session import utc
from pa_core.librarian.wiki import WEB_CITATION
from pa_evals.reproduction import ReleasedReproduction, copied_wiki
from pa_home.cut import Cut


class EvalWikiError(PaError):
    """A directory that isn't a finished eval wiki."""


@dataclass(frozen=True)
class EvalWiki:
    tree: Path
    """The wiki's tree, laid beside the throwaway L0 for the run."""
    librarian_version: str
    """The librarian version that built it, from its run log."""
    dreaming_version: str | None = None
    """The librarian version that dreamed it, from its run log; None for a wiki no dreaming
    run has changed."""


NO_LOOKUP_IN_A_REPLAY = "lookups never run in a replay, so a replayed wiki holds no [web:…] line"
"""Why a replayed eval wiki that cites a lookup is refused: it saw the web somehow, so it is
wrong by construction, and never scored."""


def load_eval_wiki(directory: Path) -> EvalWiki:
    """The eval wiki in `directory`: its tree, and the librarian versions its run log names.

    Refused unless the run log holds a replay's runs, with a committed one, all of one
    librarian version, and the last one committed (a replay that stopped on a failed run
    isn't finished); then, for a dreamed eval wiki, dreaming runs of one version. Refused too
    when any file of its tree cites a lookup, `[web:…]` in any form (`NO_LOOKUP_IN_A_REPLAY`),
    saying how many lines do.
    """
    if not directory.is_dir():
        raise EvalWikiError(f"eval wiki not found: {directory}")
    layout = ReplayTarget(directory)
    tree, run_log = layout.tree, layout.run_log
    if not tree.is_dir():
        raise EvalWikiError(f"{directory} has no {tree.name}/: it isn't an eval wiki")
    if not run_log.is_file():
        raise EvalWikiError(f"{directory} has no {run_log.name}: it isn't an eval wiki")
    history = _history(run_log)
    if not history.replays:
        raise EvalWikiError(
            f"{run_log} has no replay run" if history.dreams else f"{run_log} has no committed run"
        )
    # A count, never which lines: a replay over the data root's own L0
    # (`pa librarian replay TARGET`) is real content, and can be given here as any other.
    citing = len(lines_citing_the_web(tree))
    if citing:
        lines = "1 line of it cites" if citing == 1 else f"{citing} lines of it cite"
        raise EvalWikiError(f"{directory} is refused: {NO_LOOKUP_IN_A_REPLAY}, and {lines} one")
    return EvalWiki(tree, history.replays[-1].librarian_version, history.dreaming_version)


UNNAMED_VERSION = "unnamed (the cut's wiki commit names none)"
"""The librarian version of a cut's wiki whose last commit names none, such as a seed."""


def cut_wiki(cut: Cut, *, log_checked_elsewhere: bool = False) -> EvalWiki:
    """The wiki a cut holds, as a files-plus-wiki run over the cut is given it, held to the
    cut's research log (`_held_to_the_cuts_log`, which says what `log_checked_elsewhere` is)."""
    if cut.wiki is None or cut.manifest.wiki is None:
        raise EvalWikiError(f"the cut {cut.name} holds no wiki: the data root had none")
    _held_to_the_cuts_log(cut, cut.wiki, log_checked_elsewhere=log_checked_elsewhere)
    return EvalWiki(cut.wiki, cut.manifest.wiki.librarian_version or UNNAMED_VERSION)


def dreamed_cut_wiki(cut: Cut, directory: Path, *, log_checked_elsewhere: bool = False) -> EvalWiki:
    """The dreamed copy of `cut`'s wiki in `directory`, which a files-plus-wiki run over the
    cut is given in place of the cut's own: its tree, the librarian version the cut names, and
    the one that dreamed the copy, from its run log.

    Refused unless it is laid out as `pa librarian dream DIR --cut CUT` leaves it, a `wiki/`
    and a run log, and the run log holds only dreaming runs, a committed one among them, all
    by one version, of this cut's wiki: as of the cut's as-of time, and of a wiki built by the
    librarian version the cut names. Then held to the cut's research log as the cut's own wiki
    is (`_held_to_the_cuts_log`).
    """
    if cut.wiki is None or cut.manifest.wiki is None:
        raise EvalWikiError(f"the cut {cut.name} holds no wiki: the data root had none")
    built_by = cut.manifest.wiki.librarian_version
    tree, dreaming_version = _dreamed_alone(
        directory,
        as_of=cut.as_of,
        built_by=built_by,
        whose_time="the cut's",
        named=f"not {built_by}, which the cut names",
        not_a_copy="it isn't a dreamed copy of the cut's wiki "
        f"(pa librarian dream DIR --cut {cut.path})",
    )
    _held_to_the_cuts_log(cut, tree, log_checked_elsewhere=log_checked_elsewhere)
    return EvalWiki(tree, built_by or UNNAMED_VERSION, dreaming_version)


HELD_TO_THE_CUTS_LOG = "a cut's wiki is held to the research log the cut carries"
"""Why a cut's wiki, or a dreamed copy of it, that cites a lookup its log doesn't give is
refused: lookups run over the live wiki alone, and the host writes each fact line from the
log."""


def _held_to_the_cuts_log(cut: Cut, tree: Path, *, log_checked_elsewhere: bool) -> None:
    """Refuses the wiki at `tree`, the cut's own or a dreamed copy of it, unless each of its
    `[web:…]` stands at the end of a fact line the cut's research log gives exactly, by lint's
    rules for external facts alone (`HELD_TO_THE_CUTS_LOG`). Its other rules held when the
    wiki was written, by whichever version's lint that was.

    Refused too when the cut's manifest names a research log the cut doesn't hold, since its
    fact lines can't be held to it then: so `pa-eval check-cut-wiki` fails on the devbox over
    a cut whose log is gone. `log_checked_elsewhere` says a missing log was held to already,
    on the devbox, and leaves the wiki as it is: only the scoring run in the VM (`pa-eval run`)
    passes it, since its copy of the cut is pushed without the log, after run-evals.sh had
    `check-cut-wiki` hold the wiki to it on the devbox. A log the cut does hold is held to all
    the same.

    A refusal says how many lines, and never which: a cut's wiki is real content.
    """
    if cut.research_log is not None and not cut.research_log.is_dir():
        if log_checked_elsewhere:
            return
        citing = len(lines_citing_the_web(tree))
        lines = "1 line" if citing == 1 else f"{citing} lines"
        raise EvalWikiError(
            f"the cut {cut.name}'s wiki is refused: {HELD_TO_THE_CUTS_LOG}, and the cut names a "
            f"research log it doesn't hold here, so {lines} of it citing a lookup can't be held "
            "to it"
        )
    facts = cut.facts()
    wrong = len({(finding.path, finding.line) for finding in external_fact_findings(tree, facts)})
    if wrong:
        lines = (
            "1 line of it citing a lookup isn't"
            if wrong == 1
            else f"{wrong} lines of it citing a lookup aren't"
        )
        raise EvalWikiError(
            f"the cut {cut.name}'s wiki is refused: {HELD_TO_THE_CUTS_LOG}, and {lines} a fact "
            "line that log gives as it stands"
        )


NO_VERSION = "none (the diagnostician wrote a reproduction's starting wiki)"
"""What stands for the librarian version of a reproduction's starting wiki: no librarian built
it, so results asked over it name none."""


def reproduction_wiki(reproduction: ReleasedReproduction) -> EvalWiki:
    """The starting wiki a released reproduction holds, as a files-plus-wiki run over the
    reproduction is given it. It has no run log, and needs none. Raises StartingWikiError for
    a reproduction with none."""
    return EvalWiki(reproduction.starting_wiki(), NO_VERSION)


def dreamed_reproduction_wiki(reproduction: ReleasedReproduction, directory: Path) -> EvalWiki:
    """The dreamed copy of `reproduction`'s starting wiki in `directory`, which a
    files-plus-wiki run over the reproduction is given in place of the starting wiki: its
    tree, and the librarian version that dreamed the copy, from its run log. No librarian
    built the wiki, so no version is named for that.

    Refused (StartingWikiError) unless `pa-eval reproduction dream DIR COPY` made it as a
    copy of this reproduction's wiki (`pa_evals.reproduction.copied_wiki`), and unless its
    run log holds only dreaming runs, a committed one among them, all by one version, as of
    the reproduction's eval set's as-of time and of a wiki no librarian built.
    """
    copied_wiki(reproduction, directory)
    tree, dreaming_version = _dreamed_alone(
        directory,
        as_of=reproduction.eval_set.as_of,
        built_by=None,
        whose_time="the eval set's",
        named="and no librarian built a reproduction's starting wiki",
        not_a_copy="it isn't a dreamed copy of the reproduction's starting wiki "
        "(pa-eval reproduction dream DIR COPY)",
    )
    return EvalWiki(tree, NO_VERSION, dreaming_version)


def _dreamed_alone(
    directory: Path,
    *,
    as_of: datetime,
    built_by: str | None,
    whose_time: str,
    named: str,
    not_a_copy: str,
) -> tuple[Path, str]:
    """The tree of the copy in `directory`, which was dreamed and never replayed, and the
    librarian version that dreamed it.

    Refused, as `not_a_copy`, unless it is laid out as a dreaming run leaves a copy, a `wiki/`
    and a run log, and the run log holds only dreaming runs, a committed one among them, of
    the one wiki: as of `as_of`, which is `whose_time` as-of time, and built by `built_by`,
    which `named` says of a run that wasn't.
    """
    layout = ReplayTarget(directory)
    tree, run_log = layout.tree, layout.run_log
    if not tree.is_dir():
        raise EvalWikiError(f"{directory} has no {tree.name}/: {not_a_copy}")
    if not run_log.is_file():
        raise EvalWikiError(f"{directory} has no {run_log.name}: {not_a_copy}")
    history = _history(run_log)
    if history.replays:
        raise EvalWikiError(f"{run_log} has a replay's runs: {not_a_copy}")
    dreaming_version = history.dreaming_version
    if dreaming_version is None:
        raise EvalWikiError(f"{run_log} has no committed dreaming run: {not_a_copy}")
    other = history.dreamed_otherwise(as_of=as_of, librarian_version=built_by)
    if other is not None and other.as_of != as_of:
        raise EvalWikiError(
            f"{run_log} has a dreaming run as of {utc(other.as_of)}, not {whose_time} as-of "
            f"time ({utc(as_of)}): {not_a_copy}"
        )
    if other is not None:
        built = (
            "no librarian built"
            if other.librarian_version is None
            else f"built by librarian version {other.librarian_version}"
        )
        raise EvalWikiError(
            f"{run_log} has a dreaming run of a wiki {built}, {named}: {not_a_copy}"
        )
    return tree, dreaming_version


def lines_citing_the_web(tree: Path) -> list[str]:
    """Each line of the wiki at `tree` that cites a lookup, well-formed or not, in any file, as
    `<path>:<line>`, by path."""
    found: list[str] = []
    for path in sorted(p for p in tree.rglob("*") if p.is_file()):
        text = path.read_text(encoding="utf-8", errors="replace")
        relative = path.relative_to(tree).as_posix()
        found += [
            f"{relative}:{number}"
            for number, line in enumerate(text.splitlines(), start=1)
            if WEB_CITATION.search(line)
        ]
    return found


def _history(run_log: Path) -> RunHistory:
    try:
        return run_history(run_log)
    except RunLogError as error:
        raise EvalWikiError(str(error)) from error
