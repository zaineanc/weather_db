"""
schedule_setup.py - schedule logic and the Task Scheduler XML it generates.

No test creates, changes or removes a real scheduled task: schtasks and the
task lookup are replaced with fakes, and any unexpected schtasks call fails.
"""

import datetime
import xml.etree.ElementTree as ET

import pytest

from control import schedule_setup as ss

NS = {"t": ss.TASK_NS}
MONDAY_OCT_5 = datetime.date(2026, 10, 5)


@pytest.fixture(autouse=True)
def no_real_task_changes(monkeypatch):
    """Record schtasks calls instead of making them; fake the user and task lookup."""
    calls = []
    monkeypatch.setattr(ss, "_schtasks", lambda *args: calls.append(args) or True)
    monkeypatch.setattr(ss, "register", lambda xml: calls.append(("/Create", xml)) or True)
    monkeypatch.setattr(ss, "current_user", lambda: ("AzureAD\\Tester", "S-1-12-1-1"))
    monkeypatch.setattr(ss, "find_tasks", lambda: [])
    return calls


def _answers(monkeypatch, *answers, confirm=True):
    it = iter(answers)
    monkeypatch.setattr("builtins.input", lambda prompt: next(it))
    monkeypatch.setattr(ss, "_confirm", lambda question: confirm)


def _xml(schedule=ss.DEFAULT, today=MONDAY_OCT_5):
    return ET.fromstring(ss.build_task_xml(schedule, "S-1-12-1-1", today=today).split("\n", 1)[1])


# Parsing and timing

@pytest.mark.parametrize("text, expected", [("10", (10, 0)), ("9:30", (9, 30)), (" 14:05 ", (14, 5))])
def test_parse_time(text, expected):
    assert ss.parse_time(text) == expected


@pytest.mark.parametrize("text", ["", "25:00", "10:60", "ten", "10;30"])
def test_parse_time_rejects(text):
    with pytest.raises(ValueError):
        ss.parse_time(text)


@pytest.mark.parametrize("text, expected", [("tue", "Tuesday"), ("Friday", "Friday"), ("MO", "Monday")])
def test_parse_weekday(text, expected):
    assert ss.parse_weekday(text) == expected


@pytest.mark.parametrize("text", ["saturday", "sun", "t", "xyz"])
def test_parse_weekday_rejects(text):
    with pytest.raises(ValueError):
        ss.parse_weekday(text)


def test_office_hours():
    assert ss.in_office_hours(10, 0) and ss.in_office_hours(7, 0) and ss.in_office_hours(18, 0)
    assert not ss.in_office_hours(2, 0) and not ss.in_office_hours(18, 1) and not ss.in_office_hours(6, 59)


def test_default_is_first_tuesday_in_office_hours():
    assert (ss.DEFAULT.kind, ss.DEFAULT.weekday) == ("weekday", "Tuesday")
    assert ss.in_office_hours(ss.DEFAULT.hour, ss.DEFAULT.minute)
    assert ss.DEFAULT.catch_up


@pytest.mark.parametrize("today, schedule, expected", [
    (MONDAY_OCT_5, ss.DEFAULT, "2026-10-06 10:00"),                      # first Tuesday is tomorrow
    (datetime.date(2026, 10, 6), ss.DEFAULT, "2026-11-03 10:00"),        # never the same day
    (MONDAY_OCT_5, ss.Schedule("day", day=1, hour=9), "2026-11-01 09:00"),
    (datetime.date(2026, 12, 20), ss.Schedule("day", day=3), "2027-01-03 10:00"),
    (datetime.date(2026, 12, 20), ss.Schedule("weekday", "Friday"), "2027-01-01 10:00"),
])
def test_next_run(today, schedule, expected):
    assert f"{ss.next_run(schedule, today):%Y-%m-%d %H:%M}" == expected


# Generated task definition

