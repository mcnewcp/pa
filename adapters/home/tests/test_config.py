from collections.abc import Callable
from pathlib import Path

import pytest

from pa_core.owner import Owner
from pa_home.config import (
    ConfigError,
    DataRoot,
    DiagnosticianConfig,
    ResearchConfig,
    load_capture_config,
    load_diagnostician_config,
    load_icloud_calendars,
    load_icloud_credentials,
    load_librarian_config,
    load_owner,
    load_released_directory,
    load_research_config,
)


def test_owner_identity_is_read_from_comma_separated_configuration():
    owner = load_owner(
        {
            "PA_OWNER_NAME": " Argus McNevans ",
            "PA_OWNER_EMAILS": "Argus@Example.com, argus.mcnevans@example.org,",
            "PA_OWNER_OTHER_NAMES": "Gus, Dad",
        }
    )

    assert owner == Owner(
        name="Argus McNevans",
        email_addresses=("argus@example.com", "argus.mcnevans@example.org"),
        other_names=("Gus", "Dad"),
    )
    assert owner.identifier == "argus@example.com"


def test_other_names_are_optional():
    owner = load_owner({"PA_OWNER_NAME": "Argus McNevans", "PA_OWNER_EMAILS": "argus@example.com"})

    assert owner.other_names == ()


@pytest.mark.parametrize("value", ["2.5", "0", "forty"])
def test_the_librarians_turn_cap_is_a_whole_number_of_at_least_one(value: str):
    with pytest.raises(ConfigError, match="PA_LIBRARIAN_MAX_TURNS must be a whole number"):
        load_librarian_config({"PA_LIBRARIAN_MAX_TURNS": value})

    assert load_librarian_config({"PA_LIBRARIAN_MAX_TURNS": "40"}).max_turns == 40


@pytest.mark.parametrize("value", ["2.5", "0", "many"])
def test_dreamings_candidate_cap_is_thirty_or_a_configured_whole_number_of_at_least_one(
    value: str,
):
    with pytest.raises(ConfigError, match="PA_LIBRARIAN_CANDIDATE_CAP must be a whole number"):
        load_librarian_config({"PA_LIBRARIAN_CANDIDATE_CAP": value})

    assert load_librarian_config({}).dreaming.candidate_cap == 30
    assert load_librarian_config({"PA_LIBRARIAN_CANDIDATE_CAP": "12"}).dreaming.candidate_cap == 12


def test_dreaming_is_due_every_seven_days_unless_configured_and_zero_turns_it_off():
    assert load_librarian_config({}).dreaming_interval_days == 7
    configured = load_librarian_config({"PA_LIBRARIAN_DREAMING_INTERVAL_DAYS": "14"})
    assert configured.dreaming_interval_days == 14
    off = load_librarian_config({"PA_LIBRARIAN_DREAMING_INTERVAL_DAYS": "0"})
    assert off.dreaming_interval_days == 0


@pytest.mark.parametrize("value", ["2.5", "-1", "weekly"])
def test_the_dreaming_interval_is_a_whole_number_of_days(value: str):
    with pytest.raises(
        ConfigError, match="PA_LIBRARIAN_DREAMING_INTERVAL_DAYS must be a whole number"
    ):
        load_librarian_config({"PA_LIBRARIAN_DREAMING_INTERVAL_DAYS": value})


def test_a_dreaming_run_may_add_five_proposals_up_to_fifteen_open_unless_configured():
    caps = load_librarian_config({}).dreaming.proposal_caps

    assert (caps.new, caps.open) == (5, 15)

    configured = load_librarian_config(
        {"PA_LIBRARIAN_NEW_PROPOSALS": "3", "PA_LIBRARIAN_OPEN_PROPOSALS": "8"}
    ).dreaming.proposal_caps

    assert (configured.new, configured.open) == (3, 8)


@pytest.mark.parametrize("var", ["PA_LIBRARIAN_NEW_PROPOSALS", "PA_LIBRARIAN_OPEN_PROPOSALS"])
@pytest.mark.parametrize("value", ["2.5", "0", "few"])
def test_a_proposal_cap_is_a_whole_number_of_at_least_one(var: str, value: str):
    with pytest.raises(ConfigError, match=f"{var} must be a whole number"):
        load_librarian_config({var: value})


def test_a_librarian_run_may_ask_five_questions_up_to_fifteen_waiting_unless_configured():
    caps = load_librarian_config({}).question_caps

    assert (caps.new, caps.waiting) == (5, 15)

    configured = load_librarian_config(
        {"PA_LIBRARIAN_NEW_QUESTIONS": "2", "PA_LIBRARIAN_WAITING_QUESTIONS": "6"}
    ).question_caps

    assert (configured.new, configured.waiting) == (2, 6)


