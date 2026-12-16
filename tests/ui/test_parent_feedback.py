"""Exercise the feedback dialog through stable Application UI IDs."""

import pytest
from tests.support.gui_blocks import run_block
from tests.support.application_ui import utf16_length
from tests.support.feedback import (
    dismiss_feedback_dialog,
    feedback_editor,
    type_feedback,
)


pytestmark = pytest.mark.ui


# Draft preservation uses representative script changes; catalogue tests cover
# every translated message without repeating the whole editor journey.
@pytest.mark.parametrize('language', ['de', 'zh-Hans', 'he', 'ta'])
def test_language_switch_preserves_feedback_draft_reply_and_undo(
        launch_ui, automation, wait_for_accessible_state, language):
    from tests.support.localization_review import switch_language, review_frame, public_label_names
    ui, wait = automation, wait_for_accessible_state
    editor, _log = open_feedback(launch_ui, ui, wait)
    type_feedback(ui, 'A retained draft', wait)
    ui.setText('feedback-reply-email', 'review@example.com')
    ui.activate('feedback-close')
    wait(lambda: ui.absent('feedback-dialog', within='parent-window'), 'draft closes')
    switch_language(ui, wait, 'parent', language)
    review_frame('parent-' + language)
    ui.activate('parent-feedback-button')
    wait(lambda: ui.showing('feedback-dialog'), 'draft reopens')
    feedback_editor(ui, wait)
    assert ui.content(editor).strip() == 'A retained draft'
    assert ui.content('feedback-reply-email') == 'review@example.com'
    expected = {'de': 'Fett', 'zh-Hans': '粗体', 'he': 'מודגש', 'ta': 'தடித்த'}
    wait(lambda: ui.text('feedback-format-bold') == expected[language], 'toolbar relabels')
    review_frame('feedback-' + language)
    end = utf16_length(ui.getText(editor))
    ui.setValue('feedback-editor-selection', {'index': end, 'length': 0})
    ui.setText('feedback-editor-insert', '!')
    wait(lambda: ui.content(editor).strip() == 'A retained draft!', 'draft remains editable')
    ui.activate('feedback-undo')
    wait(lambda: ui.content(editor).strip() == 'A retained draft', 'undo survives switch')
    files = {'de': 'Dateien hinzufügen', 'zh-Hans': '添加文件',
             'he': 'הוספת קבצים', 'ta': 'கோப்புகளைச் சேர்க்கவும்'}
    assert ui.text('feedback-add-files') == files[language]
    headings = {'de': 'Die App gemeinsam verbessern', 'zh-Hans': '帮助我们改进应用',
                'he': 'עזרו לנו להשתפר', 'ta': 'மேம்படுத்த எங்களுக்கு உதவுங்கள்'}
    assert headings[language] in public_label_names(ui, 'feedback-content')


def test_feedback_restored_block_semantics(launch_ui, automation, wait_for_accessible_state):
    from tests.e2e.block_semantics import FORMATS, projection
    open_feedback(launch_ui, automation, wait_for_accessible_state,
                  scenario='feedback-restored-blocks')
    wait_for_accessible_state(
        lambda: automation.reader.block_semantics() == projection(FORMATS),
        'restored delta exposes current public block meanings')
    print('BLOCK_SEMANTICS_RESTORED', automation.reader.editor_document(), flush=True)


def test_feedback_restored_link_semantics(launch_ui, automation, wait_for_accessible_state):
    from tests.e2e import feedback_formats as formats
    from tests.e2e.accessible_ui import require
    open_feedback(launch_ui, automation, wait_for_accessible_state,
                  scenario='feedback-restored-link')
    assert formats.read(automation.reader, require, 'linked-kept-reopen') == formats.expected('linked-kept-reopen')


