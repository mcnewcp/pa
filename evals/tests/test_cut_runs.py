"""Eval runs over a cut: a real-data eval set asked against a frozen cut of the store, with no
ingest. Built here on a synthetic cut of the fixture corpus, with fake agents."""

from __future__ import annotations

import json
import shutil
import stat
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from pa_core.action_items import CheckOff, LoopReference, Mark
from pa_core.catalog import open_catalog
from pa_core.envelope import Source
from pa_core.ingest import ingest
from pa_core.librarian.replay import DreamingLogEntry, append_to_run_log
from pa_core.librarian.research_log import Lookup, Outcome
from pa_core.librarian.research_log import Source as Retrieved
from pa_core.normalizers.check_off import encode_check_off, read_check_off
from pa_core.status import SourceStatus, Status, write_status
from pa_evals.agent import AgentAnswer, AgentRequest, ScriptedAgent
from pa_evals.cli import main
from pa_evals.configurations import FILES_PLUS_WIKI
from pa_evals.eval_set import EvalSet, EvalSetError, load_eval_set
from pa_evals.eval_wiki import HELD_TO_THE_CUTS_LOG, EvalWikiError, cut_wiki, dreamed_cut_wiki
from pa_evals.harness import run_eval
from pa_evals.judge import ScriptedJudge, Verdict
from pa_evals.results import QuestionResult, RunResults
from pa_evals.run_cli import DEFAULT_RUNS_DIR, WORKSPACE
from pa_home.config import DataRoot
from pa_home.cut import Cut, load_cut, take_cut
from pa_home.filesystem_l0 import FilesystemL0
from pa_home.git_wiki import GitWikiRepository
from pa_home.research_log import FilesystemResearchLog

FIXTURES = Path(__file__).parent / "fixtures"
CORPUS = FIXTURES / "corpus"
EVAL_SET = FIXTURES / "eval_set.json"
EVAL_WIKI = FIXTURES / "eval-wiki"
LIBRARIAN_VERSION = "fedcba987654"

DEADLINE_EMAIL = "gmail_94f6b4cbc55a3b85"


@pytest.fixture
def eval_set() -> EvalSet:
    return load_eval_set(EVAL_SET)


def make_cut(
    data_root: DataRoot,
    eval_set: EvalSet,
    *,
    wiki: bool = True,
    status: bool = True,
    more: dict[str, bytes] | None = None,
    pages: dict[str, str] | None = None,
) -> Cut:
    """A cut of a data root holding the fixture corpus, captured the day before the set's
    as-of time, its wiki (the eval wiki's tree with `pages` written over it, committed by a
    run), and a status file. The data root also holds `more`, payloads by their path in the
    inbox."""
    shutil.copytree(CORPUS, data_root.inbox)
    for name, payload in (more or {}).items():
        (data_root.inbox / name).parent.mkdir(exist_ok=True)
        (data_root.inbox / name).write_bytes(payload)
    store = FilesystemL0(data_root.l0)
    captured = eval_set.as_of - timedelta(days=1)
    with open_catalog(data_root.catalog, store) as catalog:
        ingest(
            data_root.inbox,
            store,
            catalog,
            eval_set.owner.to_owner(),
            time_zone=eval_set.zone,
            now=lambda: captured,
        )
    if wiki:
        repository = GitWikiRepository.open(data_root.wiki, data_root.wiki_git)
        shutil.copytree(EVAL_WIKI / "wiki", data_root.wiki, dirs_exist_ok=True)
        for name, text in (pages or {}).items():
            (data_root.wiki / name).write_text(text)
        repository.commit(f"Observe a batch\n\nLibrarian-Version: {LIBRARIAN_VERSION}\n")
    if status:
        sources = {Source.GMAIL: SourceStatus(watermark=captured, cadence=timedelta(hours=1))}
        write_status(data_root.status, Status(sources=sources), at=captured)
    return take_cut(data_root, now=eval_set.as_of)


@pytest.fixture
def cut(tmp_path: Path, eval_set: EvalSet) -> Cut:
    return make_cut(DataRoot(tmp_path / "pa-data"), eval_set)


def files_under(path: Path) -> dict[str, bytes]:
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in path.rglob("*") if p.is_file()}


def test_a_run_over_a_cut_answers_from_the_cuts_l0_without_ingesting(eval_set, cut):
    seen: list[tuple[dict[str, bytes], list[str]]] = []

    class LookingAgent:
        def answer(self, request: AgentRequest) -> AgentAnswer:
            root = request.data_root.path
            seen.append((files_under(request.data_root.l0), sorted(p.name for p in root.iterdir())))
            return AgentAnswer(f"Oct 9 [ep:{DEADLINE_EMAIL}].")

    results = run_eval(
        cut, eval_set.only("hotel-block-deadline"), LookingAgent(), ScriptedJudge({})
    )

    [(l0, laid)] = seen
    assert l0 == files_under(cut.l0)
    # Nothing was ingested: no inbox, and no catalog.
    assert laid == ["l0", "status"]
    assert results.ingest is None
    assert results.cut is not None
    assert (results.cut.name, results.cut.as_of) == (cut.name, cut.as_of)
    assert results.cut.episodes == len(cut.episode_ids())
    [question] = results.questions
    assert question.unknown_citations == []
    assert question.evidence_recall == 1.0


