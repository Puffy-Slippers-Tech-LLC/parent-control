"""Semantic component coverage for the shared kiosk and child request form."""

from __future__ import annotations

import json
import re

import pytest
from tests.support.events import read_events as records
from tests.support.request_form import launch_request, calls, events, select_request_time


pytestmark = pytest.mark.ui


def test_remembered_overlay_binding_uses_local_approver_and_native_shared_choices(
        launch_ui, automation, wait_for_accessible_state, monkeypatch):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD, PARENT, OTHER_PARENT
    from tests.e2e.ui_observations import RequestObservation

    launch_ui('child_overlay_preview')
    ui = automation
    wait_for_accessible_state(lambda: ui.find('kiosk-request-submit') is not None,
                              'overlay form available')
    select_request_time(ui, wait_for_accessible_state)
    reader = AccessibleUI(ui.api, timeout=15, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners, application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002, PARENT: 1000, OTHER_PARENT: 1010},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    monkeypatch.setattr(reader, 'require_child_overlay_session', lambda child=CHILD: None)
    monkeypatch.setattr(reader, 'interactive_approver_uids', lambda: {'1000', '1010'})
    assert ui.find('kiosk-child-selector').get_description() == 'Selected account: ' + CHILD + '.'
    # The preview's broker seed is Jamie; explicitly establish the installed
    # journey's local overlay approver before checking the shared tuple.
    assert ui.find('kiosk-approver-selector').get_description() == 'Selected account: ' + PARENT + '.'
    for action in ('approver', 'custom', 'text', 'apps'):
        reader.run('remembered-overlay-riley-' + action, '')
    operation = 'remembered-overlay-riley-read'
    request = RequestObservation.from_request(reader.run(operation, '')['request'], operation=operation)
    assert request.child == 'fixture-child' and request.approver == 'other-fixture-parent'
    assert request.duration_seconds == 150 and request.custom_text == '2.5' and request.allow_soft is False
    assert reader.run('transfer-overlay-riley-refused', '')['outcome'] == 'passed'


def test_overlay_about_license_shared_reader_and_unchanged_form(
        launch_ui, automation, wait_for_accessible_state, monkeypatch):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD, PARENT, OTHER_PARENT
    from tests.support.gui_blocks import run_block
    from tests.support.paths import ROOT

    launch_ui('child_overlay_preview')
    ui = automation
    wait_for_accessible_state(lambda: ui.find('kiosk-request-submit') is not None,
                              'overlay form available')
    select_request_time(ui, wait_for_accessible_state)
    reader = AccessibleUI(ui.api, timeout=15, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners, application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002, PARENT: 1000, OTHER_PARENT: 1010},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    monkeypatch.setattr(reader, 'require_child_overlay_session', lambda child=CHILD: None)
    # This preview declares synthetic approvers, independent of host OS accounts.
    # Keep the shared reader's exact offered-account check against that fixture.
    monkeypatch.setattr(reader, 'interactive_approver_uids', lambda: {'1000', '1010'})
    for operation in ('overlay-valid-approver-select', 'overlay-valid-custom-open'):
        reader.run(operation, '')
    run_block(reader, 'replace', 'overlay-fraction')
    reader.run('overlay-valid-fraction-soft-select', '')
    before = reader.run('overlay-valid-fraction-soft-read', '')['valid_choice']['request']
    version = json.loads((ROOT / 'data/app.json').read_text())['version']
    reader.run('overlay-about-refused', version)
    reader.run('overlay-help-read', version)
    reader.run('overlay-information-about', version)
    reader.run('overlay-license-read', version)
    reader.run('overlay-website-read', version)
    reader.run('overlay-privacy-read', version)
    reader.run('overlay-support-read', version)
    reader.run('overlay-legal-notices-read', version)
    reader.run('overlay-about-close-ready', version)
    # The shared operation owns the close action and verifies return to the form.
    reader.run('overlay-about-closed', version)
    assert reader.run('overlay-valid-fraction-soft-read', '')['valid_choice']['request'] == before


def test_shared_overlay_choice_adapter_and_fractional_text_on_native_gtk(
        launch_ui, automation, wait_for_accessible_state, monkeypatch):
    from gi.repository import GLib
    from tests.e2e.accessible_ui import AccessibleUI, CHILD, EXISTING_CHILD, PARENT, OTHER_PARENT, KIOSK_INVALID_VALUES
    from tests.e2e.ui_observations import RequestObservation
    from tests.support.gui_blocks import run_block

    launch_ui('child_overlay_preview')
    ui = automation
    wait_for_accessible_state(lambda: ui.find('kiosk-request-submit') is not None,
                              'overlay form available')
    select_request_time(ui, wait_for_accessible_state)
    reader = AccessibleUI(ui.api, timeout=15, query_errors=ui.query_errors,
        owner_pids=ui.owner_pids, application_ids=ui.application_ids,
        application_owners=ui.application_owners, application_owner_history=ui.application_owner_history,
        fixture_uids={CHILD: 1001, EXISTING_CHILD: 1002, PARENT: 1000, OTHER_PARENT: 1010},
        dispatch=lambda: GLib.MainContext.default().iteration(False))
    # Host preview identity is supplied by its process owner, not a guest login.
    monkeypatch.setattr(reader, 'require_child_overlay_session', lambda child=CHILD: None)
    # This preview declares synthetic approvers, independent of host OS accounts.
    # Keep the shared reader's exact offered-account check against that fixture.
    monkeypatch.setattr(reader, 'interactive_approver_uids', lambda: {'1000', '1010'})
    reader.run('overlay-valid-refusals', '')
    for operation in ('overlay-valid-approver-select', 'overlay-valid-preset-select',
                      'overlay-valid-preset-read', 'overlay-valid-custom-open'):
        reader.run(operation, '')
    run_block(reader, 'replace', 'overlay-fraction')
    result = reader.run('overlay-valid-fraction-read', '')
    request = RequestObservation.from_request(result['valid_choice']['request'],
                                             operation='overlay-valid-fraction-read')
    assert request.duration_seconds == 75 and request.custom_text == '1.25'
    assert request.child == 'fixture-child' and request.child_selector_enabled is False
    for operation in ('overlay-valid-rest-select', 'overlay-valid-rest-read',
                      'overlay-valid-soft-select', 'overlay-valid-soft-read',
                      'overlay-valid-excluded-select', 'overlay-valid-excluded-read'):
        reader.run(operation, '')
    reader.run('overlay-valid-custom-open', '')
    for binding, value in KIOSK_INVALID_VALUES.items():
        run_block(reader, 'replace', 'overlay-invalid-' + binding)
        for action in ('ready', 'submit', 'read'):
            operation = f'overlay-invalid-{binding}-{action}'
            result = reader.run(operation, '')
            request = RequestObservation.from_request(result['invalid_choice']['request'], operation=operation)
            assert request.custom_text == value and request.request_enabled
    reader.run('overlay-request-cancel', '')
    wait_for_accessible_state(lambda: ui.find('kiosk-request-window') is None,
                              'shared exit closed overlay')


@pytest.fixture
def request_ui(automation):
    return automation


def open_request(launch_ui, tmp_path, ui, wait, *, overlay, scenario="normal",
                 selections_path=None, loading_release=None, request_release=None,
                 select_request=True):
    _process, path = launch_request(
        launch_ui, tmp_path, overlay=overlay, scenario=scenario,
        selections_path=selections_path, wait_for_application=False,
        loading_release=loading_release,
        request_release=request_release,
    )
    wait(lambda: ui.find("kiosk-request-window") is not None,
         "request window publishes its ID")
    wait(lambda: ui.find("kiosk-request-tabs") is not None,
         "request tabs publish their ID")
    if select_request:
        select_request_time(ui, wait)
    return path


def ready(ui, wait):
    def request_is_ready():
        button = ui.find("kiosk-request-submit")
        return button is not None and button.get_state_set().contains(ui.api.StateType.SENSITIVE)

    wait(request_is_ready, "request controls ready")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_custom_hours_save_restore_and_submit(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay)
    ready(ui, wait)
    ui.activate("kiosk-duration-custom")
    assert ui.getValue("kiosk-custom-duration-units") == "minutes"
    assert ui.getChoices("kiosk-custom-duration-units") == ["minutes", "hours"]
    assert ui.getText("kiosk-custom-duration-units") == "minutes"
    assert ui.getValue("kiosk-custom-duration-unit-minutes") is True
    assert ui.getValue("kiosk-custom-duration-unit-hours") is False
    ui.setValue("kiosk-custom-duration-units", "hours")
    assert ui.getValue("kiosk-custom-duration-unit-hours") is True
    assert ui.getValue("kiosk-custom-duration-unit-minutes") is False
    ui.activate("kiosk-custom-duration-unit-minutes")
    assert ui.getValue("kiosk-custom-duration-units") == "minutes"
    ui.activate("kiosk-custom-duration-unit-hours")
    assert ui.getValue("kiosk-custom-duration-units") == "hours"
    assert ui.getText("kiosk-custom-duration-units") == "hours"
    ui.setText("kiosk-custom-duration", "1.5")
    wait(lambda: any(call["values"][1:] == ["custom", 90.0, False, 1000, "hours"]
                     for call in calls(path, "UpdateRequestPreferencesWithUnit")),
         "hours and equivalent minutes saved together")
    if not overlay:
        ui.setValue("kiosk-child-selector", "1002")
        ready(ui, wait)
        ui.activate("kiosk-duration-custom")
        assert ui.getValue("kiosk-custom-duration-units") == "minutes"
        ui.setValue("kiosk-child-selector", "1001")
        wait(lambda: ui.getValue("kiosk-custom-duration-units") == "hours",
             "first child's unit restored")
        assert ui.getValue("kiosk-custom-duration-unit-hours") is True
        assert ui.getValue("kiosk-custom-duration-unit-minutes") is False
        assert ui.getText("kiosk-custom-duration") == "1.5"
    ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait(lambda: bool(calls(path, method)), "hour duration submitted")
    assert calls(path, method)[0]["values"] == (
        [1000, 5400, False] if overlay else [1001, 1000, 5400, False])


