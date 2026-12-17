"""E2E-076 on Kubuntu: Riley's approved time is saved, combined, paused and
started again at the SDDM station while Riley's Plasma desktop waits locked.

Riley (`child`) is the limited child and Jamie (`parent`) the parent. Every
leave locks Riley's desktop and shows SDDM's account list, which stops daily
charging on Plasma. With daily time left the station therefore offers only
**SIGN IN NOW**, never the daily-time pause: the form offers only the fixed
pause on Plasma. The station-initiated sign-out through `PauseAllowance` is
system case 330 (`session::test_sddm_station_recovery`); the child's overlay
is covered separately. Automatic start at an authenticated entry with daily time
left belongs to the retained-unlock cases. Forced broker contention stays in the unit tests; here each
**Pause timer**, **Use saved time** and approval must simply succeed.
`onpc_plasma_station_saved_time::run` performs the same stages.
"""

import time

from accessible_ui import KIOSK_BOUND_OPERATIONS
from greeter_entry_cases import history, run, setup
from journey_blocks import (native_activity_resume, native_usable_app, parent_management, plasma_leave,
                            prefixed_stages, sddm_desktop, sddm_entries, sddm_sign_in, sddm_station_entry)
from journey_checks import AllowanceJourney
from kiosk_approved_flow import approved_request
from kubuntu_sddm_sign_in import APP_ACCESS, CHILD_WORK
from private_artifacts import require
from real_interval import interval_action
from request_flow import prepared_request
from saved_time_away_daily import ACTIONS
from saved_time_fresh_login import deferred_approval
from saved_time_retained_unlock import (SECONDS_MARGIN, check_game_time, check_paused_balance,
                                       check_paused_game_time, check_running_decrease, elapsed_result)
from ui_observations import SettingsObservation


DAILY_SECONDS = 1800
SAVED_SECONDS = 900
NOW_SECONDS = 300
SAVE_REQUEST = ('child', 'parent', SAVED_SECONDS, True)
NOW_REQUEST = ('child', 'parent', NOW_SECONDS, False)
NOW_CHOICES = dict(child='fixture-child', approver='fixture-parent', duration_seconds=NOW_SECONDS,
                   allow_soft=False)
# The saved and the new minutes start together on one timer.
COMBINED_SECONDS = SAVED_SECONDS + NOW_SECONDS
HOLD_SECONDS = 30
# Riley's daily time waits while Riley is away; one read can straddle a tick.
HELD_SLACK_SECONDS = 2