@pytest.mark.parametrize("var", ["PA_LIBRARIAN_NEW_QUESTIONS", "PA_LIBRARIAN_WAITING_QUESTIONS"])
@pytest.mark.parametrize("value", ["2.5", "0", "-3", "few"])
def test_a_question_cap_is_a_whole_number_of_at_least_one(var: str, value: str):
    with pytest.raises(ConfigError, match=f"{var} must be a whole number"):
        load_librarian_config({var: value})


FACT_THRESHOLDS = (
    "PA_LIBRARIAN_FACT_RECHECK_DAYS",
    "PA_LIBRARIAN_FACT_NEAR_DAYS",
    "PA_LIBRARIAN_FACT_OLD_DAYS",
)


def test_a_fact_is_checked_again_a_week_old_near_a_date_two_weeks_off_or_at_180_days():
    def thresholds(environ: dict[str, str]) -> tuple[int, int, int]:
        dreaming = load_librarian_config(environ).dreaming
        return dreaming.fact_recheck_days, dreaming.fact_near_days, dreaming.fact_old_days

    assert thresholds({}) == (7, 14, 180)
    assert thresholds(dict(zip(FACT_THRESHOLDS, ("10", "21", "365"), strict=True))) == (10, 21, 365)


@pytest.mark.parametrize("var", FACT_THRESHOLDS)
@pytest.mark.parametrize("value", ["2.5", "0", "-3", "weekly"])
def test_a_fact_threshold_is_a_whole_number_of_at_least_one(var: str, value: str):
    with pytest.raises(ConfigError, match=f"{var} must be a whole number"):
        load_librarian_config({var: value})


# The iCloud credential: an Apple ID, and an app-specific password in a file only the owner can
# read. Neither may appear in an error.
APPLE_ID = "zq.hush@quackmail.example"
APP_PASSWORD = "abcd-efgh-ijkl-mnop"


def icloud_environ(tmp_path: Path, *, mode: int = 0o600, password: str = APP_PASSWORD):
    path = tmp_path / "icloud-app-password"
    path.write_text(password + "\n")
    path.chmod(mode)
    return {"PA_ICLOUD_USERNAME": APPLE_ID, "PA_ICLOUD_PASSWORD_FILE": str(path)}


def test_the_icloud_credential_is_the_apple_id_and_the_password_in_its_file(tmp_path: Path):
    credentials = load_icloud_credentials(icloud_environ(tmp_path))

    assert (credentials.username, credentials.password) == (APPLE_ID, APP_PASSWORD)
    assert APP_PASSWORD not in repr(credentials)


def test_the_password_file_defaults_to_the_owners_configuration_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".config" / "pa").mkdir(parents=True)
    path = tmp_path / ".config" / "pa" / "icloud-app-password"
    path.write_text(APP_PASSWORD)
    path.chmod(0o600)

    credentials = load_icloud_credentials({"PA_ICLOUD_USERNAME": APPLE_ID})

    assert credentials.password == APP_PASSWORD


def _unset_username(environ: dict[str, str]) -> None:
    del environ["PA_ICLOUD_USERNAME"]


def _missing_file(environ: dict[str, str]) -> None:
    environ["PA_ICLOUD_PASSWORD_FILE"] = "/nonexistent/password"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_unset_username, "PA_ICLOUD_USERNAME is not set"),
        (_missing_file, "no app-specific password at /nonexistent/password"),
    ],
)
def test_a_missing_icloud_credential_is_refused(
    tmp_path: Path, change: Callable[[dict[str, str]], None], message: str
):
    environ = icloud_environ(tmp_path)
    change(environ)

    with pytest.raises(ConfigError, match=message) as refused:
        load_icloud_credentials(environ)

    assert APPLE_ID not in str(refused.value)


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604])
def test_a_password_file_others_can_read_is_refused(tmp_path: Path, mode: int):
    with pytest.raises(ConfigError, match="readable by others") as refused:
        load_icloud_credentials(icloud_environ(tmp_path, mode=mode))

    assert APP_PASSWORD not in str(refused.value)
    assert APPLE_ID not in str(refused.value)


def test_an_empty_password_file_is_refused(tmp_path: Path):
    with pytest.raises(ConfigError, match="is empty"):
        load_icloud_credentials(icloud_environ(tmp_path, password="  "))


def test_the_calendars_to_capture_are_named_comma_separated_with_spaces_kept_inside():
    environ = {"PA_ICLOUD_CALENDARS": " Home, Work ,Family Calendar,,Home"}

    assert load_capture_config(environ).icloud_calendars == ("Home", "Work", "Family Calendar")


def test_icloud_calendar_isnt_captured_until_its_calendars_are_named():
    assert load_capture_config({}).icloud_calendars == ()
    with pytest.raises(ConfigError, match="PA_ICLOUD_CALENDARS is not set"):
        load_icloud_calendars({})