def test_a_cut_carries_the_check_offs_captured_by_its_as_of_time(tmp_path, eval_set):
    loop = LoopReference(
        "topics/daves-wedding.md", "me", "david-kim", (DEADLINE_EMAIL,), "5d0c1f6f3a2b4c7e"
    )

    def check_off(note: str, captured_at: datetime) -> bytes:
        return encode_check_off(
            CheckOff(loop, Mark(ticked=True, note=note)), captured_at=captured_at
        )

    cut = make_cut(
        DataRoot(tmp_path / "pa-data"),
        eval_set,
        more={
            "action_items/before.checkoff": check_off(
                "booked two rooms", eval_set.as_of - timedelta(hours=3)
            ),
            # The collector read this one after the cut was taken, by its capture header.
            "action_items/after.checkoff": check_off(
                "booked three rooms", eval_set.as_of + timedelta(hours=3)
            ),
        },
    )
    seen: list[dict[str, bytes]] = []

    class LookingAgent:
        def answer(self, request: AgentRequest) -> AgentAnswer:
            seen.append(files_under(request.data_root.l0))
            [check_off] = request.data_root.l0.glob("episodes/action_items/*/*.json")
            return AgentAnswer(f"You booked two rooms [ep:{check_off.stem}].")

    judge = ScriptedJudge({})
    results = run_eval(cut, eval_set.only("hotel-block-deadline"), LookingAgent(), judge)

    [check_off_id] = {i for i in cut.episode_ids() if i.startswith("action_items_")}
    assert cut.manifest.episodes == 5
    [l0] = seen
    assert l0 == files_under(cut.l0)
    [raw] = [data for path, data in l0.items() if path.endswith(".checkoff")]
    assert read_check_off(raw) == CheckOff(loop, Mark(ticked=True, note="booked two rooms"))
    [question] = results.questions
    assert (question.cited, question.unknown_citations) == ([check_off_id], [])
    [request] = judge.requests
    assert [episode.kind for episode in request.cited_episodes] == ["check_off"]


def test_a_run_over_a_cut_lays_its_l0_and_status_with_nothing_writable(eval_set, cut):
    laid: dict[str, int] = {}
    status: list[bytes] = []

    class LookingAgent:
        def answer(self, request: AgentRequest) -> AgentAnswer:
            root = request.data_root
            for path in [root.l0, *root.l0.rglob("*"), root.status.parent, root.status]:
                laid[path.relative_to(root.path).as_posix()] = path.stat().st_mode
            # The agent is given the cut's status as it was, not one laid at the as-of time.
            assert request.status == root.status
            status.append(root.status.read_bytes())
            return AgentAnswer("Oct 9.")

    run_eval(cut, eval_set.only("hotel-block-deadline"), LookingAgent(), ScriptedJudge({}))

    assert cut.status is not None
    assert status == [cut.status.read_bytes()]
    writable = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
    assert {path for path, mode in laid.items() if mode & writable} == set()


def test_a_cut_without_a_status_file_gives_the_agent_none(tmp_path, eval_set):
    cut = make_cut(DataRoot(tmp_path / "pa-data"), eval_set, status=False)
    agent = ScriptedAgent({"hotel-block-deadline": "Oct 9."})

    run_eval(cut, eval_set.only("hotel-block-deadline"), agent, ScriptedJudge({}))

    assert [request.status for request in agent.requests] == [None]


def test_a_run_over_a_cut_leaves_the_cut_as_it_was(eval_set, cut):
    before = files_under(cut.path)

    run_eval(cut, eval_set, ScriptedAgent({}), ScriptedJudge({}))

    assert files_under(cut.path) == before


def test_files_plus_wiki_over_a_cut_gives_the_agent_the_cuts_wiki(eval_set, cut):
    wikis: list[dict[str, bytes]] = []

    class LookingAgent:
        def answer(self, request: AgentRequest) -> AgentAnswer:
            assert request.wiki is not None
            wikis.append(files_under(request.wiki))
            return AgentAnswer("Oct 9.")

    results = run_eval(
        cut,
        eval_set.only("hotel-block-deadline"),
        LookingAgent(),
        ScriptedJudge({}),
        configuration=FILES_PLUS_WIKI,
        wiki=cut_wiki(cut),
    )

    assert cut.wiki is not None
    assert wikis == [files_under(cut.wiki)]
    assert results.wiki is not None
    assert results.wiki.librarian_version == LIBRARIAN_VERSION


# A cut's wiki with external facts (#224): held to the research log the cut carries

PAGE = "topics/daves-wedding.md"