def status(ui, wait, expected):
    wait(lambda: ui.text("kiosk-request-status") == expected, expected)


def approved_status(ui, wait, expected, *, text=None):
    wait(lambda: (node := ui.find("kiosk-approved-status")) is not None
         and node.getValue() == expected, f"Approved time status is {expected}")
    if text is not None:
        assert ui.showing("kiosk-approved-status")
        assert ui.getText("kiosk-approved-status") == text


def assert_running_total_ticks(ui, wait):
    balance = "kiosk-approved-remaining"
    grant = "kiosk-approved-grant"
    initial_seconds = ui.getValue(balance)
    initial_text = ui.getText(balance)
    initial_grant = ui.getValue(grant)
    wait(lambda: ui.getValue(balance) < initial_seconds and ui.getText(balance) != initial_text
         and ui.getValue(grant) < initial_grant,
         "remaining time and the one-time grant count down")


def request_modal(ui, identity):
    client = ui.target("kiosk-request-window").client
    modal = client.getSurfaceById(identity)
    metadata, = [surface for surface in client.listSurfaces() if surface["id"] == modal.id]
    assert metadata["visible"] and metadata["modal"]
    assert metadata["parent_id"] == "kiosk-request-window"
    return modal


def lock_confirmation(ui):
    return request_modal(ui, "kiosk-lock-confirmation")


def assert_lock_confirmation_copy(modal, title, sampled_minutes):
    assert modal.getText("kiosk-lock-title") == title
    body = modal.getText("kiosk-lock-body")
    duration = re.match(r"About (\d+)m(?: ([1-5]?\d)s)? will be saved\.", body)
    assert duration is not None, body
    seconds = 60 * int(duration[1]) + int(duration[2] or 0)
    assert 60 * (sampled_minutes - 1) <= seconds <= 60 * sampled_minutes, body
    assert all(detail in body for detail in ("lock now", "Before you return", "request station"))


def wait_for_confirmation_closed(ui, wait, identity="kiosk-lock-confirmation"):
    client = ui.target("kiosk-request-window").client
    wait(lambda: not any(surface["id"] == identity and surface["visible"]
                        for surface in client.listSurfaces()), f"{identity} closes")
    assert ui.showing("kiosk-request-window")


def open_use_later(ui, wait):
    ui.activate("kiosk-request-menu")
    wait(lambda: ui.state("kiosk-request-use-later", ui.api.StateType.SENSITIVE),
         "Request & Use Later is available")


def request_side_effects(path):
    return [event for event in records(path) if (
        event["event"] in {"close_overlay", "logout", "countdown-refresh"}
        or (event["event"] == "call" and event["method"].startswith(
            ("Request", "Pause", "UseSavedTime", "UpdateRequestPreferences")))
    )]


def check_explanation(ui, wait, path, action, title, body=None, *, deadline=False, tab=None):
    if action == "kiosk-request-use-later":
        open_use_later(ui, wait)
    tab = tab or ui.getValue("kiosk-request-tabs")
    before = request_side_effects(path)
    ui.activate(action)
    prefix = "kiosk-deadline" if deadline else "kiosk-request-explanation"
    identity = f"{prefix}-explanation" if deadline else f"{prefix}-window"
    modal = request_modal(ui, identity)
    assert modal.getText(f"{prefix}-title") == title
    dismiss = f"{prefix}-dismiss"
    assert modal.getText(dismiss) == "Got it"
    if body is None:
        assert all(element["id"] != f"{prefix}-body" for element in modal.inventory())
    else:
        assert modal.getText(f"{prefix}-body") == body
    modal.activate(dismiss)
    wait_for_confirmation_closed(ui, wait, identity)
    assert ui.getValue("kiosk-request-tabs") == tab
    assert request_side_effects(path) == before


