"""Case 268: conserve saved kiosk time through reboot and redeem before fresh login."""

from accessible_ui import NAMED_CHILD_OPERATIONS
from countdown import CountdownSample
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, fresh_desktop, native_activity_entry, native_usable_app,
                            prefixed_stages, rejected_gdm_return)
from journey_checks import require_zero_grant
from kiosk_approved_flow import approved_request
from named_app_set import named_app_set
from native_fixtures import fixture_actions
from natural_expiry_observation import await_natural_expiry
from policy_edits import AppPolicyJourney
from private_artifacts import require
from real_interval import interval_action
from saved_time_retained_unlock import (APPS, DEFERRED_SECONDS, EXPIRE, EXPIRY_OPTIONS,
                                       MINIMUM_RUNNING_SECONDS, PAUSE_BEFORE_APPROVAL, SECONDS_MARGIN,
                                       PLAN as RETAINED_PLAN, approved_time, check_game_time,
                                       check_paused_balance, check_paused_game_time,
                                       check_redemption_countdown, check_running_decrease,
                                       check_running_game_time, elapsed_interval, elapsed_result)


FIRST_SECONDS = 480
IMMEDIATE_SECONDS = 600
FIRST_REQUEST = ('child', 'parent', FIRST_SECONDS, True)
IMMEDIATE_REQUEST = ('child', 'parent', IMMEDIATE_SECONDS, True)
CANCELLED_REQUEST = ('child', 'parent', 900, True)
EXTRA_REQUEST = ('child', 'parent', DEFERRED_SECONDS, True)
COMBINED_RUNNING_SECONDS = FIRST_SECONDS + IMMEDIATE_SECONDS
MAXIMUM_SAVED_SECONDS = COMBINED_RUNNING_SECONDS + DEFERRED_SECONDS


def deferred_approval(prefix):
    return prefixed_stages(prefix, {
        'new-choices': 'ui:kiosk-request-select', 'new-estimate': 'ui:kiosk-request-estimate',
        **{f'approval-{stage}': f'ui:kiosk-saved-mate-{operation}' for stage, operation in (
            ('open', 'open'), ('qualified', 'qualified'), ('rechecked', 'rechecked'),
            ('success', 'submit-success'))},
    })


RUNNING = {
    **named_app_set(source='gdm', entry='fresh', window='new', child='child',
                    apps=APPS, prefix='rules', finish='parent'),
    'profile-before': 'ui:revoke-balances',
    'profile-zero': 'ui:time-explanation-setup-zero-read',
    'repeat-desktop': 'ui:desktop', 'switch-user': 'system:parent-switch-user',
    'gdm-switched': 'ui:gdm-returned', 'initial-no-child': 'system:child-entry-fresh',
    **approved_time('initial'),
    'first-request-tab': 'ui:kiosk-saved-tab-request',
    **deferred_approval('first'),
    'first-saved-read': 'ui:kiosk-saved-read',
    'cancel-request-tab': 'ui:kiosk-saved-tab-request',
    'cancel-new-choices': 'ui:kiosk-request-select',
    'cancel-new-estimate': 'ui:kiosk-request-estimate',
    'cancel-prompt': 'ui:kiosk-mate-bound-cancel',
    'cancel-approved-tab': 'ui:kiosk-saved-tab-approved',
    'cancel-saved-read': 'ui:kiosk-saved-read',
    'immediate-request-tab': 'ui:kiosk-saved-tab-request',
    **prefixed_stages('immediate', {
        'new-choices': 'ui:kiosk-request-select', 'new-estimate': 'ui:kiosk-request-estimate',
        **approved_request(child='fixture-child', approver='fixture-parent',
                           duration_seconds=IMMEDIATE_SECONDS, allow_soft=True, exit='automatic', explicit=True),
    }),
    **approved_time('running'),
    'running-reread': 'ui:kiosk-saved-read',
}
SAVE_AND_REBOOT = {
    **PAUSE_BEFORE_APPROVAL,
    'extra-request-tab': 'ui:kiosk-saved-tab-request',
    **deferred_approval('extra'),
    'combined-read': 'ui:kiosk-saved-read',
    'before-reboot-cancel': 'ui:kiosk-request-cancel',
    'before-reboot-returned': 'ui:gdm-station-returned',
    **prefixed_stages('reboot-parent', desktop_entry('parent', source='gdm', entry='retained')),
    'reboot-requested': 'system:parent-desktop-identity', 'reboot-greeter': 'ui:gdm-list',
    **approved_time('rebooted'),
    'before-denial-cancel': 'ui:kiosk-request-cancel',
    'before-denial-returned': 'ui:gdm-station-returned',
    **prefixed_stages('denied', desktop_entry('child', source='gdm', entry='fresh', expected='time-denied')),
    **rejected_gdm_return(),
    **approved_time('reuse'),
}
REDEEM = {
    'use-saved': 'ui:kiosk-saved-use', 'use-returned': 'ui:gdm-station-returned',
    **prefixed_stages('fresh', desktop_entry('child', source='gdm', entry='fresh')),
    'countdown': 'ui:child-countdown-present',
    **native_activity_entry('activity', child='child'),
    **prefixed_stages('soft', native_usable_app('command', child='child', role='S')),
}
SCREENS = {**RUNNING, **SAVE_AND_REBOOT, **REDEEM, **EXPIRE}
LOGIN_STAGES = (*fresh_desktop('parent'), *prefixed_stages('reboot-parent', fresh_desktop('parent')),
                *prefixed_stages('denied', fresh_desktop('child', 'time-denied')),
                *prefixed_stages('fresh', fresh_desktop('child')))