def lookup(eval_set: EvalSet, number: int, answer: str) -> Lookup:
    """The `number`th lookup, sent and answered the day before the cut was taken."""
    sent_at = eval_set.as_of - timedelta(days=1)
    return Lookup(
        id=f"W{number}",
        question="How long does the Lakeview Inn hold a wedding block?",
        sent_at=sent_at,
        outcome=Outcome.ANSWERED,
        answer=answer,
        retrieved=sent_at.date(),
        sources=(Retrieved(title="Groups", url="https://lakeview.example.com/groups"),),
    )


BLOCK_HELD = "The Lakeview Inn holds a wedding block until 14 days before the date"


def make_cut_with_facts(
    data_root: DataRoot, eval_set: EvalSet, *lines: str, logged: Sequence[Lookup] | None = None
) -> Cut:
    """A cut whose wiki's page ends in an External facts section of `lines`, and whose data root's
    research log holds `logged` (by default, the one lookup W1 answered as `BLOCK_HELD`)."""
    log = FilesystemResearchLog(data_root.research_log)
    for record in [lookup(eval_set, 1, BLOCK_HELD)] if logged is None else logged:
        log.write(record)
    page = (EVAL_WIKI / "wiki" / PAGE).read_text().rstrip()
    facts = "\n".join(lines)
    return make_cut(data_root, eval_set, pages={PAGE: f"{page}\n\n## External facts\n{facts}\n"})


def fact_line(eval_set: EvalSet, number: int = 1, answer: str = BLOCK_HELD) -> str:
    fact = lookup(eval_set, number, answer).fact
    assert fact is not None
    return fact.line


def test_a_cuts_wiki_with_an_external_fact_is_accepted_and_scored(tmp_path, eval_set):
    cut = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, fact_line(eval_set))
    wikis: list[str] = []

    class LookingAgent:
        def answer(self, request: AgentRequest) -> AgentAnswer:
            assert request.wiki is not None
            wikis.append((request.wiki / PAGE).read_text())
            return AgentAnswer(f"Oct 9 [ep:{DEADLINE_EMAIL}].")

    verdict = Verdict(correct=True, reasoning="Right date.", relevant_citations=[DEADLINE_EMAIL])

    results = run_eval(
        cut,
        eval_set.only("hotel-block-deadline"),
        LookingAgent(),
        ScriptedJudge({"hotel-block-deadline": verdict}),
        configuration=FILES_PLUS_WIKI,
        wiki=cut_wiki(cut),
    )

    [page] = wikis
    assert page.endswith(f"## External facts\n{fact_line(eval_set)}\n")
    [question] = results.questions
    assert question.status == "scored"
    assert question.correct is True
    assert (question.evidence_recall, question.citation_validity) == (1.0, 1.0)


NOT_THE_LOGS = {
    "a fact line whose text isn't the log's": lambda eval_set: fact_line(
        eval_set, answer=BLOCK_HELD.replace("14", "21")
    ),
    "a fact line citing a lookup the log doesn't hold": lambda eval_set: fact_line(eval_set, 2),
    "a [web:…] outside a fact line": lambda eval_set: (
        f"{fact_line(eval_set)}\n\n## Notes\n- The inn's rule, per [web:W1]"
    ),
}
"""External facts in a cut's wiki that the cut's log doesn't give as they stand."""


@pytest.mark.parametrize("line", NOT_THE_LOGS.values(), ids=list(NOT_THE_LOGS))
def test_a_cuts_wiki_whose_external_facts_arent_its_logs_is_refused(tmp_path, eval_set, line):
    cut = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, line(eval_set))

    with pytest.raises(EvalWikiError) as refused:
        cut_wiki(cut)

    assert str(refused.value) == (
        f"the cut {cut.name}'s wiki is refused: a cut's wiki is held to the research log the cut "
        "carries, and 1 line of it citing a lookup isn't a fact line that log gives as it stands"
    )


def test_a_refusal_counts_each_line_once_however_much_is_wrong_with_it(tmp_path, eval_set):
    redated = fact_line(eval_set, answer="The inn holds no blocks").replace("2026-", "2025-")
    cut = make_cut_with_facts(
        DataRoot(tmp_path / "pa-data"), eval_set, redated, fact_line(eval_set, 3)
    )

    with pytest.raises(EvalWikiError, match="and 2 lines of it citing a lookup aren't a fact"):
        cut_wiki(cut)


def test_a_cuts_wiki_with_a_fact_line_and_no_log_is_refused(tmp_path, eval_set):
    cut = make_cut_with_facts(
        DataRoot(tmp_path / "pa-data"), eval_set, fact_line(eval_set), logged=()
    )

    assert not cut.manifest.research_log
    with pytest.raises(EvalWikiError, match="1 line of it citing a lookup isn't"):
        cut_wiki(cut)


def test_a_dreamed_copy_of_a_cuts_wiki_is_held_to_the_cuts_log(tmp_path, eval_set):
    cut = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, fact_line(eval_set))
    copy = dreamed_copy(cut, tmp_path / "pa-data" / "replays" / "dreamed")

    assert dreamed_cut_wiki(cut, copy).tree == copy / "wiki"

    page = copy / "wiki" / PAGE
    page.write_text(page.read_text().replace(BLOCK_HELD, "The Lakeview Inn holds no blocks"))
    with pytest.raises(EvalWikiError, match="1 line of it citing a lookup isn't a fact line"):
        dreamed_cut_wiki(cut, copy)


