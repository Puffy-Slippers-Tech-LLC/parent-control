"""Case 267: conserve a running grant and redeem it into the retained desktop."""

from accessible_ui import MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS
from countdown import CountdownSample
from grant_only_profile import GrantOnlyProfileJourney
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, fresh_desktop, grant_only_time_profile,
                            native_activity_entry, native_activity_resume, native_usable_app,
                            prefixed_stages, station_entry)
from named_app_set import named_app_set
from native_fixtures import fixture_actions
from natural_expiry_observation import await_natural_expiry
from policy_edits import AppPolicyJourney
from private_artifacts import require
from real_interval import interval_action


INITIAL_SECONDS = 1200
DEFERRED_SECONDS = 300
# Time allowance in the approved-time cases: E2E-Scenario-Recipes.md.
SECONDS_MARGIN = 90
# Whatever could run out still has this much at the start of a step.
MINIMUM_RUNNING_SECONDS = 180
EXPIRY_OPTIONS = dict(maximum_seconds=1500, early_seconds=SECONDS_MARGIN, late_seconds=SECONDS_MARGIN)
TRANSFER_LEAD_SECONDS = 5
APPS = ((MATCH_APPS['A'], 'match-precise', 'allowed'),
        (MATCH_APPS['S'], 'match-soft-wildcard', 'conditional'))


def approved_time(prefix):
    return {**prefixed_stages(prefix, station_entry()),
            f'{prefix}-child': 'ui:kiosk-request-child',
            f'{prefix}-tab': 'ui:kiosk-saved-tab-approved',
            f'{prefix}-read': 'ui:kiosk-saved-read'}


def time_restriction(prefix):
    return {**prefixed_stages(prefix, desktop_entry('child', source='locked', entry='lock',
                                                  expected='time-denied')),
            f'{prefix}-return-greeter': 'system:child-return-greeter',
            f'{prefix}-returned': 'ui:gdm-returned'}


RUNNING = {
    **named_app_set(source='gdm', entry='fresh', window='new', child='child',
                    apps=APPS, prefix='rules'),
    **prefixed_stages('setup-return', desktop_entry('parent', source='gdm', entry='retained')),
    **grant_only_time_profile(source='desktop', entry='same-user', window='retained',
        initial_enabled=False, revoke_first=False, duration_seconds=INITIAL_SECONDS,
        request_initial='default', balance_readback=False),
    **prefixed_stages('fresh', desktop_entry('child', source='gdm', entry='fresh')),
    **native_activity_entry('activity', child='child'),
    **prefixed_stages('soft', native_usable_app('command', child='child', role='S')),
    'soft-capture': 'ui:overlay-native-policy-soft-activity',
    'child-switch-ready': 'ui:fresh-child-desktop',
    'child-switch': 'system:child-switch-user',
    'child-greeter': 'ui:gdm-returned',
    'retained-before': 'system:child-retained-locked',
    **prefixed_stages('running', station_entry()),
    'running-child': 'ui:kiosk-request-child',
    'approved-tab': 'ui:kiosk-saved-tab-approved',
    'running-read': 'ui:kiosk-saved-read',
    'running-reread': 'ui:kiosk-saved-read',
}
PAUSE_BEFORE_APPROVAL = {
    'blocked-request-tab': 'ui:kiosk-saved-tab-request',
    'blocked-choices': 'ui:kiosk-request-select',
    'pause-first-explanation': 'ui:kiosk-saved-pause-first',
    'blocked-approved-tab': 'ui:kiosk-saved-tab-approved',
    'running-after-explanation': 'ui:kiosk-saved-read',
    'pause-to-save': 'ui:kiosk-saved-pause',
    'paused-reread': 'ui:kiosk-saved-read',
}
SAVE = {
    **PAUSE_BEFORE_APPROVAL,
    'request-tab': 'ui:kiosk-saved-tab-request',
    'new-choices': 'ui:kiosk-request-select',
    'new-estimate': 'ui:kiosk-request-estimate',
    **{f'approval-{stage}': f'ui:kiosk-saved-mate-{operation}' for stage, operation in (
        ('open', 'open'), ('qualified', 'qualified'), ('rechecked', 'rechecked'),
        ('success', 'submit-success'))},
    'saved-read': 'ui:kiosk-saved-read',
    'saved-cancel': 'ui:kiosk-request-cancel',
    'saved-returned': 'ui:gdm-station-returned',
    'saved-retained-locked': 'system:child-retained-locked',
    'enter-locked': 'system:child-enter-locked',
    **time_restriction('denial'),
    'retained-after-save': 'system:child-retained-locked',
    **approved_time('reuse'),
}
REDEEM = {
    'use-saved': 'ui:kiosk-saved-use',
    'use-returned': 'ui:gdm-station-returned',
    **prefixed_stages('retained', desktop_entry('child', source='gdm', entry='retained')),
    'countdown': 'ui:child-countdown-present',
    'recovery-identity': 'system:child-entry-same',
    **native_activity_resume('resume-soft', child='child', binding='policy-soft'),
    'soft-retained': 'ui:overlay-native-policy-soft-activity',
}
EXPIRE = {
    'natural-expiry': 'ui:child-countdown-present',
    'lock-input-ready': 'ui:child-natural-expiry-lock-ready',
    'lock-result': 'ui:child-natural-expiry-lock-result',
    **time_restriction('expired'),
    'retained-after-expiry': 'system:child-retained-locked',
    **approved_time('after'),
    'after-read': 'ui:kiosk-saved-read-after-recovery',
    'after-cancel': 'ui:kiosk-request-cancel',
    'after-returned': 'ui:gdm-station-returned',
}
SCREENS = {**RUNNING, **SAVE, **REDEEM, **EXPIRE}
LOGINS = {'setup-return': 'parent', 'fresh': 'child', 'retained': 'child'}
LOGIN_STAGES = {f'{prefix}-{stage}' for prefix, account in LOGINS.items()
                for stage in fresh_desktop(account)}
