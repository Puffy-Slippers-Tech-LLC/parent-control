"""Product fault reporting and installed test observation."""

from dataclasses import replace
import json
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from common.oh_no_parent_control_ui.errors import ErrorHandler, ErrorReport, install_exception_hooks
from common.oh_no_parent_control_ui import feedback_transport as transport
from oh_no_parent_control_kiosk.main import RequestWindow
from tests.support import product_failure_journal as journal


@pytest.fixture
def product_failure_span(monkeypatch):
    boot = '1' * 32
    start = journal.Boundary(boot, 100, 'start-cursor', 'start')
    end = journal.Boundary(boot, 200, 'end-cursor', 'end')
    settle = journal.Boundary(boot, 250, 'settle-cursor', 'settle')
    run = Mock()
    monkeypatch.setattr(journal, '_boot', lambda: boot)
    monkeypatch.setattr(journal, 'capture_boundary', lambda: settle)
    monkeypatch.setattr(journal, 'SETTLE_SECONDS', 0)
    monkeypatch.setattr(journal, 'os', SimpleNamespace(geteuid=lambda: 0, environ=journal.os.environ))
    monkeypatch.setattr(journal.subprocess, 'run', run)

    def marker(boundary):
        return {'_BOOT_ID': boot, '_TRANSPORT': 'journal', '_UID': '0',
                '__CURSOR': boundary.cursor, journal.FENCE: boundary.token,
                '__MONOTONIC_TIMESTAMP': str(boundary.monotonic_usec)}

    def read(*rows, late=(), opening=True, seal=True, trailing=(), stderr=b'', role_uids=True):
        records = [*rows, marker(end), *late]
        if opening:
            records.insert(0, marker(start))
        if seal:
            records.append(marker(settle))
        records.extend(trailing)
        output = b'\n'.join(row if isinstance(row, bytes) else json.dumps(row).encode()
                            for row in records)
        run.return_value = subprocess.CompletedProcess([], bool(stderr), output, stderr)
        roles = {'parent_uid': 1000, 'child_uid': 1001, 'kiosk_uid': 1002} if role_uids else {}
        return journal.read_failures(start, end, **roles)

    return start, end, read


def _product_fault(start, occurred, *, received=None, component='broker', category='backend', **fields):
    parent = component == 'parent'
    program = ('/usr/bin/oh-no-parent-control-parent' if parent
               else '/usr/libexec/oh-no-parent-control-broker')
    row = {'_BOOT_ID': start.boot_id, '_TRANSPORT': 'journal', '_UID': '1000' if parent else '0',
           '_SYSTEMD_UNIT': '' if parent else journal.BROKER_UNIT,
           '_EXE': '/usr/bin/python3.14', '_CMDLINE': f'/usr/bin/python3 -I {program}',
           'MESSAGE': journal.MESSAGE, 'ONPC_FAILURE_VERSION': '1', 'ONPC_COMPONENT': component,
           'ONPC_FAILURE_CATEGORY': category, journal.OCCURRENCE: str(occurred),
           '__MONOTONIC_TIMESTAMP': str(occurred if received is None else received)}
    return {**row, **fields}