def test_a_vms_copy_of_a_cut_whose_log_was_left_behind_takes_its_wiki_as_the_devbox_held_it(
    tmp_path, eval_set
):
    taken = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, fact_line(eval_set))
    # As push_cut pushes it: everything but the research log.
    pushed = tmp_path / "vm" / taken.name
    shutil.copytree(taken.path, pushed, ignore=shutil.ignore_patterns("research-log"))
    cut = load_cut(pushed)
    agent = ScriptedAgent({"hotel-block-deadline": f"Oct 9 [ep:{DEADLINE_EMAIL}]."})

    results = run_eval(
        cut,
        eval_set.only("hotel-block-deadline"),
        agent,
        ScriptedJudge({}),
        configuration=FILES_PLUS_WIKI,
        wiki=cut_wiki(cut, log_checked_elsewhere=True),
    )

    assert [question.evidence_recall for question in results.questions] == [1.0]


def test_a_cut_whose_log_is_missing_is_refused_unless_the_caller_says_it_was_held_there(
    tmp_path, eval_set
):
    cut = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, fact_line(eval_set))
    copy = dreamed_copy(cut, tmp_path / "pa-data" / "replays" / "dreamed")
    assert cut.research_log is not None
    shutil.rmtree(cut.research_log)

    for held in (lambda: cut_wiki(cut), lambda: dreamed_cut_wiki(cut, copy)):
        with pytest.raises(EvalWikiError, match="names a research log it doesn't hold here"):
            held()


def scored_over_a_cut_with_facts(cut: Cut, eval_set: EvalSet, answer: str) -> QuestionResult:
    """What the hotel-block question scores, answered with `answer`, by a judge that would take
    any citation for relevant: the made-up one, and the lookup's."""
    relevant = [DEADLINE_EMAIL, "gmail_0000000000000000", "W1", "web:W1"]
    verdict = Verdict(correct=True, reasoning="Right date.", relevant_citations=relevant)
    judge = ScriptedJudge({"hotel-block-deadline": verdict})
    [result] = run_eval(
        cut,
        eval_set.only("hotel-block-deadline"),
        ScriptedAgent({"hotel-block-deadline": answer}),
        judge,
        configuration=FILES_PLUS_WIKI,
        wiki=cut_wiki(cut),
    ).questions
    # The judge is shown the cited episodes in L0, and nothing for the lookup.
    [request] = judge.requests
    shown = [episode for episode in result.cited if episode not in result.unknown_citations]
    assert [episode.episode_id for episode in request.cited_episodes] == shown
    return result


@pytest.mark.parametrize(
    "cited",
    [f"[ep:{DEADLINE_EMAIL}]", f"[ep:{DEADLINE_EMAIL}] [ep:gmail_0000000000000000]"],
    ids=["a valid citation", "a valid and a made-up one"],
)
def test_a_web_citation_beside_episode_citations_leaves_citation_validity_as_it_was(
    tmp_path, eval_set, cited
):
    cut = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, fact_line(eval_set))

    without = scored_over_a_cut_with_facts(cut, eval_set, f"Oct 9 {cited}.")
    beside = scored_over_a_cut_with_facts(
        cut, eval_set, f"Oct 9 {cited}; a web lookup found the inn's rule [web:W1]."
    )

    scored = ("cited", "unknown_citations", "evidence_recall", "citation_validity")
    assert [getattr(beside, name) for name in scored] == [getattr(without, name) for name in scored]
    assert DEADLINE_EMAIL in beside.cited and "W1" not in beside.cited


def test_an_answer_citing_only_a_lookup_is_scored_as_one_citing_no_episode(tmp_path, eval_set):
    cut = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, fact_line(eval_set))

    result = scored_over_a_cut_with_facts(
        cut, eval_set, "A web lookup on Oct 5 found the inn holds blocks for 14 days [web:W1]."
    )

    assert (result.cited, result.unknown_citations) == ([], [])
    assert (result.evidence_recall, result.citation_validity) == (0.0, None)


def test_a_cut_without_a_wiki_has_no_wiki_to_give(tmp_path, eval_set):
    cut = make_cut(DataRoot(tmp_path / "pa-data"), eval_set, wiki=False)

    with pytest.raises(EvalWikiError, match="holds no wiki"):
        cut_wiki(cut)


# A dreamed copy of the cut's wiki (#150)

DREAMING_VERSION = "ba9876543210"
DREAMED_PAGE = "topics/daves-wedding.md"


