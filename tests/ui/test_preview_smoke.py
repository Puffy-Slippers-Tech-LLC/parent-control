"""Functional smoke coverage for each GTK preview surface through public IDs."""

from __future__ import annotations

import hashlib
import json
import re

import pytest
from tests.support.events import read_events
from tests.support.gui_blocks import select_allowance


pytestmark = pytest.mark.ui


def start_parent(launch_ui, ui, wait, *, launcher="parent_component_preview",
                 scenario="normal", events_path=None, loading_release=None,
                 complete_language_setup=True, language="en"):
    # These cases exercise management after language setup. Script the saved
    # language so immediate error reports cannot race an unrelated first-run
    # chooser; first-run save/cancel coverage belongs to language_settings.
    environment = {"ONPC_PARENT_COMPONENT_SCENARIO": scenario,
                   "ONPC_LANGUAGE_INITIAL": language}
    if events_path is not None:
        environment["ONPC_PARENT_COMPONENT_EVENTS_PATH"] = str(events_path)
    if loading_release is not None:
        environment["ONPC_PARENT_COMPONENT_LOADING_RELEASE"] = str(loading_release)
    launch_ui(launcher, environment_overrides=environment, wait_for_application=False,
              complete_language_setup=complete_language_setup)
    wait(lambda: ui.find("parent-window") is not None, "Parent publishes its window ID")
    return ui


def wait_parent_ready(ui, wait):
    wait(lambda: ui.state("parent-screen-limit-toggle", ui.api.StateType.SENSITIVE),
         "Parent screen-time controls load")


def remaining_time_explanation(daily, grant, total, grant_state="", *, daily_state=""):
    lines = ("Daily allowance left", daily_state, daily, "+", "One-time grant left", grant_state,
             grant, "=", "Total time left", total)
    return "\n".join(filter(None, lines))


def test_parent_opens_main_shell_before_startup_check_completes(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    release = tmp_path / "startup-release"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="startup-loading", loading_release=release,
                      complete_language_setup=False)
    try:
        assert len(ui.find_all("parent-window")) == 1
        assert not ui.find_all("parent-startup-window")
        for panel in ("header", "actions", "navigation", "account", "screen"):
            assert ui.getValue(f"parent-{panel}-panel") == "blank"
        for control in ("parent-child-selector", "parent-screen-limit-toggle",
                        "parent-daily-limit-selector", "parent-time-remaining"):
            assert not ui.showing(control)
    finally:
        release.touch()
    wait_parent_ready(ui, wait_for_accessible_state)
    for panel in ("header", "actions", "navigation", "account", "screen"):
        assert ui.getValue(f"parent-{panel}-panel") == "content"
    assert ui.text("parent-time-remaining") == "47m"
    assert len(ui.find_all("parent-window")) == 1
    assert not ui.find_all("parent-startup-window")


def test_parent_reports_partial_app_limits_and_remains_usable(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="policy-warning", events_path=tmp_path / "policy-events.jsonl")
    wait_for_accessible_state(lambda: ui.showing("feedback-dialog"),
                              "the normal error report opens for the omitted rule")
    ui.activate("feedback-close")
    wait_for_accessible_state(lambda: ui.absent("feedback-dialog", within="parent-window"),
                              "closing the report keeps the Parent window open")
    wait_parent_ready(ui, wait_for_accessible_state)
    assert "may be unrestricted" in ui.text("parent-policy-warning")
    assert "Affected apps:" in ui.text("parent-policy-warning")
    select_allowance(ui, (45,))
    # The menu button's accessible name is the stable description "Daily time
    # allowance", not its child label. Observe the component's committed value.
    wait_for_accessible_state(
        lambda: any(record["event"] == "set_parent_control"
                    and record["daily_limit_minutes"] == 45
                    for record in read_events(tmp_path / "policy-events.jsonl")),
        "the unaffected daily allowance saves",
    )
    wait_for_accessible_state(
        lambda: ui.state("parent-daily-limit-selector", ui.api.StateType.SENSITIVE),
        "saving completes and controls are usable again",
    )
    ui.activate("parent-screen-limit-toggle")
    wait_for_accessible_state(
        lambda: not ui.state("parent-screen-limit-toggle", ui.api.StateType.CHECKED)
                and ui.state("parent-screen-limit-toggle", ui.api.StateType.SENSITIVE),
        "another setting changes and remains usable after its save",
    )
    wait_for_accessible_state(
        lambda: ui.absent("feedback-dialog", within="parent-window"),
        "the unchanged policy warning does not reopen the error report",
    )
    assert "may be unrestricted" in ui.text("parent-policy-warning")


@pytest.mark.parametrize("scenario", ("fedora-kde", "fedora-workstation"))
def test_parent_fedora_sign_in_advice_and_support_notice(
        launch_ui, automation, wait_for_accessible_state, scenario):
    ui = start_parent(launch_ui, automation, wait_for_accessible_state, scenario=scenario)
    wait_parent_ready(ui, wait_for_accessible_state)
    advice = ui.text("parent-screen-limit-gnome-only-notice")
    assert "must use the sign-in screen each time" in advice
    if scenario == "fedora-kde":
        assert "only to KDE Plasma." in advice and "choose KDE Plasma once at sign-in" in advice
        assert ui.text("parent-platform-notice-title") == "Fedora KDE 44 — Experimental Compatibility"
    else:
        assert "only to GNOME." in advice and "Plasma" not in advice
        assert ui.absent("parent-platform-notice-title", within="parent-window")


@pytest.mark.parametrize("launcher", ("parent_preview", "parent_component_preview"))
def test_parent_loads_management_controls_and_switches_child(
        launch_ui, automation, wait_for_accessible_state, launcher):
    ui = start_parent(launch_ui, automation, wait_for_accessible_state, launcher=launcher)
    wait_parent_ready(ui, wait_for_accessible_state)
    assert set(ui.getChoices("parent-child-selector")) == {'1001', '1002'}
    ui.setValue("parent-child-selector", "1002")
    wait_for_accessible_state(lambda: ui.showing("parent-child-selected-1002"),
                              "selected child is published by UID")
    assert ui.getValue("parent-child-selector") == "1002"



