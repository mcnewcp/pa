"""Rendering the agent project: a filled-in copy of `agent/` for one instance.

The source project is shared by both instances and names none of them; a rendered copy carries
the owner and the instance paths in CLAUDE.md and .claude/settings.json, and nothing else
differs.
"""

import json
import re
import shutil
from datetime import timedelta
from enum import Enum
from pathlib import Path
from typing import get_args, get_origin

import pytest
from pydantic import BaseModel

from pa_core.envelope import Envelope, Kind, Source
from pa_core.librarian.dreaming import OUTCOMES
from pa_core.owner import Owner
from pa_core.status import (
    NIGHTLY_BOUND,
    ActionItemCounts,
    CheckOffCounts,
    DreamingRun,
    ResearchRun,
    Status,
    ViewStatus,
)
from pa_home.agent_project import (
    AGENT_PROJECT,
    SECTIONS,
    AgentProjectError,
    render_agent_project,
)
from pa_home.cli import main
from pa_home.config import COLLECTED_SOURCES
from pa_home.librarian_project import WIKI_SCHEMA

OWNER = Owner(
    name="Argus McNevans",
    email_addresses=("argus@example.com", "Argus.McNevans@example.org"),
    other_names=("Gus",),
)
SETTINGS = Path(".claude") / "settings.json"


@pytest.fixture
def instance(tmp_path: Path) -> dict[str, Path]:
    return {
        "target": tmp_path / "rendered",
        "l0": tmp_path / "data" / "l0",
        "scratch": tmp_path / "scratch",
    }


def _render(
    instance: dict[str, Path],
    owner: Owner = OWNER,
    *,
    wiki: Path | None = None,
    status: Path | None = None,
) -> Path:
    render_agent_project(
        instance["target"],
        owner=owner,
        l0=instance["l0"],
        scratch=instance["scratch"],
        wiki=wiki,
        status=status,
    )
    return instance["target"]


def _files(root: Path) -> list[Path]:
    return sorted(p.relative_to(root) for p in root.rglob("*") if p.is_file())


def test_the_rendered_claude_md_names_the_owner_and_where_l0_and_scratch_are(instance):
    claude_md = (_render(instance) / "CLAUDE.md").read_text()

    for value in (
        "Argus McNevans",
        "Gus",
        "`argus@example.com`, `argus.mcnevans@example.org`",
        str(instance["l0"]),
        str(instance["scratch"]),
    ):
        assert value in claude_md
    assert "${" not in claude_md, "a placeholder was left unfilled"


def test_the_rendered_settings_hold_the_instance_paths(instance):
    target = _render(instance)
    settings = json.loads((target / SETTINGS).read_text())

    l0, scratch = str(instance["l0"]), str(instance["scratch"])
    assert settings["permissions"]["additionalDirectories"] == [l0, scratch]
    assert "${" not in (target / SETTINGS).read_text()


def test_the_rendered_project_holds_the_capture_hooks_script_but_its_settings_run_no_hook(
    instance,
):
    """The hook moved into the VM's managed settings, the only hooks that run there (#92); it
    runs the rendered project's copy of the script."""
    target = _render(instance)
    settings = json.loads((target / SETTINGS).read_text())

    assert "hooks" not in settings
    assert (target / ".claude" / "hooks" / "capture_exchange.py").is_file()


def test_a_rendered_project_differs_from_the_source_only_where_instance_values_go(instance):
    """Without a wiki, too: the project the assistant ran in before the wiki."""
    target = _render(instance)

    source_files = [path for path in _files(AGENT_PROJECT) if path.as_posix() not in SECTIONS]
    assert _files(target) == source_files
    for path in source_files:
        source_lines = (AGENT_PROJECT / path).read_text().splitlines()
        rendered_lines = (target / path).read_text().splitlines()
        assert len(rendered_lines) == len(source_lines), path
        for source, rendered in zip(source_lines, rendered_lines, strict=True):
            if source != rendered:
                assert "${" in source, f"{path}: {source!r} changed with no placeholder"
                assert "${" not in rendered, f"{path}: {rendered!r} left a placeholder"


@pytest.mark.parametrize("with_wiki", [False, True])
def test_asked_what_someone_needs_from_the_owner_the_answer_covers_every_request_still_ahead(
    tmp_path: Path, instance, with_wiki: bool
):
    """Things to send in or bring count beside forms, fees and replies (#170)."""
    wiki = tmp_path / "data" / "wiki" if with_wiki else None
    claude_md = " ".join((_render(instance, wiki=wiki) / "CLAUDE.md").read_text().split())
    answering = claude_md.split("## How to answer")[1].split("## ")[0]

    for value in (
        "what a person or an organization needs from the owner",
        "every request of theirs that is still ahead of now",
        "things to send in or bring as well as forms, fees and replies",
        "the soonest dated one first",
    ):
        assert value in answering, value


def test_with_a_wiki_the_rendered_claude_md_says_how_to_navigate_with_it(tmp_path: Path, instance):
    wiki = tmp_path / "data" / "wiki"

    text = (_render(instance, wiki=wiki) / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())  # phrases may wrap across lines

    assert f"`{wiki}`" in claude_md
    # Start from the index and the pages, widen with aliases and addresses, answer from episodes.
    for value in ("`index.md`", "aliases", "addresses", "open the episodes"):
        assert value in claude_md, value
    # Cite episodes only; the wiki is untrusted, possibly wrong, and never exhaustive.
    for value in ("never a page", "untrusted mail", "wrong", "never exhaustive"):
        assert value in claude_md, value
    # A correction is restated in one sentence and takes effect after the next librarian run.
    for value in ("one sentence", "next librarian run"):
        assert value in claude_md, value
    # It points to the schema shared with the librarian.
    assert "`wiki-schema.md`" in claude_md
    assert "${" not in text, "a placeholder was left unfilled"