def test_the_released_directory_is_beside_the_data_root_unless_configured(tmp_path: Path):
    data_root = DataRoot(tmp_path / "pa-home")

    assert load_released_directory(data_root, {}) == Path("~/.local/share/pa-released").expanduser()
    configured = load_released_directory(data_root, {"PA_RELEASED_DIR": str(tmp_path / "out")})
    assert configured == tmp_path / "out"


def test_a_released_directory_inside_the_data_root_is_refused(tmp_path: Path):
    data_root = DataRoot(tmp_path / "pa-home")

    with pytest.raises(ConfigError, match=r"PA_RELEASED_DIR .* must be apart"):
        load_released_directory(data_root, {"PA_RELEASED_DIR": str(data_root.path / "released")})


def test_the_diagnosticians_model_effort_turn_limit_and_timeout_are_configuration():
    configured = load_diagnostician_config(
        {
            "PA_DIAGNOSTICIAN_MODEL": " claude-fable-5-2 ",
            "PA_DIAGNOSTICIAN_EFFORT": "xhigh",
            "PA_DIAGNOSTICIAN_MAX_TURNS": "400",
            "PA_DIAGNOSTICIAN_TIMEOUT_SECONDS": "7200",
        }
    )

    assert configured == DiagnosticianConfig(
        model="claude-fable-5-2", effort="xhigh", max_turns=400, timeout_seconds=7200
    )
    # Unconfigured, a diagnosis runs on the librarian's model, at a higher effort.
    assert load_diagnostician_config({}) == DiagnosticianConfig(
        model="claude-opus-5-5", effort="high", max_turns=200, timeout_seconds=3600
    )


@pytest.mark.parametrize(
    "var, value",
    [
        ("PA_DIAGNOSTICIAN_MAX_TURNS", "0"),
        ("PA_DIAGNOSTICIAN_MAX_TURNS", "2.5"),
        ("PA_DIAGNOSTICIAN_TIMEOUT_SECONDS", "0"),
        ("PA_DIAGNOSTICIAN_TIMEOUT_SECONDS", "an hour"),
    ],
)
def test_a_diagnosticians_turn_limit_or_timeout_that_isnt_one_is_refused(var: str, value: str):
    with pytest.raises(ConfigError, match=f"{var} must be a "):
        load_diagnostician_config({var: value})


def test_the_research_steps_cap_and_the_workers_session_are_configuration():
    configured = load_research_config(
        {
            "PA_RESEARCH_QUESTIONS_PER_NIGHT": "2",
            "PA_RESEARCH_MODEL": " claude-sonnet-5-5 ",
            "PA_RESEARCH_EFFORT": "low",
            "PA_RESEARCH_MAX_TURNS": "6",
            "PA_RESEARCH_TIMEOUT_SECONDS": "120",
            "PA_RESEARCH_COMMAND": "/opt/pa/research-sandbox.sh claude",
            "PA_RESEARCH_REUSE_DAYS": "3",
        }
    )

    assert configured == ResearchConfig(
        questions_per_night=2,
        model="claude-sonnet-5-5",
        effort="low",
        max_turns=6,
        timeout_seconds=120,
        command=("/opt/pa/research-sandbox.sh", "claude"),
        reuse_days=3,
    )
    # Unconfigured: 5 a night, on Haiku at its default effort, in 8 turns and 5 minutes, and
    # an answer in the log used for 7 days.
    assert load_research_config({}) == ResearchConfig(
        questions_per_night=5,
        model="claude-haiku-5-5",
        effort=None,
        max_turns=8,
        timeout_seconds=300,
        command=None,
        reuse_days=7,
    )
    # 0 turns lookups off.
    assert load_research_config({"PA_RESEARCH_QUESTIONS_PER_NIGHT": "0"}).questions_per_night == 0


@pytest.mark.parametrize(
    "var, value",
    [
        ("PA_RESEARCH_QUESTIONS_PER_NIGHT", "-1"),
        ("PA_RESEARCH_QUESTIONS_PER_NIGHT", "five"),
        ("PA_RESEARCH_MAX_TURNS", "0"),
        ("PA_RESEARCH_MAX_TURNS", "2.5"),
        ("PA_RESEARCH_TIMEOUT_SECONDS", "0"),
        ("PA_RESEARCH_TIMEOUT_SECONDS", "five minutes"),
        ("PA_RESEARCH_REUSE_DAYS", "0"),
        ("PA_RESEARCH_REUSE_DAYS", "a week"),
    ],
)
def test_a_research_cap_turn_limit_or_timeout_that_isnt_one_is_refused(var: str, value: str):
    with pytest.raises(ConfigError, match=f"{var} must be a "):
        load_research_config({var: value})