def test_link_action_labels_follow_editing_mode_and_language(
        launch_ui, automation, wait_for_accessible_state):
    from tests.e2e import feedback_formats as formats
    from tests.e2e.accessible_ui import require
    from tests.support.localization_review import switch_language
    ui, wait = automation, wait_for_accessible_state
    editor, _ = open_feedback(launch_ui, ui, wait, scenario='feedback-restored-link')
    original = ui.getText(editor)
    ui.activate('feedback-close')
    wait(lambda: ui.absent('feedback-dialog', within='parent-window'), 'draft closes')
    switch_language(ui, wait, 'parent', 'de')
    ui.activate('parent-feedback-button')
    feedback_editor(ui, wait)
    ui.setValue('feedback-editor-selection', {'index': formats.START + 1, 'length': 0})
    wait(lambda: ui.showing('feedback-link-save'), 'existing link action appears')
    assert ui.text('feedback-link-save') == 'Link bearbeiten'
    assert ui.content('feedback-link-save') == 'Link bearbeiten'
    assert ui.text('feedback-link-remove') == 'Link entfernen'
    assert ui.content('feedback-link-remove') == 'Link entfernen'
    ui.activate('feedback-link-save')
    wait(lambda: ui.showing('feedback-link-target'), 'link editor is available')
    assert ui.text('feedback-link-save') == 'Link speichern'
    assert ui.content('feedback-link-save') == 'Link speichern'
    ui.activate('feedback-link-save')
    # Re-selecting inside the retained link makes its edit action available.
    ui.setValue('feedback-editor-selection', {'index': formats.END, 'length': 0})
    ui.setValue('feedback-editor-selection', {'index': formats.START + 1, 'length': 0})
    wait(lambda: ui.showing('feedback-link-save'), 'saved link preview opens')
    wait(lambda: ui.text('feedback-link-save') == 'Link bearbeiten', 'link preview returns')
    assert ui.getText(editor) == original
    assert formats.read(ui.reader, require, 'linked-kept-reopen') == formats.expected('linked-kept-reopen')


def test_feedback_block_semantics(
        launch_ui, automation, wait_for_accessible_state):
    """Real product semantics, shared reader, independent reopen and removal."""
    from tests.e2e.block_semantics import BODY, FORMATS, RANGES, projection
    ui = automation
    editor, _log = open_feedback(launch_ui, ui, wait_for_accessible_state)
    run_block(ui.reader, 'replace', 'body-blocks')
    assert ui.reader.block_operation('block-before') == []
    for kind in FORMATS:
        run_block(ui.reader, 'block', kind)
    assert ui.reader.block_semantics() == projection(FORMATS)
    ui.activate("feedback-close")
    wait_for_accessible_state(
        lambda: ui.absent("feedback-dialog", within="parent-window"), "feedback closed")
    ui.activate("parent-feedback-button")
    wait_for_accessible_state(lambda: ui.showing("feedback-dialog"), "feedback reopened")
    feedback_editor(ui, wait_for_accessible_state)
    assert ui.reader.block_semantics() == projection(FORMATS)
    print('BLOCK_SEMANTICS_REOPEN', ui.reader.editor_document(), flush=True)
    ui.setValue('feedback-editor-selection', {'index': 0, 'length': utf16_length(BODY)})
    ui.activate('feedback-format-clear')
    wait_for_accessible_state(lambda: ui.reader.block_semantics() == [], 'block roles removed')
    ui.activate('feedback-undo')
    wait_for_accessible_state(lambda: ui.reader.block_semantics() == projection(FORMATS),
                             'undo restores every meaning')
    ui.activate('feedback-redo')
    wait_for_accessible_state(lambda: ui.reader.block_semantics() == [], 'redo removes every meaning')


# Attachment adapter coverage uses the existing private preview/display/bus and
# owned-process cleanup; it retains the reviewed Feedback scheduler bucket.
# Linked inline, restoration and undo/redo retain those same private resources.
@pytest.mark.parametrize('linked', [False, True], ids=['all-formats', 'linked-inline'])
def test_feedback_complete_format_sequence(launch_ui, automation, wait_for_accessible_state, linked):
    # Same private preview/display/bus and owned cleanup as block qualification.
    from tests.e2e import feedback_formats as formats
    from tests.e2e.accessible_ui import UiError, require
    ui = automation
    editor, _log = open_feedback(launch_ui, ui, wait_for_accessible_state)
    run_block(ui.reader, 'replace', 'body-blocks')

    def operation(stage):
        if linked and not stage.startswith('formats-clear'):
            stage = stage.replace('formats-', 'linked-', 1)
        print('FORMAT_STAGE', stage, flush=True)
        return formats.operate(ui.reader, stage, require, UiError)

    operation('formats-before')
    if linked:
        for kind in (*formats.INLINE, 'link'):
            run_block(ui.reader, 'inline', kind, 'linked')
    else:
        run_block(ui.reader, 'formats')
    for action in ('close', 'reopen'):
        operation('formats-kept-' + action)
    run_block(ui.reader, 'inline', 'clear')
    ui.activate('feedback-undo')
    formats.read(ui.reader, require, 'linked-kept-reopen' if linked else 'formats-kept-reopen')
    ui.activate('feedback-redo')
    formats.read(ui.reader, require, 'formats-clear-read')
    for action in ('close', 'reopen'):
        operation('formats-cleared-' + action)