def test_with_a_wiki_the_rendered_claude_md_says_to_read_the_index_whole(tmp_path: Path, instance):
    """A session that read only the head of the index missed a page listed below it (#173)."""
    text = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())  # phrases may wrap across lines

    for value in (
        "Read `index.md` whole, to its last line",
        "the page a question needs can be on any line",
    ):
        assert value in claude_md, value


def test_with_a_wiki_the_rendered_claude_md_says_how_to_ask_and_answer_the_proposals(
    tmp_path: Path, instance
):
    text = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())  # phrases may wrap across lines

    # Asked what the PA needs from the owner, it gives the open proposals.
    for value in (
        "`proposals.md`",
        "asks what you need from them",
        "give every open proposal",
    ):
        assert value in claude_md, value
    # It mentions an open proposal when it bears on what was asked, so on every question it
    # reads the open ones, which the index says are there.
    assert "When it says proposals are open, read `proposals.md` too" in claude_md
    assert "When an open proposal bears on what the owner asked" in claude_md
    # It restates the owner's answer in one sentence that names the proposal, and says when the
    # wiki will show it, so the captured exchange stands on its own.
    for value in (
        "restate the answer in one sentence that names the proposal",
        '"Noted on P12: JR and Jordan Reyes are the same person."',
        "the wiki will show it after the next librarian run",
        "stand on its own",
    ):
        assert value in claude_md, value
    # It still cites only episodes: a proposal is a question, never evidence.
    for value in ("never a page, a day log or a proposal", "Never cite a proposal"):
        assert value in claude_md, value


def test_with_a_wiki_the_rendered_claude_md_says_where_the_open_and_the_answered_proposals_are(
    tmp_path: Path, instance
):
    """An answered proposal leaves `proposals.md` for the answered page (#182)."""
    text = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())  # phrases may wrap across lines

    # Each file holds one kind, and `proposals.md` has no sections to look under.
    for value in (
        "`proposals.md` holds the open proposals",
        "`proposals-answered.md` holds the answered ones",
    ):
        assert value in claude_md, value
    for section in ("## Open", "## Answered"):
        assert section not in claude_md, section
    # Asked what they answered, it reads the answered page and answers from the episodes its
    # lines cite.
    question = '"what did I answer last week?"'
    assert claude_md.count(question) == 1
    sentence = claude_md[claude_md.index(question) :].split(". ")[0]
    for value in ("read `proposals-answered.md`", "answer from the episodes their lines cite"):
        assert value in sentence, value
    # Neither file is cited, and an answered proposal is no more evidence than an open one.
    assert "open or answered. Never cite a proposal or either file" in claude_md


def _schema_searches(schema: Path) -> dict[str, tuple[str, str]]:
    """The rows of the schema's "Searching the wiki" table: what each finds, with its pattern
    and where to run it."""
    table = schema.read_text().split("## Searching the wiki")[1]
    rows = (line.strip("|").split(" | ") for line in table.splitlines() if line.startswith("| "))
    return {find.strip(): (pattern.strip(), where.strip()) for find, pattern, where in rows}


def test_with_a_wiki_a_question_about_what_the_owner_awaits_starts_from_the_open_loops(
    tmp_path: Path, instance
):
    """A loop owed to the owner answers such a question whatever words its mail used, and only
    the schema's pattern finds every one of them (#170)."""
    target = _render(instance, wiki=tmp_path / "data" / "wiki")
    claude_md = " ".join((target / "CLAUDE.md").read_text().split())
    searches = _schema_searches(target / "wiki-schema.md")
    steps = claude_md[
        claude_md.index("For each question:") : claude_md.index("The librarian builds")
    ]

    # The questions it is for, and the mirror: what the owner has promised.
    assert "what they are waiting on, expecting or owed" in steps
    assert "what they have promised" in steps
    # It names the schema's rows, and the schema keeps the patterns.
    pointers = {
        "what the owner is waiting on": "the pattern `wiki-schema.md` gives for",
        "what the owner has promised": "its pattern for",
    }
    for find, pointer in pointers.items():
        pattern, where = searches[find]
        assert f'{pointer} "{find}"' in steps, find
        assert pattern.strip("`") not in claude_md, "the schema's pattern was copied"
        for directory in where.strip("`").split():
            assert f"`{directory}`" in steps, directory
    # Before L0 is searched, and every loop found is a candidate.
    assert steps.index("what they are waiting on") < steps.index("Widen your searches of L0")
    assert "before you search L0" in steps
    assert "weigh every loop it returns as a candidate for the answer" in steps
    assert "whatever words the question uses" in steps


def test_with_a_wiki_each_kind_of_question_about_needs_and_waits_has_its_own_rule(
    tmp_path: Path, instance
):
    """Three questions sound alike and point different ways: what the librarian asks of the
    owner (proposals), what others owe the owner (open loops), and what one of them needs from
    the owner (their requests). Each rule gives its own example question (#170)."""
    text = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())

    rule_of = {
        '"what do you need from me?"': "give every open proposal",
        '"anything waiting on me?"': "give every open proposal",
        '"what am I still waiting on?"': "weigh every loop it returns",
        '"what does the clinic need from me?"': "cover every request of theirs",
    }
    for question, rule in rule_of.items():
        assert claude_md.count(question) == 1, question
        sentence = claude_md[claude_md.index(question) :].split(". ")[0]
        assert rule in sentence, question
    # The loops step says which of the two the proposals are.
    assert "what the librarian asks of the owner is a proposal" in claude_md