def test_product_failure_allowance_matches_occurrence_in_owned_span(product_failure_span):
    start, end, read = product_failure_span
    allowance = journal.Allowance('broker', 'backend', 120, 180)
    for category in ('unfamiliar', 'unexpected'):
        with pytest.raises(ValueError, match='invalid product fault allowance'):
            journal.Allowance('broker', category, 120, 180)

    stale = _product_fault(start, 99, received=110)
    ordinary = {'_BOOT_ID': start.boot_id, '_TRANSPORT': 'journal', 'MESSAGE': 'ordinary log traffic'}
    unowned = _product_fault(start, 119, _CMDLINE='/usr/bin/python3 -I /tmp/unowned')
    for rows, late in (
        ((stale, ordinary, unowned), ()),
        ((stale, ordinary, unowned, _product_fault(start, 120),
          _product_fault(start, 154, MESSAGE='different display text', PRIORITY='6')), (
            _product_fault(start, 179, received=212, MESSAGE='late private exception detail'),)),
    ):
        result = journal.evaluate_failures(read(*rows, late=late), start=start, end=end,
                                           allowances=(allowance,))
        assert result.complete and result.unexpected == () and result.diagnostics == ()
        assert result.unattributed == 1
        assert result.disposition() == journal.FailureDisposition.PASS

    observation = read(
        _product_fault(start, 128, component='parent'),
        _product_fault(start, 135, category='operation'),
        _product_fault(start, 145, category='unfamiliar'),
        _product_fault(start, 155, category='unexpected'),
        late=(_product_fault(start, 179, received=211),
              _product_fault(start, 180, received=212),
              _product_fault(start, 200, received=213)),
    )
    result = journal.evaluate_failures(observation, start=start, end=end, allowances=(allowance,))
    assert result.complete
    assert result.unexpected == (
        journal.Event('parent', 'backend', 128, 'gtk'),
        journal.Event('broker', 'operation', 135, 'broker'),
        journal.Event('broker', 'unfamiliar', 145, 'broker'),
        journal.Event('broker', 'unexpected', 155, 'broker'),
        journal.Event('broker', 'backend', 180, 'broker'),
    )


@pytest.mark.parametrize(('fields', 'reason'), (
    ({'ONPC_FAILURE_CATEGORY': 'private category text'}, 'invalid failure category'),
    ({'ONPC_FAILURE_VERSION': '2'}, 'unsupported failure record format'),
))
def test_product_failure_invalid_required_row_does_not_hide_valid_row(product_failure_span, fields, reason):
    start, end, read = product_failure_span
    broken = _product_fault(start, 120, **fields)
    good = _product_fault(start, 130, category='startup')
    for rows, faults in (((broken,), ()), ((broken, good), (journal.Event('broker', 'startup', 130, 'broker'),))):
        result = journal.evaluate_failures(read(*rows), start=start, end=end)
        assert not result.complete and result.reason == reason
        assert result.unexpected == faults
        assert 'private category text' not in '\n'.join(result.diagnostics)


def test_product_failure_partial_read_retains_only_verified_faults(product_failure_span, monkeypatch):
    start, end, read = product_failure_span
    faults = [_product_fault(start, occurred) for occurred in range(130, 150)]
    assert read(trailing=(b'{unreadable row',))['complete']
    assert read(b'{unreadable row')['reason'] == 'invalid journal output'
    for rows in ((), faults):
        observation = read(b'{unreadable row', *rows, seal=False, stderr=b'private transport detail')
        result = journal.evaluate_failures(observation, start=start, end=end)
        assert not result.complete and result.reason == 'journal query unavailable'
        assert len(result.unexpected) == len(rows)
        expected = journal.FailureDisposition.FAIL if rows else journal.FailureDisposition.BLOCKED
        assert result.disposition() == expected
        assert result.disposition(case_failed=True) == journal.FailureDisposition.FAIL
        assert len(result.diagnostics) <= journal.MAX_DIAGNOSTIC_EVENTS + 2
        assert 'private' not in '\n'.join(result.diagnostics)
        if rows:
            assert result.diagnostics[-2] == '12 additional unexpected product faults'

    # A broken projection or unrecognized reason cannot erase another valid fault
    # or expose raw detail in test output.
    observation = read(*faults[:1])
    observation['events'].insert(0, {'monotonic_usec': True, 'detail': 'private message'})
    observation['reason'] = 'private failure detail'
    result = journal.evaluate_failures(observation, start=start, end=end)
    assert not result.complete and result.unexpected == (journal.Event('broker', 'backend', 130, 'broker'),)
    assert 'private' not in '\n'.join(result.diagnostics)

    capture = Mock(side_effect=journal.EvidenceUnavailable('journal boundary confirmation timed out'))
    monkeypatch.setattr(journal, 'capture_boundary', capture)
    result = journal.evaluate_failures(read(faults[0], stderr=b'later query failure'),
                                       start=start, end=end)
    capture.assert_called_once_with()
    assert result.reason == 'journal boundary confirmation timed out'
    assert result.unexpected == (journal.Event('broker', 'backend', 130, 'broker'),)

    capture.reset_mock()
    monkeypatch.setattr(journal, '_closed_span', Mock(side_effect=OSError('later span failure')))
    result = journal.evaluate_failures(read(), start=start, end=end)
    capture.assert_called_once_with()
    assert result.reason == 'journal boundary confirmation timed out'