@pytest.mark.parametrize("scenario", ("normal", "no-users"))
def test_parent_child_account_info_bubble(
        launch_ui, automation, wait_for_accessible_state, scenario):
    ui = start_parent(launch_ui, automation, wait_for_accessible_state, scenario=scenario)
    wait_for_accessible_state(lambda: ui.showing("parent-language-ready"),
                              "Parent finishes language setup")
    assert not ui.showing("parent-child-account-info-popover")
    ui.activate("parent-child-account-info")
    wait_for_accessible_state(lambda: ui.showing("parent-child-account-info-text"),
                              "account eligibility bubble opens")
    assert ui.text("parent-child-account-info-text") == (
        "Only non-admin accounts can be managed."
    )
    assert ui.getValue("parent-child-account-info") is True
    ui.setValue("parent-child-account-info", False)
    wait_for_accessible_state(lambda: not ui.showing("parent-child-account-info-popover"),
                              "account eligibility bubble closes")
    ui.setValue("parent-child-account-info", True)
    wait_for_accessible_state(lambda: ui.showing("parent-child-account-info-text"),
                              "API reopens the account eligibility bubble")
    ui.activate("parent-child-account-info")
    wait_for_accessible_state(lambda: not ui.showing("parent-child-account-info-popover"),
                              "a second activation dismisses the bubble")
    assert ui.getValue("parent-child-account-info") is False


def test_parent_daily_allowance_custom_then_preset_saves(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    events = tmp_path / "allowance-events.jsonl"

    def saved_allowances():
        return [record["daily_limit_minutes"] for record in read_events(events)
                if record["event"] == "set_parent_control"]

    ui = start_parent(launch_ui, automation, wait_for_accessible_state, events_path=events)
    wait_parent_ready(ui, wait_for_accessible_state)
    select_allowance(ui, ('custom',))
    ui.setText("parent-custom-daily-limit", "91")
    # The controls can still be ready while the custom autosave is debouncing.
    wait_for_accessible_state(lambda: 91 in saved_allowances(), "custom allowance saves")
    wait_parent_ready(ui, wait_for_accessible_state)
    select_allowance(ui, (45,))
    wait_for_accessible_state(lambda: 45 in saved_allowances(), "preset allowance saves")
    assert saved_allowances()[-2:] == [91, 45]


@pytest.mark.parametrize("scenario", ("denied", "unavailable"))
def test_parent_failed_discovery_disables_management_until_report_closes(
        launch_ui, automation, wait_for_accessible_state, scenario):
    process, _log = launch_ui(
        "parent_component_preview",
        environment_overrides={"ONPC_PARENT_COMPONENT_SCENARIO": scenario},
        wait_for_application=False,
        complete_language_setup=False,
    )
    ui = automation
    wait_for_accessible_state(lambda: ui.showing("feedback-dialog"),
                              "startup feedback opens")
    assert not ui.showing("language-dialog")
    evidence = {}
    for identity in ("parent-child-selector", "parent-screen-limit-toggle", "parent-revoke-button"):
        node = ui.target(identity)
        snapshot = node.element.snapshot()
        evidence[identity] = {key: snapshot[key] for key in (
            'id', 'surface_id', 'parent_id', 'visible', 'enabled')}
    diagnostic = _log.with_name("parent-failed-discovery-public-state.json")
    diagnostic.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print("Failed-discovery public states:", diagnostic)
    for identity in ("parent-child-selector", "parent-screen-limit-toggle",
                     "parent-revoke-button"):
        assert not ui.state(identity, ui.api.StateType.SENSITIVE)
    ui.activate("feedback-close")
    assert process.wait(timeout=5) == 0


def test_parent_no_child_message_is_explicit(
        launch_ui, automation, wait_for_accessible_state):
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="no-users")
    wait_for_accessible_state(lambda: ui.showing("parent-no-users-message"),
                              "empty-account explanation is shown")
    assert ui.text("parent-no-users-message") == (
        "No interactive non-administrator account was found."
    )


def test_parent_loading_state_disables_conflicting_controls(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    events_path = tmp_path / "loading-events.jsonl"
    release = tmp_path / "loading-release"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="loading", events_path=events_path, loading_release=release)
    evidence = {
        "events_before_public_read": read_events(events_path),
        "toggle_sensitive": ui.state("parent-screen-limit-toggle", ui.api.StateType.SENSITIVE),
        "allowance_sensitive": ui.state("parent-daily-limit-selector", ui.api.StateType.SENSITIVE),
        "events_after_public_read": read_events(events_path),
    }
    diagnostic = tmp_path / "loading-public-state.json"
    diagnostic.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print("Loading public state:", diagnostic)
    try:
        assert not ui.state("parent-screen-limit-toggle", ui.api.StateType.SENSITIVE)
        assert not ui.state("parent-daily-limit-selector", ui.api.StateType.SENSITIVE)
        assert ui.getValue("parent-screen-panel") == "blank"
        assert not ui.showing("parent-screen-limit-toggle")
        assert not ui.showing("parent-daily-limit-selector")
    finally:
        release.touch()
    wait_parent_ready(ui, wait_for_accessible_state)
    wait_for_accessible_state(
        lambda: ui.state("parent-daily-limit-selector", ui.api.StateType.SENSITIVE),
        "daily allowance loads",
    )


def test_parent_time_status_retries(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    path = tmp_path / "status-events.jsonl"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="status-retries", events_path=path)
    wait_for_accessible_state(lambda: ui.text("parent-time-remaining") == "47m",
                              "remaining time loads after retries")
    wait_for_accessible_state(
        lambda: sum(record["event"] == "get_screen_time_status"
                    for record in read_events(path)) == 3,
        "two failed attempts followed by successful retry",
    )


@pytest.mark.parametrize("scenario, detail, can_revoke", (
    ("status-busy", "Time controls are busy.", False),
    ("status-unavailable", "Time status unavailable", False),
    ("status-recovery", "Updating approved time…", True),
))
def test_parent_time_status_reports_unavailable_and_can_retry(
        launch_ui, automation, wait_for_accessible_state, tmp_path, scenario, detail, can_revoke):
    release = tmp_path / "status-release"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario=scenario, loading_release=release)
    # Window activation can start another read. The unit tests check the backoff.
    wait_for_accessible_state(
        lambda: ui.showing("parent-time-retry"),
        "remaining time can be retried after bounded automatic attempts",
    )
    assert ui.text("parent-time-remaining") == "Unavailable"
    assert detail in ui.getText("parent-time-status")
    assert detail in ui.target("parent-time-status").get_description()
    assert ui.target("parent-time-retry").snapshot()["parent_id"] == "parent-time-status"
    assert ui.state("parent-revoke-button", ui.api.StateType.SENSITIVE) is can_revoke
    assert not ui.showing("feedback-dialog")
    release.touch()
    ui.activate("parent-time-retry")
    wait_for_accessible_state(
        lambda: ui.text("parent-time-remaining") == "47m" and
        "Time left for today" in ui.getText("parent-time-status") and not ui.showing("parent-time-retry"),
        "retry restores both balances",
    )