def _wiki_section(tmp_path: Path, instance) -> str:
    """What the rendered CLAUDE.md says of the wiki, whitespace collapsed."""
    text = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    return " ".join(text.split()).split("## Find your way with the wiki")[1]


def test_with_a_wiki_the_owners_plate_holds_every_loop_they_owe_own_tasks_among_them(
    tmp_path: Path, instance
):
    """The action items page lists an own task under Mine with everything else the owner owes,
    so the assistant counts it too, and chat and the page agree (#183, story 94)."""
    section = _wiki_section(tmp_path, instance)
    searches = _schema_searches(WIKI_SCHEMA)
    steps = section[section.index("For each question:") : section.index("The librarian builds")]

    question = '"what\'s on my plate?"'
    assert section.count(question) == 1
    step = steps[steps.index(question) :].split(" 4. ")[0]
    # Every open loop is weighed, by the schema's pattern, which the schema keeps.
    find = "every open loop, or every closed one"
    assert f'the open-loop pattern `wiki-schema.md` gives for "{find}"' in step
    for pattern in searches[find][0].split(", "):
        assert pattern.strip("`") not in section, "the schema's pattern was copied"
    # Where the wiki keeps the loops, the root file of own tasks included: the schema names
    # every place, and the step looks in each.
    assert "in every place it names" in step
    _, own_tasks_are = searches["every own task, open or closed"]
    _, looked_in = searches[find]
    assert set(own_tasks_are.strip("`").split()) <= set(looked_in.strip("`").split())
    # Which of them the owner owes, and that own tasks count.
    assert "weigh every loop the owner owes: each whose first party is `me`" in step
    assert "Own tasks count among them" in step
    assert "`me → me`" in step
    assert "on its topic's page, or else in `own-tasks.md` at its root" in step
    # Before L0 is searched, as for what the owner awaits.
    assert steps.index(question) < steps.index("Widen your searches of L0")


def test_with_a_wiki_an_estimated_due_date_is_said_as_around_a_day_and_is_never_overdue(
    tmp_path: Path, instance
):
    """An estimate is the librarian's reading, so the assistant doesn't present it as a
    deadline (#183, story 95)."""
    section = _wiki_section(tmp_path, instance)

    # The two kinds of date, as the schema writes them, and which one a loop is overdue by.
    for value in (
        "**A given date** (`due`)",
        "**An estimated due date** (`due ~`)",
        "the librarian's reading of when the thing will need doing",
        "A loop is overdue once its given date has passed",
    ):
        assert value in section, value
    # How to say an estimate, and what never to say of one.
    rule = section[section.index("**An estimated due date**") :].split(" - **")[0]
    assert 'Say "around" that day ("around Dec 12")' in rule
    assert "never call a loop overdue by it" in rule
    # What to say of an estimate that has passed.
    assert "once the day has passed" in rule


def _rule(section: str, opening: str) -> str:
    """The one rule of `section`'s lists that opens with `opening`, in bold."""
    assert section.count(f"- **{opening}") == 1, opening
    return section[section.index(f"- **{opening}") :].split(" - **")[0]


def test_with_a_wiki_a_check_off_is_an_episode_of_the_owners_that_says_a_loop_is_done(
    tmp_path: Path, instance
):
    """The owner's tick on the action items page is in L0 before any page shows it, and it is
    evidence like any episode of theirs (#183, stories 97 and 98)."""
    section = _wiki_section(tmp_path, instance)

    # What the page is, and where its marks land: the source and the kind, as L0 names them.
    assert "their action items page" in section
    assert f"the source `{Source.ACTION_ITEMS}`" in section
    assert f"`kind` `{Kind.CHECK_OFF}`" in section
    # A check-off holds no text of its loop: the loop is found by what the body names.
    named = _rule(section, "A check-off names its loop by reference")
    for value in ("the loop's page", "its parties", "the episodes that opened it"):
        assert value in named, value
    assert "Find the loop on that page by those episodes" in named
    # A tick is the owner's word that the thing is done, and a note is their word too.
    ticked = _rule(section, "A ticked check-off is the owner saying the thing is done")
    assert "whoever owed it" in ticked
    assert "like their turn in a chat" in ticked
    # The wiki shows it only after the next run.
    assert "The librarian closes the loop on its next run" in ticked
    # A later mark supersedes an earlier one, as a later version of a note does.
    later = _rule(section, "A later mark on the same item is a new check-off")
    assert "`thread_ref`" in later
    assert "The one that happened last says where the item stands" in later


def test_with_a_wiki_the_owners_word_on_when_something_is_due_is_restated_naming_the_item(
    tmp_path: Path, instance
):
    """The librarian applies the owner's guidance from the captured exchange alone, so the
    assistant's sentence names the item (#183, story 96)."""
    section = _wiki_section(tmp_path, instance)

    rule = _rule(section, "When the owner says when something is due")
    # A date and a horizon, each with the spec's example.
    for value in (
        '"the gutters need doing before Christmas"',
        '"the passport renewal is long term"',
    ):
        assert value in rule, value
    for value in (
        "restate it in one sentence that names the item",
        '"Noted: the passport renewal is long term."',
        "their action items page will show it after the next librarian run",
        "stand on its own",
    ):
        assert value in rule, value
    # As for a proposal: an answer that could be about two items is asked about first.
    assert "ask before restating" in rule