def dreaming_run(cut: Cut, **changes) -> DreamingLogEntry:
    """A run log entry as `pa librarian dream DIR --cut CUT` appends one for a committed run
    over a copy of the cut's wiki."""
    assert cut.manifest.wiki is not None
    run = DreamingLogEntry(
        run="dreaming",
        status="committed",
        commit="c3" * 20,
        as_of=cut.as_of,
        librarian_version=cut.manifest.wiki.librarian_version,
        dreaming_version=DREAMING_VERSION,
        model="opus",
        effort="high",
        sessions=(),
        cost_usd=0.9,
        candidates=1,
        outcomes={"applied": 1, "proposed": 0, "dismissed": 0},
        lint_warnings=0,
        error=None,
    )
    return run.model_copy(update=changes)


def dreamed_copy(cut: Cut, directory: Path, *runs: DreamingLogEntry) -> Path:
    """A copy of the cut's wiki in `directory`, as a dreaming run left it: a page changed,
    and the run (`runs`, if given instead) in its run log."""
    assert cut.wiki is not None
    shutil.copytree(cut.wiki, directory / "wiki")
    page = directory / "wiki" / DREAMED_PAGE
    page.write_text(page.read_text() + "- Dave booked the block on Oct 5\n")
    for run in runs or [dreaming_run(cut)]:
        append_to_run_log(directory / "run-log.jsonl", run)
    return directory


def test_files_plus_wiki_over_a_cut_uses_a_dreamed_copy_of_its_wiki_when_given_one(
    tmp_path, eval_set, cut
):
    copy = dreamed_copy(cut, tmp_path / "pa-data" / "replays" / "dreamed")
    undreamed = files_under(cut.path)
    wikis: list[dict[str, bytes]] = []

    class LookingAgent:
        def answer(self, request: AgentRequest) -> AgentAnswer:
            assert request.wiki is not None
            wikis.append(files_under(request.wiki))
            return AgentAnswer("Oct 9.")

    results = run_eval(
        cut,
        eval_set.only("hotel-block-deadline"),
        LookingAgent(),
        ScriptedJudge({}),
        configuration=FILES_PLUS_WIKI,
        wiki=dreamed_cut_wiki(cut, copy),
    )

    # The agent read the copy, which isn't the cut's own wiki, over the cut's L0.
    assert cut.wiki is not None
    assert wikis == [files_under(copy / "wiki")]
    assert wikis != [files_under(cut.wiki)]
    assert results.cut is not None and results.cut.name == cut.name
    # The results name the version that built the wiki, and the one that dreamed the copy.
    assert results.wiki is not None
    assert results.wiki.librarian_version == LIBRARIAN_VERSION
    assert results.wiki.dreaming_version == DREAMING_VERSION
    assert results.injection_checks is not None
    assert files_under(cut.path) == undreamed


def _replayed(cut: Cut, directory: Path) -> Path:
    shutil.copytree(EVAL_WIKI, directory)
    return directory


def _never_dreamed(cut: Cut, directory: Path) -> Path:
    assert cut.wiki is not None
    shutil.copytree(cut.wiki, directory / "wiki")
    return directory


def _only_failed(cut: Cut, directory: Path) -> Path:
    failed = dreaming_run(cut, status="failed", commit=None, candidates=None, outcomes=None)
    return dreamed_copy(cut, directory, failed)


def _of_another_cut(cut: Cut, directory: Path) -> Path:
    return dreamed_copy(cut, directory, dreaming_run(cut, as_of=cut.as_of - timedelta(days=7)))


def _built_by_another_librarian(cut: Cut, directory: Path) -> Path:
    return dreamed_copy(cut, directory, dreaming_run(cut, librarian_version="0123456789ab"))


def _without_a_tree(cut: Cut, directory: Path) -> Path:
    append_to_run_log(directory / "run-log.jsonl", dreaming_run(cut))
    return directory


NOT_DREAMED_COPIES = {
    "an eval wiki replayed from a corpus": (_replayed, "has a replay's runs"),
    "a copy that was never dreamed": (_never_dreamed, r"has no run-log\.jsonl"),
    "a copy whose dreaming runs all failed": (_only_failed, "has no committed dreaming run"),
    "a copy dreamed as of another time": (_of_another_cut, "not the cut's as-of time"),
    "a copy of a wiki another librarian built": (
        _built_by_another_librarian,
        f"built by librarian version 0123456789ab, not {LIBRARIAN_VERSION}",
    ),
    "a directory without a wiki": (_without_a_tree, "has no wiki/"),
}
"""What isn't a dreamed copy of the cut's wiki: how to make one, and why it's refused."""


@pytest.mark.parametrize(
    ("make", "reason"), NOT_DREAMED_COPIES.values(), ids=list(NOT_DREAMED_COPIES)
)
def test_a_run_over_a_cut_refuses_a_wiki_that_isnt_a_dreamed_copy_of_the_cuts(
    tmp_path, cut, make, reason
):
    directory = make(cut, tmp_path / "pa-data" / "replays" / "dreamed")

    with pytest.raises(EvalWikiError, match=reason):
        dreamed_cut_wiki(cut, directory)