def test_parent_ignores_time_status_for_previously_selected_child(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    path = tmp_path / "status-events.jsonl"
    release = tmp_path / "status-release"
    next_release = release.with_suffix(".next")
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="status-stale-child", events_path=path, loading_release=release)

    def status_requested(uid):
        return any(event["event"] == "get_screen_time_status" and event["uid"] == uid
                   for event in read_events(path))

    try:
        wait_for_accessible_state(lambda: status_requested(1001),
                                  "first child's status request is held")
        ui.setValue("parent-child-selector", "1002")
        release.touch()
        wait_for_accessible_state(lambda: status_requested(1002),
                                  "second child's status request starts after the late reply")
        assert not ui.showing("parent-time-remaining")
        assert not ui.state("parent-revoke-button", ui.api.StateType.SENSITIVE)
    finally:
        release.touch()
        next_release.touch()
    wait_for_accessible_state(
        lambda: ui.showing("parent-time-remaining") and ui.text("parent-time-remaining") == "47m",
        "only the selected child's balance is displayed",
    )
    assert "Timer paused" not in ui.text("parent-time-explanation")


@pytest.mark.parametrize("succeeds", (True, False), ids=("cleared", "failed"))
def test_parent_can_revoke_saved_only_time(
        launch_ui, automation, wait_for_accessible_state, tmp_path, succeeds):
    release = tmp_path / "revoke-release"
    path = tmp_path / "status-events.jsonl"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="saved-only" if succeeds else "saved-revoke-fails",
                      events_path=path, loading_release=release)
    wait_for_accessible_state(lambda: ui.state("parent-revoke-button", ui.api.StateType.SENSITIVE),
                              "saved time enables Revoke")
    assert ui.text("parent-time-remaining") == "8m"
    assert "The child can start this time later." in ui.getText("parent-time-status")
    assert "One-time grant left\nTimer paused\n8m" in ui.text("parent-time-explanation")
    soft_blocks = "parent-time-soft-blocks-status"
    assert (ui.text(soft_blocks), ui.getValue(soft_blocks)) == ("Soft blocked apps allowed for 8m", 480)
    ui.activate("parent-revoke-button")
    wait_for_accessible_state(lambda: ui.showing("parent-revoke-dialog"),
                              "existing confirmation is shown")
    assert ui.text("parent-revoke-saved-warning") == "This also clears saved time."
    ui.activate("parent-revoke-confirm")
    if succeeds:
        try:
            wait_for_accessible_state(
                lambda: any(event["event"] == "revoke_one_time_grant" and event["uid"] == 1001
                            for event in read_events(path)),
                "confirmed revoke is pending for the selected child",
            )
            assert ui.text("parent-time-remaining") == "Loading…"
            assert not ui.showing(soft_blocks)
            assert not ui.state("parent-revoke-button", ui.api.StateType.SENSITIVE)
        finally:
            release.touch()
        wait_for_accessible_state(lambda: ui.text("parent-time-remaining") == "0m",
                                  "revocation refreshes the saved balance")
        assert "Timer paused" not in ui.text("parent-time-explanation")
        assert (ui.text(soft_blocks), ui.getValue(soft_blocks)) == ("Soft blocked apps not allowed", 0)
        assert not ui.state("parent-revoke-button", ui.api.StateType.SENSITIVE)
    else:
        wait_for_accessible_state(lambda: ui.showing("feedback-dialog"),
                                  "the failed revoke opens the usual error report")
        ui.activate("feedback-close")
        wait_for_accessible_state(
            lambda: ui.text("parent-time-remaining") == "8m" and
            ui.state("parent-revoke-button", ui.api.StateType.SENSITIVE),
            "the refreshed saved balance can still be revoked",
        )


def test_parent_zero_balance_keeps_revoke_unavailable_with_limits_on_and_off(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    path = tmp_path / 'zero-balance-events.jsonl'
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario='zero-total', events_path=path)
    wait_parent_ready(ui, wait_for_accessible_state)
    wait_for_accessible_state(lambda: ui.text('parent-time-remaining') == '0m',
                              'the zero balance is loaded')
    assert ui.text('parent-time-explanation') == remaining_time_explanation('0m', '0m', '0m')
    assert ui.state('parent-screen-limit-toggle', ui.api.StateType.CHECKED)
    assert not ui.state('parent-revoke-button', ui.api.StateType.SENSITIVE)
    ui.activate('parent-screen-limit-toggle')
    wait_for_accessible_state(
        lambda: not ui.state('parent-screen-limit-toggle', ui.api.StateType.CHECKED)
                and ui.state('parent-screen-limit-toggle', ui.api.StateType.SENSITIVE),
        'the disabled screen limit saves')
    assert not ui.state('parent-revoke-button', ui.api.StateType.SENSITIVE)
    saves = [record for record in read_events(path) if record['event'] == 'set_parent_control']
    assert saves == [{'daily_limit_minutes': 0, 'enabled': False,
                      'event': 'set_parent_control', 'uid': 1001}]
    assert not any(record['event'] == 'revoke_one_time_grant' for record in read_events(path))


@pytest.mark.parametrize("scenario", ("normal", "save-fails"))
def test_parent_screen_time_change_saves_or_restores(
        launch_ui, automation, wait_for_accessible_state, tmp_path, scenario):
    path = tmp_path / f"{scenario}.jsonl"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario=scenario, events_path=path)
    wait_parent_ready(ui, wait_for_accessible_state)
    assert ui.state("parent-screen-limit-toggle", ui.api.StateType.CHECKED)
    ui.activate("parent-screen-limit-toggle")
    wait_for_accessible_state(
        lambda: any(record["event"] == "set_parent_control"
                    for record in read_events(path)),
        "screen-time change reaches broker",
    )
    if scenario == "normal":
        records = [record for record in read_events(path)
                   if record["event"] == "set_parent_control"]
        assert records == [{"daily_limit_minutes": 90, "enabled": False,
                            "event": "set_parent_control", "uid": 1001}]
    else:
        wait_for_accessible_state(
            lambda: ui.state("parent-screen-limit-toggle", ui.api.StateType.CHECKED),
            "failed save restores confirmed value",
        )


def test_parent_representative_daily_presets_through_installed_reader(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD
    from tests.support.gui_blocks import select_allowance
    from tests.e2e.allowance_values import REPRESENTATIVE_PRESETS

    path = tmp_path / "daily-presets.jsonl"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      events_path=path)
    wait_parent_ready(ui, wait_for_accessible_state)
    reader = AccessibleUI(
        ui.api, timeout=10, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001},
        dispatch=lambda: GLib.MainContext.default().iteration(False),
    )
    for minutes in (15, *REPRESENTATIVE_PRESETS, 15):
        select_allowance(reader, (minutes,), child=CHILD)
        assert reader.allowance_preset(CHILD, minutes, action='read') == {
            'minutes': minutes, 'saved': True}
        wait_for_accessible_state(
            lambda: [record['daily_limit_minutes'] for record in read_events(path)
                     if record['event'] == 'set_parent_control'][-1:] == [minutes],
            f"preset {minutes} independently committed")