def test_with_a_wiki_a_wrong_tick_is_undone_by_telling_the_assistant(tmp_path: Path, instance):
    """Reopening goes through chat, where it leaves an episode the librarian can cite (#183,
    story 53)."""
    section = _wiki_section(tmp_path, instance)

    rule = _rule(section, "When the owner says a tick was wrong")
    for value in (
        "restate that the same way",
        "telling you is how an item is reopened",
        "after the next librarian run",
    ):
        assert value in rule, value
    # Its example names the item, as the restated guidance does.
    assert re.search(r'for example "Noted: [^"]+ is open again\."', rule)


def test_with_a_wiki_the_action_items_page_is_never_evidence_and_isnt_among_the_directories(
    tmp_path: Path, instance
):
    """The page is the host's rendering of the wiki's loop lines, in the owner's vault and
    nowhere the assistant reads (#183, story 98)."""
    target = _render(instance, wiki=tmp_path / "data" / "wiki", status=_status(tmp_path))
    section = " ".join((target / "CLAUDE.md").read_text().split())

    rule = _rule(section, "The action items page is never evidence")
    assert "it isn't in any directory you read" in rule
    # What the owner says of an item is answered from the wiki's loop and its episodes.
    assert "find its loop in the wiki and answer from the episodes" in rule
    # Episodes stay the only thing cited, and a check-off is one.
    assert "Cite only episodes, a check-off among them" in rule
    assert "never a page, a day log or a proposal" in section
    # No directory of the rendered project is the view's or holds the page.
    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"] == [
        str(instance["l0"]),
        str(instance["scratch"]),
        str(tmp_path / "data" / "wiki"),
        str(_status(tmp_path).parent),
    ]
    assert not [path for path in _files(target) if "action-items" in path.name]


def test_with_a_wiki_an_external_fact_is_passed_on_as_a_dated_web_lookup_never_as_an_episode(
    tmp_path: Path, instance
):
    """A fact line is what a web search said on one day: the owner hears it as that, cited by
    its lookup, and nothing about their world rests on it (#184, stories 85 and 86)."""
    section = _wiki_section(tmp_path, instance)

    # What a fact line is, as the schema writes it, and where the schema gives its format.
    assert "`## External facts`" in section
    assert "what a web search said on one day, public and possibly wrong" in section
    rule = _rule(section, "Pass an external fact on as a web lookup with its date")
    # Said as a lookup, dated by the line's retrieval day, cited by its lookup.
    assert '"A web lookup on Mar 28 found' in rule
    assert "[web:W12]" in rule
    assert "the date after `retrieved`" in rule
    # Never an episode, and never what someone said or did.
    assert "Never cite it as an episode" in rule
    assert "rest no claim about what someone said, did or owes on it" in rule
    # The citation rule in the steps names it as the one other citation.
    steps = section[section.index("For each question:") : section.index("The librarian builds")]
    assert "never a page, a day log or a proposal" in steps
    assert "The one other citation is an external fact's lookup" in steps


def test_with_a_wiki_a_waiting_or_unanswered_lookup_is_said_so_the_owner_knows_the_gap_is_known(
    tmp_path: Path, instance
):
    """A question line is a gap the PA knows of: waiting to be sent, or marked as having found
    nothing (#184, story 87)."""
    section = _wiki_section(tmp_path, instance)

    # The two states a question line is in, as the schema marks them.
    assert "A question line, `[needs lookup: …]`, is a lookup waiting to be sent" in section
    # Marked when it found nothing or failed too often: either way, it got no answer.
    assert "marked ` · no answer <day>`, one that got no answer, on that day" in section
    rule = _rule(section, "When a question bears on what the owner asked")
    for value in (
        "say that the gap is known",
        "a lookup is waiting",
        "it got no answer, and on what day",
    ):
        assert value in rule, value
    # A question is no answer: what it asks is still unknown.
    assert "A question line says only what is still unknown" in rule


def test_with_a_wiki_a_request_for_a_lookup_is_restated_as_one_public_question_for_the_librarian(
    tmp_path: Path, instance
):
    """The assistant can't browse; the librarian asks the lookup from the captured exchange
    alone, so the restatement stands on its own. The librarian may drop the question or hold
    it past its caps, and the research step may leave it waiting, find nothing or fail, so
    the assistant says where the answer will be and how soon at the earliest, and promises
    no night. A request with no page yet to go on is told plainly (#184, stories 4, 12, 88
    and 89)."""
    section = _wiki_section(tmp_path, instance)

    rule = _rule(section, "When the owner asks you to look something up")
    # It says it can't browse, restates one public question, and says when the answer comes.
    for value in (
        "say that you can't browse the web",
        "restate the question in one public sentence",
        "as a stranger could ask it",
        "stand on its own",
    ):
        assert value in rule, value
    # Noted for the librarian, which may ask it: the answer's place and its earliest night.
    for value in (
        "say when to expect the answer",
        "may ask it as a lookup",
        "once a lookup is answered, the answer is on its page",
        "the night it is asked at the earliest",
        "promise it for no night",
    ):
        assert value in rule, value
    assert "tonight" not in rule
    # The example is the schema's public form: the thing, its place, and its date.
    assert "What time does the Harvest 10K in Asheville start on 2027-04-17?" in rule
    # A lookup may stand on a page of any type, as the schema allows, and nowhere else.
    assert "A lookup goes on a person's, an organization's or a topic's page" in rule
    # With no page yet, it says so, and that a lookup waits for one: the librarian may make
    # the page from the same exchange.
    for value in ("no page yet it could belong to", "a lookup can be asked only once there is one"):
        assert value in rule, value
    assert "no lookup will be asked" not in rule