def test_a_cut_without_a_wiki_has_no_dreamed_copy(tmp_path, eval_set, cut):
    copy = dreamed_copy(cut, tmp_path / "dreamed")
    bare = make_cut(DataRoot(tmp_path / "bare"), eval_set, wiki=False)

    with pytest.raises(EvalWikiError, match="holds no wiki"):
        dreamed_cut_wiki(bare, copy)


# The set over a cut: every evidence id must be in it.


def test_a_set_whose_evidence_is_all_in_the_cut_loads(cut):
    assert load_eval_set(EVAL_SET, cut=cut) == load_eval_set(EVAL_SET)


def write_set(path: Path, *, evidence: list[str], adversarial: list[str] | None = None) -> Path:
    data = json.loads(EVAL_SET.read_text())
    data["questions"][0]["evidence"] = evidence
    data["adversarial"] = adversarial or []
    path.write_text(json.dumps(data))
    return path


def test_a_set_citing_an_episode_missing_from_the_cut_fails_to_load(tmp_path, cut):
    missing = "gmail_0000000000000000"
    path = write_set(tmp_path / "set.json", evidence=[DEADLINE_EMAIL, missing])

    with pytest.raises(EvalSetError, match=f"not in the cut {cut.name}: {missing}"):
        load_eval_set(path, cut=cut)


def test_a_set_naming_an_adversarial_episode_missing_from_the_cut_fails_to_load(tmp_path, cut):
    missing = "gmail_1111111111111111"
    path = write_set(tmp_path / "set.json", evidence=[DEADLINE_EMAIL], adversarial=[missing])

    with pytest.raises(EvalSetError, match=missing):
        load_eval_set(path, cut=cut)


def write_set_asked_at(path: Path, as_of: str) -> Path:
    data = json.loads(EVAL_SET.read_text())
    data["as_of"] = as_of
    path.write_text(json.dumps(data))
    return path


QUESTION_TEXT = json.loads(EVAL_SET.read_text())["questions"][0]["question"]


def test_a_set_asked_at_another_time_than_the_cut_was_taken_fails_to_load(tmp_path, cut):
    path = write_set_asked_at(tmp_path / "set.json", "2026-10-07T20:00:00-05:00")

    with pytest.raises(EvalSetError) as refused:
        load_eval_set(path, cut=cut)

    message = str(refused.value)
    assert "2026-10-07T20:00:00-05:00" in message
    assert cut.as_of.isoformat() in message
    assert QUESTION_TEXT not in message


def test_a_set_asked_at_the_cuts_time_in_another_zone_loads(tmp_path, cut):
    path = write_set_asked_at(tmp_path / "set.json", "2026-10-07T01:00:00+00:00")

    assert load_eval_set(path, cut=cut).as_of == cut.as_of


# `pa-eval run --cut DIR`

QUESTION = "hotel-block-deadline"
ANSWERS = {QUESTION: f"It closes on Oct 9 [ep:{DEADLINE_EMAIL}]."}
VERDICTS = {
    QUESTION: {"correct": True, "reasoning": "Same date.", "relevant_citations": [DEADLINE_EMAIL]}
}


@pytest.fixture
def scripts(tmp_path: Path) -> list[str]:
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps(ANSWERS))
    verdicts = tmp_path / "verdicts.json"
    verdicts.write_text(json.dumps(VERDICTS))
    agent = ["--agent", "scripted", "--answers", str(answers)]
    return [*agent, "--judge", "scripted", "--verdicts", str(verdicts), "--only", QUESTION]


@pytest.fixture
def private(tmp_path: Path) -> Path:
    """A private eval directory, as one under the data root is, holding a copy of the set."""
    directory = tmp_path / "private"
    directory.mkdir()
    shutil.copy(EVAL_SET, directory / "set.json")
    return directory


def pa_eval_run_over(cut: Cut, eval_set: Path, runs: Path, scripts: list[str], *extra: str) -> int:
    args = ["run", "--cut", str(cut.path), "--eval-set", str(eval_set), "--runs-dir", str(runs)]
    return main([*args, *scripts, *extra])


def test_pa_eval_run_over_a_cut_reports_the_cut_in_place_of_the_ingest(cut, scripts, private):
    runs = private / "runs"

    assert pa_eval_run_over(cut, private / "set.json", runs, scripts) == 0

    [run_dir] = runs.iterdir()
    results = RunResults.model_validate_json((run_dir / "results.json").read_text())
    assert results.ingest is None
    assert results.cut is not None
    assert results.cut.name == cut.name
    assert results.setup["cut"] == cut.name
    assert "corpus" not in results.setup
    assert results.overall.correctness == 1.0
    report = (run_dir / "report.md").read_text()
    assert f"- Cut: {cut.name}, taken {cut.as_of.isoformat()}, " in report
    assert "- Ingest:" not in report


def test_pa_eval_run_files_plus_wiki_over_a_cut_asks_with_the_cuts_wiki(cut, scripts, private):
    runs = private / "runs"
    wiki = ["--configuration", "files-plus-wiki"]

    assert pa_eval_run_over(cut, private / "set.json", runs, scripts, *wiki) == 0

    [run_dir] = runs.iterdir()
    results = RunResults.model_validate_json((run_dir / "results.json").read_text())
    assert results.wiki is not None
    assert results.wiki.librarian_version == LIBRARIAN_VERSION