@pytest.mark.parametrize("overlay,scenario,opening_tab", (
    (False, "normal", "approved"),
    (True, "normal", "approved"),
    (True, "expired-opening-balance", "request"),
), ids=("kiosk", "child-overlay", "expired-before-reply"))
def test_opening_balance_selects_first_tab(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay, scenario, opening_tab):
    ui, wait = request_ui, wait_for_accessible_state
    release = tmp_path / "release-opening-balance"
    try:
        _, path = launch_request(launch_ui, tmp_path, overlay=overlay, scenario=scenario,
                                 loading_release=release, complete_language_setup=False,
                                 initial_language="en")
        wait(lambda: ui.showing("kiosk-request-window"), "request window is open")
        wait(lambda: bool(calls(path, "GetGrantStatus")), "opening balance request is pending")
        assert not ui.showing("kiosk-request-tabs")
        assert not ui.showing("kiosk-request-status")
        assert not ui.showing("kiosk-menu-button")
        assert not ui.showing("kiosk-request-submit")
    finally:
        release.touch()
    wait(lambda: ui.showing("kiosk-request-tabs"), "request tabs are revealed")
    assert ui.getValue("kiosk-request-tabs") == opening_tab
    if opening_tab == "request":
        ready(ui, wait)
        return
    wait(lambda: ui.showing("kiosk-approved-remaining"), "shows remaining daily allowance")
    assert 0 < ui.getValue("kiosk-approved-remaining") <= 47 * 60
    assert not ui.showing("kiosk-approved-use-saved")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_approved_time_tabs_preserve_request_choices_and_show_remaining_time_breakdown(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay, scenario="approved-saved",
                        select_request=False)
    wait(lambda: ui.getValue("kiosk-request-tabs") == "approved", "opens on Approved time")
    approved_status(ui, wait, "ready")
    assert ui.getValue("kiosk-approved-remaining") == 73 * 60 + 3
    ui.setValue("kiosk-request-tabs", "request")
    estimate = "Estimated remaining time: 1h 43m 3s"
    status(ui, wait, estimate)
    ui.activate("kiosk-request-menu")
    menu = ui.target("kiosk-request-menu-popover")
    assert menu.get_child_count() == 1
    assert menu.get_child_at_index(0).identity == "kiosk-request-use-later"
    assert ui.getText("kiosk-request-use-later") == "Request & Use Later"
    assert ui.getText("kiosk-request-status") == estimate
    assert ui.absent("kiosk-request-save-hint", within="kiosk-request-window")
    assert ui.absent("kiosk-request-already-saved", within="kiosk-request-window")
    ui.setValue("kiosk-request-menu", False)
    assert ui.getText("kiosk-request-status") == estimate
    ready(ui, wait)
    assert ui.getValue("kiosk-request-tabs") == "request"
    assert ui.getText("kiosk-tab-request") == "Request time"
    assert ui.getText("kiosk-tab-approved") == "Approved time"
    assert ui.absent("kiosk-preferences-button", within="kiosk-request-window")
    assert ui.absent("kiosk-request-logo", within="kiosk-request-window")
    assert ui.getValue("kiosk-tab-request") is True
    assert ui.getValue("kiosk-tab-approved") is False
    assert ui.showing("kiosk-approver-selector")
    ui.setValue("kiosk-approver-selector", "1010")
    ui.setValue("kiosk-duration", "custom")
    ui.setValue("kiosk-custom-duration-units", "hours")
    ui.setText("kiosk-custom-duration", "1.25")
    ui.setValue("kiosk-soft-apps-toggle", True)
    status(ui, wait, "Estimated remaining time: 2h 28m 3s")
    assert ui.getValue("kiosk-request-tabs") == "request"

    ui.activate("kiosk-tab-approved")
    approved_status(ui, wait, "ready")
    assert ui.getValue("kiosk-request-tabs") == "approved"
    assert ui.getValue("kiosk-tab-request") is False
    assert ui.getValue("kiosk-tab-approved") is True
    ui.activate("kiosk-tab-approved")
    assert ui.getValue("kiosk-tab-approved") is True
    assert not ui.showing("kiosk-approver-selector")
    assert not ui.showing("kiosk-request-submit")
    assert not ui.showing("kiosk-request-status")
    assert ui.showing("kiosk-request-status-panel")
    assert ui.absent("kiosk-approved-footer-hint", within="kiosk-request-window")
    assert ui.showing("kiosk-request-cancel")
    assert ui.showing("kiosk-child-selector")
    assert ui.getValue("kiosk-child-selector") == "1001"
    assert ui.state("kiosk-child-selector", ui.api.StateType.SENSITIVE) is (not overlay)
    assert ui.getText("kiosk-approved-remaining-title") == "Remaining time"
    assert ui.getValue("kiosk-approved-remaining") == 73 * 60 + 3
    assert ui.getText("kiosk-approved-remaining") == "1h 13m 3s"
    assert ui.getText("kiosk-approved-daily-label") == "Daily allowance left"
    assert ui.getText("kiosk-approved-daily") == "7m 54s"
    assert ui.getText("kiosk-approved-plus") == "+"
    assert ui.getText("kiosk-approved-grant-label") == "One-time grant left"
    assert ui.getText("kiosk-approved-grant") == "1h 5m 9s"
    for component in ("running", "saved"):
        assert ui.absent(f"kiosk-approved-{component}", within="kiosk-request-window")
    assert ui.getText("kiosk-approved-running-status") == "Timer paused"
    assert ui.getText("kiosk-approved-soft-blocks-status") == "Soft blocked apps not allowed"
    hint = ui.target("kiosk-approved-saved-hint")
    assert hint.getText() == "Sign in to start your timer."
    assert hint.get_parent() == ui.target("kiosk-request-status-panel")
    assert not ui.showing("kiosk-approved-pause-hint")
    assert ui.getText("kiosk-approved-use-saved") == "SIGN IN NOW"
    assert ui.target("kiosk-approved-use-saved").get_parent() == ui.target("kiosk-request-actions")
    assert ui.absent("kiosk-approved-menu", within="kiosk-request-window")
    assert not ui.showing("kiosk-approved-pause")

    ui.setValue("kiosk-request-tabs", "request")
    assert ui.getValue("kiosk-tab-request") is True
    assert ui.showing("kiosk-request-submit")
    assert ui.showing("kiosk-request-status")
    assert not ui.showing("kiosk-approved-saved-hint")
    assert ui.showing("kiosk-approver-selector")
    assert ui.getValue("kiosk-approver-selector") == "1010"
    assert ui.getValue("kiosk-duration") == "custom"
    assert ui.getValue("kiosk-custom-duration-units") == "hours"
    assert ui.getText("kiosk-custom-duration") == "1.25"
    assert ui.getValue("kiosk-soft-apps-toggle") is True
    ui.setValue("kiosk-duration", "0")
    status(ui, wait, "If approved, access until midnight.")
    assert ui.state("kiosk-request-submit", ui.api.StateType.SENSITIVE)
    open_use_later(ui, wait)
    ui.setValue("kiosk-request-menu", False)
    assert not (calls(path, "PauseGrant") or calls(path, "UseSavedTime")
                or calls(path, "RequestDeferredAccess") or calls(path, "RequestAccess")
                or calls(path, "RequestOwnAccess"))

    if not overlay:
        ui.setValue("kiosk-child-selector", "1002")
        status(ui, wait, "Estimated remaining time: 38m")
        assert ui.getValue("kiosk-request-tabs") == "request"
        ui.setValue("kiosk-request-tabs", "approved")
        wait(lambda: ui.showing("kiosk-approved-remaining")
             and ui.getValue("kiosk-approved-remaining") == 480, "new child's remaining time")
        assert ui.getValue("kiosk-request-tabs") == "approved"
        assert ui.getText("kiosk-approved-daily") == "0m"
        assert ui.getText("kiosk-approved-grant") == "8m"
        assert ui.showing("kiosk-approved-use-saved")
        assert ui.getText("kiosk-approved-saved-hint") == (
            "Use saved time, then sign in."
        )


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_approved_time_counts_down_daily_allowance_with_a_saved_grant(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    open_request(launch_ui, tmp_path, ui, wait, overlay=overlay,
                 scenario="approved-saved-with-running-allowance", select_request=False)
    wait(lambda: ui.getValue("kiosk-request-tabs") == "approved", "opens on Approved time")
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer running"
    assert ui.getText("kiosk-approved-pause") == "Pause timer"
    assert not ui.showing("kiosk-approved-use-saved")
    assert ui.absent("kiosk-approved-saved-title", within="kiosk-request-window")

    total_control = ui.target("kiosk-approved-remaining")
    daily_control = ui.target("kiosk-approved-daily")
    grant_control = ui.target("kiosk-approved-grant")
    total = total_control.getValue()
    for _ in range(3):
        previous = total
        previous_text = total_control.getText()
        wait(lambda: total_control.getValue() < previous, "green total counts down")
        total = total_control.getValue()
        daily = daily_control.getValue()
        grant = grant_control.getValue()
        assert total == previous - 1
        assert total_control.getText() != previous_text
        assert total == daily + grant
        assert grant == 65 * 60 + 9


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_approved_time_pause_pending_and_saved_balance(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    release = tmp_path / "pause-release"
    refresh_release = tmp_path / "pause-status-release"
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay,
                        scenario="approved-used-up" if overlay else "approved-running",
                        request_release=release, loading_release=refresh_release, select_request=False)
    wait(lambda: ui.getValue("kiosk-request-tabs") == "approved", "opens on Approved time")
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer running"
    assert ui.getText("kiosk-approved-pause-hint") == (
        "Pause to save time for later."
    )
    assert not ui.showing("kiosk-approved-saved-hint")
    total, daily = (1080, 0) if overlay else (1800, 720)
    assert total - 60 <= ui.getValue("kiosk-approved-remaining") <= total
    assert ui.getValue("kiosk-approved-daily") == daily
    assert not ui.showing("kiosk-approved-use-saved")
    assert_running_total_ticks(ui, wait)

    select_request_time(ui, wait)
    ui.setValue("kiosk-duration", "0")
    ui.activate("kiosk-tab-approved")
    try:
        ui.activate("kiosk-approved-pause")
        if overlay:
            modal = lock_confirmation(ui)
            assert_lock_confirmation_copy(modal, "Pause and lock the screen?", 18)
            modal.activate(modal.id)
            wait_for_confirmation_closed(ui, wait)
            assert ui.getValue("kiosk-request-tabs") == "approved"
            assert not calls(path, "PauseGrant")

            ui.activate("kiosk-approved-pause")
            lock_confirmation(ui).close()
            wait_for_confirmation_closed(ui, wait)
            assert not calls(path, "PauseGrant")

            ui.activate("kiosk-approved-pause")
            modal = lock_confirmation(ui)
            assert modal.getText("kiosk-lock-cancel") == "CANCEL"
            assert modal.getText("kiosk-lock-confirm") == "PAUSE & LOCK"
            modal.activate("kiosk-lock-confirm")
        wait_for_confirmation_closed(ui, wait)
        approved_status(ui, wait, "pending", text="Pausing timer…")
        assert not ui.showing("kiosk-approved-remaining")
        assert [item["values"] for item in calls(path, "PauseGrant")] == [[1001, 5]]
        assert not ui.state("kiosk-tab-request", ui.api.StateType.SENSITIVE)
        assert not ui.state("kiosk-child-selector", ui.api.StateType.SENSITIVE)
        assert ui.getValue("kiosk-child-selector") == "1001"
        assert ui.showing("kiosk-approved-pause")
        assert ui.getText("kiosk-approved-pause") == "Pause timer"
        assert not ui.state("kiosk-approved-pause", ui.api.StateType.SENSITIVE)
        assert not ui.showing("kiosk-approved-request-more")
        assert not ui.showing("kiosk-approved-use-saved")
        reads_before_release = len(calls(path, "GetGrantStatus"))
    finally:
        release.touch()

    if overlay:
        wait(lambda: bool(events(path, "close_overlay")), "pause closes behind the lock")
        return
    try:
        wait(lambda: len(calls(path, "GetGrantStatus")) > reads_before_release,
             "the kiosk requests the updated balance")
        approved_status(ui, wait, "pending", text="Pausing timer…")
        assert ui.showing("kiosk-approved-pause")
        assert ui.getText("kiosk-approved-pause") == "Pause timer"
        assert not ui.state("kiosk-approved-pause", ui.api.StateType.SENSITIVE)
        assert not ui.showing("kiosk-approved-request-more")
    finally:
        refresh_release.touch()
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer paused"
    assert ui.getValue("kiosk-approved-remaining") == 1800
    assert ui.getText("kiosk-approved-use-saved") == "SIGN IN NOW"
    assert ui.getText("kiosk-approved-saved-hint") == (
        "Sign in to start your timer."
    )
    ui.activate("kiosk-approved-use-saved")
    assert [item["values"] for item in calls(path, "UseSavedTime")] == [[1001, 6]]
    wait(lambda: ui.showing("kiosk-result-title")
         and ui.getText("kiosk-result-title") == "Timer running", "timer started confirmation")
    wait(lambda: bool(events(path, "logout")), "started timer returns to sign-in")


def test_approved_time_counts_down_on_kiosk_reentry_after_using_saved_time(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=False, scenario="approved-redeemed",
                        select_request=False)
    wait(lambda: ui.getValue("kiosk-request-tabs") == "approved", "reopens on Approved time")
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer running"
    assert 1800 < ui.getValue("kiosk-approved-remaining") <= 1860
    assert_running_total_ticks(ui, wait)


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_approved_time_fixed_grant_covered_by_daily_time(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    open_request(launch_ui, tmp_path, ui, wait, overlay=overlay, scenario="approved-covered",
                 select_request=False)
    wait(lambda: ui.getValue("kiosk-request-tabs") == "approved", "opens on Approved time")
    approved_status(ui, wait, "ready")
    if overlay:
        assert ui.getText("kiosk-approved-running-status") == "Timer running"
        assert ui.getText("kiosk-approved-pause") == "Pause timer"
        total = ui.target("kiosk-approved-remaining")
        first = total.getValue()
        wait(lambda: total.getValue() < first, "daily allowance counts down during desktop use")
    else:
        assert ui.getText("kiosk-approved-running-status") == "Timer paused"
        assert ui.getText("kiosk-approved-use-allowance") == "SIGN IN NOW"
        assert ui.getValue("kiosk-approved-remaining") == 720
        assert ui.getText("kiosk-approved-daily") == "12m"
    assert ui.getText("kiosk-approved-grant") == "0m"
    assert not ui.showing("kiosk-approved-use-saved")
    assert not ui.showing("kiosk-approved-request-more")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_approved_time_warns_that_a_game_still_open_will_close(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    game_state = tmp_path / "game-state"
    open_request(launch_ui, tmp_path, ui, wait, overlay=overlay, scenario="approved-game-open",
                 request_release=game_state, select_request=False)
    wait(lambda: ui.getValue("kiosk-request-tabs") == "approved", "opens on Approved time")
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer running"
    assert ui.getText("kiosk-approved-soft-blocks-status") == "Soft blocked apps not allowed"
    assert ui.getText("kiosk-approved-saved-hint") == (
        "Ask for more game time. Signing in now closes your game."
    )
    assert not ui.showing("kiosk-approved-pause-hint")
    assert ui.showing("kiosk-approved-pause")

    game_state.write_text("game-closed")
    wait(lambda: ui.showing("kiosk-approved-pause-hint"), "ordinary hint returns when the game closes")
    assert not ui.showing("kiosk-approved-saved-hint")
    assert ui.getText("kiosk-approved-pause-hint") == "Pause to save time for later."


LOCK_SENTENCE = "Your screen will lock when game time ends."


# Soft-app time left, running or saved, gives each hint its second wording.
@pytest.mark.parametrize(("scenario", "overlay", "shown", "hint"), (
    ("approved-running-soft-apps", False, "pause",
     f"{LOCK_SENTENCE} Pause to save time for later."),
    ("approved-running-soft-apps", True, "pause",
     f"{LOCK_SENTENCE} Pause to save time for later."),
    ("approved-saved-soft-apps", False, "saved",
     f"Sign in to start your timer. {LOCK_SENTENCE}"),
    ("approved-saved-soft-apps", True, "saved",
     f"Sign in to start your timer. {LOCK_SENTENCE}"),
    ("approved-saved-no-daily-soft-apps", False, "saved",
     f"Use saved time, then sign in. {LOCK_SENTENCE}"),
    ("approved-saved-no-daily-soft-apps", True, "saved", f"Add saved time to the timer. {LOCK_SENTENCE}"),
    ("approved-saved-no-daily", True, "saved", "Add saved time to the timer."),
), ids=("running-kiosk", "running-overlay", "saved-kiosk", "saved-overlay",
        "saved-only-kiosk", "saved-only-overlay", "saved-only-overlay-without-game-time"))
def test_approved_time_hint_says_the_screen_locks_while_game_time_is_left(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, scenario, overlay, shown, hint):
    ui, wait = request_ui, wait_for_accessible_state
    open_request(launch_ui, tmp_path, ui, wait, overlay=overlay, scenario=scenario, select_request=False)
    wait(lambda: ui.getValue("kiosk-request-tabs") == "approved", "opens on Approved time")
    approved_status(ui, wait, "ready")
    soft = ui.getText("kiosk-approved-soft-blocks-status")
    assert soft.startswith("Soft blocked apps allowed for ") is scenario.endswith("-soft-apps")
    hidden = "saved" if shown == "pause" else "pause"
    assert ui.showing(f"kiosk-approved-{shown}-hint")
    assert ui.getText(f"kiosk-approved-{shown}-hint") == hint
    assert not ui.showing(f"kiosk-approved-{hidden}-hint")
    assert ui.showing("kiosk-request-cancel")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
@pytest.mark.parametrize("approved_soft_apps", (False, True), ids=("excluded", "included"))
def test_midnight_deadline_explanations_preserve_the_grant_and_session(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay, approved_soft_apps):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay,
                        scenario="approved-deadline-soft-apps" if approved_soft_apps else "approved-deadline",
                        select_request=False)
    wait(lambda: ui.getValue("kiosk-request-tabs") == "approved", "opens on Approved time")
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer running"
    soft_blocks = ui.target("kiosk-approved-soft-blocks-status")
    if approved_soft_apps:
        # Soft-app time runs to midnight and counts down with the timer.
        assert soft_blocks.getText().startswith("Soft blocked apps allowed for ")
        first = soft_blocks.getValue()
        wait(lambda: 0 < soft_blocks.getValue() < first, "soft-app time counts down")
    else:
        assert (soft_blocks.getText(), soft_blocks.getValue()) == ("Soft blocked apps not allowed", 0)
    assert ui.getText("kiosk-approved-deadline") == "Approved until 00:00"
    assert ui.target("kiosk-approved-deadline").get_parent() == ui.target("kiosk-request-status-panel")
    assert ui.getValue("kiosk-approved-remaining") > 0
    assert not ui.showing("kiosk-approved-use-saved")
    assert not ui.showing("kiosk-approved-saved-hint")
    # Rest of the day shows the lock sentence alone, and only with soft-app time.
    if approved_soft_apps:
        assert ui.showing("kiosk-approved-pause-hint")
        assert ui.getText("kiosk-approved-pause-hint") == LOCK_SENTENCE
    else:
        assert not ui.showing("kiosk-approved-pause-hint")
    title = "You can already use the computer until midnight."
    body = ("Take a break whenever you like. You can come back at any time until midnight. "
            "Asking for more time or pausing your timer won't give you any extra time today.")
    check_explanation(ui, wait, path, "kiosk-approved-pause", title, body, deadline=True)

    select_request_time(ui, wait)
    status(ui, wait, "Approved until midnight")
    ui.setValue("kiosk-duration", "0")
    assert ui.getValue("kiosk-soft-apps-toggle") is False
    # Asking again for the approved app choice explains the deadline instead.
    ui.setValue("kiosk-soft-apps-toggle", approved_soft_apps)
    status(ui, wait, "Approved until midnight")
    for action in ("kiosk-request-submit", "kiosk-request-use-later"):
        check_explanation(ui, wait, path, action, title, body, deadline=True)

    ui.setValue("kiosk-soft-apps-toggle", True)
    ui.setValue("kiosk-duration", "custom")
    ui.setText("kiosk-custom-duration", "0.09")
    status(ui, wait, "Approved until midnight")
    for action in ("kiosk-request-submit", "kiosk-request-use-later"):
        check_explanation(ui, wait, path, action, title, body, deadline=True)
    assert ui.getText("kiosk-custom-duration") == "0.09"
    ui.activate("kiosk-tab-approved")
    assert ui.getText("kiosk-approved-running-status") == "Timer running"
    assert ui.getText("kiosk-approved-deadline") == "Approved until 00:00"


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
@pytest.mark.parametrize("scenario,allow_soft", (
    ("approved-deadline", True),
    ("approved-deadline-soft-apps", False),
    ("approved-deadline-short-soft-apps", True),
), ids=("no-game-time", "game-time-until-midnight", "game-time-ends-before-midnight"))
def test_midnight_request_only_asks_for_game_time_until_midnight(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay, scenario, allow_soft):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay, scenario=scenario)
    status(ui, wait, "Approved until midnight")
    ui.setValue("kiosk-duration", "0")
    ui.setValue("kiosk-soft-apps-toggle", allow_soft)
    if not allow_soft:
        # Without soft apps Rest of the day changes nothing, so the deadline is explained.
        title = "You can already use the computer until midnight."
        body = ("Take a break whenever you like. You can come back at any time until midnight. "
                "Asking for more time or pausing your timer won't give you any extra time today.")
        check_explanation(ui, wait, path, "kiosk-request-submit", title, body, deadline=True)
        return
    ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait(lambda: bool(calls(path, method)), "asks the parent for soft apps until midnight")
    expected = [1000, 0, True]
    assert [call["values"] for call in calls(path, method)] == [
        expected if overlay else [1001, *expected]]


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_other_deadline_explains_pause_and_deferral_but_can_be_replaced(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay,
                        scenario="approved-other-deadline", select_request=False)
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer running"
    deadline = ui.getText("kiosk-approved-deadline")
    match = re.fullmatch(r"Approved until ((?:[01][0-9]|2[0-3]):[0-5][0-9])", deadline)
    assert match is not None and match[1] != "00:00"
    title = f"You can play until {match[1]}"
    body = (f"Take a break whenever you like. You can come back and play before {match[1]}. "
            "Pausing won’t make playtime last longer.")
    check_explanation(ui, wait, path, "kiosk-approved-pause", title, body, deadline=True)
    assert ui.getText("kiosk-approved-deadline") == deadline

    select_request_time(ui, wait)
    status(ui, wait, "Estimated remaining time: 30m")
    check_explanation(ui, wait, path, "kiosk-request-use-later", title, body, deadline=True)
    ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait(lambda: bool(calls(path, method)), "asks the parent for a replacement fixed grant")
    assert [call["values"] for call in calls(path, method)] == [
        [1000, 1800, False] if overlay else [1001, 1000, 1800, False]]


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_grant_status_retry_works_from_both_tabs_until_daily_only_is_known(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    timer_phase = tmp_path / "allowance-state"
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay, scenario="approved-retry",
                        request_release=timer_phase, select_request=False)
    status(ui, wait, "Time controls are busy. Try again.")
    assert ui.getValue("kiosk-request-tabs") == "request"
    assert not ui.state("kiosk-tab-approved", ui.api.StateType.SENSITIVE)
    ui.activate("kiosk-request-retry")
    ready(ui, wait)
    ui.activate("kiosk-tab-approved")
    approved_status(ui, wait, "unavailable", text="Time status unavailable")
    assert not ui.showing("kiosk-approved-remaining")
    ui.activate("kiosk-approved-retry")
    approved_status(ui, wait, "busy", text="Time controls are busy. Try again.")
    assert not ui.state("kiosk-tab-request", ui.api.StateType.SENSITIVE)
    assert not ui.state("kiosk-child-selector", ui.api.StateType.SENSITIVE)
    ui.activate("kiosk-approved-retry")
    approved_status(ui, wait, "recovery", text="Loading time status…")
    assert ui.showing("kiosk-approved-retry")
    assert ui.getText("kiosk-approved-retry") == "Loading…"
    assert not ui.state("kiosk-approved-retry", ui.api.StateType.SENSITIVE)
    assert not ui.showing("kiosk-approved-pause")
    assert not ui.showing("kiosk-approved-use-saved")
    approved_status(ui, wait, "ready")
    assert not ui.showing("kiosk-approved-status")
    assert len(calls(path, "GetGrantStatus")) >= 5
    assert not ui.showing("kiosk-approved-retry")
    assert not ui.showing("kiosk-approved-use-saved")
    assert not ui.showing("kiosk-approved-request-more")

    def timer_status(caption):
        return ui.showing("kiosk-approved-running-status") and ui.getText(
            "kiosk-approved-running-status") == caption

    if not overlay:
        wait(lambda: timer_status("Timer paused"), "signed-out allowance is paused")
        assert ui.getValue("kiosk-approved-remaining") == 720
        assert ui.getValue("kiosk-approved-daily") == 720
        assert ui.getText("kiosk-approved-use-allowance") == "SIGN IN NOW"
        assert ui.getText("kiosk-approved-saved-hint") == (
            "Sign in to start your timer."
        )
        assert not ui.showing("kiosk-approved-pause")
        timer_phase.write_text("running")
    wait(lambda: timer_status("Timer running"), "allowance is running")
    remaining = ui.getValue("kiosk-approved-remaining")
    assert 0 < remaining < 720
    assert ui.getValue("kiosk-approved-grant") == 0
    wait(lambda: 0 < ui.getValue("kiosk-approved-daily") < remaining
         and 0 < ui.getValue("kiosk-approved-remaining") < remaining,
         "daily allowance and remaining time count down between status reads")
    assert ui.getText("kiosk-approved-pause") == "Pause timer"
    assert ui.getText("kiosk-approved-pause-hint") == (
        "Pause to save time for later."
    )
    assert not ui.showing("kiosk-approved-saved-hint")
    assert not ui.showing("kiosk-approved-use-allowance")
    dialog_id = "kiosk-allowance-logout-confirmation"
    ui.activate("kiosk-approved-pause")
    confirmation = request_modal(ui, dialog_id)
    assert confirmation.getText("kiosk-allowance-logout-body") == (
        "You'll be signed out and your timer will pause. Anything you haven't saved will be lost. "
        "To keep it, choose Cancel, go back to your desktop and save your work before signing out."
    )
    assert confirmation.getText("kiosk-allowance-logout-confirm") == "SIGN OUT & PAUSE"
    confirmation.activate("kiosk-allowance-logout-cancel")
    wait_for_confirmation_closed(ui, wait, dialog_id)
    assert timer_status("Timer running")
    assert not calls(path, "PauseAllowance")
    ui.activate("kiosk-approved-pause")
    request_modal(ui, dialog_id).activate("kiosk-allowance-logout-confirm")
    if overlay:
        wait(lambda: bool(events(path, "close_overlay")), "sign-out closes the overlay")
    else:
        wait(lambda: len(calls(path, "PauseAllowance")) == 1 and timer_status("Timer running"),
             "the station refreshes after signing out the child")
        timer_phase.write_text("paused")
        wait(lambda: timer_status("Timer paused"), "the station notices that GNOME stopped counting")
        assert ui.getValue("kiosk-approved-remaining") == 665
        ui.activate("kiosk-approved-use-allowance")
        wait(lambda: ui.showing("kiosk-result-action") and re.fullmatch(
            r"Return to Sign-In \([123]\)", ui.getText("kiosk-result-action")),
            "allowance returns to the sign-in screen with a countdown")
        wait(lambda: bool(events(path, "logout")), "return countdown exits the kiosk")
    assert len(calls(path, "PauseAllowance")) == 1
    assert not calls(path, "PauseGrant") and not calls(path, "UseSavedTime")


def test_overlay_signs_out_to_pause_daily_allowance_with_a_grant_waiting(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=True, scenario="approved-running",
                        select_request=False)
    approved_status(ui, wait, "ready")
    daily, grant = ui.target("kiosk-approved-daily"), ui.target("kiosk-approved-grant")
    first = daily.getValue()
    wait(lambda: daily.getValue() < first, "daily allowance counts down first")
    assert grant.getValue() == 1080
    ui.activate("kiosk-approved-pause")
    request_modal(ui, "kiosk-allowance-logout-confirmation").activate("kiosk-allowance-logout-confirm")
    wait(lambda: bool(events(path, "close_overlay")), "sign-out closes the overlay")
    assert len(calls(path, "PauseAllowance")) == 1 and not calls(path, "PauseGrant")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_request_explanations_precede_validation_when_timer_is_running(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay,
                        scenario="approved-used-up", select_request=False)
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer running"
    select_request_time(ui, wait)
    ready(ui, wait)
    open_use_later(ui, wait)
    ui.setValue("kiosk-request-menu", False)
    assert not calls(path, "RequestDeferredAccess")

    cannot_save = "Rest of the day can't be saved as it won't give you any extra time today."
    pause_first = "Pause your timer first"
    pause_detail = ("Your timer is still running. If you want to ask for more time and use it later, "
                    "please pause your timer first.")
    ui.setValue("kiosk-duration", "0")
    check_explanation(ui, wait, path, "kiosk-request-use-later", cannot_save)

    ui.setValue("kiosk-duration", "custom")
    ui.setText("kiosk-custom-duration", "0.09")
    status(ui, wait, "Enter a number from 0.1 to 1440 minutes.")
    # Got it points to Pause timer on Approved time; the request stays as entered.
    check_explanation(ui, wait, path, "kiosk-request-use-later", pause_first, pause_detail,
                      tab="approved")
    assert ui.showing("kiosk-approved-pause")
    ui.setValue("kiosk-request-tabs", "request")
    assert ui.getText("kiosk-custom-duration") == "0.09"

    # Only saved credit counts against the deferred limit. The running timer
    # plus this request would exceed 24 hours, but the request alone fits.
    ui.setText("kiosk-custom-duration", "1440")
    assert ui.getText("kiosk-custom-duration") == "1440"
    check_explanation(ui, wait, path, "kiosk-request-use-later", pause_first, pause_detail,
                      tab="approved")
    ui.setValue("kiosk-request-tabs", "request")

    ui.setValue("kiosk-duration", "1800")
    ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait(lambda: bool(calls(path, method)), "asks the parent for more time while the timer runs")
    assert [call["values"] for call in calls(path, method)] == [
        [1000, 1800, False] if overlay else [1001, 1000, 1800, False]]


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_saved_approval_without_pause_stays_open_until_saved_time_is_used(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    release = tmp_path / "start-timer-release"
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay,
                        scenario="approved-saved-no-daily", request_release=release,
                        select_request=False)
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer paused"
    assert not ui.showing("kiosk-approved-pause")
    select_request_time(ui, wait)
    status(ui, wait, "Estimated remaining time: 38m")
    ui.setValue("kiosk-duration", "custom")
    ui.setText("kiosk-custom-duration", "1440")
    ui.activate("kiosk-request-menu")
    assert not ui.state("kiosk-request-use-later", ui.api.StateType.SENSITIVE)
    ui.setValue("kiosk-request-menu", False)
    ui.setValue("kiosk-duration", "1800")
    status(ui, wait, "Estimated remaining time: 38m")
    open_use_later(ui, wait)
    assert ui.getText("kiosk-request-status") == "Estimated remaining time: 38m"
    ui.activate("kiosk-request-use-later")
    approved_status(ui, wait, "ready")
    assert ui.getValue("kiosk-request-tabs") == "approved"
    assert ui.getText("kiosk-approved-running-status") == "Timer paused"
    assert ui.getValue("kiosk-approved-remaining") == 2280
    assert ui.getValue("kiosk-approved-grant") == 2280
    assert ui.getText("kiosk-approved-use-saved") == "Use saved time"
    assert [item["values"] for item in calls(path, "RequestDeferredAccess")] == [[1001, 1000, 1800, False, 5]]
    assert not calls(path, "PauseGrant") and not calls(path, "PauseAllowance")
    assert not events(path, "close_overlay") and not events(path, "logout")
    assert not events(path, "countdown-refresh")
    if overlay:
        return
    try:
        ui.activate("kiosk-approved-use-saved")
        approved_status(ui, wait, "pending", text="Starting timer…")
    finally:
        release.touch()
    wait(lambda: ui.showing("kiosk-result-title")
         and ui.getText("kiosk-result-title") == "Timer running", "timer started confirmation")
    assert [item["values"] for item in calls(path, "UseSavedTime")] == [[1001, 6]]
    wait(lambda: bool(events(path, "logout")), "started timer returns to sign-in")


def test_overlay_use_saved_time_refreshes_the_countdown_and_closes(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=True, scenario="approved-saved",
                        select_request=False)
    approved_status(ui, wait, "ready")
    ui.activate("kiosk-approved-use-saved")
    wait(lambda: ui.showing("kiosk-result-title")
         and ui.getText("kiosk-result-title") == "Timer running", "timer started confirmation")
    assert len(events(path, "countdown-refresh")) == 1
    assert [item["values"] for item in calls(path, "UseSavedTime")] == [[1001, 5]]
    wait(lambda: bool(events(path, "close_overlay")), "timer confirmation closes the overlay")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_cancelled_parent_prompt_keeps_deferred_mode_and_request_choices(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    release = tmp_path / "parent-cancel"
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay,
                        scenario="deferred-cancelled", request_release=release)
    status(ui, wait, "Estimated remaining time: 30m")
    ui.activate("kiosk-tab-approved")
    approved_status(ui, wait, "empty", text="No approved time available")
    assert not ui.showing("kiosk-approved-pause")
    select_request_time(ui, wait)
    ui.setValue("kiosk-approver-selector", "1010")
    ui.setValue("kiosk-soft-apps-toggle", True)
    open_use_later(ui, wait)
    ui.activate("kiosk-request-use-later")
    try:
        status(ui, wait, "Waiting for approval…")
        for control in ("kiosk-request-submit", "kiosk-request-menu", "kiosk-tab-approved",
                        "kiosk-child-selector", "kiosk-approver-selector", "kiosk-request-cancel"):
            assert not ui.state(control, ui.api.StateType.SENSITIVE)
        wait(lambda: bool(calls(path, "RequestDeferredAccess")), "parent request dispatched")
    finally:
        release.touch()
    status(ui, wait, "Estimated remaining time: 30m")
    assert ui.getValue("kiosk-approver-selector") == "1010"
    assert ui.getValue("kiosk-soft-apps-toggle") is True
    assert [item["values"] for item in calls(path, "RequestDeferredAccess")] == [[1001, 1010, 1800, True, 5]]
    assert not calls(path, "RequestOwnAccess" if overlay else "RequestAccess")
    assert not events(path, "countdown-refresh")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_stale_deferred_request_preserves_saved_time_and_refreshes_status(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay, scenario="deferred-stale")
    status(ui, wait, "Estimated remaining time: 38m")
    reads_before_request = len(calls(path, "GetGrantStatus"))
    open_use_later(ui, wait)
    ui.activate("kiosk-request-use-later")
    feedback = "The time status changed. Try again."
    status(ui, wait, feedback)
    wait(lambda: len(calls(path, "GetGrantStatus")) > reads_before_request, "status refreshed")
    assert ui.getValue("kiosk-request-tabs") == "request"
    ui.activate("kiosk-tab-approved")
    approved_status(ui, wait, "ready")
    assert ui.showing("kiosk-approved-use-saved")
    assert ui.getText("kiosk-approved-running-status") == "Timer paused"
    assert ui.getValue("kiosk-approved-remaining") == 480
    assert ui.showing("kiosk-approved-feedback")
    assert ui.getText("kiosk-approved-feedback") == feedback
    assert not events(path, "close_overlay") and not events(path, "logout")
    assert not events(path, "countdown-refresh")


@pytest.mark.parametrize("scenario, message", (
    ("pause-stale", "The time status changed. Try again."),
    ("pause-after-lock", "The timer could not be paused."),
))
def test_overlay_pause_refusal_and_failure_keep_the_form_open(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, scenario, message):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=True, scenario=scenario)
    ready(ui, wait)
    ui.activate("kiosk-tab-approved")
    approved_status(ui, wait, "ready")
    ui.activate("kiosk-approved-pause")
    lock_confirmation(ui).activate("kiosk-lock-confirm")
    wait(lambda: ui.showing("kiosk-approved-feedback")
         and ui.getText("kiosk-approved-feedback") == message, "pause failure is visible in the form")
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer running"
    assert len(calls(path, "PauseGrant")) == 1
    assert len(calls(path, "GetGrantStatus")) >= 2
    assert not events(path, "close_overlay")