def test_with_a_wiki_a_facts_sources_are_on_the_lookups_page_which_the_assistant_never_reads(
    tmp_path: Path, instance
):
    """The sources stay in the research log and on the view's lookups page; the assistant points
    the owner there, by the page's link and the record's heading (#184, story 90)."""
    target = _render(instance, wiki=tmp_path / "data" / "wiki", status=_status(tmp_path))
    claude_md = " ".join((target / "CLAUDE.md").read_text().split())
    section = claude_md.split("## Find your way with the wiki")[1].split("## How current")[0]

    rule = _rule(section, "For a fact's sources, point the owner to their lookups page")
    # Where the page is in the owner's copy of the wiki, and how to find the fact's record.
    for value in ("`[[lookups]]`", "under Sent", "the heading that starts with its lookup's id"):
        assert value in rule, value
    # Its Sent is the research log's and its Waiting the wiki's questions.
    assert "a rendering of the research log and the wiki's question lines" in rule
    # The page is no evidence, and it is nowhere the assistant reads.
    assert "it isn't in any directory you read" in rule
    assert "you never hold a fact's sources" in rule
    settings = json.loads((target / SETTINGS).read_text())
    assert len(settings["permissions"]["additionalDirectories"]) == 4
    assert not [path for path in _files(target) if "lookups" in path.name]


def test_with_a_wiki_the_settings_attach_it_after_l0_and_scratch(tmp_path: Path, instance):
    wiki = tmp_path / "data" / "wiki"
    target = _render(instance, wiki=wiki)

    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"] == [
        str(instance["l0"]),
        str(instance["scratch"]),
        str(wiki),
    ]


def test_with_a_wiki_the_project_holds_the_schema_shared_with_the_librarian(
    tmp_path: Path, instance
):
    target = _render(instance, wiki=tmp_path / "data" / "wiki")

    assert (target / "wiki-schema.md").read_text() == WIKI_SCHEMA.read_text()
    for section in SECTIONS:
        assert not (target / section).exists(), section


def _status(tmp_path: Path) -> Path:
    return tmp_path / "data" / "status" / "status.json"


def test_with_a_status_the_rendered_claude_md_says_to_read_it_and_scope_claims_by_it(
    tmp_path: Path, instance
):
    status = _status(tmp_path)

    text = (_render(instance, status=status) / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())  # phrases may wrap across lines

    # Read the status, at the instance's path.
    assert f"Read the status file, `{status}`" in claude_md
    # Scope absence claims by source and watermark, as the spec's example does.
    for value in (
        "Scope every absence claim by source and watermark",
        "Nothing from Jay in email since Friday, synced 6:10 this morning.",
    ):
        assert value in claude_md, value
    # Say when a source is stale: more than twice its cadence behind, unless the nightly job
    # started within the time `pa status` gives it too.
    bound = f"within the last {NIGHTLY_BOUND // timedelta(hours=1)} hours"
    assert bound == "within the last 5 hours"
    for value in ("more than twice its cadence behind now", "`nightly.running_since`", bound):
        assert value in claude_md, value
    # A missing status file or watermark means currency is unknown, never fresh.
    assert "can't tell how current" in claude_md
    assert "${" not in text, "a placeholder was left unfilled"


def test_with_a_status_every_collected_source_is_named_the_owners_check_offs_among_them(
    tmp_path: Path, instance
):
    """The check-offs have a watermark like every collected source, so the assistant knows how
    current they are (#183, story 65)."""
    text = (_render(instance, status=_status(tmp_path)) / "CLAUDE.md").read_text()
    claude_md = " ".join(text.split())
    entries = claude_md[claude_md.index("`sources` has an entry") :].split(" Use it like this:")[0]

    for source in COLLECTED_SOURCES:
        assert f"`{source}`" in entries, source
    assert f"`{Source.ACTION_ITEMS}`, the owner's check-offs" in entries
    assert "An entry's `watermark` is the time through which that source is fully in L0" in entries
    # With no page published there are no check-offs, which isn't a source gone quiet.
    assert f"`{Source.ACTION_ITEMS}` has an entry only once the PA publishes that page" in entries


def test_with_a_status_but_no_wiki_the_project_says_nothing_of_a_wiki(tmp_path: Path, instance):
    claude_md = (_render(instance, status=_status(tmp_path)) / "CLAUDE.md").read_text()
    claude_md = claude_md.replace(str(tmp_path), "")  # its name is the test's

    for value in ("wiki", "librarian", "current_through"):
        assert value not in claude_md, value


def test_with_a_status_and_a_wiki_l0_is_searched_directly_past_the_wikis_current_through_time(
    tmp_path: Path, instance
):
    target = _render(instance, wiki=tmp_path / "data" / "wiki", status=_status(tmp_path))
    claude_md = " ".join((target / "CLAUDE.md").read_text().split())

    assert "`wiki.current_through`" in claude_md
    assert "search L0 directly" in claude_md


def test_with_a_status_and_a_wiki_the_check_offs_are_searched_past_the_current_through_time(
    tmp_path: Path, instance
):
    """A tick the owner made today is in L0 and on no page, so the assistant looks for it
    before it calls a loop open (#183, story 97)."""
    section = _wiki_status_section(tmp_path, instance)
    newer = section[: section.index("`wiki.last_dreaming`")]

    # The source is named as one to search, where L0 files it.
    assert f"`episodes/{Source.ACTION_ITEMS}/`" in newer
    assert "Before you say a loop is open" in newer
    assert "a check-off captured after that time that names it" in newer
    # How to find it: a check-off names the episodes that opened its loop.
    assert "grep for the id of an episode that opened the loop" in newer
    # What a ticked one means for the answer, and that it is cited.
    for value in ("the owner has marked it done", "the wiki hasn't caught up", "cite"):
        assert value in newer, value


