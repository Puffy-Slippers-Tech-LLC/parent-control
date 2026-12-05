"""Shared request controls remain usable at supported display scales."""

import pytest

from tests.support.request_form import calls, launch_request, select_request_time


pytestmark = pytest.mark.ui


def test_child_preview_language_survives_overlay_cancel_and_reopen(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    from tests.support.localization_review import switch_language
    ui, wait = automation, wait_for_accessible_state
    language_file = tmp_path / 'language'
    environment = {'OH_NO_PARENT_CONTROL_PREVIEW_LANGUAGE_FILE': str(language_file)}
    process, _log = launch_ui('child_overlay_preview', environment_overrides=environment)
    switch_language(ui, wait, 'kiosk', 'de')
    assert language_file.read_text(encoding='utf-8') == 'de'
    ui.activate('kiosk-request-cancel')
    process.wait(timeout=10)
    assert language_file.read_text(encoding='utf-8') == 'de'
    ui.reconstruct('child-request')
    launch_ui('child_overlay_preview', environment_overrides=environment)
    select_request_time(ui, wait)
    wait(lambda: ui.getText('kiosk-request-submit') == 'Anfragen und jetzt nutzen',
         'reopened overlay reads the shared preview language')


# Pair representative script changes with both shared-form surfaces. Exhaustive
# catalogue checks do not need a GUI journey for every independent language.
@pytest.mark.parametrize('overlay,dpi_scale,language', [
    (False, 1, 'de'), (True, 1.25, 'zh-Hans'),
    (False, 1, 'he'), (True, 1.25, 'ta'),
])
def test_translated_request_preserves_choices_and_custom_draft(
        launch_ui, automation, request_display_scale, wait_for_accessible_state,
        tmp_path, overlay, dpi_scale, language):
    from tests.support.localization_review import switch_language, review_frame
    ui, wait = automation, wait_for_accessible_state
    _process, path = launch_request(launch_ui, tmp_path, overlay=overlay,
                                   scenario='remembered', wait_for_application=False)
    select_request_time(ui, wait)
    wait(lambda: ui.state('kiosk-request-submit', ui.api.StateType.SENSITIVE), 'ready')
    ui.setText('kiosk-custom-duration', '2.75')
    wait(lambda: ui.content('kiosk-custom-duration') == '2.75', 'custom draft typed')
    switch_language(ui, wait, 'kiosk', language)
    assert ui.content('kiosk-custom-duration') == '2.75'
    visible = {'de': 'Anfragen und jetzt nutzen', 'zh-Hans': '请求并立即使用',
               'he': 'לבקש ולהשתמש עכשיו', 'ta': 'கேட்டு இப்போதே பயன்படுத்தவும்'}
    assert ui.getText('kiosk-request-submit') == visible[language]
    request_tab = {'de': 'Zeit anfragen', 'zh-Hans': '请求时间',
                   'he': 'לבקש זמן', 'ta': 'நேரம் கேட்கவும்'}
    assert ui.getText('kiosk-tab-request') == request_tab[language]
    review_frame('request-' + language + ('-overlay' if overlay else '-kiosk'))
    soft_label = ui.text('kiosk-soft-apps-label')
    ui.activate('kiosk-request-submit')
    method = 'RequestOwnAccess' if overlay else 'RequestAccess'
    wait(lambda: bool(calls(path, method)), 'translated request submits')
    assert calls(path, method)[0]['values'] == (
        [1010, 165, True] if overlay else [1001, 1010, 165, True])
    soft = {'de': 'Vorübergehend freigebbare Apps erlauben',
            'zh-Hans': '允许使用需授权的应用',
            'he': 'מתן גישה ליישומים החסומים עם אפשרות להיתר זמני',
            'ta': 'தற்காலிகமாகத் தடையை நீக்கக்கூடிய செயலிகளை அனுமதிக்கவும்'}
    assert soft_label == soft[language]


@pytest.mark.parametrize("overlay", (False, True), ids=("kiosk", "child-overlay"))
def test_request_time_layout_ignores_approved_time_height(hermetic_ui_session, overlay):
    """Isolated check of the form's size request; no product surface is launched.

    The component tests read the message itself through the Application UI API.
    """
    import subprocess
    import sys
    from tests.support.paths import ROOT

    # The AT-SPI observer loads GTK 3, so measure GTK 4 in one waited child.
    script = '''
import sys
import time
import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gdk, Gtk
from common.oh_no_parent_control_ui import messages as m
from common.oh_no_parent_control_ui.grant_client import GrantStatus
from kiosk.oh_no_parent_control_kiosk.request_content import RequestContent

Gtk.init()
provider = Gtk.CssProvider()
provider.load_from_path('kiosk/oh_no_parent_control_kiosk/style.css')
Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                          Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
nothing = lambda *_: None
form = RequestContent(nothing, nothing, lock_child_selector=sys.argv[1] == 'True')
window = Gtk.Window(child=form)
form.set_accounts([(1001, 'Alex', '')])
form.set_approvers([(1000, 'Taylor', '')])
form.set_preferences({'parent_control_enabled': True})
form.set_grant_actions(request_use_later=nothing, pause=nothing, use_saved=nothing, retry=nothing)
now = int(time.time())
form.set_grant_status('ready', GrantStatus(
    5, now, 0, 1070, 1070, 1070, 0, 'fixed', now + 1070, 0, False, soft_app_open=True))
form.select_tab('request')

def height(widget):
    return widget.measure(Gtk.Orientation.VERTICAL, 360).natural

request_height = height(form._screen_limit_overlay)
assert height(form._pages) == request_height, (height(form._pages), request_height)
form.select_tab('approved')
approved_height = height(form._pages)
form.select_tab('request')
form.set_grant_feedback(m.TIME_STATUS_CHANGED)
assert height(form._pages) == request_height
form.select_tab('approved')
assert form._approved_feedback.get_visible() and height(form._pages) > approved_height
form.select_tab('request')
assert height(form._pages) == request_height
window.destroy()
'''
    result = subprocess.run([sys.executable, '-c', script, str(overlay)], cwd=ROOT,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("overlay,dpi_scale", (
    (False, 1), (True, 1.25),
), ids=("kiosk", "child-fractional"))
def test_request_layout_keeps_all_choices_and_submission_reachable(
        launch_ui, automation, request_display_scale, wait_for_accessible_state,
        tmp_path, overlay, dpi_scale):
    """Exercise the full form through public IDs after actual display scaling."""
    _process, path = launch_request(
        launch_ui, tmp_path, overlay=overlay, scenario="approved-saved",
        wait_for_application=False,
    )
    ui = automation
    wait_for_accessible_state(
        lambda: ui.showing("kiosk-approved-remaining")
        and ui.getValue("kiosk-approved-remaining") == 73 * 60 + 3,
        "scaled form opens on Approved time with the remaining time",
    )
    assert ui.showing("kiosk-approved-use-saved")
    ui.activate("kiosk-tab-request")
    ui.activate("kiosk-request-menu")
    assert ui.showing("kiosk-request-use-later")
    ui.setValue("kiosk-request-menu", False)
    ui.setValue("kiosk-approver-selector", "1010")
    ui.activate("kiosk-duration-300")
    ui.activate("kiosk-request-submit")
    method = "RequestOwnAccess" if overlay else "RequestAccess"
    wait_for_accessible_state(lambda: bool(calls(path, method)),
                              "scaled form submits selected values")
    assert calls(path, method)[0]["values"] == (
        [1010, 300, False] if overlay else [1001, 1010, 300, False]
    )


@pytest.mark.parametrize("overlay,dpi_scale", (
    (False, 1), (True, 1.25),
), ids=("kiosk", "child-fractional"))
def test_game_still_open_message_keeps_the_timer_action_reachable(
        launch_ui, automation, request_display_scale, wait_for_accessible_state,
        tmp_path, overlay, dpi_scale):
    """The open-game warning stays visible alongside the timer action."""
    launch_request(launch_ui, tmp_path, overlay=overlay, scenario="approved-game-open",
                   wait_for_application=False)
    ui = automation
    wait_for_accessible_state(lambda: ui.showing("kiosk-approved-saved-hint"),
                              "scaled form shows the open-game message")
    assert ui.getText("kiosk-approved-saved-hint") == (
        "Ask for more game time. Signing in now closes your game.")
    assert ui.showing("kiosk-approved-pause")
    assert ui.state("kiosk-approved-pause", ui.api.StateType.SENSITIVE)
    assert ui.showing("kiosk-request-cancel")


@pytest.mark.parametrize("overlay,dpi_scale,language", (
    (False, 1, "de"), (True, 1.25, "ta"),
), ids=("kiosk-de", "child-fractional-ta"))
def test_translated_game_time_hint_keeps_the_timer_action_reachable(
        launch_ui, automation, request_display_scale, wait_for_accessible_state,
        tmp_path, overlay, dpi_scale, language):
    """The longest hints, saying the screen locks when game time ends, wrap in long translations."""
    from tests.support.localization_review import review_frame, switch_language
    ui, wait = automation, wait_for_accessible_state
    launch_request(launch_ui, tmp_path, overlay=overlay, scenario="approved-saved-no-daily-soft-apps",
                   wait_for_application=False)
    wait(lambda: ui.showing("kiosk-approved-saved-hint"), "scaled form shows the saved-time hint")
    english = ui.getText("kiosk-approved-saved-hint")
    assert english.endswith("Your screen will lock when game time ends.")
    switch_language(ui, wait, "kiosk", language)
    wait(lambda: ui.getText("kiosk-approved-saved-hint") != english, "translated saved-time hint")
    review_frame(f"approved-game-time-hint-{language}" + ("-overlay" if overlay else "-kiosk"))
    assert ui.showing("kiosk-approved-saved-hint")
    assert ui.showing("kiosk-approved-use-saved")
    assert ui.state("kiosk-approved-use-saved", ui.api.StateType.SENSITIVE)
    assert ui.showing("kiosk-request-cancel")