def test_feedback_basic_installed_edit_sequence(
        launch_ui, automation, wait_for_accessible_state):
    """The same text, bold and emoji sample used by installed case 152."""
    open_feedback(launch_ui, automation, wait_for_accessible_state)
    reader = automation.reader
    run_block(reader, 'replace', 'body-first')
    run_block(reader, 'bold')
    run_block(reader, 'scalar', 'body-smoke')
    assert reader.basic_feedback_formatting() == {
        'blocks': [], 'inline': ['bold'], 'link': None,
        'normal_comparison': True, 'text_exact': True}


def test_feedback_unicode_and_hidden_character_validation(
        launch_ui, automation, wait_for_accessible_state):
    """Non-ASCII, combining marks and multi-scalar emoji remain exact in the GUI."""
    editor, _ = open_feedback(launch_ui, automation, wait_for_accessible_state)
    ui = automation
    value = 'é' + 'e\u0301' + '漢' + '😀' + '👍🏽' + '👩\u200d💻'
    ui.setText(editor, value)
    wait_for_accessible_state(lambda: ui.content(editor).rstrip('\n') == value,
                              'all Unicode scalars remain exact')
    ui.activate('feedback-close')
    wait_for_accessible_state(lambda: ui.absent('feedback-dialog', within='parent-window'),
                              'Unicode draft closes')
    ui.activate('parent-feedback-button')
    feedback_editor(ui, wait_for_accessible_state)
    wait_for_accessible_state(lambda: ui.content(editor).rstrip('\n') == value,
                              'Unicode draft survives reopening')
    run_block(ui.reader, 'hidden')
    ui.reader.run('rejection-hidden-send', '')
    assert ui.reader.run('rejection-hidden-read', '')['feedback_state']['validation'] == 'hidden-invalid'


def test_attachment_items_adapter_reads_real_rows_and_removes_one(
        launch_ui, automation, wait_for_accessible_state):
    open_feedback(launch_ui, automation, wait_for_accessible_state,
                  scenario="attachment-items")
    wait_for_accessible_state(
        lambda: automation.text("feedback-logs-row") == "diagnostic-logs.zip",
        "diagnostics are ready")
    assert automation.reader.attachment_operation('attachment-details')['items'] == [
        ['Second note.txt', '33 bytes'], ['Synthetic note.txt', '26 bytes']]
    before = automation.reader.attachment_operation('attachment-details')['items']
    assert automation.reader.attachment_operation('attachment-preview') == {
        'checked': 'attachment-preview', 'items': before, 'preview': 'not-offered'}
    assert automation.reader.attachment_operation('attachment-preview-return')['items'] == before
    assert automation.reader.attachment_operation('attachment-remove')['items'] == [
        ['Synthetic note.txt', '26 bytes']]
    assert automation.reader.attachment_operation('attachment-remaining')['items'] == [
        ['Synthetic note.txt', '26 bytes']]


