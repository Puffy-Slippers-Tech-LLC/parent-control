"""Shared ID-only interactions with the real feedback editor."""


EDITOR_ID = "feedback-editor-input"
DIALOG_CLOSE_IDS = {
    "feedback-privacy-dialog": "feedback-privacy-close",
    "feedback-success-dialog": "feedback-success-close",
}


def feedback_editor(ui, wait_for_accessible_state):
    wait_for_accessible_state(lambda: ui.find(EDITOR_ID) is not None,
                              "feedback editor publishes its public ID")
    return EDITOR_ID


def type_feedback(ui, value, wait_for_accessible_state):
    ui.setText(EDITOR_ID, value)
    wait_for_accessible_state(
        lambda: ui.content(EDITOR_ID).strip() == value,
        "rich feedback editor contains the supplied text",
    )


def dismiss_feedback_dialog(ui, wait_for_accessible_state, identity, *, within):
    """Close a known feedback modal through its stable public response ID."""
    wait_for_accessible_state(lambda: ui.showing(identity), identity + " opens")
    ui.activate(DIALOG_CLOSE_IDS[identity])
    wait_for_accessible_state(lambda: ui.absent(identity, within=within), identity + " closes")


def attachment_choices(directory, batches):
    """Stage declared paths for the frontend's real attachment loader."""
    from tests.e2e.accessible_ui import ATTACHMENT_INPUTS, BOUNDARY_FILES

    paths = {}
    for batch in batches:
        inputs = ATTACHMENT_INPUTS if batch == 'standard' else BOUNDARY_FILES[batch]
        root = directory / batch
        root.mkdir()
        paths[batch] = []
        for name, data in inputs:
            path = root / name
            path.write_bytes(data)
            paths[batch].append(path)
    return paths


def add_component_attachments(ui, batch, paths):
    """Use the same public file loader and result comparisons as installed tests."""
    ui.boundary_operation(f'boundary-{batch}-before')
    ui.add_feedback_attachments(paths['single' if batch == 'changed' else batch])
    ui.boundary_operation(f'boundary-{batch}-result')
    return ui.boundary_operation(f'boundary-{batch}-preserved')