def test_product_failure_read_binds_evidence_to_owned_boot_and_case(product_failure_span, monkeypatch):
    start, end, read = product_failure_span
    fault = _product_fault(start, 130)
    foreign = _product_fault(start, 140, _BOOT_ID='2' * 32)
    observation = read(fault, foreign, opening=False)
    result = journal.evaluate_failures(observation, start=start, end=end)
    assert not result.complete and result.reason == 'opening journal boundary unavailable'
    assert result.unexpected == (journal.Event('broker', 'backend', 130, 'broker'),)
    assert result.disposition() == journal.FailureDisposition.FAIL

    # A response from another case or another boot cannot be reused even if
    # its occurrence time fits the current interval.
    observation = read(fault)
    for wrong_start, wrong_end in (
        (replace(start, token='different-start'), end),
        (replace(start, boot_id='2' * 32), replace(end, boot_id='2' * 32)),
    ):
        result = journal.evaluate_failures(observation, start=wrong_start, end=wrong_end)
        assert result.disposition() == journal.FailureDisposition.BLOCKED
        assert result.unexpected == ()

    added_parent = _product_fault(start, 130, component='parent', _UID='1009')
    false_parent = {**added_parent, '_CMDLINE': '/usr/bin/python3 -I /tmp/other-script'}
    broad = read(added_parent, false_parent, role_uids=False)
    result = journal.evaluate_failures(broad, start=start, end=end)
    assert result.complete and result.unattributed == 1
    assert result.unexpected == (journal.Event('parent', 'backend', 130, 'gtk'),)

    monkeypatch.setattr(journal.os, 'geteuid', lambda: 1000)
    result = journal.evaluate_failures(read(fault), start=start, end=end)
    assert result.disposition() == journal.FailureDisposition.BLOCKED
    assert result.reason == 'failure observation requires the authorized guest reader'


@pytest.mark.parametrize('failure', (None, 'connect', 'dispatch', 'reply'))
def test_reboot_uses_unprivileged_async_logind_and_reports_failure(monkeypatch, failure):
    from gi.repository import Gio
    from common.oh_no_parent_control_ui.errors import request_reboot
    connection, done = Mock(), Mock()
    error = PermissionError('private detail')
    connect = Mock()
    monkeypatch.setattr(Gio, 'bus_get', connect)
    monkeypatch.setattr(Gio, 'bus_get_finish', Mock(
        return_value=connection, side_effect=error if failure == 'connect' else None))
    connection.call.side_effect = error if failure == 'dispatch' else None
    connection.call_finish.side_effect = error if failure == 'reply' else None
    request_reboot(done)
    assert connect.call_args.args[:2] == (Gio.BusType.SYSTEM, None)
    done.assert_not_called()
    connect.call_args.args[2](None, object())
    if failure not in ('connect', 'dispatch'):
        args = connection.call.call_args.args
        assert args[:4] == ('org.freedesktop.login1', '/org/freedesktop/login1',
                            'org.freedesktop.login1.Manager', 'Reboot')
        assert args[4].unpack() == (True,)
        assert args[6:9] == (Gio.DBusCallFlags.NONE, 120_000, None)
        done.assert_not_called()
        args[9](connection, object())
    done.assert_called_once_with(error if failure else None)
    connection.call_sync.assert_not_called()


