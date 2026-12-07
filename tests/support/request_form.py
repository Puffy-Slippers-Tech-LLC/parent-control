"""Shared launch and event readers for the request-form component fixture."""

from tests.support.events import read_events


def launch_request(launch_ui, tmp_path, *, overlay, scenario="normal", selections_path=None,
                   wait_for_application=False, complete_language_setup=True,
                   loading_release=None, request_release=None, feedback_status=202,
                   feedback_retry_release=None, feedback_retry_status=202, initial_language=None):
    path = tmp_path / f"request-{overlay}-{scenario}.jsonl"
    application, _log = launch_ui(
        "request_component_preview", wait_for_application=wait_for_application,
        complete_language_setup=complete_language_setup,
        environment_overrides={
            **({"ONPC_LANGUAGE_INITIAL": initial_language} if initial_language is not None else {}),
            "ONPC_REQUEST_COMPONENT_EVENTS_PATH": str(path),
            "ONPC_REQUEST_COMPONENT_OVERLAY": "1" if overlay else "0",
            "ONPC_REQUEST_COMPONENT_SCENARIO": scenario,
            "ONPC_REQUEST_COMPONENT_SELECTIONS_PATH": str(selections_path or ""),
            "ONPC_REQUEST_COMPONENT_LOADING_RELEASE": str(loading_release or ""),
            "ONPC_REQUEST_COMPONENT_REQUEST_RELEASE": str(request_release or ""),
            "ONPC_FEEDBACK_STATUS": str(feedback_status),
            "ONPC_FEEDBACK_RETRY_RELEASE": str(feedback_retry_release or ""),
            "ONPC_FEEDBACK_RETRY_STATUS": str(feedback_retry_status),
        },
    )
    return application, path


def calls(path, method):
    return [item for item in read_events(path)
            if item["event"] == "call" and item["method"] == method]


def events(path, event):
    return [item for item in read_events(path) if item["event"] == event]


def select_request_time(ui, wait):
    """Choose Request time before exercising request controls."""
    wait(lambda: ui.showing('kiosk-request-tabs')
         and ui.state('kiosk-request-tabs', ui.api.StateType.SENSITIVE), 'request tabs available')
    ui.setValue('kiosk-request-tabs', 'request')


def submit_request(ui, wait):
    """Submit once after the component's request control becomes ready."""
    select_request_time(ui, wait)
    wait(lambda: ui.state('kiosk-request-submit', ui.api.StateType.SENSITIVE),
         'request is ready')
    ui.activate('kiosk-request-submit')


def open_preset_preferences(ui, wait):
    """Use the request menu and await the asynchronous language read."""
    ui.setValue('kiosk-menu-button', 'preferences')
    wait(lambda: ui.showing('preferences-tabs'), 'preferences available')
    ui.setValue('preferences-tabs', 'presets')