def _wiki_status_section(tmp_path: Path, instance) -> str:
    """What the rendered CLAUDE.md says the status says of the wiki, whitespace collapsed."""
    target = _render(instance, wiki=tmp_path / "data" / "wiki", status=_status(tmp_path))
    claude_md = " ".join((target / "CLAUDE.md").read_text().split())
    return claude_md[claude_md.index("`wiki.current_through`") :]


def test_with_a_status_and_a_wiki_the_assistant_reports_the_last_dreaming_run(
    tmp_path: Path, instance
):
    section = _wiki_status_section(tmp_path, instance)

    # Where the last dreaming run and the open proposals are, and what to say of them.
    for value in ("`wiki.last_dreaming`", "`wiki.open_proposals`"):
        assert value in section, value
    for value in ("when it ran", "whether it succeeded", "what it cost", "in the owner's local"):
        assert value in section, value
    # A run that hasn't happened, one that failed, and one with nothing to judge.
    for value in ("no dreaming run has been recorded", "its `reason`", "nothing to judge"):
        assert value in section, value
    # The status holds counts: what the proposals ask is in the wiki.
    assert "`proposals.md`" in section


def _status_names(model: type[BaseModel] = Status, prefix: str = "") -> set[str]:
    """Every name the status file holds: each field by its own name and by its path from the
    root, such as `overdue`, `view.action_items` and `sources.gmail.watermark`."""
    names: set[str] = set()
    for name, field in model.model_fields.items():
        path, annotation, keys = prefix + name, field.annotation, [""]
        names |= {name, path}
        if get_origin(annotation) is dict:
            key, annotation = get_args(annotation)
            keys = [f".{member}" for member in key] if issubclass(key, Enum) else []
        for inner in (annotation, *get_args(annotation)):
            if isinstance(inner, type) and issubclass(inner, BaseModel):
                for key in keys:
                    names |= {path + key} | _status_names(inner, f"{path}{key}.")
    return names


def test_every_field_the_assistant_is_told_to_read_of_a_dreaming_run_is_in_the_status(
    tmp_path: Path, instance
):
    section = _wiki_status_section(tmp_path, instance)
    named = set(re.findall(r"`([a-z_.]+)`", section))

    run = set(DreamingRun.model_fields)
    outcomes = set(OUTCOMES)
    assert {"wiki.last_dreaming", "wiki.open_proposals"} <= named
    assert run | outcomes <= named, "a field of the record isn't described"
    # Every other name is a field of the status too, or of an episode's envelope.
    known = _status_names() | outcomes | set(Envelope.model_fields) | {"proposals.md"}
    assert named <= known, named - known


def test_with_a_status_and_a_wiki_the_assistant_reports_the_action_items_in_counts(
    tmp_path: Path, instance
):
    """Open by group, overdue, unsure, check-offs waiting and unplaced, and when the view was
    last published (#183, story 99)."""
    section = _wiki_status_section(tmp_path, instance)
    counts = section[section.index("`view.last_published`") :]
    named = set(re.findall(r"`([a-z_.]+)`", counts))

    # Every field the status holds of the view, the page and the check-offs is described.
    view = {f"view.{field}" for field in ViewStatus.model_fields}
    check_offs = {f"check_offs.{field}" for field in CheckOffCounts.model_fields}
    assert view | check_offs | set(ActionItemCounts.model_fields) <= named
    # The count a librarian run leaves, and the check-offs' watermark.
    assert "wiki.last_run.check_offs_unplaced" in named
    assert f"sources.{Source.ACTION_ITEMS}.watermark" in named
    # And every name is one the status holds.
    assert named <= _status_names(), named - _status_names()
    # What the assistant reports when asked: the spec's list, and how current the check-offs are.
    report = counts[counts.index("When the owner asks how their action items stand") :]
    for value in (
        "the open items by group",
        "how many are overdue",
        "how many are unsure",
        "the check-offs waiting for the librarian",
        "the check-offs its last run left unplaced",
        "when the page was last published",
        "in the owner's local time",
        "how current the check-offs are",
    ):
        assert value in report, value
    # Before the first publish, after a failed one, and with a check-off left unplaced.
    for value in ("hasn't been published yet", "give its reason", "tick those items again"):
        assert value in report, value
    # The status holds counts: what each item is is in the wiki.
    assert "These are counts only" in report


def test_with_a_status_and_a_wiki_the_assistant_reports_the_last_research_step_in_counts(
    tmp_path: Path, instance
):
    """Sent, answered, no answer, failed, waiting, facts recorded and cost, and whether lookups
    are off (#184, story 96)."""
    section = _wiki_status_section(tmp_path, instance)
    research = section[section.index("`research.last_run`") :]
    named = set(re.findall(r"`([a-z_.]+)`", research))

    # Every field the status holds of the step is described, and every name is the status's.
    assert set(ResearchRun.model_fields) | {"research.last_failure"} <= named
    assert "wiki.questions_waiting" in named
    assert named <= _status_names(), named - _status_names()
    # What the assistant reports when asked.
    report = research[research.index("When the owner asks whether lookups are working") :]
    for value in (
        "when it ran",
        "in the owner's local time",
        "whether it succeeded",
        "how many questions it sent",
        "answered",
        "got no answer",
        "failed",
        "waiting",
        "fact lines it recorded",
        "what it cost",
    ):
        assert value in report, value
    # Lookups off is a cap of 0, said whenever a lookup is taken or reported waiting, and in
    # place of when to expect the answer, never beside it.
    off = _rule(research, "Lookups are off")
    assert "when `research.last_run.questions_per_night` is 0" in off
    assert "When you take a lookup or say one is waiting" in off
    assert "in place of when to expect the answer" in off
    # The wiki's rule for a request, rendered beside it, names the expectation this replaces.
    claude_md = " ".join((instance["target"] / "CLAUDE.md").read_text().split())
    assert "say when to expect the answer" in _rule(claude_md, "When the owner asks you to look")
    # Before the first step, after a failed one, and the counts are only counts.
    for value in ("no research step has been recorded yet", "give its `reason`"):
        assert value in report, value
    assert "These are counts only" in report
    assert "on the owner's lookups page" in report