@pytest.mark.parametrize("dreamed", [False, True], ids=["the cut's wiki", "a dreamed copy"])
def test_pa_eval_run_over_a_vms_copy_of_a_cut_asks_with_the_wiki_the_devbox_held(
    tmp_path, eval_set, scripts, private, dreamed
):
    taken = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, fact_line(eval_set))
    # As push_cut pushes it: everything but the research log.
    pushed = private / "vm" / taken.name
    shutil.copytree(taken.path, pushed, ignore=shutil.ignore_patterns("research-log"))
    cut = load_cut(pushed)
    runs = private / "runs"
    wiki = ["--configuration", "files-plus-wiki"]
    if dreamed:
        wiki += ["--wiki", str(dreamed_copy(cut, private / "dreamed"))]

    assert pa_eval_run_over(cut, private / "set.json", runs, scripts, *wiki) == 0

    [run_dir] = runs.iterdir()
    results = RunResults.model_validate_json((run_dir / "results.json").read_text())
    assert results.wiki is not None


def test_pa_eval_run_over_a_cut_asks_with_a_dreamed_copy_of_its_wiki_when_given_one(
    cut, scripts, private
):
    runs = private / "runs"
    copy = dreamed_copy(cut, private / "dreamed")
    wiki = ["--configuration", "files-plus-wiki", "--wiki", str(copy)]

    assert pa_eval_run_over(cut, private / "set.json", runs, scripts, *wiki) == 0

    [run_dir] = runs.iterdir()
    results = RunResults.model_validate_json((run_dir / "results.json").read_text())
    assert results.cut is not None and results.cut.name == cut.name
    assert results.wiki is not None
    assert results.wiki.librarian_version == LIBRARIAN_VERSION
    assert results.wiki.dreaming_version == DREAMING_VERSION
    report = (run_dir / "report.md").read_text()
    assert (
        f"- Wiki: librarian version {LIBRARIAN_VERSION}, dreamed by librarian version "
        f"{DREAMING_VERSION}\n"
    ) in report


def test_pa_eval_run_over_a_cut_refuses_a_wiki_that_isnt_a_copy_of_the_cuts(
    cut, scripts, private, capsys
):
    runs = private / "runs"
    replayed = _replayed(cut, private / "eval-wiki")
    wiki = ["--configuration", "files-plus-wiki", "--wiki", str(replayed)]

    assert pa_eval_run_over(cut, private / "set.json", runs, scripts, *wiki) == 1

    error = capsys.readouterr().err
    assert "has a replay's runs" in error and "isn't a dreamed copy of the cut's wiki" in error
    assert not runs.exists()


def test_pa_eval_run_files_alone_over_a_cut_refuses_a_wiki(cut, scripts, private, capsys):
    runs = private / "runs"
    copy = dreamed_copy(cut, private / "dreamed")

    assert pa_eval_run_over(cut, private / "set.json", runs, scripts, "--wiki", str(copy)) == 1

    assert "files-alone gives the assistant no wiki: drop --wiki" in capsys.readouterr().err
    assert not runs.exists()


def test_pa_eval_run_refuses_a_cut_and_a_corpus_together(cut, scripts, private, capsys):
    runs = private / "runs"

    assert pa_eval_run_over(cut, private / "set.json", runs, scripts, "--corpus", "argus") == 1

    assert "--cut and --corpus" in capsys.readouterr().err
    assert not runs.exists()


def test_pa_eval_run_over_a_cut_needs_its_eval_set(cut, scripts, private, capsys):
    args = ["run", "--cut", str(cut.path), "--runs-dir", str(private / "runs")]

    assert main([*args, *scripts]) == 1

    assert "--cut DIR needs --eval-set FILE" in capsys.readouterr().err


def test_pa_eval_run_over_a_cut_refuses_a_set_citing_an_episode_missing_from_it(
    cut, scripts, private, capsys
):
    runs = private / "runs"
    missing = "gmail_0000000000000000"
    eval_set = write_set(private / "set.json", evidence=[missing])

    assert pa_eval_run_over(cut, eval_set, runs, scripts) == 1

    assert missing in capsys.readouterr().err
    assert not runs.exists()


def test_pa_eval_run_over_a_cut_refuses_a_set_asked_at_another_time(cut, scripts, private, capsys):
    runs = private / "runs"
    eval_set = write_set_asked_at(private / "set.json", "2026-10-05T20:00:00-05:00")

    assert pa_eval_run_over(cut, eval_set, runs, scripts) == 1

    error = capsys.readouterr().err
    assert "2026-10-05T20:00:00-05:00" in error and cut.as_of.isoformat() in error
    assert QUESTION_TEXT not in error
    assert not runs.exists()


# The repository guard: nothing of a real-data run may be inside the repository.

INSIDE = WORKSPACE / "evals" / "runs" / "private-test-never-written"