def test_parent_daily_preset_and_custom_limit_autosave(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD
    path = tmp_path / "daily-limit-events.jsonl"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="custom-limit", events_path=path)
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.setText("parent-custom-daily-limit", "74")
    wait_for_accessible_state(
        lambda: any(record["event"] == "set_parent_control"
                    and record["daily_limit_minutes"] == 74
                    for record in read_events(path)),
        "custom allowance saves",
    )
    select_allowance(ui, (45,))
    wait_for_accessible_state(
        lambda: any(record["event"] == "set_parent_control"
                    and record["daily_limit_minutes"] == 45
                    for record in read_events(path)),
        "preset allowance saves",
    )
    reader = AccessibleUI(
        ui.api, timeout=10, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001},
        dispatch=lambda: GLib.MainContext.default().iteration(False),
    )
    for minutes in (0, 15):
        for action in ('select', 'read'):
            assert reader.allowance_preset(CHILD, minutes, action=action) == {
                'minutes': minutes, 'saved': True}
        wait_for_accessible_state(
            lambda: any(record["event"] == "set_parent_control"
                        and record["daily_limit_minutes"] == minutes
                        for record in read_events(path)), "ordinary preset saves")
    # Exercise zero and the ordinary validation action; recovery below checks
    # the minimum positive value and maximum without ordinary-value repeats.
    for minutes, activate in ((0, False), (2, True)):
        reader.custom_allowance(CHILD, minutes, action='open')
        ui.setText('parent-custom-daily-limit', str(minutes))
        if activate:
            ui.activate('parent-custom-daily-limit')
        wait_for_accessible_state(
            lambda: any(record['event'] == 'set_parent_control'
                        and record['daily_limit_minutes'] == minutes
                        for record in read_events(path)), 'custom commit saves')
        reader.custom_allowance(CHILD, minutes, action='saved')
        assert reader.settings(CHILD)['allowance'] == [str(minutes) + ' minutes']
        reader.custom_allowance(CHILD, minutes, action='reopen-current')

    # Match the live boundary-to-invalid transition after reopening the editor.
    reader.allowance_preset(CHILD, 15, action='select')
    reader.allowance_preset(CHILD, 15, action='read')
    reader.custom_allowance(CHILD, 15, action='open')
    from tests.e2e.allowance_values import INVALID, INVALID_DESCRIPTION
    for binding, value in INVALID.items():
        ui.setText('parent-custom-daily-limit', value)
        assert reader.invalid_allowance(binding) == {'binding': binding, 'validation': 'rejected'}
        assert ui.target('parent-custom-daily-limit').get_description() == INVALID_DESCRIPTION
        saves = [record for record in read_events(path) if record['event'] == 'set_parent_control']
        assert saves[-1]['daily_limit_minutes'] == 15
    ui.setText('parent-custom-daily-limit', '1')
    reader.custom_allowance(CHILD, 1, action='saved')
    assert ui.target('parent-custom-daily-limit').get_description() == (
        'Enter a whole number of minutes from zero through 1439.')
    # Verify the maximum as a complete edit, without testing caret behavior
    # during intermediate autosaves.
    ui.setText('parent-custom-daily-limit', '1439')
    reader.custom_allowance(CHILD, 1439, action='saved')
    assert reader.settings(CHILD)['allowance'] == ['1439 minutes']


def test_rapid_custom_edits_save_last_value_while_previous_save_is_pending(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD

    # Reuse the private held-save fixture, bus/display and owned preview. The
    # release file controls only the synthetic broker, never product UI state.
    release = tmp_path / 'release-save'
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario='held-save', loading_release=release)
    wait_parent_ready(ui, wait_for_accessible_state)
    select_allowance(ui, ('custom',))
    reader = AccessibleUI(
        ui.api, timeout=10, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    try:
        ui.setText('parent-custom-daily-limit', '5')
        ui.activate('parent-custom-daily-limit')
        wait_for_accessible_state(
            lambda: not ui.state('parent-child-selector', ui.api.StateType.SENSITIVE),
            'first custom save is held before the next edit')
        ui.setText('parent-custom-daily-limit', '6')
        ui.activate('parent-custom-daily-limit')
        assert ui.getText('parent-custom-daily-limit') == '6'
    finally:
        release.touch()
    reader.parent_save_snapshot(CHILD, True)
    assert reader.settings(CHILD)['allowance'] == ['6 minutes']
    # Reselect from the normal policy load instead of accepting the draft as
    # proof of persistence in the scripted backend.
    ui.setValue('parent-child-selector', '1002')
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.setValue('parent-child-selector', '1001')
    reader.parent_save_snapshot(CHILD, True)
    assert reader.settings(CHILD)['allowance'] == ['6 minutes']


def test_parent_rejected_custom_allowance_reloads_saved_value(
        launch_ui, automation, wait_for_accessible_state):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD

    ui = start_parent(launch_ui, automation, wait_for_accessible_state)
    wait_parent_ready(ui, wait_for_accessible_state)
    reader = AccessibleUI(
        ui.api, timeout=10, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001},
        dispatch=lambda: GLib.MainContext.default().iteration(False),
    )
    reader.allowance_preset(CHILD, 15, action='select')
    reader.custom_allowance(CHILD, 15, action='open')
    ui.setText('parent-custom-daily-limit', '')
    assert reader.invalid_allowance('empty') == {'binding': 'empty', 'validation': 'rejected'}

    # Match Task 040a's public reload: visit the other child and return before
    # reading the saved preset and reopening its custom editor.
    for uid in (1002, 1001):
        ui.setValue('parent-child-selector', str(uid))
        wait_for_accessible_state(lambda: ui.showing(f'parent-child-selected-{uid}'),
                                  'selected child changes')
        wait_parent_ready(ui, wait_for_accessible_state)
    reader.allowance_preset(CHILD, 15, action='read')
    reader.custom_allowance(CHILD, 15, action='open')
    assert ui.content('parent-custom-daily-limit', maximum=16) == '15'
    assert ui.target('parent-custom-daily-limit').get_description() == (
        'Enter a whole number of minutes from zero through 1439.')