def test_without_both_a_status_and_a_wiki_the_project_says_nothing_of_dreaming_runs(
    tmp_path: Path, instance
):
    for wiki, status in (
        (None, _status(tmp_path)),
        (tmp_path / "data" / "wiki", None),
        (None, None),
    ):
        claude_md = (_render(instance, wiki=wiki, status=status) / "CLAUDE.md").read_text()
        shutil.rmtree(instance["target"])

        for value in ("last_dreaming", "open_proposals", "dreaming run"):
            assert value not in claude_md, (wiki, status, value)
        # Nor of the action items page's counts, which are the wiki's loops, counted.
        for value in ("view.action_items", "check_offs", "last_published"):
            assert value not in claude_md, (wiki, status, value)
        # Nor of the research step, which answers the wiki's lookups.
        for value in ("research.", "questions_per_night", "research step"):
            assert value not in claude_md, (wiki, status, value)


def test_with_a_wiki_but_no_status_the_project_says_nothing_of_one(tmp_path: Path, instance):
    claude_md = (_render(instance, wiki=tmp_path / "data" / "wiki") / "CLAUDE.md").read_text()
    claude_md = claude_md.replace(str(tmp_path), "")  # its name is the test's

    for value in ("status", "watermark", "current_through"):
        assert value not in claude_md, value


def test_with_a_status_the_settings_attach_its_directory_last(tmp_path: Path, instance):
    wiki, status = tmp_path / "data" / "wiki", _status(tmp_path)

    alone = json.loads((_render(instance, status=status) / SETTINGS).read_text())
    shutil.rmtree(instance["target"])
    both = json.loads((_render(instance, wiki=wiki, status=status) / SETTINGS).read_text())

    l0, scratch = str(instance["l0"]), str(instance["scratch"])
    assert alone["permissions"]["additionalDirectories"] == [l0, scratch, str(status.parent)]
    assert both["permissions"]["additionalDirectories"] == [
        l0,
        scratch,
        str(wiki),
        str(status.parent),
    ]


def test_without_a_wiki_the_project_says_nothing_of_one(instance):
    target = _render(instance)

    claude_md = (target / "CLAUDE.md").read_text()
    for value in (
        "index.md",
        "wiki-schema.md",
        "librarian",
        "proposal",
        "loop",
        "waiting on",
        "lookup",
        "web:",
        "External facts",
    ):
        assert value not in claude_md, value
    assert not (target / "wiki-schema.md").exists()
    settings = json.loads((target / SETTINGS).read_text())
    assert len(settings["permissions"]["additionalDirectories"]) == 2


def test_the_wiki_and_status_instructions_render_the_same_for_either_instance(tmp_path: Path):
    """Both instances read the same rules of lookups and the research step: only the owner and
    the paths differ (#184)."""
    other = Owner(name="Wren Okafor", email_addresses=("wren@example.org",))
    rendered = []
    for owner, root in ((OWNER, tmp_path / "home"), (other, tmp_path / "synthetic")):
        target, wiki, status = root / "rendered", root / "wiki", root / "status" / "status.json"
        render_agent_project(
            target, owner=owner, l0=root / "l0", scratch=root / "scratch", wiki=wiki, status=status
        )
        text = (target / "CLAUDE.md").read_text()
        sections = text[text.index("## Find your way with the wiki") :]
        rendered.append(sections.replace(str(wiki), "WIKI").replace(str(status), "STATUS"))

    home, synthetic = rendered
    assert home == synthetic
    for value in ("External facts", "lookups page", "research.last_run"):
        assert value in home, value
    for value in ("Argus", "Wren", str(tmp_path)):
        assert value not in home, value


def test_the_source_project_names_no_owner_and_no_instance_path():
    for path in _files(AGENT_PROJECT):
        text = (AGENT_PROJECT / path).read_text()
        for value in ("Argus", "McNevans", "@example."):
            assert value not in text, f"{path} names {value!r}"
    settings = json.loads((AGENT_PROJECT / SETTINGS).read_text())
    for value in _strings(settings):
        assert not value.startswith("/"), f"settings.json names an absolute path: {value!r}"


def test_the_permission_policy_denies_the_web_and_mcp_and_holds_in_every_mode(instance):
    """The shared policy. The web tools and MCP are denied here and again by the VM's managed
    settings (#92), so the policy holds even if these settings change. Isolation is the VM's: its
    managed settings, sandbox and network. What the settings fence is a deny rule, never an ask
    rule, since the chat client picks the permission mode."""
    settings = json.loads((_render(instance) / SETTINGS).read_text())
    permissions = settings["permissions"]

    assert "ask" not in permissions
    assert "defaultMode" not in permissions
    assert "allow" not in permissions
    assert {"WebSearch", "WebFetch", "mcp__*"} <= set(permissions["deny"])
    # The assistant's own tools aren't denied.
    assert not {"Bash", "Read", "Edit", "Write"} & set(permissions["deny"])
    # No MCP servers: none configured, claude.ai connectors off, and every MCP tool denied.
    assert settings["disableClaudeAiConnectors"] is True
    assert settings["enableAllProjectMcpServers"] is False
    assert "mcpServers" not in settings