# Jamie gives 30 daily minutes, H Hard and S Soft, and signs out. Riley opens
# the work, where both blocked apps are refused, and leaves.
SETUP = {
    **setup(30),
    **sddm_desktop('child', 'child', 'fresh'),
    **CHILD_WORK,
    **plasma_leave('child', 'child-leave'),
}
# Daily time waits and offers no pause. Request & Use Later saves 15 minutes
# with soft apps, still the same after a wait.
SAVE = {
    **prefixed_stages('save', sddm_station_entry()),
    'save-child': 'ui:kiosk-request-child',
    'save-tab': 'ui:kiosk-saved-tab-approved',
    'save-read': 'ui:kiosk-saved-read',
    'save-request-tab': 'ui:kiosk-saved-tab-request',
    **deferred_approval('save'),
    'saved-read': 'ui:kiosk-saved-read',
    'saved-reread': 'ui:kiosk-saved-read',
}
# Five more minutes without soft apps, to use now: the prompt is cancelled with
# the balance unchanged, then a fresh request is approved.
NOW = {
    'cancel-request-tab': 'ui:kiosk-saved-tab-request',
    **prefixed_stages('cancel', prepared_request(prefix='new', entry='open', initial='observed', **NOW_CHOICES)),
    'cancel-prompt': 'ui:kiosk-mate-bound-cancel',
    'cancel-tab': 'ui:kiosk-saved-tab-approved',
    'cancel-read': 'ui:kiosk-saved-read',
    'request-tab': 'ui:kiosk-saved-tab-request',
    **prepared_request(prefix='new', entry='open', initial='observed', **NOW_CHOICES),
    **approved_request(exit='automatic', explicit=True, **NOW_CHOICES),
    'new-returned': 'ui:sddm-station-returned',
}
# The running fixed time, with only its 15 soft minutes, is paused while Riley
# is away and daily time waits. Approved time keeps the saved balance.
PAUSE = {
    **prefixed_stages('pause', sddm_station_entry()),
    'pause-child': 'ui:kiosk-request-child',
    'pause-tab': 'ui:kiosk-saved-tab-approved',
    'pause-read': 'ui:kiosk-saved-read',
    'pause-reread': 'ui:kiosk-saved-read',
    'pause-timer': 'ui:kiosk-saved-pause',
    'paused-reread': 'ui:kiosk-saved-read',
    'paused-cancel': 'ui:kiosk-request-cancel',
    'paused-returned': 'ui:sddm-station-returned',
}
# Jamie reads daily time beside the saved minutes, takes the daily time away,
# which a saved grant does not prevent, and signs out.
ZERO = {
    **sddm_desktop('parent', 'zero', 'fresh'),
    **prefixed_stages('zero', {**parent_management(), 'parent-command': 'ui:plasma-parent-command-launch'}),
    'zero-balance': 'ui:revoke-balances',
    'zero-allowance': 'ui:time-explanation-zero-read',
    'zero-saved-settings': 'ui:parent-selected',
    **plasma_leave('parent', 'zero-leave', logout=True),
}
# Riley's password is refused. Use saved time starts it once and returns to
# SDDM. Riley returns to the same desktop: S opens and closes, the same work
# takes another submit and H, sharing S's fixture slot, is refused.
USE = {
    **sddm_sign_in('child', 'denied', result='time-denied'),
    'denied-locked': 'system:child-retained-locked',
    **prefixed_stages('use', sddm_station_entry()),
    'use-child': 'ui:kiosk-request-child',
    'use-tab': 'ui:kiosk-saved-tab-approved',
    'use-read': 'ui:kiosk-saved-read',
    'use-saved': 'ui:kiosk-saved-use',
    'use-returned': 'ui:sddm-station-returned',
    **sddm_desktop('child', 'final', 'retained'),
    **prefixed_stages('soft-app', native_usable_app('command', child='child', role='S', desktop_observation=False)),
    'soft-app-close': 'ui:overlay-native-soft-close',
    'soft-app-closed': 'ui:overlay-native-soft-closed',
    **native_activity_resume('final-work', child='child'),
    'final-hard-refused': 'ui:overlay-native-hard-command-blocked',
}
STEPS = (SETUP, SAVE, NOW, PAUSE, ZERO, USE)
SCREENS = {stage: tag for step in STEPS for stage, tag in step.items()}
require(len(SCREENS) == sum(len(step) for step in STEPS), 'plasma-station-saved-time:stage-names')
PLAN = history('kubuntu-plasma-station-saved-time', 'kubuntu_plasma_station_saved_time', STEPS,
    entries=sddm_entries(SCREENS), minutes=30, greeter_provider='sddm',
    settings_checks={'zero-parent-selected': 'saved-settings',
                     'zero-saved-settings': SettingsObservation('fixture-child', True, ('0 minutes',))},
    kiosk_request=NOW_REQUEST,
    kiosk_requests={stage: SAVE_REQUEST for stage, tag in SAVE.items()
                    if stage.startswith('save-') and tag[3:] in KIOSK_BOUND_OPERATIONS},
    activity_checks={'final-work-opened': ('work-capture', 'same')},
    stage_actions={'parent-desktop': 'keep-ssh-session', 'saved-read': 'real-interval',
                   'pause-read': 'real-interval'})


