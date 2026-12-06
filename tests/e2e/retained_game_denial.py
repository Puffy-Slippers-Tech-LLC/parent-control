"""289b: Turning control off keeps Jordan's game and denies a second instance."""
from accessible_ui import (MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS,
                           OVERLAY_BOUND_OPERATIONS)
from feedback_composition import text_fragment
from game_permission import APPS
from installed_journey import JourneyPlan
from journey_blocks import (app_policy_entry, desktop_entry, game_usable_app, overlay_entry,
                            prefixed_stages)
from named_app_set import saved_rows
from native_fixtures import fixture_actions
from policy_edits import AppPolicyJourney, policy_edit
from private_artifacts import require
from request_flow import approval_and_return
from synthetic_files import work_document_actions
from ui_observations import SettingsObservation


SOFT_SECONDS = 900
SCREENS = app_policy_entry(child='existing', allowance='time-explanation-setup-thirty-read',
                           initial_rows=False)
for index, (app, draft, access) in enumerate(APPS):
    SCREENS.update(policy_edit(app, draft, access, 'policy-' + str(index), setup=True))
SCREENS.update({**text_fragment('catalogue-clear', 'clear'), **saved_rows(APPS, 'saved'),
                'parent-desktop': 'ui:desktop', 'parent-switch': 'system:parent-switch-user',
                'parent-gdm': 'ui:gdm-returned'})
LOGINS, CHALLENGES, ACTIVITIES, ENTRIES, OVERLAYS = {}, {}, {}, {}, {}
SETTINGS = {'parent-selected': SettingsObservation('existing-fixture-child', False, ('0 minutes',)),
            'saved-settings': SettingsObservation('existing-fixture-child', True, ('30 minutes',))}


def entry(prefix, account, retained=False):
    screens = prefixed_stages(prefix, desktop_entry(
        account, source='gdm', entry='retained' if retained else 'fresh'))
    if retained and account == 'other-child':
        # Fullscreen games hide Shell's Activities control. The active unlocked
        # session and following game read establish the usable retained return.
        screens[prefix + '-desktop'] = 'system:standard-desktop-identity'
    LOGINS.update(screens)
    role = 'recipient' if account == 'parent' else 'standard-recipient'
    CHALLENGES[prefix] = (account, prefix + '-' + role + '-qualified',
                         prefix + '-' + role + '-rechecked')
    return screens


for mode in ('windowed', 'fullscreen'):
    if mode == 'fullscreen':
        # The first slice leaves the saved 30 minutes intact with control off.
        # Re-enable control before the second slice's fresh child entry.
        SCREENS.update({**entry('reset-parent', 'parent', True),
            'reset-retained': 'ui:retained-parent-read',
            'reset-enable': 'ui:parent-toggle-enabled',
            'reset-settings': 'ui:existing-returned', 'reset-balance': 'ui:time-explanation-refresh-read',
            'reset-desktop': 'ui:desktop', 'reset-switch': 'system:parent-switch-user',
            'reset-gdm': 'ui:gdm-returned'})
        SETTINGS['reset-settings'] = SettingsObservation('existing-fixture-child', True, ('30 minutes',))
    screens = {**entry(mode + '-entry', 'other-child'),
        **prefixed_stages(mode + '-work', {action: 'ui:work-jordan-' + action for action in (
            'open', 'opened', *(('edit', 'save', 'saved') if mode == 'windowed' else ()),
            'submit', 'submitted', 'activity')})}
    prefix = mode + '-grant'
    flow = {**overlay_entry('request', 'panel', form_operation='request-overlay-jordan-ready'),
            **approval_and_return(prefix='new', entry='open', surface='overlay',
                child='existing-fixture-child', approver='fixture-parent',
                duration_seconds=SOFT_SECONDS, allow_soft=True)}
    del flow['countdown']
    OVERLAYS.update({prefix + '-' + stage: ('other-child', 'parent', SOFT_SECONDS, True)
                    for stage, tag in flow.items()
                    if tag.removeprefix('ui:') in OVERLAY_BOUND_OPERATIONS})
    screens.update({**prefixed_stages(prefix, flow),
        **prefixed_stages(mode + '-play', {**game_usable_app(level=1, mode=mode),
                                          'capture': 'ui:game-activity'})})
    prefix = mode + '-off'
    capture = mode + '-play-capture'
    screens.update({prefix + '-leave': 'system:standard-desktop-identity',
        prefix + '-switch': 'system:standard-switch-user', prefix + '-gdm': 'ui:gdm-returned',
        **entry(prefix + '-parent', 'parent', True), prefix + '-retained': 'ui:retained-parent-read',
        prefix + '-toggle': 'ui:parent-toggle-disabled', prefix + '-settings': 'ui:existing-returned',
        prefix + '-parent-leave': 'ui:desktop', prefix + '-parent-switch': 'system:parent-switch-user',
        prefix + '-parent-gdm': 'ui:gdm-returned', **entry(prefix + '-child', 'other-child', True),
        prefix + '-game-before': 'ui:game-activity', prefix + '-work-before': 'ui:work-jordan-activity',
        prefix + '-denied': 'ui:game-' + ('fullscreen-' if mode == 'fullscreen' else '') + 'secondary-command-blocked',
        prefix + '-game-after': 'ui:game-activity', prefix + '-continue': 'ui:game-resume',
        prefix + '-played': 'ui:game-resumed-activity', prefix + '-hard': 'ui:native-hard-command-blocked',
        prefix + '-submit': 'ui:work-jordan-resubmit', prefix + '-submitted': 'ui:work-jordan-submitted',
        prefix + '-work-after': 'ui:work-jordan-activity'})
    SETTINGS[prefix + '-settings'] = SettingsObservation('existing-fixture-child', False, ('30 minutes',))
    ENTRIES[prefix + '-child-entry-guard'] = capture
    for side in ('before', 'after'):
        ACTIVITIES[prefix + '-game-' + side] = (capture, 'same')
        ACTIVITIES[prefix + '-work-' + side] = (mode + '-work-activity', 'same')
    screens.update({mode + '-work-close': 'ui:work-jordan-close',
                    mode + '-work-closed': 'ui:work-jordan-closed',
                    mode + '-logout': 'system:standard-logout', mode + '-logged-out': 'ui:gdm-returned'})
    SCREENS.update(screens)