INVOCATIONS = (*LOGIN_STAGES, *rejected_gdm_return(), 'natural-expiry', 'lock-input-ready', 'lock-result')
PLAN = JourneyPlan(
    prefix='saved-time-reboot-fresh-login', worker_mode='saved_time_fresh_login', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: f'step-{index}' for index, screens in enumerate(
                (RUNNING, SAVE_AND_REBOOT, REDEEM, EXPIRE), 1) for stage in screens},
            'installed-greeter': 'start'},
    advance_after={'running-reread': 'step-2', 'reuse-read': 'step-3', 'soft-submitted': 'step-4'},
    stage_actions={'desktop': 'native-verify', 'running-read': 'real-interval',
                   'pause-to-save': 'real-interval',
                   'natural-expiry': 'natural-expiry'},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    match_checks=RETAINED_PLAN.match_checks, access_checks=RETAINED_PLAN.access_checks,
    balance_checks={'profile-zero': 0},
    invocations=tuple(stage for stage in SCREENS if stage in INVOCATIONS),
    challenges={'parent-login': ('parent', 'recipient-qualified', 'recipient-rechecked'),
                'reboot-parent': ('parent', 'reboot-parent-recipient-qualified', 'reboot-parent-recipient-rechecked'),
                'denied': ('child', 'denied-child-recipient-qualified', 'denied-child-recipient-rechecked'),
                'fresh': ('child', 'fresh-child-recipient-qualified', 'fresh-child-recipient-rechecked')},
    activity_entries={'natural-expiry': 'activity-capture'},
    reboot_transition=('reboot-requested', 'reboot-greeter'),
    kiosk_request=IMMEDIATE_REQUEST,
    kiosk_requests={**{stage: FIRST_REQUEST for stage in deferred_approval('first')},
                    **{stage: CANCELLED_REQUEST for stage in (
                        'cancel-new-choices', 'cancel-new-estimate', 'cancel-prompt')},
                    **{stage: EXTRA_REQUEST for stage in PAUSE_BEFORE_APPROVAL},
                    **{stage: EXTRA_REQUEST for stage in deferred_approval('extra')}},
    assertions_after={'running-reread': 'running-time-elapses', 'reuse-read': 'time-saved-and-stable',
                      'soft-submitted': 'saved-time-restores-access',
                      'after-read': 'restriction-returns-without-saved-copy'},
)