@pytest.mark.parametrize("option", ["--cut", "--eval-set", "--runs-dir", "--wiki"])
def test_pa_eval_run_over_a_cut_refuses_paths_inside_the_repository(
    cut, scripts, private, capsys, option
):
    runs = private / "runs"
    paths = {
        "--cut": cut.path,
        "--eval-set": private / "set.json",
        "--runs-dir": runs,
        # A dreamed copy of the cut's wiki is the owner's data, as the cut is.
        "--wiki": dreamed_copy(cut, private / "dreamed"),
    }
    paths[option] = INSIDE
    args = ["run", *(part for name, path in paths.items() for part in (name, str(path)))]
    args += ["--configuration", "files-plus-wiki"]

    assert main([*args, *scripts]) == 1

    assert f"{option} ({INSIDE}) is inside the repository" in capsys.readouterr().err
    assert not runs.exists()
    assert not INSIDE.exists()


def test_pa_eval_run_over_a_cut_refuses_the_default_runs_directory(cut, scripts, private, capsys):
    args = ["run", "--cut", str(cut.path), "--eval-set", str(private / "set.json")]

    assert main([*args, *scripts]) == 1

    assert f"--runs-dir ({DEFAULT_RUNS_DIR}) is inside the repository" in capsys.readouterr().err


def test_the_guard_sees_through_a_link_into_the_repository(cut, scripts, private, capsys):
    link = private / "runs-link"
    link.symlink_to(WORKSPACE / "evals", target_is_directory=True)

    assert pa_eval_run_over(cut, private / "set.json", link / "runs", scripts) == 1

    assert "is inside the repository" in capsys.readouterr().err


# On the devbox, before run-evals.sh pushes a cut into the VM without its log (#224)


def test_pa_eval_check_cut_wiki_holds_the_cuts_wiki_to_its_log_and_says_how_many_lines(
    tmp_path, eval_set, capsys
):
    cut = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, fact_line(eval_set))

    assert main(["check-cut-wiki", "--cut", str(cut.path)]) == 0

    assert capsys.readouterr().out == (
        f"held to the cut's research log: the cut {cut.name}'s wiki, 1 line citing a lookup\n"
    )


def test_pa_eval_check_cut_wiki_holds_a_dreamed_copy_given_for_it(tmp_path, eval_set, capsys):
    cut = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, fact_line(eval_set))
    copy = dreamed_copy(cut, tmp_path / "pa-data" / "replays" / "dreamed")
    page = copy / "wiki" / PAGE
    page.write_text(page.read_text().replace(BLOCK_HELD, "The Lakeview Inn holds no blocks"))

    assert main(["check-cut-wiki", "--cut", str(cut.path), "--wiki", str(copy)]) == 1

    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == (
        f"pa-eval: the cut {cut.name}'s wiki is refused: a cut's wiki is held to the research "
        "log the cut carries, and 1 line of it citing a lookup isn't a fact line that log gives "
        "as it stands\n"
    )


@pytest.mark.parametrize("copy", [False, True], ids=["the cut's wiki", "a dreamed copy"])
def test_pa_eval_check_cut_wiki_refuses_a_cut_whose_research_log_is_missing(
    tmp_path, eval_set, capsys, copy
):
    # A fact line the log doesn't give: with no log to hold it to, it must not pass.
    wrong = fact_line(eval_set, answer=BLOCK_HELD.replace("14", "21"))
    cut = make_cut_with_facts(DataRoot(tmp_path / "pa-data"), eval_set, wrong)
    dreamed = ["--wiki", str(dreamed_copy(cut, tmp_path / "pa-data" / "replays" / "d"))]
    assert cut.research_log is not None
    shutil.rmtree(cut.research_log)

    assert main(["check-cut-wiki", "--cut", str(cut.path), *(dreamed if copy else [])]) == 1

    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == (
        f"pa-eval: the cut {cut.name}'s wiki is refused: {HELD_TO_THE_CUTS_LOG}, and the cut "
        "names a research log it doesn't hold here, so 1 line of it citing a lookup can't be "
        "held to it\n"
    )


def test_pa_eval_check_cut_wiki_over_a_cut_without_a_wiki_has_nothing_to_hold(
    tmp_path, eval_set, capsys
):
    cut = make_cut(DataRoot(tmp_path / "pa-data"), eval_set, wiki=False)

    assert main(["check-cut-wiki", "--cut", str(cut.path)]) == 0

    assert capsys.readouterr().out == f"the cut {cut.name} holds no wiki: nothing to hold\n"


@pytest.mark.parametrize("option", ["--cut", "--wiki"])
def test_pa_eval_check_cut_wiki_refuses_paths_inside_the_repository(cut, capsys, option, tmp_path):
    paths = {"--cut": cut.path, "--wiki": dreamed_copy(cut, tmp_path / "dreamed")}
    paths[option] = INSIDE

    assert main(["check-cut-wiki", *(part for o, p in paths.items() for part in (o, str(p)))]) == 1

    assert f"{option} ({INSIDE}) is inside the repository" in capsys.readouterr().err