def test_lost_redemption_reply_rereads_after_recovery_without_using_twice(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=False, scenario="redeem-lost",
                        select_request=False)
    wait(lambda: ui.getValue("kiosk-request-tabs") == "approved", "kiosk opens on Approved time")
    assert ui.getValue("kiosk-approved-remaining") == 480
    ui.activate("kiosk-approved-use-saved")
    approved_status(ui, wait, "ready")
    assert ui.getText("kiosk-approved-running-status") == "Timer running"
    assert ui.getValue("kiosk-approved-remaining") > 0
    assert not ui.showing("kiosk-approved-use-saved")
    assert [item["values"] for item in calls(path, "UseSavedTime")] == [[1001, 5]]
    assert len(calls(path, "GetGrantStatus")) >= 3


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_opening_form_stays_hidden_until_preferences_arrive(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    release = tmp_path / "preferences-release"
    try:
        _, path = launch_request(launch_ui, tmp_path, overlay=overlay, scenario="loading",
                                 loading_release=release, complete_language_setup=False,
                                 initial_language="en")
        wait_for_accessible_state(lambda: request_ui.showing("kiosk-request-window"),
                                  "request window is open")
        wait_for_accessible_state(lambda: bool(calls(path, "GetPreferences")),
                                  "preferences request is pending")
        assert not request_ui.showing("kiosk-request-submit")
        assert not request_ui.showing("kiosk-request-tabs")
        assert not events(path, "preferences-ready")
        assert not events(path, "preferences-release-timeout")
    finally:
        release.touch()
    wait_for_accessible_state(lambda: bool(events(path, "preferences-ready")),
                              "preferences response is delivered")
    approved_status(request_ui, wait_for_accessible_state, "ready")
    request_ui.activate("kiosk-tab-request")
    ready(request_ui, wait_for_accessible_state)
    status(request_ui, wait_for_accessible_state, "Estimated remaining time: 1h 17m")
    assert request_ui.getValue("kiosk-request-tabs") == "request"


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_control_disabled_never_submits(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, scenario="control-disabled", select_request=False)
    wait_for_accessible_state(
        lambda: request_ui.showing("kiosk-screen-limit-notice"), "disabled-screen explanation")
    assert request_ui.getText("kiosk-screen-limit-notice") == "Screen limit is not enabled in Parent App"
    assert request_ui.getValue("kiosk-request-tabs") == "request"
    assert not request_ui.state("kiosk-request-submit", request_ui.api.StateType.SENSITIVE)
    request_ui.activate("kiosk-tab-approved")
    approved_status(request_ui, wait_for_accessible_state, "disabled",
                    text="Screen limit is not enabled in Parent App")
    assert not request_ui.showing("kiosk-approved-pause")
    assert not request_ui.showing("kiosk-approved-use-saved")
    assert not calls(path, "RequestOwnAccess" if overlay else "RequestAccess")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_no_approver_explains_why_request_is_unavailable(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, scenario="no-approvers")
    status(request_ui, wait_for_accessible_state,
           "No local interactive administrator accounts are available.")
    assert not request_ui.state("kiosk-request-submit", request_ui.api.StateType.SENSITIVE)
    assert not calls(path, "RequestOwnAccess" if overlay else "RequestAccess")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_shared_predefined_approver_and_soft_choices_submit(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui = request_ui
    path = open_request(launch_ui, tmp_path, ui, wait_for_accessible_state,
                        overlay=overlay, scenario="no-remaining-time")
    ready(ui, wait_for_accessible_state)
    ui.setValue("kiosk-approver-selector", "1010")
    ui.activate("kiosk-duration-300")
    ui.setValue("kiosk-soft-apps-toggle", True)
    ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait_for_accessible_state(lambda: bool(calls(path, method)), "submitted request")
    assert calls(path, method)[0]["values"] == (
        [1010, 300, True] if overlay else [1001, 1010, 300, True]
    )


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_shared_rest_of_day_choice_submits_zero_seconds(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, scenario="approved-saved-no-daily")
    ready(request_ui, wait_for_accessible_state)
    request_ui.setValue("kiosk-duration", "0")
    status(request_ui, wait_for_accessible_state, "If approved, access until midnight.")
    assert not calls(path, "RequestDeferredAccess")
    request_ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait_for_accessible_state(lambda: bool(calls(path, method)), "rest-of-day request")
    assert calls(path, method)[0]["values"] == (
        [1000, 0, False] if overlay else [1001, 1000, 0, False]
    )


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_responsive_form_accepts_semantic_selection_and_submission(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay)
    ready(ui, wait)
    ui.activate("kiosk-duration-300")
    ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait_for_accessible_state(lambda: bool(calls(path, method)), "submitted request")
    assert calls(path, method)[0]["values"] == (
        [1000, 300, False] if overlay else [1001, 1000, 300, False]
    )


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_shared_custom_duration_preserves_fractional_minute_precision(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, scenario="remembered")
    ready(request_ui, wait_for_accessible_state)
    request_ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait_for_accessible_state(lambda: bool(calls(path, method)), "custom-duration request")
    assert calls(path, method)[0]["values"] == (
        [1010, 150, True] if overlay else [1001, 1010, 150, True]
    )


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
@pytest.mark.parametrize("seconds", (1800, 2700), ids=("30-minute-preset", "45-minute-custom"))
def test_custom_45_minutes_and_30_minute_preset_submit_distinct_durations(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay, seconds):
    ui = request_ui
    path = open_request(launch_ui, tmp_path, ui, wait_for_accessible_state,
                        overlay=overlay, scenario="remembered")
    ready(ui, wait_for_accessible_state)
    ui.setText("kiosk-custom-duration", "45")
    wait_for_accessible_state(
        lambda: any(call["values"][1:3] == ["custom", 45.0]
                    for call in calls(path, "UpdateRequestPreferencesWithUnit")),
        "custom 45-minute choice saved",
    )
    if seconds == 1800:
        assert ui.target("kiosk-duration-1800").get_name() == "Request 30 minutes"
        ui.activate("kiosk-duration-1800")
        wait_for_accessible_state(
            lambda: any(call["values"][1] == "1800"
                        for call in calls(path, "UpdateRequestPreferencesWithUnit")),
            "30-minute preset replaces custom choice",
        )
    ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait_for_accessible_state(lambda: bool(calls(path, method)), "duration submitted")
    assert calls(path, method)[0]["values"] == (
        [1010, seconds, True] if overlay else [1001, 1010, seconds, True]
    )


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
@pytest.mark.parametrize("scenario", ("custom-too-small", "custom-too-large"))
def test_shared_custom_duration_rejects_values_outside_range(
        launch_ui, request_ui, wait_for_accessible_state,
        tmp_path, overlay, scenario):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, scenario=scenario)
    ready(request_ui, wait_for_accessible_state)
    request_ui.activate("kiosk-request-submit")
    status(request_ui, wait_for_accessible_state,
           "Enter a number from 0.1 to 1440 minutes.")
    assert not calls(path, "RequestOwnAccess" if overlay else "RequestAccess")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_custom_hours_range_feedback(launch_ui, request_ui, wait_for_accessible_state,
                                     tmp_path, overlay):
    ui = request_ui
    path = open_request(launch_ui, tmp_path, ui, wait_for_accessible_state,
                        overlay=overlay, scenario="custom-too-large")
    ready(ui, wait_for_accessible_state)
    ui.setValue("kiosk-custom-duration-units", "hours")
    ui.setText("kiosk-custom-duration", "200")
    status(ui, wait_for_accessible_state, "Allowed range: 0.0016666667 – 24 hours.")
    ui.activate("kiosk-request-submit")
    status(ui, wait_for_accessible_state, "Allowed range: 0.0016666667 – 24 hours.")
    assert not calls(path, "RequestOwnAccess" if overlay else "RequestAccess")


def test_kiosk_child_selection_reloads_that_childs_preferences(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path):
    ui = request_ui
    path = open_request(launch_ui, tmp_path, ui, wait_for_accessible_state,
                        overlay=False)
    ready(ui, wait_for_accessible_state)
    ui.activate("kiosk-child-selector")
    ui.activate("kiosk-child-choice-1002")
    wait_for_accessible_state(
        lambda: any(call["values"] == [1002] for call in calls(path, "GetPreferences")),
        "selected child's preferences",
    )


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
@pytest.mark.parametrize("stale", (False, True), ids=("remembered", "removed-accounts"))
def test_local_selections_restore_only_eligible_accounts(
        launch_ui, request_ui, wait_for_accessible_state,
        tmp_path, overlay, stale):
    selections = tmp_path / "request-selections.json"
    selections.write_text(json.dumps({
        "child_uid": 9999 if stale else 1002,
        "approver_uid": 9998 if stale else 1010,
    }))
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, selections_path=selections)
    ready(request_ui, wait_for_accessible_state)
    target = 1001 if overlay or stale else 1002
    approver = 1000 if stale else 1010
    assert calls(path, "GetPreferences")[0]["values"] == [target]
    if overlay:
        assert not request_ui.state("kiosk-child-selector", request_ui.api.StateType.SENSITIVE)
        assert not calls(path, "ListManagedUsers")
        assert json.loads(selections.read_text())["child_uid"] == (9999 if stale else 1002)
    request_ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait_for_accessible_state(lambda: bool(calls(path, method)), "request with local selections")
    assert calls(path, method)[0]["values"] == (
        [approver, 1800, False] if overlay else [target, approver, 1800, False]
    )


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_local_selection_changes_are_saved_before_submission(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    selections = tmp_path / "request-selections.json"
    ui = request_ui
    path = open_request(launch_ui, tmp_path, ui, wait_for_accessible_state,
                        overlay=overlay, selections_path=selections)
    ready(ui, wait_for_accessible_state)
    ui.setValue("kiosk-approver-selector", "1010")
    wait_for_accessible_state(
        lambda: selections.exists() and json.loads(selections.read_text()).get("approver_uid") == 1010,
        "locally saved approver",
    )
    if not overlay:
        ui.setValue("kiosk-child-selector", "1002")
        wait_for_accessible_state(
            lambda: json.loads(selections.read_text()).get("child_uid") == 1002,
            "locally saved child",
        )
        ready(ui, wait_for_accessible_state)
    stored = json.loads(selections.read_text())
    assert stored == ({"approver_uid": 1010} if overlay else
                      {"child_uid": 1002, "approver_uid": 1010})
    assert not calls(path, "RequestOwnAccess" if overlay else "RequestAccess")


def test_kiosk_no_child_explains_how_to_continue(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path):
    open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                 overlay=False, scenario="no-children", select_request=False)
    status(request_ui, wait_for_accessible_state,
           "No local standard accounts are available. Create one, then reopen this screen.")
    assert request_ui.getValue("kiosk-request-tabs") == "request"