@pytest.mark.parametrize('standalone', (False, True))
def test_update_dialog_default_close_red_reboot_coalescing_and_failure(monkeypatch, standalone):
    from gi.repository import Gtk
    from common.oh_no_parent_control_ui import errors, accessibility, translation_widgets
    parent = SimpleNamespace()
    dialog, message, status = Mock(), Mock(), Mock()
    widgets = iter((dialog, message, status))
    localized = Mock(side_effect=lambda *args, **kwargs: next(widgets))
    monkeypatch.setattr(translation_widgets, 'localized', localized)
    monkeypatch.setattr(translation_widgets, 'set_text', Mock())
    monkeypatch.setattr(Gtk, 'HeaderBar', Mock())
    monkeypatch.setattr(accessibility, 'set_automation_id', Mock())
    monkeypatch.setattr(accessibility, 'add_identified_window_controls', Mock())
    close, reboot = Mock(), Mock()
    buttons = Mock(side_effect=(close, reboot))
    monkeypatch.setattr(accessibility, 'add_dialog_button', buttons)
    request, dismissed = Mock(), Mock()
    monkeypatch.setattr(errors, 'request_reboot', request)
    options = {'application': parent} if standalone else {'parent': parent}
    assert errors.show_update_required(**options, on_close=dismissed) is dialog
    assert localized.call_args_list[0].kwargs['modal'] is True
    assert localized.call_args_list[0].kwargs['transient_for'] is (None if standalone else parent)
    if standalone:
        assert localized.call_args_list[0].kwargs['application'] is parent
    assert buttons.call_args.kwargs['css_class'] == 'destructive-action'
    dialog.set_default_response.assert_called_once_with(Gtk.ResponseType.CLOSE)
    callbacks = {call.args[0]: call.args[1] for call in dialog.connect.call_args_list}
    assert errors.show_update_required(**options) is dialog
    assert localized.call_count == 3
    request.assert_not_called()
    callbacks['response'](dialog, Gtk.ResponseType.ACCEPT)
    callbacks['response'](dialog, Gtk.ResponseType.ACCEPT)
    request.assert_called_once()
    assert callbacks['close-request']() is True
    reboot.set_sensitive.assert_called_with(False)
    dialog.destroy.assert_not_called()
    request.call_args.args[0](PermissionError('private detail'))
    reboot.set_sensitive.assert_called_with(True)
    assert callbacks['close-request']() is False
    status.set_visible.assert_called_with(True)
    dismissed.assert_not_called()
    callbacks['response'](dialog, Gtk.ResponseType.CLOSE)
    dialog.destroy.assert_called_once()
    dismissed.assert_called_once()
    assert parent._update_required_dialog is None


def test_update_dialog_leaves_fullscreen_before_reboot_and_restores_on_failure(monkeypatch):
    from gi.repository import Gtk
    from common.oh_no_parent_control_ui import errors, accessibility, translation_widgets
    parent = Mock(_update_required_dialog=None)
    parent.is_fullscreen.return_value = True
    dialog = Mock()
    widgets = iter((dialog, Mock(), Mock()))
    monkeypatch.setattr(translation_widgets, 'localized', Mock(side_effect=lambda *a, **k: next(widgets)))
    monkeypatch.setattr(translation_widgets, 'set_text', Mock())
    monkeypatch.setattr(Gtk, 'HeaderBar', Mock())
    monkeypatch.setattr(accessibility, 'set_automation_id', Mock())
    monkeypatch.setattr(accessibility, 'add_identified_window_controls', Mock())
    monkeypatch.setattr(accessibility, 'add_dialog_button', Mock(side_effect=(Mock(), Mock())))
    request = Mock()
    monkeypatch.setattr(errors, 'request_reboot', request)
    restore = Mock()
    errors.show_update_required(parent, fullscreen=restore)
    response = next(call.args[1] for call in dialog.connect.call_args_list if call.args[0] == 'response')
    response(dialog, Gtk.ResponseType.ACCEPT)
    parent.unfullscreen.assert_called_once_with()
    assert parent.connect.call_args.args[0] == 'notify::fullscreened'
    left = parent.connect.call_args.args[1]
    # The reboot waits for the compositor's confirmed state, not the request.
    left(parent, None)
    request.assert_not_called()
    parent.is_fullscreen.return_value = False
    left(parent, None)
    parent.disconnect.assert_called_once_with(parent.connect.return_value)
    request.assert_called_once()
    restore.assert_not_called()
    request.call_args.args[0](PermissionError('private detail'))
    restore.assert_called_once_with()
    parent.fullscreen.assert_not_called()