def test_catalogue_search_replacement_and_clear(
        launch_ui, automation, wait_for_accessible_state):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD
    ui = start_parent(launch_ui, automation, wait_for_accessible_state)
    wait_parent_ready(ui, wait_for_accessible_state)
    reader = AccessibleUI(ui.api, timeout=10, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    reader.parent_page(CHILD, 'App Limits')
    original = reader.app_rows(CHILD)
    for binding in ('catalogue-name', 'catalogue-absent', 'catalogue-clear'):
        from tests.e2e.accessible_ui import TEXT_VALUES
        reader.set_text('parent-app-search', TEXT_VALUES[binding][1], child=CHILD)
        # Retry only the complete public observation, never the mutation.
        assert reader.wait(
            lambda: reader.read_synthetic_text(binding, child=CHILD),
            'catalogue-exact-text',
        )['exact']
        wait_for_accessible_state(lambda: reader.app_rows(CHILD) == (
            original if binding == 'catalogue-clear' else ()), 'complete search result')


@pytest.mark.parametrize('binding,masks', (
    ('catalogue-name', ((3, 7),)),
    ('catalogue-description', ((3, 7),)),
    ('catalogue-identifier', ((3, 7), (1, 1), (2, 6))),
    ('catalogue-clear', ((3, 7), (0, 7), (3, 0), (1, 7), (2, 7),
                         (3, 1), (3, 2), (3, 4))),
    ('catalogue-absent', ((3, 7),)),
))
def test_catalogue_query_and_representative_filter_results(
        launch_ui, automation, wait_for_accessible_state, tmp_path, binding, masks):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD
    from tests.e2e.native_fixtures import expected_rows, catalogue_rows
    from tests.support.gui_blocks import run_block
    events = tmp_path / 'catalogue-events.jsonl'
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario='catalogue', events_path=events)
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.setValue('parent-child-selector', '1002')
    wait_for_accessible_state(lambda: ui.showing('parent-child-selected-1002'), 'Jordan selected')
    reader = AccessibleUI(ui.api, timeout=20, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    reader.parent_page(EXISTING_CHILD, 'App Limits')
    access_overrides = {
        'parent-app-' + hashlib.sha256(
            f'com.puffyslippers.ONPCTest.{role}.desktop'.encode()).hexdigest()[:16]: access
        for role, access in (('H', 'permanent'), ('S', 'conditional'))}
    initial = tuple((identity, access_overrides.get(identity, access), match)
                    for identity, access, match in expected_rows())
    assert reader.app_rows(EXISTING_CHILD) == initial
    run_block(reader, 'replace', binding, child='existing')
    # Cover each category, empty filters and combined predicates without
    # multiplying every search query by every possible filter permutation.
    for match_mask, access_mask in masks:
        run_block(reader, 'filter', 'match-rule', str(match_mask),
                  f'filter-match-rule-{match_mask}', child='existing')
        run_block(reader, 'filter', 'access-rule', str(access_mask),
                  f'filter-access-rule-{access_mask}', child='existing')
        expected = catalogue_rows(binding, initial, match_mask=match_mask, access_mask=access_mask)
        wait_for_accessible_state(lambda: reader.app_rows(EXISTING_CHILD) == expected,
                                  'exact query/filter result including empty results')
    for kind, mask in (('match-rule', 3), ('access-rule', 7)):
        run_block(reader, 'filter', kind, str(mask), f'filter-{kind}-{mask}', child='existing')
    run_block(reader, 'replace', 'catalogue-clear', child='existing')
    wait_for_accessible_state(lambda: reader.app_rows(EXISTING_CHILD) == initial,
                              'complete unchanged policies after clear')
    assert not any(record['event'] in ('set_preferences', 'set_parent_control')
                   for record in read_events(events))


def test_public_policy_legend_full_read_and_unchanged_choices(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD
    events = tmp_path / 'legend-events.jsonl'
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario='catalogue', events_path=events)
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.setValue('parent-child-selector', '1002')
    wait_for_accessible_state(lambda: ui.showing('parent-child-selected-1002'), 'Jordan selected')
    reader = AccessibleUI(ui.api, timeout=20, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    reader.parent_page(EXISTING_CHILD, 'App Limits')
    initial = reader.app_rows(EXISTING_CHILD)
    expanded = reader.run('policy-legend-expand', '')['legend']
    assert expanded['activated'] is True
    read = reader.run('policy-legend-read', '')['legend']
    assert read == {key: value for key, value in expanded.items() if key != 'activated'}
    assert len(read['rules']) == 5 and len(read['headings']) == 2
    ui.activate('parent-legend-close')
    wait_for_accessible_state(
        lambda: ui.getValue('parent-legend-toggle') is False,
        'legend disclosure is reset after closing')
    # Existing clients can still set the disclosure's boolean value and read
    # the same complete explanations after the floating panel is reopened.
    ui.setValue('parent-legend-toggle', True)
    assert reader.run('policy-legend-read', '')['legend'] == read
    assert reader.app_rows(EXISTING_CHILD) == initial
    assert not any(record['event'] in ('set_preferences', 'set_parent_control')
                   for record in read_events(events))


def test_app_access_choices_save_and_independent_readback(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD, MATCH_APP, ACCESS_CHOICES
    from tests.support.gui_blocks import run_block
    events = tmp_path / 'access-events.jsonl'
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario='catalogue', events_path=events)
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.setValue('parent-child-selector', '1002')
    wait_for_accessible_state(lambda: ui.showing('parent-child-selected-1002'), 'Jordan selected')
    reader = AccessibleUI(ui.api, timeout=30, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    reader.parent_page(EXISTING_CHILD, 'App Limits')
    for choice in ACCESS_CHOICES:
        result = run_block(reader, 'access-choice', 'access-' + choice, 'access-row', child='existing')
        assert result['access-row']['access'] == {'app': MATCH_APP, 'choice': choice}
    reader.parent_page(EXISTING_CHILD, 'Screen Limits')
    reader.parent_page(EXISTING_CHILD, 'App Limits')
    assert reader.read_app_access(EXISTING_CHILD, MATCH_APP) == {
        'app': MATCH_APP, 'choice': choice}
    records = [record for record in read_events(events) if record['event'] == 'set_preferences']
    assert len(records) == 2  # The initially selected Allowed choice causes no write.


def test_policy_composite_filtered_and_independent_entry(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    import json
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD, MATCH_APP, MATCH_RULES
    from tests.e2e.policy_edits import policy_edit
    from tests.support.gui_blocks import run_block
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario='catalogue', events_path=tmp_path / 'policy-events.jsonl')
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.setValue('parent-child-selector', '1002')
    wait_for_accessible_state(lambda: ui.showing('parent-child-selected-1002'), 'Jordan selected')
    reader = AccessibleUI(ui.api, timeout=30, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    for index, (draft, access, filters) in enumerate((
        ('match-wildcard-appimages', 'permanent', (('match-rule', 3), ('access-rule', 7))),
        ('match-precise', 'conditional', ()),
    )):
        reader.parent_page(EXISTING_CHILD, 'App Limits')
        prefix = 'independent-' + str(index)
        screens = policy_edit(MATCH_APP, draft, access, prefix, filters=filters)
        result = run_block(reader, 'edit-policy', MATCH_APP, draft, access, prefix,
                           json.dumps(filters), operations=screens,
                           child_bindings={stage: 'existing' for stage, operation in screens.items()
                                           if operation != 'ui:catalogue-identifier-rows'})
        expected_match = {'app': MATCH_APP, 'rule': MATCH_RULES[2 if index == 0 else 0]}
        expected_access = {'app': MATCH_APP, 'choice': access}
        assert result[prefix + '-final-match']['match'] == expected_match
        assert result[prefix + '-access']['access'] == expected_access
        reader.parent_page(EXISTING_CHILD, 'Screen Limits')
        reader.parent_page(EXISTING_CHILD, 'App Limits')
        assert reader.read_match_rule(EXISTING_CHILD, MATCH_APP) == expected_match
        assert reader.read_app_access(EXISTING_CHILD, MATCH_APP) == expected_access


@pytest.mark.parametrize('binding', ('match-precise', 'match-precise-basename',
                                    'match-wildcard', 'match-wildcard-basename',
                                    'match-soft-precise'))
def test_match_editor_valid_save_cancel_matrix(
        launch_ui, automation, wait_for_accessible_state, tmp_path, binding):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD, MATCH_APP, MATCH_APPS, MATCH_RULES
    from tests.support.gui_blocks import run_block
    events = tmp_path / 'match-events.jsonl'
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario='catalogue', events_path=events)
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.setValue('parent-child-selector', '1002')
    wait_for_accessible_state(lambda: ui.showing('parent-child-selected-1002'), 'Jordan selected')
    reader = AccessibleUI(ui.api, timeout=30, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    reader.parent_page(EXISTING_CHILD, 'App Limits')
    app = MATCH_APPS['S'] if binding == 'match-soft-precise' else MATCH_APP
    operation = 'match-soft-' if binding == 'match-soft-precise' else 'match-'
    original = reader.read_match_rule(EXISTING_CHILD, app)
    run_block(reader, 'match-editor', operation + 'open', operation + 'read', child='existing')
    run_block(reader, 'replace', binding, child='existing')
    cancelled = run_block(reader, 'match-response', operation + 'cancel', operation + 'row', child='existing')
    assert cancelled[operation + 'row']['match'] == original
    assert not any(record['event'] == 'set_preferences' for record in read_events(events))
    # Supply an independently open editor, then call the same public read leaf.
    reader.open_match_rule(EXISTING_CHILD, app)
    assert reader.run(operation + 'read', '', child='existing')['match'] == original
    run_block(reader, 'replace', binding, child='existing')
    saved = run_block(reader, 'match-response', operation + 'save', operation + 'row', child='existing')
    expected = MATCH_RULES[5 if binding == 'match-soft-precise' else 1 if 'wildcard' in binding else 0]
    assert saved[operation + 'row']['match'] == {'app': app, 'rule': expected}
    reader.open_match_rule(EXISTING_CHILD, app)
    assert reader.read_match_rule(EXISTING_CHILD, app, editor=True)['rule'] == expected
    reader.respond_match_rule(EXISTING_CHILD, app, 'cancel')


@pytest.mark.parametrize('old_binding,response', (
    ('match-precise', 'cancel'), ('match-wildcard', 'reset'),
))
def test_match_editor_invalid_drafts_cancel_or_reset(
        launch_ui, automation, wait_for_accessible_state, tmp_path, old_binding, response):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD, MATCH_APP, MATCH_RULES, MATCH_INVALID
    from tests.support.gui_blocks import run_block
    events = tmp_path / 'match-invalid-events.jsonl'
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario='catalogue', events_path=events)
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.setValue('parent-child-selector', '1002')
    wait_for_accessible_state(lambda: ui.showing('parent-child-selected-1002'), 'Jordan selected')
    reader = AccessibleUI(ui.api, timeout=30, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    reader.parent_page(EXISTING_CHILD, 'App Limits')
    run_block(reader, 'match-editor', 'match-open', 'match-read', child='existing')
    run_block(reader, 'replace', old_binding, child='existing')
    run_block(reader, 'match-response', 'match-save', 'match-row', child='existing')
    old = reader.read_match_rule(EXISTING_CHILD, MATCH_APP)
    for invalid, message in MATCH_INVALID.items():
        run_block(reader, 'match-editor', 'match-open', 'match-read', child='existing')
        before = sum(record['event'] == 'set_preferences' for record in read_events(events))
        run_block(reader, 'replace', 'match-invalid-' + invalid, child='existing')
        assert reader.run('match-invalid-' + invalid, '', child='existing')['match'] == {
            'invalid': invalid, 'message': message}
        assert sum(record['event'] == 'set_preferences' for record in read_events(events)) == before
        # The refusal retains the exact draft and editor; exit uses one normal response.
        result = run_block(reader, 'match-response', 'match-' + response, 'match-row', child='existing')
        expected = old if response == 'cancel' else {'app': MATCH_APP, 'rule': MATCH_RULES[0]}
        assert result['match-row']['match'] == expected
        reader.open_match_rule(EXISTING_CHILD, MATCH_APP)
        assert reader.read_match_rule(EXISTING_CHILD, MATCH_APP, editor=True) == expected
        if response == 'reset':
            writes = [record for record in read_events(events) if record['event'] == 'set_preferences']
            assert len(writes) == before + 1  # Reset saved immediately, with no Save input.
            run_block(reader, 'replace', old_binding, child='existing')
            run_block(reader, 'match-response', 'match-save', 'match-row', child='existing')
        else:
            assert sum(record['event'] == 'set_preferences' for record in read_events(events)) == before
            reader.respond_match_rule(EXISTING_CHILD, MATCH_APP, 'cancel')


@pytest.mark.parametrize('confirmed_binding', ('match-precise', 'match-wildcard'))
def test_rejected_parent_rule_report_review_and_confirmed_policy(
        launch_ui, automation, wait_for_accessible_state, tmp_path, confirmed_binding):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD, MATCH_APP
    from tests.e2e.parent_reports import report_review, report_close
    from tests.support.gui_blocks import run_block
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario='rejected-rule', events_path=tmp_path / 'report-events.jsonl')
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.setValue('parent-child-selector', '1002')
    wait_for_accessible_state(lambda: ui.showing('parent-child-selected-1002'), 'Jordan selected')
    reader = AccessibleUI(ui.api, timeout=30, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    reader.parent_page(EXISTING_CHILD, 'App Limits')
    assert reader.parent_report_operation('parent-report-refused') == {'refusal': 'absent'}
    run_block(reader, 'match-editor', 'match-open', 'match-read', child='existing')
    run_block(reader, 'replace', confirmed_binding, child='existing')
    run_block(reader, 'match-response', 'match-save', 'match-row', child='existing')
    before = reader.read_match_rule(EXISTING_CHILD, MATCH_APP)
    for prefix in ('review', 'independent'):
        run_block(reader, 'match-editor', 'match-open', 'match-read', child='existing')
        run_block(reader, 'replace', 'match-rejected-directory', child='existing')
        assert reader.respond_match_rule(EXISTING_CHILD, MATCH_APP, 'rejected') == {'closed': 'rejected'}
        result = run_block(reader, 'report-review', prefix, operations=report_review(prefix))
        assert result[prefix + '-report']['feedback']['draft'] == 'parent-rule-error'
        assert result[prefix + '-actions']['feedback'] == result[prefix + '-feedback-privacy-returned']['feedback']
        assert reader.read_match_rule(EXISTING_CHILD, MATCH_APP) == before
    run_block(reader, 'match-editor', 'match-open', 'match-read', child='existing')
    run_block(reader, 'replace', 'match-rejected-directory', child='existing')
    assert reader.respond_match_rule(EXISTING_CHILD, MATCH_APP, 'rejected') == {'closed': 'rejected'}
    result = run_block(reader, 'report-close', 'decline', operations=report_close('decline'))
    assert result['decline-report']['feedback']['draft'] == 'parent-rule-error'
    assert reader.read_match_rule(EXISTING_CHILD, MATCH_APP) == before
    assert all(record['event'] != 'feedback_post'
               for record in read_events(tmp_path / 'report-events.jsonl'))


@pytest.mark.parametrize("running", (True, False), ids=("running-apps", "no-running-apps"))
def test_parent_app_search_rule_edit_and_revocation_confirmation(
        launch_ui, automation, wait_for_accessible_state, tmp_path, running):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD
    path = tmp_path / "app-events.jsonl"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      events_path=path, scenario="mixed" if running else "no-running-apps")
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.activate("parent-page-app-limits")
    wait_for_accessible_state(
        lambda: (search := ui.find("parent-app-search")) is not None
        and search.get_state_set().contains(ui.api.StateType.SENSITIVE),
        "app catalogue loads",
    )
    icons = {}
    for app_id in ("com.mojang.Minecraft.desktop", "steam.desktop"):
        app_key = hashlib.sha256(app_id.encode()).hexdigest()[:16]
        icons[app_id] = ui.getValue(f"parent-app-{app_key}-icon")
    ui.setText("parent-app-search", "thunderbird")
    key = hashlib.sha256(b"thunderbird_thunderbird.desktop").hexdigest()[:16]
    wait_for_accessible_state(lambda: ui.showing(f"parent-app-{key}"),
                              "matching app remains visible")
    ui.activate(f"parent-app-{key}-match-rule")
    wait_for_accessible_state(lambda: ui.showing("parent-match-rule-dialog"),
                              "match-rule dialog opens")
    ui.setText("parent-match-rule-entry", "/snap/bin/thunderbird")
    ui.activate("parent-match-rule-save")
    wait_for_accessible_state(
        lambda: any(record["event"] == "set_preferences" for record in read_events(path)),
        "match rule saves",
    )
    ui.activate("parent-page-screen-limits")
    wait_for_accessible_state(lambda: ui.state("parent-revoke-button", ui.api.StateType.SENSITIVE),
                              "revoke action is ready")
    reader = AccessibleUI(
        ui.api, timeout=10, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners,
        application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002},
        dispatch=lambda: GLib.MainContext.default().iteration(False),
    )
    before_settings = reader.settings(CHILD)
    before_balances = ui.text("parent-time-explanation")
    if running:
        assert before_balances == remaining_time_explanation("47m", "15m", "1h 2m", "Timer running")
    reader.open_revoke_warning(CHILD)
    wait_for_accessible_state(lambda: ui.showing("parent-revoke-dialog"),
                              "revoke confirmation opens")
    assert "Riley (Child)" in ui.text("parent-revoke-warning")
    if running:
        assert ui.text("parent-revoke-apps-heading") == "These running soft blocked apps will be closed:"
        assert ui.getValue("parent-revoke-apps") == ["com.mojang.Minecraft.desktop", "steam.desktop"]
        for app_id, name in (("com.mojang.Minecraft.desktop", "Minecraft"), ("steam.desktop", "Steam")):
            app_key = hashlib.sha256(app_id.encode()).hexdigest()[:16]
            assert ui.text(f"parent-revoke-app-{app_key}") == name
            assert ui.text(f"parent-revoke-app-{app_key}-bullet") == "•"
            assert ui.getValue(f"parent-revoke-app-{app_key}-icon") == icons[app_id]
    else:
        assert ui.find("parent-revoke-apps-heading") is None
        assert ui.find("parent-revoke-apps") is None
    reader.cancel_revoke(CHILD)
    assert reader.settings(CHILD) == before_settings
    assert ui.text("parent-time-explanation") == before_balances
    assert all(record['event'] != 'revoke_one_time_grant' for record in read_events(path))

    def read_policy():
        reader.reload_revoke_settings(CHILD)
        reader.parent_page(CHILD, 'App Limits')
        apps = reader.app_rows(CHILD)
        rules = [ui.getValue(identity + '-match-rule') for identity, _access, _match in apps]
        reader.parent_page(CHILD, 'Screen Limits')
        return reader.settings(CHILD), apps, rules

    before_saved = read_policy()
    reader.open_revoke_warning(CHILD)
    reader.confirm_revoke(CHILD, confirm=True)
    wait_for_accessible_state(
        lambda: any(record["event"] == "revoke_one_time_grant"
                    for record in read_events(path)),
        "confirmed revocation reaches broker",
    )
    assert read_policy() == before_saved
    assert ui.text("parent-time-explanation") == remaining_time_explanation("47m", "0m", "47m")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_shared_request_preview_smoke(
        launch_ui, automation, wait_for_accessible_state, overlay):
    launcher = "child_overlay_preview" if overlay else "kiosk_preview"
    launch_ui(launcher, wait_for_application=False, complete_language_setup=False)
    ui = automation
    wait_for_accessible_state(lambda: ui.find("kiosk-request-window") is not None,
                              "request preview publishes IDs")
    assert ui.absent("kiosk-mute-button", within="kiosk-request-window")
    commands = set(ui.getChoices('kiosk-menu-button'))
    assert 'about' in commands
    assert ('help' in commands) is overlay
    wait_for_accessible_state(lambda: ui.getValue("kiosk-request-tabs") == "approved",
                              "preview opens Approved time")
    wait_for_accessible_state(lambda: ui.showing("kiosk-approved-running-status")
                              and ui.getText("kiosk-approved-running-status") == "Timer running"
                              and ui.state("kiosk-approved-pause", ui.api.StateType.SENSITIVE),
                              "preview shows a running timer")
    assert ui.absent("language-dialog", within="kiosk-request-window")
    ui.reader.open_language_preferences("kiosk")
    ui.reader.cancel_language("kiosk")


@pytest.mark.parametrize("scenario, daily, grant, total, state", (
    ("mixed", "47m", "15m", "1h 2m", "Timer running"),
    ("daily-only", "47m", "0m", "47m", ""),
    ("normal", "47m", "0m", "47m", "Timer running"),
    ("exact-hours", "0m", "2h", "2h", "Timer running"),
    ("deadline", "47m", "15m", "1h 2m", "Approved until 21:30"),
    ("status-old-broker", "47m", "15m", "1h 2m", ""),
))
def test_parent_remaining_time_explanation(
        launch_ui, automation, wait_for_accessible_state,
        scenario, daily, grant, total, state):
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario=scenario)
    expected = remaining_time_explanation(daily, grant, total, state)
    wait_for_accessible_state(lambda: ui.text("parent-time-explanation") == expected,
                              "remaining-time explanation is public")
    assert ui.text("parent-time-remaining") == total
    assert ui.absent("parent-time-saved", within="parent-window")
    assert ui.absent("parent-time-saved-status", within="parent-window")
    wait_for_accessible_state(lambda: ui.state("parent-revoke-button", ui.api.StateType.SENSITIVE),
                              "positive displayed time enables Revoke")
    ui.activate("parent-time-calculation-collapse")
    wait_for_accessible_state(lambda: not ui.showing("parent-time-explanation"),
                              "collapsed explanation is not showing")
    ui.setValue("parent-time-status", True)
    wait_for_accessible_state(lambda: ui.showing("parent-time-explanation"),
                              "explicit expansion shows the explanation")
    assert ui.getValue("parent-time-status") is True
    assert ui.text("parent-time-explanation") == expected


@pytest.mark.parametrize(("scenario", "state"), (
    ("started-saved-timer", "Timer running"),
    ("legacy-timer", ""),
    ("daily-running", "Timer running"),
))
def test_parent_running_timer_counts_down_between_broker_reads(
        launch_ui, automation, wait_for_accessible_state, tmp_path, scenario, state):
    path = tmp_path / "parent-events.jsonl"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state, scenario=scenario, events_path=path)
    wait_parent_ready(ui, wait_for_accessible_state)

    observed = []

    def read_countdown():
        total = ui.text("parent-time-remaining")
        pattern = r"2m ([1-5]?\d)s" if scenario == "daily-running" else r"1h 1m ([1-5]?\d)s"
        match = re.fullmatch(pattern, total)
        if not match or not ui.showing("parent-time-explanation"):
            return False
        seconds = int(match[1])
        if scenario == "daily-running":
            assert seconds <= 35
            expected = remaining_time_explanation(total, "0m", total, daily_state=state)
        else:
            expected = remaining_time_explanation("47m", f"14m {seconds}s", total, state)
        if ui.text("parent-time-explanation") != expected:
            return False
        if not observed:
            observed.append(seconds)
        return seconds < observed[0]

    wait_for_accessible_state(read_countdown, "both public time displays count down together")
    assert sum(record["event"] == "get_screen_time_status" for record in read_events(path)) == 1