PLAN = JourneyPlan(
    prefix='saved-time-retained-unlock', worker_mode='saved_time_retained_unlock',
    screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: f'step-{index}' for index, screens in enumerate(
                (RUNNING, SAVE, REDEEM, EXPIRE), 1) for stage in screens},
            'installed-greeter': 'start'},
    advance_after={'running-reread': 'step-2', 'reuse-read': 'step-3',
                   'soft-retained': 'step-4'},
    stage_actions={'desktop': 'native-verify', 'running-read': 'real-interval',
                   'pause-to-save': 'real-interval',
                   'natural-expiry': 'natural-expiry'},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    match_checks={'rules-saved-a-match': (MATCH_APPS['A'], MATCH_RULES[0]),
                  'rules-saved-s-match': (MATCH_APPS['S'], MATCH_RULES[4])},
    access_checks={'rules-saved-a-access': (MATCH_APPS['A'], 'allowed'),
                   'rules-saved-s-access': (MATCH_APPS['S'], 'conditional')},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES
                      or stage in ('natural-expiry', 'lock-input-ready', 'lock-result')),
    challenges={prefix: (account, f'{prefix}-' + ('child-' if account == 'child' else '')
                         + 'recipient-qualified',
                         f'{prefix}-' + ('child-' if account == 'child' else '')
                         + 'recipient-rechecked') for prefix, account in LOGINS.items()},
    activity_entries={'retained-entry-guard': 'soft-capture', 'natural-expiry': 'activity-capture'},
    activity_checks={'resume-soft-opened': ('soft-capture', 'same'),
                     'soft-retained': ('soft-capture', 'same')},
    kiosk_request=('child', 'parent', DEFERRED_SECONDS, True),
    assertions_after={'running-reread': 'running-time-elapses', 'reuse-read': 'time-saved-and-stable',
                      'soft-retained': 'saved-time-restores-access',
                      'after-read': 'restriction-returns-without-saved-copy'},
)


def elapsed_interval(before, after, *, maximum_seconds=1200):
    """Bracket elapsed time between events observed within two controller reads."""
    low = (after[0] - before[1]) / 1e9
    high = (after[1] - before[0]) / 1e9
    require(0 < low <= high <= maximum_seconds, 'saved-time:read-interval')
    return low, high


def elapsed_result(low, high):
    return [round(low, 3), round(high, 3)]


def check_game_time(value, *, control, wording):
    """Check the public soft-app capsule and footer together."""
    hint = None if control is None and wording is None else {'control': control, 'wording': wording}
    require(value['hint'] == hint, 'saved-time:game-hint')
    capsule = value['soft_apps']
    if value['state'] == 'empty' and hint is None:
        require(capsule is None, 'saved-time:empty-game-capsule')
        return 0
    allowed = wording == 'screen-lock'
    require(capsule is not None and capsule['allowed'] is allowed
            and type(capsule['seconds']) is int
            and (capsule['seconds'] > 0 if allowed else capsule['seconds'] == 0),
            'saved-time:game-capsule')
    return capsule['seconds']