@pytest.mark.parametrize('overlay', (False, True))
def test_reboot_result_does_not_become_generic_error_on_late_failure(monkeypatch, overlay):
    from gi.repository import Gio
    from common.oh_no_parent_control_ui import messages as m
    import oh_no_parent_control_kiosk.main as kiosk
    monkeypatch.setattr(kiosk, 'set_text', Mock())
    modal = Mock()
    monkeypatch.setattr(kiosk, 'show_update_required', modal)
    window = SimpleNamespace(_child_overlay=overlay, _stack=Mock(), _result_action=Mock(),
                             _show_result=Mock(), _errors=Mock(), _estimate_closed=False,
                             _fullscreen=Mock())
    window._show_error = lambda error: RequestWindow._show_error(window, error)
    error = Gio.DBusError.new_for_dbus_error(
        'com.puffyslippers.OhNoParentControl1.Error.RebootRequired', 'private detail')
    window._show_error(error)
    RequestWindow._language_failed(window, RuntimeError('late unavailable'))
    assert window._reboot_required is True
    assert modal.call_count == 2
    # Only the full-screen Child App overlay leaves full screen before rebooting.
    assert modal.call_args.kwargs == {'fullscreen': window._fullscreen if overlay else None}
    window._show_result.assert_called_with(m.RESTART_REQUIRED, m.RESTART_FOR_PROPER_OPERATION)
    window._stack.set_sensitive.assert_called_with(True)
    window._errors.capture.assert_not_called()


@pytest.mark.parametrize("component", ("Kiosk App", "Child App", "Parent App"))
def test_error_report_component_copy_and_exception_chain(component, caplog):
    cause = ValueError("internal /private/path user@example.test")
    error = RuntimeError("operation failed")
    error.__cause__ = cause
    handler = ErrorHandler(None, component)
    report = handler.capture(error, "Request unavailable", "Please try again later.")
    assert report.subject == f"[Oh No! Parent Control] [{component}] Error Report"
    assert "Error categories: RuntimeError, ValueError" in report.message
    assert "user@example.test" not in repr(report)
    assert "/private/path" not in repr(report)
    assert "operation failed" not in repr(report)
    assert "user@example.test" not in caplog.text
    assert "/private/path" not in caplog.text
    assert "operation failed" not in caplog.text
    assert "RuntimeError" in caplog.text


def test_large_exception_is_a_valid_editable_report():
    report = ErrorReport.capture("Child App", RuntimeError("😀\0" * 5000))
    assert "RuntimeError" in report.message
    assert "😀" not in report.message
    assert transport.validation_error(report.message, "", "1.0") is None
    assert len(report.message.encode("utf-16-le")) // 2 < 4500


def test_report_coalesces_failures_without_overwriting_draft():
    dialogs = []

    def factory(parent, **kwargs):
        dialog = SimpleNamespace(parent=parent, kwargs=kwargs, present=Mock(), destroy=Mock())
        dialogs.append(dialog)
        return dialog

    handler = ErrorHandler(object(), "Kiosk App", dialog_factory=factory)
    done = Mock()
    first = handler.handle(RuntimeError("first"), on_close=done)
    second = handler.handle(RuntimeError("second"))
    assert first is second
    assert len(dialogs) == 1
    assert first.kwargs["kiosk_session"] is True
    assert first.kwargs["report"].internal == "RuntimeError"
    assert "first" not in first.kwargs["report"].message
    done.assert_not_called()
    first.kwargs["on_close"]()
    done.assert_called_once()
    first.destroy.assert_called_once()
    handler.handle(RuntimeError("third"))
    assert len(dialogs) == 2


@pytest.mark.parametrize("enabled", (True, False))
def test_result_exit_reviews_only_when_toggle_is_enabled(enabled):
    report = ErrorReport.capture("Kiosk App", RuntimeError("test"))
    window = SimpleNamespace(
        _error_report=report, _report_error=Mock(get_active=Mock(return_value=enabled)),
        _errors=Mock(), _cancel=Mock(),
    )
    RequestWindow._result_dismissed(window)
    if enabled:
        window._errors.present.assert_called_once_with(report, on_close=window._cancel)
        window._cancel.assert_not_called()
    else:
        window._errors.present.assert_not_called()
        window._cancel.assert_called_once()