def test_parent_running_daily_allowance_shows_localized_status_under_daily_time(
        launch_ui, automation, wait_for_accessible_state):
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="daily-running", language="zh-Hans")
    wait_parent_ready(ui, wait_for_accessible_state)
    wait_for_accessible_state(
        lambda: re.match(r"每日可用时间剩余\n计时器正在运行\n2分钟 [1-5]?\d秒\n",
                         ui.text("parent-time-explanation")),
        "daily countdown shows the localized timer status below the daily label",
    )


def test_parent_soft_app_countdown_updates_while_the_total_stays_flat(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    path = tmp_path / "parent-events.jsonl"
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="soft-apps-running", events_path=path)
    wait_parent_ready(ui, wait_for_accessible_state)
    capsule = "parent-time-soft-blocks-status"
    first = ui.getValue(capsule)
    assert first > 0
    assert ui.text(capsule).startswith("Soft blocked apps allowed for ")
    assert ui.text("parent-time-remaining") == "47m"
    ui.activate("parent-time-calculation-collapse")
    wait_for_accessible_state(lambda: not ui.showing("parent-time-explanation"),
                              "the calculation is collapsed")
    assert ui.showing(capsule)
    ui.setValue("parent-pages", "app-limits")
    assert ui.getValue("parent-pages") == "app-limits"
    assert ui.showing(capsule)
    wait_for_accessible_state(lambda: 0 < ui.getValue(capsule) < first,
                              "soft-app time counts down on App Limits")
    wait_for_accessible_state(lambda: ui.text(capsule) == "Soft blocked apps not allowed",
                              "the capsule shows blocked access after soft-app time expires")
    assert ui.getValue(capsule) == 0
    ui.setValue("parent-pages", "screen-limits")
    assert ui.showing(capsule)
    assert ui.text("parent-time-remaining") == "47m"
    assert sum(event["event"] == "get_screen_time_status" for event in read_events(path)) == 1