def check_running_game_time(value):
    seconds = check_game_time(value, control='pause', wording='screen-lock')
    require(MINIMUM_RUNNING_SECONDS <= seconds <= value['remaining_seconds']
            and value['remaining_seconds'] - seconds <= SECONDS_MARGIN,
            'saved-time:running-game-balance')
    return seconds


def check_paused_game_time(running, value, read_bounds):
    before, bounds = running
    low, high = elapsed_interval(bounds, read_bounds)
    saved = check_game_time(value, control='saved', wording='screen-lock')
    deduction = before - saved
    require(MINIMUM_RUNNING_SECONDS <= saved <= value['remaining_seconds']
            and low + TRANSFER_LEAD_SECONDS - SECONDS_MARGIN <= deduction
            <= high + TRANSFER_LEAD_SECONDS + SECONDS_MARGIN,
            'saved-time:paused-game-balance')
    return saved


def check_running_decrease(running, seconds, read_bounds):
    before, bounds = running
    low, high = elapsed_interval(bounds, read_bounds)
    decrease = before - seconds
    require(0 < decrease and low - SECONDS_MARGIN <= decrease <= high + SECONDS_MARGIN,
            'saved-time:running-decrease')
    return {'decrease_seconds': decrease, 'elapsed_interval_seconds': elapsed_result(low, high)}


def check_paused_balance(running, result, read_bounds):
    before, bounds = running
    low, high = elapsed_interval(bounds, read_bounds)
    low += TRANSFER_LEAD_SECONDS
    high += TRANSFER_LEAD_SECONDS
    value = result['time']
    saved = value['remaining_seconds']
    require(result['paused'] and result['remaining_seconds'] >= MINIMUM_RUNNING_SECONDS
            and value['child'] == 'fixture-child' and value['state'] == 'ready'
            and value['timer_state'] == 'saved' and value['actions']['use_saved']
            and not value['actions']['pause'] and value['grant_seconds'] == saved
            and 0 < saved and before - high - SECONDS_MARGIN <= saved <= before - low + SECONDS_MARGIN,
            'saved-time:pause-conservation')
    return {'saved_seconds': saved, 'running_before_seconds': before,
            'elapsed_interval_seconds': elapsed_result(low, high)}


def check_redemption_countdown(sample, *, total, game, redemption, maximum_seconds):
    low, high = elapsed_interval(redemption, sample.read_bounds, maximum_seconds=maximum_seconds)
    seconds = sample.countdown.seconds
    deduction = total - seconds
    require(0 < seconds and low - SECONDS_MARGIN <= deduction <= high + SECONDS_MARGIN,
            'saved-time:redemption-countdown')
    game_deduction = game - seconds
    require(sample.countdown.tooltip.startswith('• Game time remaining: ')
            and low - SECONDS_MARGIN <= game_deduction <= high + SECONDS_MARGIN,
            'saved-time:game-redemption-countdown')
    return {'deducted_seconds': deduction, 'deducted_game_seconds': game_deduction,
            'elapsed_interval_seconds': elapsed_result(low, high)}