SCREENS['cleanup'] = 'ui:gdm-returned'
PLAN = JourneyPlan(
    prefix='retained-game-denial', worker_mode='retained_game_denial', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: 'step-1' for stage in SCREENS}, 'installed-greeter': 'start'},
    stage_actions={'desktop': 'native-verify', 'parent-switch': 'work-prepare',
                   'windowed-work-saved': 'work-jordan-saved', 'cleanup': 'work-cleanup'},
    child_bindings={stage: 'existing' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    settings_checks=SETTINGS, balance_checks={'allowance-configured': 1800},
    match_checks={'saved-' + role + '-match': (app, rule) for role, app, rule in (
        ('a', MATCH_APPS['A'], MATCH_RULES[0]), ('h', MATCH_APPS['H'], MATCH_RULES[3]),
        ('game', MATCH_APPS['Game'], MATCH_RULES[-1]))},
    access_checks={'saved-' + role + '-access': (app, access)
                   for role, (app, _draft, access) in zip(('a', 'h', 'game'), APPS)},
    invocations=tuple(stage for stage in SCREENS if stage in LOGINS and not stage.endswith('entry-guard')
        or stage.endswith(('request-panel', 'request-launch', 'request-form'))),
    challenges=CHALLENGES, activity_checks=ACTIVITIES, activity_entries=ENTRIES,
    overlay_request=('other-child', 'parent', SOFT_SECONDS, True), overlay_requests=OVERLAYS,
)


class RetainedGameDenialJourney(AppPolicyJourney):
    def __init__(self, context, progress):
        work = work_document_actions()
        super().__init__(context, progress, PLAN, actions={
            **fixture_actions(include_refusal=False, profile='game'),
            **{name: work[name] for name in ('work-prepare', 'work-jordan-saved', 'work-cleanup')}})
        self.approval_starts = {}

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'reset-balance':
            require(observed['ui']['time_explanation']['one_time']['seconds'] == 0,
                    'retained-game-denial:reset-grant')
        mode = stage.split('-', 1)[0]
        if stage.endswith('-approval-submit-ready'):
            self.approval_starts[mode] = self.ui.read_bounds[0]
        if stage.endswith('-off-settings'):
            # Bracket the transition from before approval input through saved readback.
            elapsed = self.ui.read_bounds[1] - self.approval_starts[mode]
            require(0 < elapsed < SOFT_SECONDS * 1_000_000_000,
                    'retained-game-denial:control-off-after-soft-time')

    def check_activity(self, stage, observed):
        super().check_activity(stage, observed)
        if stage.endswith('-off-played'):
            mode = stage.split('-', 1)[0]
            original = self.activity_observations[mode + '-play-capture']
            current = self.activity_observations[stage]
            require((current.binding, current.pid, current.endpoint, current.owner, current.state[:2]) ==
                    (original.binding, original.pid, original.endpoint, original.owner, original.state[:2]),
                    'retained-game-denial:original-playable-window')
            observed['comparison'] = {'original_window_playable': True, 'outcome': 'passed'}