def open_feedback(launch_ui, ui, wait, *, scenario="normal", status=None,
                  collection_release=None, retry_release=None):
    environment = {"ONPC_PARENT_COMPONENT_SCENARIO": scenario,
                   "GTK_IM_MODULE": "gtk-im-context-simple"}
    if status is not None:
        environment["ONPC_FEEDBACK_STATUS"] = str(status)
    if collection_release is not None:
        environment["ONPC_FEEDBACK_COLLECTION_RELEASE"] = str(collection_release)
    if retry_release is not None:
        environment['ONPC_FEEDBACK_RETRY_RELEASE'] = str(retry_release)
    _process, log = launch_ui(
        "parent_component_preview", environment_overrides=environment,
        wait_for_application=False,
    )
    wait(lambda: ui.find("parent-feedback-button") is not None,
         "Parent feedback action publishes its ID")
    ui.activate("parent-feedback-button")
    wait(lambda: ui.showing("feedback-dialog"), "feedback dialog opens")
    editor = feedback_editor(ui, wait)
    assert ui.text('feedback-dialog') == 'Send Feedback'
    assert ui.text('feedback-send') == 'Send Feedback'
    return editor, log


def test_attachment_validation_matrix_and_source_snapshot(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    """Full frontend matrix with real reads of declared input files."""
    from tests.support.feedback import attachment_choices, add_component_attachments
    from tests.e2e.accessible_ui import CHANGED_ATTACHMENT
    batches = ('standard', 'count', 'sixth', 'maximum', 'oversized', 'total',
               'overflow', 'name180', 'name181', 'hidden', 'mixed', 'single')
    paths = attachment_choices(tmp_path, batches)
    open_feedback(launch_ui, automation, wait_for_accessible_state)
    ui = automation.reader
    ui.feedback_snapshot()
    ui.add_feedback_attachments(paths['standard'])
    ui.chooser_operation('chooser-attachments')
    ui.attachment_operation('attachment-remove')
    ui.attachment_operation('attachment-remaining')
    ui.boundary_operation('boundary-clear-small')
    for batch in ('count', 'sixth'):
        add_component_attachments(ui, batch, paths)
    ui.boundary_operation('boundary-clear-count')
    ui.boundary_operation('boundary-exclude-logs')
    for batch in ('maximum', 'oversized', 'total'):
        add_component_attachments(ui, batch, paths)
    ui.boundary_operation('boundary-remove-total')
    add_component_attachments(ui, 'overflow', paths)
    ui.boundary_operation('boundary-clear-maximum')
    for batch in ('name180', 'name181', 'hidden', 'mixed'):
        add_component_attachments(ui, batch, paths)
    ui.boundary_operation('boundary-clear-name')
    add_component_attachments(ui, 'single', paths)
    paths['single'][0].write_bytes(CHANGED_ATTACHMENT[0][1])
    ui.boundary_operation('boundary-source-unchanged')
    ui.boundary_operation('boundary-remove-single')
    assert add_component_attachments(ui, 'changed', paths)['items'] == [
        ['Synthetic note.txt', '34 bytes']]


def test_feedback_draft_and_optional_attachment(
        launch_ui, automation, wait_for_accessible_state, collect_application_logs, tmp_path):
    from common.oh_no_parent_control_ui.diagnostic_bundle import build_bundle

    ui = automation
    editor, log_path = open_feedback(launch_ui, ui, wait_for_accessible_state)
    type_feedback(ui, "Feedback draft must stay local.", wait_for_accessible_state)
    ui.activate("feedback-privacy-link")
    wait_for_accessible_state(lambda: ui.showing("feedback-privacy-dialog"),
                              "privacy dialog opens")
    assert "Diagnostic logs do not collect account names" in ui.text("feedback-privacy-text")
    assert ui.reader.clickable_link("feedback-full-privacy-link")
    dismiss_feedback_dialog(ui, wait_for_accessible_state, "feedback-privacy-dialog",
                            within="feedback-dialog")
    wait_for_accessible_state(
        lambda: ui.state("feedback-download-logs", ui.api.StateType.SENSITIVE),
        "diagnostics are ready",
    )
    destination = tmp_path / 'review.zip'
    ui.reader._feedback_file_action('feedback-download-logs', 'exportLogs', '',
                                    refusal='InvalidArgument')
    assert not list(tmp_path.iterdir())
    ui.reader._feedback_file_action('feedback-download-logs', 'exportLogs', str(destination))
    wait_for_accessible_state(
        lambda: 'Downloaded · Ready to examine' in ui.content('feedback-logs-row'),
        'the feedback dialog confirms the export',
    )
    assert destination.read_bytes() == build_bundle([])
    assert destination.stat().st_mode & 0o777 == 0o600
    ui.activate("feedback-toggle-logs")
    wait_for_accessible_state(lambda: ui.text("feedback-logs-row") == "No logs attached",
                              "logs removed")
    ui.activate("feedback-toggle-logs")
    wait_for_accessible_state(lambda: ui.text("feedback-logs-row") == "diagnostic-logs.zip",
                              "logs restored")
    assert ui.content(editor).strip() == "Feedback draft must stay local."
    wait_for_accessible_state(lambda: ui.state("feedback-send", ui.api.StateType.SENSITIVE),
                              "feedback send is ready")
    ui.activate("feedback-close")
    wait_for_accessible_state(lambda: ui.absent("feedback-dialog", within="parent-window"),
                              "feedback dialog closed")
    ui.activate("parent-feedback-button")
    wait_for_accessible_state(lambda: ui.showing("feedback-dialog"),
                              "feedback dialog reopens")
    feedback_editor(ui, wait_for_accessible_state)
    assert ui.content(editor).strip() == "Feedback draft must stay local."
    log = collect_application_logs(log_path)
    assert "Feedback draft must stay local." not in log
    assert "Traceback" not in log
    assert "Theme parser error" not in log




def test_collection_observer_waits_for_finished_state(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    release = tmp_path / 'collection-release'
    launch_ui('parent_component_preview', environment_overrides={
        'ONPC_PARENT_COMPONENT_SCENARIO': 'feedback-collecting',
        'ONPC_FEEDBACK_COLLECTION_RELEASE': str(release),
    }, wait_for_application=False)
    wait_for_accessible_state(lambda: automation.find('parent-feedback-button') is not None,
                              'Parent feedback entry')
    automation.activate('parent-feedback-button')
    release.touch()
    try:
        result = automation.reader.wait_feedback_collection()
    finally:
        release.touch()
    assert result == {'collecting': False, 'download': True}


def test_collection_progress_disables_send_but_allows_editing(
        launch_ui, automation, wait_for_accessible_state, tmp_path):
    ui = automation
    release = tmp_path / "feedback-collection-release"
    editor, _log = open_feedback(
        launch_ui, ui, wait_for_accessible_state,
        scenario="feedback-collecting",
        collection_release=release,
    )
    try:
        wait_for_accessible_state(lambda: ui.showing("feedback-collection-status"),
                                  "collection progress is public")
        assert not ui.state("feedback-send", ui.api.StateType.SENSITIVE)
        assert ui.state("feedback-close", ui.api.StateType.SENSITIVE)
        assert ui.state(editor, ui.api.StateType.SENSITIVE)
        type_feedback(ui, "Draft during collection", wait_for_accessible_state)
    finally:
        release.touch()
    wait_for_accessible_state(lambda: ui.find("feedback-logs-row") is not None
                              and ui.text("feedback-logs-row") == "diagnostic-logs.zip",
                              "diagnostics collection completes")
    wait_for_accessible_state(lambda: ui.state("feedback-send", ui.api.StateType.SENSITIVE),
                              "collection enables sending")
    assert ui.content(editor).strip() == "Draft during collection"
    assert ui.absent("feedback-collection-status", within="feedback-dialog")


def test_feedback_retry_recovers_without_another_send(
        launch_ui, automation, wait_for_accessible_state,
        collect_application_logs, tmp_path):
    ui, wait = automation, wait_for_accessible_state
    release = tmp_path / "feedback-retry-release"
    editor, log_path = open_feedback(
        launch_ui, ui, wait, status=503, retry_release=release,
    )
    draft = "A parent's synthetic report awaiting recovery."
    type_feedback(ui, draft, wait)
    ui.reader.wait_feedback_collection()
    assert ui.content("feedback-reply-email") == ""
    ui.activate("feedback-send")
    wait(lambda: ui.showing("feedback-anonymous-dialog"),
         "parent confirms this anonymous submission")
    ui.activate("feedback-send-anonymously")
    try:
        wait(lambda: ui.text("feedback-status").startswith(
            "Could not confirm submission. Retrying in "),
            "automatic retry is public")
        assert ui.showing("feedback-dialog")
        assert ui.absent("feedback-success-dialog", within="parent-window")
        assert ui.content(editor).strip() == draft
        assert ui.content("feedback-reply-email") == ""
        for control in (editor, "feedback-reply-email", "feedback-send",
                        "feedback-toggle-logs", "feedback-add-files"):
            assert not ui.state(control, ui.api.StateType.SENSITIVE)
        assert ui.state("feedback-close", ui.api.StateType.SENSITIVE)
    finally:
        # Release even on failure so owned preview teardown never strands a post.
        release.touch()
    wait(lambda: ui.showing("feedback-success-dialog"),
         "the same submission succeeds automatically")
    assert ui.absent("feedback-dialog", within="parent-window")
    assert ui.text("feedback-success-text") == (
        "Your feedback was sent successfully. We appreciate your help making the app better.")
    dismiss_feedback_dialog(ui, wait, "feedback-success-dialog", within="parent-window")
    log = collect_application_logs(log_path)
    assert log.count("component-feedback-post") == 2
    assert log.count("component-feedback-frozen-retry") == 1
    assert draft not in log
    assert "Traceback" not in log


def test_feedback_retry_finishes_after_parent_closes_feedback(
        launch_ui, automation, wait_for_accessible_state,
        collect_application_logs, tmp_path):
    from tests.support.feedback import attachment_choices
    from tests.e2e.accessible_ui import BOUNDARY_FILES

    ui, wait = automation, wait_for_accessible_state
    release = tmp_path / "feedback-retry-release"
    paths = attachment_choices(tmp_path, ('single',))
    editor, log_path = open_feedback(
        launch_ui, ui, wait, status=503, retry_release=release,
    )
    parent = ui.target("parent-window")
    draft = "A parent's synthetic report awaiting background completion."
    ui.reader.wait_feedback_collection()
    ui.reader.add_feedback_attachments(paths['single'])
    wait(lambda: ui.text("feedback-status") == "1 file attachment ready.",
         "parent's synthetic customer file is attached")
    assert ui.reader.feedback_snapshot(attachment_state=(
        BOUNDARY_FILES['single'], "1 file attachment ready.", True,
    ))['items'] == [['Synthetic note.txt', '26 bytes']]
    type_feedback(ui, draft, wait)
    ui.setText("feedback-reply-email", "first@example.invalid")
    ui.activate("feedback-send")
    try:
        wait(lambda: ui.text("feedback-status").startswith(
            "Could not confirm submission. Retrying in "),
            "parent observes automatic retry before closing feedback")
        ui.activate("feedback-close")
        wait(lambda: ui.absent("feedback-dialog", within="parent-window"),
             "only feedback closes while Parent remains open")
    finally:
        release.touch()

    # Read the existing public status on the hidden surface. A released mock
    # response or elapsed time alone does not prove the app handled completion.
    wait(lambda: ui.text("feedback-status") == "Feedback submitted.",
         "the closed feedback submission actually completes")
    assert ui.target("parent-window") == parent
    assert ui.showing("parent-window")
    assert ui.absent("feedback-dialog", within="parent-window")
    assert ui.absent("feedback-success-dialog", within="parent-window")
    ui.activate("parent-feedback-button")
    wait(lambda: ui.showing("feedback-dialog"), "parent reopens feedback")
    feedback_editor(ui, wait)
    ui.reader.wait_feedback_collection()
    cleared = ui.reader.feedback_snapshot()
    assert cleared['draft'] == 'initial-empty'
    assert cleared['attachments'] == ['diagnostic-logs.zip']
    assert not ui.content(editor).strip()
    assert ui.content("feedback-reply-email") == ""
    assert ui.absent("feedback-success-dialog", within="parent-window")
    log = collect_application_logs(log_path)
    assert log.count("component-feedback-post") == 2
    assert log.count("component-feedback-frozen-retry") == 1
    assert draft not in log
    assert "first@example.invalid" not in log
    assert "Traceback" not in log


@pytest.mark.parametrize("reply_email", ["", "first@example.invalid"],
                         ids=["anonymous", "with-reply"])
def test_parent_exit_discards_pending_feedback_and_reopened_draft(
        launch_ui, automation, wait_for_accessible_state,
        collect_application_logs, tmp_path, reply_email):
    from tests.support.feedback import attachment_choices
    from tests.e2e.accessible_ui import BOUNDARY_FILES

    ui, wait = automation, wait_for_accessible_state
    release = tmp_path / "feedback-retry-release"
    paths = attachment_choices(tmp_path, ('single',))
    process, log_path = launch_ui(
        "parent_component_preview", environment_overrides={
            "ONPC_FEEDBACK_STATUS": "503",
            "ONPC_FEEDBACK_RETRY_RELEASE": str(release),
            "GTK_IM_MODULE": "gtk-im-context-simple",
        },
    )
    wait(lambda: ui.find("parent-feedback-button") is not None,
         "Parent is ready before its feedback submission")
    ui.reader.open_feedback()
    ui.reader.add_feedback_attachments(paths['single'])
    wait(lambda: ui.text("feedback-status") == "1 file attachment ready.",
         "parent's customer file is ready before sending")
    assert ui.reader.feedback_snapshot(attachment_state=(
        BOUNDARY_FILES['single'], "1 file attachment ready.", True,
    ))['items'] == [['Synthetic note.txt', '26 bytes']]
    draft = "A parent's synthetic report abandoned when Parent exits."
    type_feedback(ui, draft, wait)
    ui.setText("feedback-reply-email", reply_email)
    ui.activate("feedback-send")
    try:
        if not reply_email:
            wait(lambda: ui.showing("feedback-anonymous-dialog"),
                 "parent explicitly confirms sending anonymously")
            ui.activate("feedback-send-anonymously")
        wait(lambda: ui.text("feedback-status").startswith(
            "Could not confirm submission. Retrying in "),
            "parent observes the pending retry")
        wait(lambda: collect_application_logs(log_path).count(
            "component-feedback-post") == 2,
            "the retry response is held by this preview's fixture")
        ui.activate("feedback-close")
        wait(lambda: ui.absent("feedback-dialog", within="parent-window"),
             "parent closes feedback before exiting Parent")
        ui.close("parent-window")
        assert process.wait(timeout=20) == 0
        closed_log = collect_application_logs(log_path)
        assert closed_log.count("component-feedback-post") == 2
        assert "component-feedback-frozen-retry" not in closed_log
        assert "Traceback" not in closed_log

        # A new process must acquire its own endpoint, never reuse the old owner.
        ui.reconstruct("parent")
        reopened, reopened_log_path = launch_ui("parent_component_preview")
        wait(lambda: ui.find("parent-feedback-button") is not None,
             "a fresh Parent process is ready")
        assert reopened.pid != process.pid
        assert ui.target("parent-window").get_process_id() == reopened.pid
        cleared = ui.reader.open_feedback()
        assert cleared['draft'] == 'initial-empty'
        assert cleared['attachments'] == ['diagnostic-logs.zip']
        assert ui.content("feedback-reply-email") == ""
    finally:
        # Release only while the owned preview fixture still exists, on failures too.
        release.touch()

    # Releasing the old response cannot revive its exited process or new draft.
    assert process.poll() == 0
    assert ui.reader.feedback_snapshot() == cleared
    assert ui.absent("feedback-success-dialog", within="parent-window")
    reopened_log = collect_application_logs(reopened_log_path)
    assert "component-feedback-post" not in reopened_log
    assert draft not in closed_log + reopened_log
    assert "first@example.invalid" not in closed_log + reopened_log
    assert "Traceback" not in reopened_log


@pytest.mark.parametrize("status, reply_email", [
    pytest.param(202, "", id="anonymous-success"),
    pytest.param(202, "first@example.invalid", id="reply-success"),
    pytest.param(409, "", id="409"),
    pytest.param(413, "", id="413"),
    pytest.param(422, "", id="422"),
])
def test_feedback_submission_outcomes(
        launch_ui, automation, wait_for_accessible_state,
        collect_application_logs, tmp_path, status, reply_email):
    from tests.support.feedback import attachment_choices
    from tests.e2e.accessible_ui import BOUNDARY_FILES

    ui = automation
    anonymous_success = status == 202 and not reply_email
    if anonymous_success:
        paths = attachment_choices(tmp_path, ('single',))
    editor, log_path = open_feedback(
        launch_ui, ui, wait_for_accessible_state, status=status,
    )
    if anonymous_success:
        ui.reader.wait_feedback_collection()
        ui.reader.add_feedback_attachments(paths['single'])
        wait_for_accessible_state(
            lambda: ui.text("feedback-status") == "1 file attachment ready.",
            "synthetic customer file is attached",
        )
        assert ui.reader.feedback_snapshot(attachment_state=(
            BOUNDARY_FILES['single'], "1 file attachment ready.", True,
        ))['items'] == [['Synthetic note.txt', '26 bytes']]
    type_feedback(ui, "A private feedback draft", wait_for_accessible_state)
    wait_for_accessible_state(lambda: ui.state("feedback-send", ui.api.StateType.SENSITIVE),
                              "feedback send is ready")
    assert ui.content("feedback-reply-email") == ""
    assert "component-feedback-post" not in collect_application_logs(log_path)
    ui.activate("feedback-send")
    wait_for_accessible_state(lambda: ui.showing("feedback-anonymous-dialog"),
                              "blank email asks before sending")
    assert ui.text("feedback-anonymous-dialog") == "Send Feedback Anonymously?"
    assert "component-feedback-post" not in collect_application_logs(log_path)
    if reply_email:
        ui.activate("feedback-add-email")
        assert ui.content(editor).strip() == "A private feedback draft"
        assert "component-feedback-post" not in collect_application_logs(log_path)
        ui.setText("feedback-reply-email", reply_email)
        ui.activate("feedback-send")
    else:
        ui.activate("feedback-send-anonymously")
    if status == 409:
        wait_for_accessible_state(
            lambda: ui.text("feedback-send") == "Submit again (may duplicate)",
            "duplicate-safe retry offered",
        )
        assert ui.content(editor).strip() == "A private feedback draft"
        ui.activate("feedback-send")
    elif status == 413:
        wait_for_accessible_state(lambda: ui.showing("feedback-send-without-logs"),
                                  "send without logs offered")
        assert ui.content(editor).strip() == "A private feedback draft"
        ui.activate("feedback-send-without-logs")
    elif status == 422:
        expected = ("Feedback was not accepted. Your draft is preserved. Check your "
                    "feedback and reply address before sending again.")
        wait_for_accessible_state(lambda: ui.find("feedback-status") is not None
                                  and ui.text("feedback-status") == expected,
                                  "rejected feedback preserves draft")
        assert ui.content(editor).strip() == "A private feedback draft"
        assert ui.state(editor, ui.api.StateType.SENSITIVE)
        ui.activate("feedback-send")
    if status != 202:
        wait_for_accessible_state(lambda: ui.showing("feedback-anonymous-dialog"),
                                  "each explicit anonymous send needs approval")
        ui.activate("feedback-send-anonymously")
    wait_for_accessible_state(lambda: ui.showing("feedback-success-dialog"),
                              "success confirmation opens")
    wait_for_accessible_state(lambda: ui.absent("feedback-dialog", within="parent-window"),
                              "feedback editor hides before confirmation dismissal")
    body = "Your feedback was sent successfully. We appreciate your help making the app better."
    if reply_email:
        body += ("\n\nWe may contact you at the email address you provided if we have "
                 "any follow-up questions.")
    assert ui.text("feedback-success-text") == body
    dismiss_feedback_dialog(ui, wait_for_accessible_state, "feedback-success-dialog",
                            within="parent-window")
    ui.activate("parent-feedback-button")
    wait_for_accessible_state(lambda: ui.showing("feedback-dialog"),
                              "feedback dialog reopens")
    feedback_editor(ui, wait_for_accessible_state)
    assert not ui.content(editor).strip()
    assert ui.content("feedback-reply-email") == ""
    if anonymous_success:
        # Reopening refreshes diagnostics; they are not retained customer files.
        ui.reader.wait_feedback_collection()
        assert ui.reader.feedback_snapshot()['attachments'] == ['diagnostic-logs.zip']
    if status == 413:
        assert ui.text("feedback-logs-row") == "No logs attached"
    log = collect_application_logs(log_path)
    assert log.count("component-feedback-post") == (1 if status == 202 else 2)
    assert "A private feedback draft" not in log
    assert "Traceback" not in log