class SavedTimeFreshLoginJourney(AppPolicyJourney):
    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions={
            **fixture_actions(include_refusal=False, profile='activity'),
            'real-interval': interval_action(2), 'natural-expiry': self.natural_expiry,
        } if actions is None else actions)
        self.immediate_approval_bounds = None
        self.running = None
        self.running_game = None
        self.paused = None
        self.paused_game = None
        self.saved = None
        self.saved_game = None
        self.redemption = None
        self.expiry_sample = None

    @staticmethod
    def check_balance(value, *, saved, running):
        require(value['child'] == 'fixture-child' and value['remaining_seconds'] == saved + running
                and (not (saved or running) or value['grant_seconds'] == saved + running)
                and value['timer_state'] == ('saved' if saved else 'fixed' if running else 'none')
                and value['state'] == ('ready' if saved or running else 'empty')
                and value['actions']['use_saved'] is bool(saved)
                and value['actions']['pause'] is bool(running), 'saved-time:fresh-login-balance')

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        ui = observed.get('ui', {})
        value = ui.get('saved_time')
        if stage == 'profile-before':
            require_zero_grant(ui['revoke_cancel']['balances'])
        elif stage in ('initial-read', 'after-read'):
            self.check_balance(value, saved=0, running=0)
            check_game_time(value, control=None, wording=None)
        elif stage in ('first-saved-read', 'cancel-saved-read'):
            self.check_balance(value, saved=FIRST_SECONDS, running=0)
            require(check_game_time(value, control='saved', wording='screen-lock') == FIRST_SECONDS,
                    'saved-time:first-saved-game-balance')
        elif stage == 'immediate-approval-success':
            self.immediate_approval_bounds = self.ui.read_bounds
        elif stage in ('running-read', 'running-reread', 'running-after-explanation'):
            seconds = value['remaining_seconds']
            require(type(seconds) is int and MINIMUM_RUNNING_SECONDS <= seconds <= COMBINED_RUNNING_SECONDS,
                    'saved-time:immediate-running-grant')
            self.check_balance(value, saved=0, running=seconds)
            game_seconds = check_running_game_time(value)
            if stage == 'running-read':
                low, high = elapsed_interval(self.immediate_approval_bounds, self.ui.read_bounds,
                                             maximum_seconds=COMBINED_RUNNING_SECONDS)
                # The bracket must detect omission of the first saved grant.
                require(high - low + 2 * SECONDS_MARGIN < FIRST_SECONDS,
                        'saved-time:immediate-approval-precision')
                deduction = COMBINED_RUNNING_SECONDS - seconds
                require(low - SECONDS_MARGIN <= deduction <= high + SECONDS_MARGIN,
                        'saved-time:immediate-combined-grant')
                game_deduction = COMBINED_RUNNING_SECONDS - game_seconds
                require(low - SECONDS_MARGIN <= game_deduction <= high + SECONDS_MARGIN,
                        'saved-time:immediate-combined-game-balance')
                observed['comparison'] = {'approved_seconds': COMBINED_RUNNING_SECONDS,
                                          'deducted_seconds': deduction,
                                          'deducted_game_seconds': game_deduction,
                                          'elapsed_interval_seconds': elapsed_result(low, high)}
            else:
                observed['comparison'] = check_running_decrease(self.running, seconds, self.ui.read_bounds)
                observed['comparison']['game'] = check_running_decrease(
                    self.running_game, game_seconds, self.ui.read_bounds)
            self.running = (seconds, self.ui.read_bounds)
            self.running_game = (game_seconds, self.ui.read_bounds)
        elif stage == 'pause-to-save':
            observed['comparison'] = check_paused_balance(self.running, value, self.ui.read_bounds)
            self.paused = observed['comparison']['saved_seconds']
            self.paused_game = check_paused_game_time(self.running_game, value['time'], self.ui.read_bounds)
            observed['comparison']['saved_game_seconds'] = self.paused_game
        elif stage == 'paused-reread':
            self.check_balance(value, saved=self.paused, running=0)
            require(check_game_time(value, control='saved', wording='screen-lock') == self.paused_game,
                    'saved-time:game-changed-while-paused')
        elif stage == 'combined-read':
            self.saved = value['remaining_seconds']
            require(self.saved == self.paused + DEFERRED_SECONDS <= MAXIMUM_SAVED_SECONDS,
                    'saved-time:deferred-approval-addition')
            self.check_balance(value, saved=self.saved, running=0)
            self.saved_game = check_game_time(value, control='saved', wording='screen-lock')
            require(self.saved_game == self.paused_game + DEFERRED_SECONDS <= self.saved,
                    'saved-time:deferred-game-addition')
            observed['comparison'] = {'added_seconds': self.saved - self.paused,
                                      'added_game_seconds': self.saved_game - self.paused_game}
        elif stage in ('rebooted-read', 'reuse-read'):
            self.check_balance(value, saved=self.saved, running=0)
            require(check_game_time(value, control='saved', wording='screen-lock') == self.saved_game,
                    'saved-time:saved-game-changed')
        elif stage == 'use-saved':
            require(value['remaining_seconds'] == self.saved, 'saved-time:wrong-redemption-balance')
            self.redemption = self.ui.read_bounds
        elif stage in ('countdown', 'natural-expiry'):
            current = CountdownSample.from_ui(ui, boot_sha256=observed['boot_sha256'])
            observed['comparison'] = check_redemption_countdown(current, total=self.saved,
                game=self.saved_game, redemption=self.redemption, maximum_seconds=self.saved)
            if stage == 'countdown':
                require(current.countdown.seconds >= MINIMUM_RUNNING_SECONDS,
                        'saved-time:resumed-game-headroom')
            else:
                self.expiry_sample = current

    @staticmethod
    def natural_expiry(journey, guard):
        return await_natural_expiry(journey, guard, journey.expiry_sample,
                                    journey.activity_observations['activity-capture'], **EXPIRY_OPTIONS)


def execute(recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-066/saved-time-fresh-login'
    record_installed_journey(recorder, context, PLAN, timeout=3600, journey_type=SavedTimeFreshLoginJourney)


E2E_CASES = {'saved-time-fresh-login': execute}