def test_child_overlay_uses_fixed_child_identity(launch_ui, request_ui,
                                                  wait_for_accessible_state, tmp_path):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=True, select_request=False)
    wait_for_accessible_state(
        lambda: bool(calls(path, "GetOwnAccount")), "own child identity lookup",
    )
    assert not request_ui.state("kiosk-child-selector", request_ui.api.StateType.SENSITIVE)
    assert not calls(path, "ListManagedUsers")


def test_child_overlay_activation_reuses_its_wayland_surface(
        launch_ui, request_ui, wait_for_accessible_state):
    initial_token = 'onpc-test-child-request-initial'
    primary, protocol_log = launch_ui('child_overlay_preview', environment_overrides={
        'WAYLAND_DEBUG': 'client', 'XDG_ACTIVATION_TOKEN': initial_token,
    })
    select_request_time(request_ui, wait_for_accessible_state)

    def activated_surface(token):
        # These synthetic tokens witness protocol delivery to the compositor.
        # Focus still depends on a compositor accepting a real click token.
        pattern = rf'xdg_activation_v1[#@]\d+\.activate\("{re.escape(token)}", (wl_surface[#@]\d+)\)'
        match = re.search(pattern, protocol_log.read_text(encoding='utf-8', errors='replace'))
        return match.group(1) if match else None

    wait_for_accessible_state(
        lambda: activated_surface(initial_token), 'initial Wayland activation on the request surface')
    original_surface = activated_surface(initial_token)
    # Check the request belongs to the activated window. Other GTK surfaces
    # (popovers, dialogs) cannot establish fullscreen placement for it.
    protocol = protocol_log.read_text(encoding='utf-8', errors='replace')
    shell_surface = re.search(
        rf'get_xdg_surface\(new id (xdg_surface[#@]\d+), {re.escape(original_surface)}\)', protocol)
    assert shell_surface
    toplevel = re.search(
        rf'{re.escape(shell_surface[1])}\.get_toplevel\(new id (xdg_toplevel[#@]\d+)\)', protocol)
    assert toplevel and f'{toplevel[1]}.set_fullscreen(' in protocol
    # The component entry uses the same application ID and command-line
    # dispatch on the private bus. A relay exits after the existing app handles it.
    for token in ('onpc-test-child-request-repeat-one', 'onpc-test-child-request-repeat-two'):
        relay, _log = launch_ui('request_component_preview', complete_language_setup=False,
                                environment_overrides={
                                    'ONPC_REQUEST_COMPONENT_OVERLAY': '1',
                                    'XDG_ACTIVATION_TOKEN': token,
                                })
        assert relay.wait(timeout=10) == 0
        wait_for_accessible_state(lambda: activated_surface(token) is not None,
                                  'fresh Wayland activation from the repeat launcher')
        assert activated_surface(token) == original_surface

    assert primary.poll() is None
    assert request_ui.getValue('kiosk-request-tabs') == 'request'