@pytest.mark.parametrize("component", ("Kiosk App", "Child App", "Parent App"))
def test_report_subject_is_in_frozen_multipart_submission(component, monkeypatch):
    report = ErrorReport.capture(component, RuntimeError("error"))
    submission = transport.Submission.create(report.message, "", "1.0", subject=report.subject)
    response = Mock(status_code=202, json=Mock(return_value={"ok": True}))
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock()
    session = Mock(post=Mock(return_value=response))
    session.__enter__ = Mock(return_value=session)
    session.__exit__ = Mock()
    monkeypatch.setattr(transport.requests, "Session", lambda: session)
    assert transport.send_once(submission).kind == "success"
    assert ("title", (None, report.subject)) in session.post.call_args.kwargs["files"]


def test_transport_rejects_header_injection():
    with pytest.raises(ValueError, match="title"):
        transport.Submission.create("message", "", "1.0", subject="bad\r\nBcc: x@y.test")


def test_uncaught_callbacks_and_threads_share_main_loop_handler_and_stop_at_shutdown(monkeypatch, caplog):
    import sys
    import threading
    from gi.repository import GLib

    callbacks = []
    monkeypatch.setattr(GLib, "idle_add", lambda *args: callbacks.append(args))
    previous = sys.excepthook
    previous_thread = threading.excepthook
    window = SimpleNamespace(_show_error=Mock())
    application = Mock(get_windows=Mock(return_value=[window]))
    install_exception_hooks(application, "Parent App")
    shutdown = application.connect.call_args.args[1]
    error = RuntimeError("private internal details")
    second = PermissionError("private second failure")
    try:
        sys.excepthook(type(error), error, None)
        threading.excepthook(SimpleNamespace(exc_type=type(second), exc_value=second, exc_traceback=None))
        assert len(callbacks) == 1
        from common.oh_no_parent_control_ui.diagnostic_events import decode
        assert any(decode(record.onpc_payload)["fields"].get("error_type") == "PermissionError"
                   for record in caplog.records)
        assert "private second failure" not in caplog.text
        callback, captured = callbacks.pop()
        callback(captured)
        window._show_error.assert_called_once_with(error, failure_category=None)
        thread_hook = threading.excepthook
        shutdown()
        assert sys.excepthook is previous
        assert threading.excepthook is previous_thread
        thread_hook(SimpleNamespace(exc_type=type(error), exc_value=error, exc_traceback=None))
        assert callbacks == []
    finally:
        shutdown()


def test_exception_hook_retains_error_surface_failure_before_startup_fallback(monkeypatch, caplog):
    import sys
    from gi.repository import GLib
    from common.oh_no_parent_control_ui import errors
    from common.oh_no_parent_control_ui.diagnostic_events import decode

    callbacks = []
    monkeypatch.setattr(GLib, "idle_add", lambda *args: callbacks.append(args))
    original = ValueError("private original")
    window = SimpleNamespace(_show_error=Mock(side_effect=PermissionError("private report failure")))
    application = Mock(get_windows=Mock(return_value=[window]))
    fallback = Mock(side_effect=RuntimeError("private fallback failure"))
    monkeypatch.setattr(errors, "show_startup_error", fallback)
    install_exception_hooks(application, "Kiosk App")
    shutdown = application.connect.call_args.args[1]
    try:
        sys.excepthook(type(original), original, None)
        callback, captured = callbacks.pop()
        callback(captured)
        fallback.assert_called_once_with(application, "Kiosk App", original, failure_category=None)
        types = [decode(record.onpc_payload)["fields"].get("error_type") for record in caplog.records]
        assert "ValueError" in types and "PermissionError" in types and "RuntimeError" in types
        assert "private" not in caplog.text
    finally:
        shutdown()


def test_syntax_errors_do_not_copy_source_lines_into_report():
    error = SyntaxError("invalid syntax", ("example.py", 1, 1, 'secret = "private-token"'))
    report = ErrorReport.capture("Parent App", error)
    assert "Error categories: other" in report.message
    assert "invalid syntax" not in report.message
    assert "private-token" not in report.message