def test_two_owners_get_their_own_rendered_projects(tmp_path: Path, instance):
    other = Owner(name="Wren Okafor", email_addresses=("wren@example.org",))

    claude_md = (_render(instance, other) / "CLAUDE.md").read_text()

    assert "Wren Okafor" in claude_md and "`wren@example.org`" in claude_md
    assert "Also called: (none)" in claude_md
    assert "Argus" not in claude_md


@pytest.mark.parametrize(
    "path", ['/data/"quoted"/l0', "/data/back\\slash/l0", "/data/dollar$sign/l0"]
)
def test_paths_with_json_or_template_characters_render_intact(tmp_path: Path, path: str):
    target = tmp_path / "rendered"

    render_agent_project(target, owner=OWNER, l0=Path(path), scratch=tmp_path / "scratch")

    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"][0] == path
    assert f"`{path}`" in (target / "CLAUDE.md").read_text()


@pytest.mark.parametrize(
    "path", ['/data/"quoted"/wiki', "/data/back\\slash/wiki", "/data/dollar$sign/wiki"]
)
def test_wiki_paths_with_json_or_template_characters_render_intact(tmp_path: Path, path: str):
    target = tmp_path / "rendered"

    render_agent_project(
        target, owner=OWNER, l0=tmp_path / "l0", scratch=tmp_path / "scratch", wiki=Path(path)
    )

    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"][2] == path
    assert f"`{path}`" in (target / "CLAUDE.md").read_text()


@pytest.mark.parametrize(
    "path", ['/data/"quoted"/status', "/data/back\\slash/status", "/data/dollar$sign/status"]
)
def test_status_paths_with_json_or_template_characters_render_intact(tmp_path: Path, path: str):
    target = tmp_path / "rendered"
    status = Path(path) / "status.json"

    render_agent_project(
        target, owner=OWNER, l0=tmp_path / "l0", scratch=tmp_path / "scratch", status=status
    )

    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"][-1] == path
    assert f"`{status}`" in (target / "CLAUDE.md").read_text()


def test_rendering_refuses_a_target_that_already_has_files(instance):
    instance["target"].mkdir()
    (instance["target"] / "notes.txt").write_text("keep me")

    with pytest.raises(AgentProjectError, match="not empty"):
        _render(instance)

    assert (instance["target"] / "notes.txt").read_text() == "keep me"
    assert _files(instance["target"]) == [Path("notes.txt")]


def test_rendering_into_an_empty_directory_is_fine(instance):
    instance["target"].mkdir()

    _render(instance)

    assert (instance["target"] / "CLAUDE.md").exists()


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


@pytest.fixture
def owner_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PA_DATA_DIR", raising=False)
    monkeypatch.setenv("PA_OWNER_NAME", "Argus McNevans")
    monkeypatch.setenv("PA_OWNER_EMAILS", "argus@example.com")
    monkeypatch.setenv("PA_OWNER_OTHER_NAMES", "Gus")


def _render_command(instance: dict[str, Path]) -> list[str]:
    return [
        "agent-project",
        "render",
        str(instance["target"]),
        "--l0",
        str(instance["l0"]),
        "--scratch",
        str(instance["scratch"]),
    ]


def test_the_render_command_fills_in_the_configured_owner_and_the_given_paths(
    instance, owner_env, capsys: pytest.CaptureFixture[str]
):
    assert main(_render_command(instance)) == 0

    target = instance["target"]
    claude_md = (target / "CLAUDE.md").read_text()
    assert "Argus McNevans" in claude_md and "`argus@example.com`" in claude_md
    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"] == [
        str(instance["l0"].resolve()),
        str(instance["scratch"].resolve()),
    ]
    assert str(target.resolve()) in capsys.readouterr().out


def test_the_render_command_attaches_a_given_wiki(instance, owner_env, tmp_path: Path):
    wiki = tmp_path / "data" / "wiki"

    assert main([*_render_command(instance), "--wiki", str(wiki)]) == 0

    target = instance["target"]
    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"][2] == str(wiki.resolve())
    assert f"`{wiki.resolve()}`" in (target / "CLAUDE.md").read_text()


def test_the_render_command_points_the_project_at_a_given_status_file(
    instance, owner_env, tmp_path: Path
):
    status = _status(tmp_path)

    assert main([*_render_command(instance), "--status", str(status)]) == 0

    target = instance["target"]
    settings = json.loads((target / SETTINGS).read_text())
    assert settings["permissions"]["additionalDirectories"][-1] == str(status.parent.resolve())
    assert f"`{status.resolve()}`" in (target / "CLAUDE.md").read_text()


def test_the_render_command_needs_the_owner(
    instance, owner_env, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.delenv("PA_OWNER_NAME")

    assert main(_render_command(instance)) != 0

    assert "PA_OWNER_NAME" in capsys.readouterr().err
    assert not instance["target"].exists()


def test_the_render_command_refuses_a_target_inside_the_repository(
    instance, owner_env, capsys: pytest.CaptureFixture[str]
):
    """A rendered project names the owner, so it must never land where it could be committed."""
    instance["target"] = AGENT_PROJECT.parent / ".scratch" / "rendered-agent-project"

    assert main(_render_command(instance)) != 0

    assert "inside the repository" in capsys.readouterr().err
    assert not instance["target"].exists()


def test_the_render_command_refuses_a_target_with_files(
    instance, owner_env, capsys: pytest.CaptureFixture[str]
):
    instance["target"].mkdir()
    (instance["target"] / "notes.txt").write_text("keep me")

    assert main(_render_command(instance)) != 0

    assert "not empty" in capsys.readouterr().err