def test_weekday_trigger():
    trigger = _xml().find("t:Triggers/t:CalendarTrigger", NS)
    assert trigger.find("t:StartBoundary", NS).text == "2026-10-06T10:00:00"
    by = trigger.find("t:ScheduleByMonthDayOfWeek", NS)
    assert [w.text for w in by.findall("t:Weeks/t:Week", NS)] == ["1"]
    assert by.find("t:DaysOfWeek/t:Tuesday", NS) is not None
    assert len(by.find("t:Months", NS)) == 12


def test_day_of_month_trigger():
    by = _xml(ss.Schedule("day", day=3, hour=11, minute=30)).find(
        "t:Triggers/t:CalendarTrigger/t:ScheduleByMonth", NS)
    assert [d.text for d in by.findall("t:DaysOfMonth/t:Day", NS)] == ["3"]
    assert len(by.find("t:Months", NS)) == 12


def test_task_starts_no_earlier_than_tomorrow():
    """So saving the schedule can't immediately start a production run."""
    start = _xml().find("t:Triggers/t:CalendarTrigger/t:StartBoundary", NS).text
    assert datetime.datetime.fromisoformat(start).date() > MONDAY_OCT_5


def test_runs_only_while_logged_in_without_a_stored_password():
    principal = _xml().find("t:Principals/t:Principal", NS)
    assert principal.find("t:LogonType", NS).text == "InteractiveToken"
    assert principal.find("t:RunLevel", NS).text == "LeastPrivilege"
    assert principal.find("t:UserId", NS).text == "S-1-12-1-1"


def test_settings():
    settings = _xml().find("t:Settings", NS)
    value = lambda tag: settings.find(f"t:{tag}", NS).text
    assert value("StartWhenAvailable") == "true"
    assert value("MultipleInstancesPolicy") == "IgnoreNew"
    assert value("DisallowStartIfOnBatteries") == "false"
    assert value("StopIfGoingOnBatteries") == "false"
    assert value("WakeToRun") == "false"
    assert value("ExecutionTimeLimit") == "PT2H"
    no_catch_up = _xml(ss.Schedule(catch_up=False)).find("t:Settings/t:StartWhenAvailable", NS)
    assert no_catch_up.text == "false"


def test_action_runs_this_projects_run_monthly():
    action = _xml().find("t:Actions/t:Exec", NS)
    assert action.find("t:Command", NS).text == "cmd.exe"
    assert action.find("t:Arguments", NS).text == f'/c "{ss.PROJECT_DIR / "run_monthly.bat"}"'
    assert action.find("t:WorkingDirectory", NS).text == str(ss.PROJECT_DIR)
    assert (ss.PROJECT_DIR / "run_monthly.bat").exists()


def test_xml_declares_utf16_for_schtasks():
    assert ss.build_task_xml(ss.DEFAULT, "S-1").startswith('<?xml version="1.0" encoding="UTF-16"?>')


# Interactive flows (nothing real is changed)

def test_guided_setup_with_defaults_saves_one_task(monkeypatch, no_real_task_changes):
    _answers(monkeypatch, "", "", "", "")            # accept every default
    assert ss.setup() == 0
    assert [c[0] for c in no_real_task_changes] == ["/Create"]
    assert "<Tuesday />" in no_real_task_changes[0][1]


def test_declined_setup_changes_nothing(monkeypatch, no_real_task_changes):
    _answers(monkeypatch, "2", "15", "13:00", "n", confirm=False)
    assert ss.setup() == 1
    assert no_real_task_changes == []


def test_cancelled_prompt_changes_nothing(monkeypatch, no_real_task_changes):
    def eof(prompt):
        raise EOFError
    monkeypatch.setattr("builtins.input", eof)
    assert ss.setup() == 1
    assert no_real_task_changes == []


