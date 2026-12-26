"""Public GUI activity projections for repository-owned application fixtures.

Host qualification does not qualify package installation or product enforcement.
Installed consumers must launch the declared package/route themselves.
"""

import re

class FixtureUI:
    def __init__(self, ui, kind, instance='primary', *, require=None, window=None, observation=None):
        if require is None:
            from tests.e2e.accessible_ui import require
        self.require = require
        self.require(kind in ('native', 'flatpak', 'snap', 'game')
                and (instance in ('primary', 'secondary')
                     or kind in ('native', 'flatpak') and instance in ('hard', 'soft')), 'ui:fixture-binding')
        self.ui = ui
        self.scope = f'onpc-fixture-{kind}-{instance}'
        self.window = window
        self.observation = observation

    def target(self, control, *, showing=True):
        identity = self.target_id(control)
        if self.observation is None:
            return self.ui.id_target(identity, showing=showing)
        node = self.ui.snapshot_owned_target(identity, root=self.window, showing=showing,
                                             observation=self.observation)
        self.require(node is not None, 'ui:fixture-control-unavailable')
        return node

    def target_id(self, control):
        self.require(control in ('status', 'draft', 'edit', 'submit', 'submitted', 'score', 'move', 'close', 'mode', 'fullscreen', 'save', 'saved'),
                'ui:fixture-control')
        return self.scope + '-' + control

    def text(self, control):
        node = self.target(control)
        self.require(node.get_role_name() != 'password text', 'ui:masked-text')
        value = node.get_name()
        if control == 'draft':
            text = node.get_text_iface()
            self.require(text is not None, 'ui:fixture-text')
            count = self.ui.api.Text.get_character_count(text)
            self.require(type(count) is int and 0 <= count <= 256, 'ui:fixture-text-bound')
            value = self.ui.api.Text.get_text(text, 0, count)
        self.require(type(value) is str and len(value) <= 256, 'ui:fixture-text-bound')
        return value

    def ready(self):
        return self.ui.wait(lambda: self.text('status') == 'Ready', 'fixture-ready')

    def focus_draft(self):
        node = self.target('draft')
        self.require(self.ui.has_state(node, self.ui.api.StateType.SENSITIVE), 'ui:unusable-target')
        # GTK applies the button's click a moment later. On a draft that already
        # has focus that would select its text again after the caller's first key.
        if not self.ui.has_state(node, self.ui.api.StateType.FOCUSED):
            self.ui.activate_id(self.target_id('edit'))
            self.ui.wait(lambda: self.ui.has_state(self.target('draft'), self.ui.api.StateType.FOCUSED),
                         'fixture-draft-focus')

    def snapshot(self):
        score = self.text('score')
        self.require(re.fullmatch(r'Moves: [0-9]+; token: [0-3]', score), 'ui:fixture-score')
        return {'draft': self.text('draft'), 'submitted': self.text('submitted'), 'score': score}

    def submit(self):
        expected = self.text('draft')
        self.ui.activate_id(self.target_id('submit'))
        self.ui.wait(lambda: self.text('submitted') == expected, 'fixture-submitted')

    def move(self):
        before = self.snapshot()
        moves = int(before['score'].split(';')[0].removeprefix('Moves: ')) + 1
        self.ui.activate_id(self.target_id('move'))
        self.ui.wait(lambda: self.text('score') == f'Moves: {moves}; token: {moves % 4}',
                     'fixture-moved')
        return self.snapshot()

    def closed(self, *, surrounding_id):
        # Absence needs a positive, independently identified destination.
        return self.ui.wait(
            lambda: self.ui.absent_id(self.scope, within=surrounding_id),
            'fixture-closed')
