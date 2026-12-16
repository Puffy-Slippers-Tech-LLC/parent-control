"""Exercise collection lifecycle without a display, email, or real diagnostics."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from common.oh_no_parent_control_ui import feedback
from common.oh_no_parent_control_ui.feedback_transport import Attachment


@pytest.fixture
def dialog(monkeypatch):
    from tests.support.objects import set_plain_text, plain_accessible_text
    from common.oh_no_parent_control_ui import accessibility
    monkeypatch.setattr(feedback, 'set_text', set_plain_text)
    monkeypatch.setattr(accessibility, 'accessible_text', plain_accessible_text)
    jobs, callbacks = [], []
    # Exercise the lifecycle with widget doubles even in a displayless build.
    monkeypatch.setattr(feedback, "_feedback_icon", Mock())
    monkeypatch.setattr(feedback.threading, "Thread",
                        lambda *, target, daemon: SimpleNamespace(start=lambda: jobs.append(target)))
    monkeypatch.setattr(feedback.GLib, "idle_add", lambda fn, *args: callbacks.append((fn, args)))
    monkeypatch.setattr(feedback, "collect_logs", Mock(return_value=b"validated snapshot"))
    monkeypatch.setattr(feedback, "app_version", lambda: "1.2")
    monkeypatch.setattr(feedback.transport, "SENDING_ENABLED", True)
    instance = SimpleNamespace(
        _busy=False, _collecting=False, _collection_failed=False, _broker_away=False, _disposed=False,
        _parent_feedback=False, _anonymous_dialog=None, _confirm_anonymous_send=Mock(),
        _include_logs=True, _logs=None, _kiosk_session=False, _on_close=None, _report=None,
        _attachment_rows=[], _user_attachments=[], _subject="", _cancelled=Mock(),
        get_visible=Mock(return_value=True), _choose_download=Mock(),
        _submission_progress=Mock(), _submission_done=Mock(),
        _update_attachment_accessibility=Mock(),
    )
    for name in ("message", "reply", "reply_field", "collection_row", "collection_spinner", "attachment",
                 "attachment_button", "download_button", "add_attachment_button",
                 "without_logs", "retry_logs", "send_button", "close_button", "status"):
        setattr(instance, "_" + name, Mock())
    instance._message.plain_text = "My feedback draft"
    instance._message.html = "<p>My feedback draft</p>"
    instance._reply.get_text.return_value = ""
    for name in ("_visibility_changed", "_start_collection", "_broker_vanished", "_broker_appeared", "_collection_done", "_set_busy",
                 "_render_attachment", "_toggle_attachment", "_send", "_sending_hint", "_download_logs",
                 "_set_status", "_load_attachments"):
        method = getattr(feedback.FeedbackDialog, name)
        setattr(instance, name, method.__get__(instance))
    instance.jobs, instance.callbacks = jobs, callbacks
    return instance


def finish_collection(dialog):
    dialog.jobs.pop(0)()
    callback, args = dialog.callbacks.pop(0)
    callback(*args)


def test_attachment_automation_keys_are_stable_and_never_duplicate():
    first = Attachment.create("same.txt", b"same bytes")
    second = Attachment.create("same.txt", b"same bytes")
    other = Attachment.create("other.txt", b"other bytes")
    first_key = feedback._attachment_automation_key(first, set())
    assert feedback._attachment_automation_key(first, set()) == first_key
    assert feedback._attachment_automation_key(second, {first_key}) == f"{first_key}-2"
    assert feedback._attachment_automation_key(other, {first_key}) != first_key


# These boundary checks use only bounded in-memory bytes and the fixture's
# queued worker/widget doubles; no files, threads, display, bus or network.
# They retain this module's compatible unit scheduling.
@pytest.mark.parametrize("include_logs,extra_byte", [(False, 0), (True, 0), (False, 1)])
def test_selected_attachment_total_counts_only_included_diagnostics(dialog, include_logs, extra_byte):
    dialog._start_collection()
    finish_collection(dialog)
    if not include_logs:
        dialog._toggle_attachment(None)
    assert dialog._include_logs is include_logs
    assert dialog._logs == b"validated snapshot"
    existing = Attachment.create("Maximum.txt", b"M" * (5 * 1024 * 1024))
    content = b"T" * (3 * 1024 * 1024 + extra_byte)
    dialog._user_attachments = [existing]
    dialog._attachments_loaded = Mock()
    info = SimpleNamespace(get_size=lambda: len(content),
                           get_display_name=lambda: "Total.txt",
                           get_content_type=lambda: None)
    selected_file = SimpleNamespace(query_info=lambda *_: info,
        load_bytes=lambda _: (SimpleNamespace(get_data=lambda: content), None))
    selected = SimpleNamespace(get_n_items=lambda: 1, get_item=lambda _: selected_file)
    chooser = SimpleNamespace(open_multiple_finish=lambda _: selected)

    feedback.FeedbackDialog._attachments_selected(dialog, chooser, None)
    assert dialog._busy and len(dialog.jobs) == 1
    dialog.jobs.pop(0)()
    callback, args = dialog.callbacks.pop(0)
    assert callback is dialog._attachments_loaded
    if include_logs or extra_byte:
        assert args == (None, "Attachments and diagnostic logs must total 8 MB or less.")
    else:
        attachments, error = args
        assert error is None
        assert [(item.name, item.data) for item in attachments] == [("Total.txt", content)]
    assert dialog._user_attachments == [existing]


def test_kiosk_forbidden_controls_do_not_publish_automation_ids():
    for identity in (
            "feedback-add-files", "feedback-download-logs",
            "feedback-full-privacy-link"):
        assert feedback._non_kiosk_automation_id(True, identity) is None
        assert feedback._non_kiosk_automation_id(False, identity) == identity


def test_open_collects_before_send_without_blocking_editor(dialog):
    dialog._visibility_changed()
    assert dialog._collecting
    assert len(dialog.jobs) == 1
    dialog._collection_row.set_visible.assert_called_with(True)
    dialog._send_button.set_sensitive.assert_called_with(False)
    dialog._message.set_sensitive.assert_called_with(True)
    dialog._reply.set_sensitive.assert_called_with(True)
    dialog._close_button.set_label.assert_called_with("Close")
    dialog._send(None)
    assert len(dialog.jobs) == 1  # The guarded send cannot create a submission.
    finish_collection(dialog)
    assert not dialog._collecting
    assert dialog._logs == b"validated snapshot"
    dialog._collection_row.set_visible.assert_called_with(False)
    dialog._attachment.set_title.assert_called_with("diagnostic-logs.zip")
    dialog._send_button.set_sensitive.assert_called_with(True)
    assert dialog._message.plain_text == "My feedback draft"


def test_download_and_send_use_the_reviewed_snapshot(dialog, monkeypatch):
    submitted = []
    monkeypatch.setattr(feedback.transport, "submit", lambda value, *_: submitted.append(value) or Mock())
    dialog._start_collection()
    finish_collection(dialog)
    dialog._download_logs(None)
    dialog._choose_download.assert_called_once_with(b"validated snapshot")
    dialog._set_busy(False)
    dialog._send(None)
    dialog.jobs.pop(0)()
    assert submitted[0].logs == b"validated snapshot"
    assert submitted[0].message == "My feedback draft"
    feedback.collect_logs.assert_called_once()


def test_parent_blank_reply_requires_fresh_confirmation_before_submission(dialog):
    dialog._parent_feedback = True
    dialog._start_collection()
    finish_collection(dialog)
    dialog._reply.get_text.return_value = '   '
    dialog._send(None)
    dialog._confirm_anonymous_send.assert_called_once_with()
    assert not dialog.jobs and not dialog._busy
    dialog._send(None, anonymous_confirmed=True)
    assert dialog._busy and len(dialog.jobs) == 1
    assert dialog._submission.reply_email == ''
    dialog._set_busy(False)
    dialog._send(None)
    assert dialog._confirm_anonymous_send.call_count == 2


def test_parent_reply_bypasses_confirmation_but_invalid_draft_does_not_send(dialog):
    dialog._parent_feedback = True
    dialog._start_collection()
    finish_collection(dialog)
    dialog._reply.get_text.return_value = 'invalid'
    dialog._send(None)
    dialog._status.add_css_class.assert_called_with('feedback-error-status')
    dialog._reply_field.add_css_class.assert_called_with('feedback-reply-invalid')
    dialog._status.set_label.assert_called_with('Enter a valid email address, or leave it blank')
    assert not dialog.jobs and not dialog._busy
    dialog._confirm_anonymous_send.assert_not_called()
    dialog._reply.get_text.return_value = 'reply@example.com'
    feedback.FeedbackDialog._reply_changed(dialog, None)
    dialog._reply_field.remove_css_class.assert_called_with('feedback-reply-invalid')
    dialog._send(None)
    assert dialog._busy and len(dialog.jobs) == 1
    assert dialog._submission.reply_email == 'reply@example.com'
    dialog._status.remove_css_class.assert_called_with('feedback-error-status')
    dialog._reply_field.remove_css_class.assert_called_with('feedback-reply-invalid')
    dialog._confirm_anonymous_send.assert_not_called()


@pytest.mark.parametrize('error_report', (False, True))
def test_empty_feedback_border_only_marks_ordinary_feedback(dialog, error_report):
    dialog._include_logs = False
    dialog._report = object() if error_report else None
    dialog._message.plain_text = '  \n'
    dialog._message.html = ''
    dialog._send(None)
    assert not dialog.jobs and not dialog._busy
    dialog._status.set_label.assert_called_with('Please enter your feedback.')
    if error_report:
        dialog._message.add_css_class.assert_not_called()
    else:
        dialog._message.add_css_class.assert_called_once_with('error')


@pytest.mark.parametrize('error_report', (False, True))
@pytest.mark.parametrize('kiosk_session', (False, True))
def test_send_label_keeps_report_mode_during_submission(dialog, error_report, kiosk_session):
    from common.oh_no_parent_control_ui.errors import ErrorReport

    dialog._kiosk_session = kiosk_session
    if error_report:
        dialog._report = ErrorReport.capture('Kiosk App' if kiosk_session else 'Parent App',
                                            RuntimeError())
        dialog._subject = dialog._report.subject
    dialog._start_collection()
    finish_collection(dialog)
    dialog._send(None)
    assert dialog._busy and len(dialog.jobs) == 1
    expected = 'Send Error Report' if error_report else 'Send Feedback'
    dialog._send_button.set_label.assert_called_once_with(expected)
    assert dialog._submission.subject == dialog._subject


def test_failure_resolves_animation_and_requires_retry_or_explicit_opt_out(dialog):
    feedback.collect_logs.side_effect = OSError("private-person@example.test")
    dialog._start_collection()
    finish_collection(dialog)
    assert dialog._collection_failed and not dialog._collecting
    dialog._retry_logs.set_visible.assert_called_with(True)
    dialog._without_logs.set_visible.assert_called_with(True)
    dialog._send_button.set_sensitive.assert_called_with(False)
    assert "private-person" not in str(dialog._status.set_label.call_args)
    dialog._toggle_attachment(None)
    dialog._send_button.set_sensitive.assert_called_with(True)
    assert not dialog._include_logs
    feedback.collect_logs.side_effect = None
    dialog._toggle_attachment(None)
    assert dialog._collecting
    finish_collection(dialog)
    dialog._send_button.set_sensitive.assert_called_with(True)


def test_collection_that_failed_while_the_broker_was_away_runs_when_it_returns(dialog):
    feedback.collect_logs.side_effect = OSError("broker stopped for an upgrade")
    dialog._start_collection()
    finish_collection(dialog)
    assert dialog._collection_failed
    dialog._broker_appeared()
    assert not dialog.jobs, "a broker that was already there has not returned"
    dialog.get_visible.return_value = False
    dialog._broker_vanished()
    dialog._broker_appeared()
    assert not dialog.jobs, "a hidden form collects afresh when it is opened again"
    dialog.get_visible.return_value = True
    feedback.collect_logs.side_effect = None
    dialog._broker_vanished()
    dialog._broker_appeared()
    assert dialog._collecting
    finish_collection(dialog)
    assert dialog._logs == b"validated snapshot" and not dialog._collection_failed
    dialog._broker_vanished()
    dialog._broker_appeared()
    assert not dialog.jobs, "collected logs stay as they are"


def test_reopening_during_collection_keeps_one_worker_then_refreshes_next_open(dialog):
    dialog._visibility_changed()
    dialog.get_visible.return_value = False
    dialog._visibility_changed()
    dialog.get_visible.return_value = True
    dialog._visibility_changed()
    assert len(dialog.jobs) == 1
    finish_collection(dialog)
    dialog.get_visible.return_value = False
    dialog._visibility_changed()
    dialog.get_visible.return_value = True
    dialog._visibility_changed()
    assert dialog._logs is None and len(dialog.jobs) == 1
    dialog._send_button.set_sensitive.assert_called_with(False)


def test_reopening_during_submission_preserves_frozen_snapshot(dialog):
    dialog._logs = b"submitted snapshot"
    dialog._busy = True
    dialog._visibility_changed()
    assert not dialog.jobs
    assert dialog._logs == b"submitted snapshot"


def test_late_collection_completion_does_not_touch_destroyed_widgets(dialog):
    dialog._start_collection()
    dialog._disposed = True
    dialog._attachment.reset_mock()
    dialog._send_button.reset_mock()
    finish_collection(dialog)
    assert not dialog._attachment.mock_calls
    assert not dialog._send_button.mock_calls


def test_kiosk_collection_cannot_reveal_download_and_error_close_is_correct(dialog):
    dialog._kiosk_session = True
    dialog._on_close = Mock()
    dialog._start_collection()
    dialog._close_button.set_label.assert_called_with("Close")
    finish_collection(dialog)
    dialog._download_button.set_visible.assert_called_with(False)
    dialog._download_logs(None)
    dialog._choose_download.assert_not_called()


def test_worker_start_failure_restores_retry_state(dialog, monkeypatch):
    monkeypatch.setattr(feedback.threading, "Thread", Mock(side_effect=RuntimeError("private")))
    dialog._start_collection()
    assert not dialog._collecting
    assert dialog._collection_failed
    dialog._retry_logs.set_visible.assert_called_with(True)