@pytest.mark.parametrize("overlay, scenario, expected", (
    (False, "denied", "Request denied"), (True, "denied", "Request denied"),
    (False, "cancelled", "Estimated remaining time: 1h 17m"),
    (True, "cancelled", "Estimated remaining time: 1h 17m"),
))
def test_outcomes_are_actionable_and_redacted(launch_ui, request_ui,
                                              wait_for_accessible_state, tmp_path,
                                              overlay, scenario, expected):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, scenario=scenario)
    ready(request_ui, wait_for_accessible_state)
    request_ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait_for_accessible_state(lambda: bool(calls(path, method)), "request outcome")
    if scenario == "denied":
        status(request_ui, wait_for_accessible_state, expected)
        ready(request_ui, wait_for_accessible_state)
    else:
        status(request_ui, wait_for_accessible_state, expected)


def test_late_saved_balance_keeps_kiosk_denial_visible(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path):
    ui, wait = request_ui, wait_for_accessible_state
    release = tmp_path / "release-updated-balance"
    try:
        path = open_request(launch_ui, tmp_path, ui, wait, overlay=False,
                            scenario="denied-with-delayed-saved-time", loading_release=release)
        ready(ui, wait)
        ui.setValue("kiosk-duration", "900")
        wait(lambda: any(call["values"] == [1001, 900] for call in calls(path, "GetGrantStatus")),
             "updated balance request is pending")
        ui.activate("kiosk-request-submit")
        status(ui, wait, "Request denied")
    finally:
        release.touch()

    approved_status(ui, wait, "ready")
    assert ui.getValue("kiosk-request-tabs") == "request"
    assert ui.showing("kiosk-request-status")
    assert ui.getText("kiosk-request-status") == "Request denied"
    assert ui.state("kiosk-request-submit", ui.api.StateType.SENSITIVE)


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_service_failure_shows_only_redacted_public_copy(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                 overlay=overlay, scenario="service-failure")
    ready(request_ui, wait_for_accessible_state)
    request_ui.activate("kiosk-request-submit")
    wait_for_accessible_state(
        lambda: request_ui.showing("kiosk-result-title")
        and request_ui.getText("kiosk-result-title") == "Request unavailable",
        "redacted failure title is public",
    )
    detail = request_ui.getText("kiosk-result-detail")
    assert "org.example" not in detail
    assert "/private/path" not in detail


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_single_flight_disables_request_controls_while_authentication_is_active(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    release = tmp_path / "request-release"
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, scenario="slow-request", request_release=release)
    ready(request_ui, wait_for_accessible_state)
    try:
        request_ui.activate("kiosk-request-submit")
        wait_for_accessible_state(
            lambda: not request_ui.state("kiosk-request-submit", request_ui.api.StateType.SENSITIVE),
            "single-flight request is disabled")
        method = "RequestOwnAccess" if overlay else "RequestAccess"
        wait_for_accessible_state(lambda: len(calls(path, method)) == 1,
                                  "one in-flight request")
        assert not request_ui.state("kiosk-request-cancel", request_ui.api.StateType.SENSITIVE)
        # Observe the disabled form while the single request is in flight.
        assert request_ui.showing("kiosk-request-window")
        assert request_ui.showing("kiosk-request-submit")
        assert not request_ui.state("kiosk-request-submit", request_ui.api.StateType.SENSITIVE)
        assert request_ui.absent("kiosk-result-title", within="kiosk-request-window")
        assert len(calls(path, method)) == 1
    finally:
        # Complete the synthetic authentication after checking the busy form.
        release.touch()
    expected = "Time granted" if overlay else "Request approved"
    wait_for_accessible_state(
        lambda: request_ui.showing("kiosk-result-title")
        and request_ui.getText("kiosk-result-title") == expected,
        "completed request is public")
    assert request_ui.showing("kiosk-request-window")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_mute_control_stays_hidden_with_remembered_preferences(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, scenario="remembered")
    ready(request_ui, wait_for_accessible_state)
    assert request_ui.absent("kiosk-mute-button", within="kiosk-request-window")
    assert not calls(path, "SetRequestMuted")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_cancel_uses_each_modes_idle_exit_behavior(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, select_request=False)
    request_ui.activate("kiosk-request-cancel")
    expected = "close_overlay" if overlay else "logout"
    wait_for_accessible_state(lambda: bool(events(path, expected)), f"Cancel {expected}")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_result_action_uses_each_modes_exit_behavior(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, scenario="service-failure")
    ready(request_ui, wait_for_accessible_state)
    request_ui.activate("kiosk-request-submit")
    wait_for_accessible_state(
        lambda: request_ui.showing("kiosk-result-title")
        and request_ui.getText("kiosk-result-title") == "Request unavailable",
        "failure result")
    wait_for_accessible_state(lambda: request_ui.find("kiosk-report-row") is not None,
                              "report choice published")
    request_ui.activate("kiosk-report-row")
    request_ui.activate("kiosk-result-action")
    expected = "close_overlay" if overlay else "logout"
    wait_for_accessible_state(lambda: bool(events(path, expected)), f"result {expected}")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_approval_uses_each_modes_result_exit_callback(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay)
    ready(request_ui, wait_for_accessible_state)
    request_ui.activate("kiosk-request-submit")
    wait_for_accessible_state(
        lambda: request_ui.showing("kiosk-result-title")
        and request_ui.getText("kiosk-result-title") == (
            "Time granted" if overlay else "Request approved"),
        "approval result is public",
    )
    expected = "close_overlay" if overlay else "logout"
    wait_for_accessible_state(lambda: bool(events(path, expected)), f"approved {expected}")
    assert len(events(path, "countdown-refresh")) == int(overlay)


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_footer_estimate_tracks_requested_duration(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay)
    status(request_ui, wait_for_accessible_state,
           "Estimated remaining time: 1h 17m")
    request_ui.activate("kiosk-duration-300")
    status(request_ui, wait_for_accessible_state,
           "Estimated remaining time: 52m")
    assert calls(path, "GetGrantStatus")[-1]["values"] == [1001, 300]


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
@pytest.mark.parametrize("scenario, expected", (
    ("rest-of-day", "If approved, access until midnight."),
    ("two-hours-grant-only", "Estimated remaining time: 2h"),
    ("estimate-unavailable", "Time estimate unavailable"),
))
def test_footer_special_cases_keep_requests_available(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay, scenario, expected):
    path = open_request(launch_ui, tmp_path, request_ui, wait_for_accessible_state,
                        overlay=overlay, scenario=scenario, select_request=scenario == "rest-of-day")
    status(request_ui, wait_for_accessible_state, expected)
    assert request_ui.state("kiosk-request-submit", request_ui.api.StateType.SENSITIVE)
    if scenario == "estimate-unavailable":
        assert request_ui.absent("feedback-dialog", within="kiosk-request-window")
        request_ui.activate("kiosk-request-cancel")
        expected_exit = "close_overlay" if overlay else "logout"
        wait_for_accessible_state(lambda: bool(events(path, expected_exit)),
                                  "unavailable estimate leaves Cancel usable")
    if scenario == "rest-of-day":
        open_use_later(request_ui, wait_for_accessible_state)
        assert request_ui.getText("kiosk-request-status") == expected
        assert not calls(path, "GetTimeStatus")
    if scenario == "two-hours-grant-only":
        assert request_ui.getValue("kiosk-request-tabs") == "request"
        request_ui.activate("kiosk-tab-approved")
        approved_status(request_ui, wait_for_accessible_state, "empty",
                        text="No approved time available")
        assert request_ui.getValue("kiosk-approved-remaining") == 0
        assert request_ui.getText("kiosk-approved-remaining") == "0m"
        request_ui.activate("kiosk-approved-request-more")
        wait_for_accessible_state(lambda: request_ui.getValue("kiosk-request-tabs") == "request",
                                  "Request more time opens Request time")