def test_off_hours_time_needs_a_second_confirmation(monkeypatch):
    asked = []
    it = iter(["1", "Tuesday", "02:00", "11:00", "y"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(it))
    monkeypatch.setattr(ss, "_confirm", lambda q: asked.append(q) or False)  # refuse 02:00
    schedule = ss.ask_schedule()
    assert (schedule.hour, schedule.minute) == (11, 0)
    assert len(asked) == 1 and asked[0].startswith("Keep this time anyway?")


def test_setup_replaces_other_tasks_that_run_the_pipeline(monkeypatch, no_real_task_changes):
    monkeypatch.setattr(ss, "find_tasks", lambda: [
        {"FullName": "\\weather_db monthly"}, {"FullName": "\\Old\\weather run"}])
    _answers(monkeypatch, "", "", "", "")
    assert ss.setup() == 0
    assert [c[0] for c in no_real_task_changes] == ["/Create", "/Delete"]
    assert no_real_task_changes[1][1:] == ("/TN", "\\Old\\weather run", "/F")


def test_failed_create_leaves_other_tasks_alone(monkeypatch, no_real_task_changes):
    monkeypatch.setattr(ss, "register", lambda xml: False)
    monkeypatch.setattr(ss, "find_tasks", lambda: [{"FullName": "\\Old\\weather run"}])
    _answers(monkeypatch, "", "", "", "")
    assert ss.setup() == 1
    assert no_real_task_changes == []


@pytest.mark.parametrize("enabled, state, flag", [(False, "Ready", "/DISABLE"),
                                                  (True, "Disabled", "/ENABLE")])
def test_pause_and_resume(monkeypatch, no_real_task_changes, enabled, state, flag):
    monkeypatch.setattr(ss, "find_tasks", lambda: [{"FullName": "\\weather_db monthly", "State": state}])
    monkeypatch.setattr(ss, "_confirm", lambda q: True)
    assert ss.set_enabled(enabled) == 0
    assert no_real_task_changes == [("/Change", "/TN", "\\weather_db monthly", flag)]


@pytest.mark.parametrize("enabled, state, message", [(False, "Disabled", "already paused"),
                                                     (True, "Ready", "already active")])
def test_pause_or_resume_when_already_in_that_state(monkeypatch, capsys, no_real_task_changes,
                                                    enabled, state, message):
    monkeypatch.setattr(ss, "find_tasks", lambda: [{"FullName": "\\weather_db monthly", "State": state}])
    monkeypatch.setattr(ss, "_confirm", lambda q: pytest.fail("should not ask"))
    assert ss.set_enabled(enabled) == 0
    assert message in capsys.readouterr().out
    assert no_real_task_changes == []


@pytest.mark.parametrize("action", [lambda: ss.set_enabled(False), ss.remove])
def test_warns_that_pause_or_remove_does_not_stop_a_running_run(monkeypatch, capsys, action):
    monkeypatch.setattr(ss, "find_tasks", lambda: [{"FullName": "\\weather_db monthly", "State": "Running"}])
    monkeypatch.setattr(ss, "_confirm", lambda q: False)
    action()
    assert "doesn't stop it" in capsys.readouterr().out


def test_remove_needs_confirmation(monkeypatch, no_real_task_changes):
    monkeypatch.setattr(ss, "find_tasks", lambda: [{"FullName": "\\weather_db monthly"}])
    monkeypatch.setattr(ss, "_confirm", lambda q: False)
    assert ss.remove() == 1
    assert no_real_task_changes == []


def test_main_menu_offers_the_schedule():
    from control import pipeline_control
    assert "5  Monthly schedule" in pipeline_control.MENU


# Edge cases and bad input

@pytest.mark.parametrize("text, expected", [
    ("10am", (10, 0)), ("2:30 pm", (14, 30)), ("12am", (0, 0)), ("12pm", (12, 0)),
    ("14.30", (14, 30)), ("9 a.m.", (9, 0)), ("11:15PM", (23, 15)),
])
def test_parse_time_accepts_common_formats(text, expected):
    assert ss.parse_time(text) == expected


@pytest.mark.parametrize("text", ["13pm", "0am", "10 m", "1430", "10:5", "-1", "10:00:00"])
def test_parse_time_rejects_odd_formats(text):
    with pytest.raises(ValueError):
        ss.parse_time(text)


def test_weekend_gets_a_clear_explanation():
    with pytest.raises(ValueError, match="weekends"):
        ss.parse_weekday("sat")


@pytest.mark.parametrize("text, expected", [("3", 3), ("03", 3), ("3rd", 3), ("21st", 21), (" 28 ", 28)])
def test_parse_day(text, expected):
    assert ss.parse_day(text) == expected


@pytest.mark.parametrize("text", ["0", "29", "31", "x", "-1", "3.5", "1 2"])
def test_parse_day_rejects(text):
    with pytest.raises(ValueError):
        ss.parse_day(text)


@pytest.mark.parametrize("text, expected", [("y", True), ("YES", True), (" n ", False), ("No", False)])
def test_parse_yes_no(text, expected):
    assert ss.parse_yes_no(text) is expected


@pytest.mark.parametrize("text", ["maybe", "yep", "0", "ja"])
def test_parse_yes_no_rejects(text):
    with pytest.raises(ValueError):
        ss.parse_yes_no(text)


def test_every_question_re_asks_after_a_bad_answer(monkeypatch):
    answers = iter(["3", "1.", "saturday", "tue", "25:00", "10am", "maybe", "n"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert ss.ask_schedule() == ss.Schedule("weekday", "Tuesday", 1, 10, 0, catch_up=False)
    assert next(answers, None) is None


def test_day_of_month_path_re_asks(monkeypatch):
    answers = iter(["2", "31", "3rd", "", "y"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    schedule = ss.ask_schedule()
    assert (schedule.kind, schedule.day, schedule.hour) == ("day", 3, 10)


@pytest.mark.parametrize("broken", ["find_tasks", "current_user"])
def test_setup_stops_safely_when_windows_lookups_fail(monkeypatch, capsys, no_real_task_changes, broken):
    def fail():
        raise OSError("simulated")
    monkeypatch.setattr(ss, broken, fail)
    monkeypatch.setattr(ss, "_confirm", lambda q: pytest.fail("should not ask"))
    assert ss.setup(ss.DEFAULT) == 1
    assert "nothing was changed" in capsys.readouterr().out.lower()
    assert no_real_task_changes == []


def test_paused_schedule_shows_no_next_run(monkeypatch, capsys):
    monkeypatch.setattr(ss, "find_tasks", lambda: [{
        "FullName": "\\weather_db monthly", "State": "Disabled", "Description": "",
        "NextRun": "Mon 2026-11-02 10:00", "LastRun": None, "LastResult": 267011}])
    ss.show()
    out = capsys.readouterr().out
    assert "PAUSED" in out and "2026-11-02" not in out


def test_show_reports_a_failed_lookup(monkeypatch, capsys):
    def fail():
        raise OSError("simulated")
    monkeypatch.setattr(ss, "find_tasks", fail)
    assert ss.show() == 1
    assert "Could not read Task Scheduler" in capsys.readouterr().out


def test_schedule_menu_handles_bad_input_and_enter(monkeypatch, capsys, no_real_task_changes):
    answers = iter(["", "x", "Pause", "4.", "b"])     # Enter must not leave the menu
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert ss.menu() == 0
    assert next(answers, None) is None
    out = capsys.readouterr().out
    assert "Unknown choice 'x'" in out
    assert "No schedule to change" in out and "No schedule to remove" in out
    assert no_real_task_changes == []


def test_schedule_menu_survives_an_error_in_an_action(monkeypatch, capsys):
    answers = iter(["1", "b"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(ss, "setup", lambda: 1 / 0)
    assert ss.menu() == 0
    assert "Something went wrong: ZeroDivisionError" in capsys.readouterr().out