def test_parent_access_status_info_explains_the_selected_child(
        launch_ui, automation, wait_for_accessible_state):
    ui = start_parent(launch_ui, automation, wait_for_accessible_state,
                      scenario="catalogue")
    wait_parent_ready(ui, wait_for_accessible_state)
    label = "parent-app-limit-status-label"
    toggle = "parent-access-status-toggle"
    popover = "parent-access-status-popover"
    content = "parent-access-status-content"
    assert ui.showing(label) and ui.getText(label) == "App limit status:"
    assert ui.getValue(toggle) is False and not ui.showing(popover)
    ui.activate(toggle)
    wait_for_accessible_state(lambda: ui.showing(popover), "access explanation opens")
    assert ui.getValue(toggle) is True
    assert ui.getText(popover).startswith("App Limit Status\nUnderstanding temporary app access\n")
    explanation = (
        "Soft Blocked Apps\n"
        "This shows whether Riley is currently allowed to use soft blocked apps.\n\n"
        "Temporary access can be granted through a one-time grant at the kiosk or in the child overlay.\n\n"
        "One-time grants do not change the configured app access rules."
    )
    assert ui.getText(content) == explanation
    ui.activate("parent-access-status-close")
    wait_for_accessible_state(lambda: ui.getValue(toggle) is False and not ui.showing(popover),
                              "closing resets the info toggle")

    ui.setValue("parent-child-selector", "1002")
    wait_parent_ready(ui, wait_for_accessible_state)
    ui.setValue("parent-pages", "app-limits")
    assert ui.showing(label) and ui.getText(label) == "App limit status:"
    ui.setValue(toggle, True)
    wait_for_accessible_state(lambda: ui.showing(content), "access explanation opens on App Limits")
    assert ui.getText(content) == explanation.replace("Riley", "Jordan")
    ui.setValue(toggle, False)
    wait_for_accessible_state(lambda: ui.getValue(toggle) is False and not ui.showing(popover),
                              "the info toggle dismisses the explanation")