def test_footer_estimate_changes_with_selected_child(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path):
    ui = request_ui
    path = open_request(launch_ui, tmp_path, ui, wait_for_accessible_state,
                        overlay=False)
    status(ui, wait_for_accessible_state,
           "Estimated remaining time: 1h 17m")
    ui.setValue("kiosk-child-selector", "1002")
    status(ui, wait_for_accessible_state,
           "Estimated remaining time: 45m")
    assert calls(path, "GetGrantStatus")[-1]["values"] == [1002, 1800]


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_older_broker_reports_saved_time_unavailable_and_can_still_approve_now(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui, wait = request_ui, wait_for_accessible_state
    path = open_request(launch_ui, tmp_path, ui, wait, overlay=overlay, scenario="older-broker",
                        select_request=False)
    status(ui, wait, "Estimated remaining time: 1h 17m")
    ui.activate("kiosk-request-menu")
    assert not ui.state("kiosk-request-use-later", ui.api.StateType.SENSITIVE)
    ui.setValue("kiosk-request-menu", False)
    ui.activate("kiosk-tab-approved")
    approved_status(ui, wait, "unavailable", text="Time status unavailable")
    assert not ui.showing("kiosk-approved-remaining")
    assert not ui.showing("kiosk-approved-pause")
    ui.activate("kiosk-tab-request")
    ui.activate("kiosk-request-submit")
    wait(lambda: ui.showing("kiosk-result-title"), "legacy approval result")
    assert ui.getText("kiosk-result-title") == ("Time granted" if overlay else "Request approved")
    assert len(calls(path, "RequestOwnAccess" if overlay else "RequestAccess")) == 1
    assert not calls(path, "RequestDeferredAccess")


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_footer_estimate_tracks_custom_edits_and_preserves_validation(
        launch_ui, request_ui, wait_for_accessible_state, tmp_path, overlay):
    ui = request_ui
    open_request(launch_ui, tmp_path, ui, wait_for_accessible_state,
                 overlay=overlay, scenario="remembered")
    status(ui, wait_for_accessible_state,
           "Estimated remaining time: 49m 30s")
    for value, expected in (
        ("0.5", "Estimated remaining time: 47m 30s"),
        ("0.09", "Enter a number from 0.1 to 1440 minutes."),
        ("5", "Estimated remaining time: 52m"),
    ):
        ui.setText("kiosk-custom-duration", value)
        status(ui, wait_for_accessible_state, expected)