class SavedTimeRetainedUnlockJourney(GrantOnlyProfileJourney, AppPolicyJourney):
    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, grant_seconds=INITIAL_SECONDS, actions={
            **fixture_actions(include_refusal=False, profile='activity'),
            'real-interval': interval_action(2),
            'natural-expiry': self.natural_expiry,
        } if actions is None else actions)
        self.running = None
        self.running_game = None
        self.paused = None
        self.paused_game = None
        self.saved = None
        self.saved_game = None
        self.redemption = None
        self.retained_session = None
        self.expiry_sample = None

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'retained-before':
            self.retained_session = observed['system']['session_sha256']
        if stage in ('saved-retained-locked', 'denial-entry-guard', 'retained-after-save',
                     'retained-entry-guard', 'recovery-identity', 'expired-entry-guard',
                     'retained-after-expiry'):
            require(self.retained_session is not None
                    and observed['system']['session_sha256'] == self.retained_session,
                    'saved-time:retained-session-replaced')

        value = observed.get('ui', {}).get('saved_time')
        if stage in ('running-read', 'running-reread', 'running-after-explanation',
                     'paused-reread', 'saved-read', 'reuse-read', 'after-read'):
            require(value['child'] == 'fixture-child', 'saved-time:wrong-child')
        if stage in ('running-read', 'running-reread', 'running-after-explanation'):
            seconds = value['remaining_seconds']
            require(value['state'] == 'ready' and type(seconds) is int
                    and MINIMUM_RUNNING_SECONDS <= seconds <= INITIAL_SECONDS
                    and value['timer_state'] == 'fixed' and value['grant_seconds'] == seconds
                    and value['actions']['pause']
                    and not value['actions']['use_saved'], 'saved-time:initial-running-grant')
            game_seconds = check_running_game_time(value)
            if stage != 'running-read':
                observed['comparison'] = check_running_decrease(self.running, seconds, self.ui.read_bounds)
                observed['comparison']['game'] = check_running_decrease(
                    self.running_game, game_seconds, self.ui.read_bounds)
            self.running = (seconds, self.ui.read_bounds)
            self.running_game = (game_seconds, self.ui.read_bounds)
        elif stage == 'profile-request-new-estimate':
            initial = observed['ui']['valid_choice']
            require(initial['request']['child'] == 'fixture-child'
                    and initial['request']['approver'] == 'fixture-parent'
                    and initial['request']['duration_seconds'] == INITIAL_SECONDS
                    and initial['request']['allow_soft'] is True
                    and initial['estimate']['kind'] == 'fixed'
                    and initial['estimate']['seconds'] == INITIAL_SECONDS,
                    'saved-time:initial-request')
        elif stage == 'new-estimate':
            choice = observed['ui']['valid_choice']['request']
            require(choice['child'] == 'fixture-child' and choice['approver'] == 'fixture-parent'
                    and choice['duration_seconds'] == DEFERRED_SECONDS and choice['custom_text'] == '5'
                    and choice['allow_soft'] is True, 'saved-time:deferred-request')
        elif stage == 'pause-to-save':
            observed['comparison'] = check_paused_balance(self.running, value, self.ui.read_bounds)
            self.paused = observed['comparison']['saved_seconds']
            self.paused_game = check_paused_game_time(self.running_game, value['time'], self.ui.read_bounds)
            observed['comparison']['saved_game_seconds'] = self.paused_game
        elif stage == 'paused-reread':
            game_seconds = check_game_time(value, control='saved', wording='screen-lock')
            require(value['timer_state'] == 'saved' and value['actions']['use_saved']
                    and value['remaining_seconds'] == self.paused and game_seconds == self.paused_game,
                    'saved-time:changed-while-paused')
        elif stage in ('saved-read', 'reuse-read'):
            saved = value['remaining_seconds']
            require(value['state'] == 'ready' and type(saved) is int
                    and DEFERRED_SECONDS < saved <= INITIAL_SECONDS + DEFERRED_SECONDS
                    and value['timer_state'] == 'saved' and value['grant_seconds'] == saved
                    and value['actions']['use_saved']
                    and not value['actions']['pause'], 'saved-time:saved-without-running-time')
            game_seconds = check_game_time(value, control='saved', wording='screen-lock')
            if stage == 'saved-read':
                require(saved == self.paused + DEFERRED_SECONDS, 'saved-time:deferred-approval-addition')
                require(game_seconds == self.paused_game + DEFERRED_SECONDS <= saved,
                        'saved-time:deferred-game-addition')
                self.saved = saved
                self.saved_game = game_seconds
                observed['comparison'] = {'added_seconds': saved - self.paused,
                                          'added_game_seconds': game_seconds - self.paused_game}
            else:
                require(saved == self.saved, 'saved-time:changed-across-kiosk-visits')
                require(game_seconds == self.saved_game, 'saved-time:game-changed-across-kiosk-visits')
        elif stage == 'use-saved':
            require(value['remaining_seconds'] == self.saved, 'saved-time:wrong-redemption-balance')
            self.redemption = self.ui.read_bounds
        elif stage in ('countdown', 'natural-expiry'):
            current = CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])
            observed['comparison'] = check_redemption_countdown(current, total=self.saved,
                game=self.saved_game, redemption=self.redemption, maximum_seconds=self.saved)
            if stage == 'countdown':
                require(current.countdown.seconds >= MINIMUM_RUNNING_SECONDS,
                        'saved-time:resumed-game-headroom')
            else:
                self.expiry_sample = current
        elif stage == 'after-read':
            require(value['state'] == 'empty' and value['timer_state'] == 'none'
                    and value['remaining_seconds'] == 0 and not value['actions']['use_saved'],
                    'saved-time:spent-balance-reappeared')
            check_game_time(value, control=None, wording=None)

    @staticmethod
    def natural_expiry(journey, guard):
        return await_natural_expiry(journey, guard, journey.expiry_sample,
                                    journey.activity_observations['activity-capture'], **EXPIRY_OPTIONS)


def execute(recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-066/saved-time-retained-unlock'
    record_installed_journey(recorder, context, PLAN, timeout=3600,
                             journey_type=SavedTimeRetainedUnlockJourney)


E2E_CASES = {'saved-time-retained-unlock': execute}