class PlasmaStationSavedTimeJourney(AllowanceJourney):
    """Station balances in seconds, compared over controller-monotonic brackets.

    `marks` holds when each stage's check ran, before its reply and so before
    the next input: the immediate approval is issued between the rechecked
    prompt's mark and the success mark.
    """

    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions)
        self.marks = {}
        self.daily = self.saved = self.running = self.running_game = None
        self.paused = self.paused_game = self.session = None

    def card(self, value, timer):
        """Riley's Approved time in the declared timer state, offering only its one action."""
        require(value['child'] == 'fixture-child' and value['state'] == 'ready' and value['timer_state'] == timer
                and [name for name, offered in value['actions'].items() if offered] == [ACTIONS[timer]],
                'plasma-station-saved-time:approved-time-state')
        return value['remaining_seconds'] - value['grant_seconds'], value['grant_seconds']

    def issued(self, seconds):
        """Bounds of `seconds` approved at the immediate approval and run down by the latest read."""
        low = (self.ui.read_bounds[0] - self.marks['approval-success']) / 1e9
        high = (self.ui.read_bounds[1] - self.marks['approval-rechecked']) / 1e9
        # The bracket must detect omission of the five new minutes.
        require(0 < low and high - low + 2 * SECONDS_MARGIN < NOW_SECONDS,
                'plasma-station-saved-time:approval-precision')
        return seconds - high - SECONDS_MARGIN, seconds - low + SECONDS_MARGIN, (low, high)

    def check_saved(self, observed, value):
        """15 saved minutes with soft apps, unchanged, beside the waiting daily time."""
        daily, grant = self.card(value, 'saved')
        soft = check_game_time(value, control='saved', wording='screen-lock')
        # Riley is away: daily time waits at its first reading.
        require(abs(daily - self.daily) <= HELD_SLACK_SECONDS and grant == soft == SAVED_SECONDS,
                'plasma-station-saved-time:saved-balance')
        self.saved = value['remaining_seconds']
        observed['comparison'] = {'daily_seconds': daily, 'saved_seconds': grant, 'saved_soft_seconds': soft}

    def check_choice(self, stage, observed):
        """The bound request, and for use now the combined timer's estimate."""
        if stage not in ('save-new-estimate', 'cancel-new-estimate', 'new-estimate'):
            return
        value = observed['ui']['valid_choice']
        request = value['request']
        seconds, soft = (SAVED_SECONDS, True) if stage == 'save-new-estimate' else (NOW_SECONDS, False)
        require(request['child'] == 'fixture-child' and request['approver'] == 'fixture-parent'
                and request['duration_seconds'] == seconds and request['allow_soft'] is soft,
                'plasma-station-saved-time:request')
        if stage != 'save-new-estimate':
            # Used now, the timer counts daily time, the saved and the new minutes once.
            require(value['estimate']['kind'] == 'fixed'
                    and abs(value['estimate']['seconds'] - self.saved - NOW_SECONDS) <= HELD_SLACK_SECONDS,
                    'plasma-station-saved-time:combined-estimate')

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        self.marks[stage] = time.monotonic_ns()
        self.check_choice(stage, observed)
        if stage in APP_ACCESS:
            app, choice = APP_ACCESS[stage]
            require(observed['ui'].get('access') == {'app': app, 'choice': choice},
                    'plasma-station-saved-time:access')
        value = observed.get('ui', {}).get('saved_time')
        if stage == 'save-read':
            # Daily time waits while Riley is away; SIGN IN NOW is its only action.
            self.daily = value['remaining_seconds']
            self.card(value, 'allowance-paused')
            require(0 < self.daily <= DAILY_SECONDS and value['soft_apps'] == {'seconds': 0, 'allowed': False},
                    'plasma-station-saved-time:daily-waiting')
            observed['comparison'] = {'daily_seconds': self.daily, 'daily_pause_offered': False}
        elif stage in ('saved-read', 'saved-reread', 'cancel-read'):
            self.check_saved(observed, value)
        elif stage == 'cancel-prompt':
            mate = observed['ui']['mate']
            require(mate['cancelled'] is True and mate['duration_seconds'] == NOW_SECONDS
                    and mate['allow_soft'] is False, 'plasma-station-saved-time:cancelled-approval')
        elif stage == 'pause-read':
            # Daily time waits; the fixed time and its soft minutes ran down since approval.
            daily, grant = self.card(value, 'fixed')
            soft = check_game_time(value, control='pause', wording='screen-lock')
            low, high, bounds = self.issued(COMBINED_SECONDS)
            soft_low, soft_high, _bounds = self.issued(SAVED_SECONDS)
            require(abs(daily - self.daily) <= HELD_SLACK_SECONDS and low <= grant <= high
                    and soft_low <= soft <= soft_high and soft <= grant, 'plasma-station-saved-time:running-grant')
            self.running, self.running_game = (grant, self.ui.read_bounds), (soft, self.ui.read_bounds)
            observed['comparison'] = {'daily_seconds': daily, 'grant_seconds': grant, 'soft_seconds': soft,
                                      'elapsed_interval_seconds': elapsed_result(*bounds)}
        elif stage == 'pause-reread':
            daily, grant = self.card(value, 'fixed')
            soft = check_game_time(value, control='pause', wording='screen-lock')
            require(abs(daily - self.daily) <= HELD_SLACK_SECONDS, 'plasma-station-saved-time:daily-charged')
            observed['comparison'] = check_running_decrease(self.running, grant, self.ui.read_bounds)
            observed['comparison']['game'] = check_running_decrease(self.running_game, soft, self.ui.read_bounds)
            self.running, self.running_game = (grant, self.ui.read_bounds), (soft, self.ui.read_bounds)
        elif stage == 'pause-timer':
            # Only the fixed part is saved; Riley's waiting daily time stays beside it.
            daily, grant = self.card(value['time'], 'saved')
            require(abs(daily - self.daily) <= HELD_SLACK_SECONDS, 'plasma-station-saved-time:daily-paused')
            self.daily = daily
            fixed = {**value, 'time': {**value['time'], 'remaining_seconds': grant}}
            observed['comparison'] = check_paused_balance(self.running, fixed, self.ui.read_bounds)
            self.paused = observed['comparison']['saved_seconds']
            self.paused_game = check_paused_game_time(self.running_game, fixed['time'], self.ui.read_bounds)
            observed['comparison']['saved_game_seconds'] = self.paused_game
        elif stage in ('paused-reread', 'use-read'):
            # Nothing ticks: the paused balance stands beside the waiting, later zeroed, daily time.
            daily, grant = self.card(value, 'saved')
            require(daily == (self.daily if stage == 'paused-reread' else 0) and grant == self.paused
                    and check_game_time(value, control='saved', wording='screen-lock') == self.paused_game,
                    'plasma-station-saved-time:changed-while-paused')
        elif stage == 'zero-balance':
            # A saved grant does not prevent Jamie's save; Parent reads it beside daily time.
            balance = observed['ui']['revoke_cancel']
            require(balance['settings'] == {'child': 'fixture-child', 'limit_enabled': True,
                                            'allowance': ['30 minutes']}, 'plasma-station-saved-time:allowance')
            balances = balance['balances']
            daily, grant, total = (balances[key]['seconds'] for key in ('daily', 'one_time', 'total'))
            precision = max(balances[key]['precision_seconds'] for key in ('daily', 'one_time', 'total'))
            require(abs(daily - self.daily) <= precision and abs(grant - self.paused) <= precision
                    and abs(total - self.daily - self.paused) <= precision, 'plasma-station-saved-time:saved-balance')
            observed['comparison'] = {'daily': daily, 'one_time': grant, 'total': total}
        elif stage == 'zero-allowance':
            value = observed['ui']['time_explanation']
            daily, grant, total = (value[key]['seconds'] for key in ('daily', 'one_time', 'total'))
            precision = max(value[key]['precision_seconds'] for key in ('daily', 'one_time', 'total'))
            require(daily == 0 and abs(grant - self.paused) <= precision and abs(total - grant) <= precision,
                    'plasma-station-saved-time:saved-kept')
        elif stage == 'use-saved':
            require(value['remaining_seconds'] == self.paused, 'plasma-station-saved-time:wrong-redemption-balance')
        elif stage == 'denied-locked':
            self.session = observed['system']['session_sha256']
        elif stage == 'final-entry-guard':
            require(self.session is not None and observed['system']['session_sha256'] == self.session,
                    'plasma-station-saved-time:session-replaced')
            observed.setdefault('comparison', {})['same_riley_desktop'] = True


def execute(recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-076/plasma-station-pause-and-saved-time'
    run(recorder, context, PLAN, PlasmaStationSavedTimeJourney, 5400,
        {'real-interval': interval_action(HOLD_SECONDS)})


E2E_CASES = {'plasma-station-pause-and-saved-time': execute}
