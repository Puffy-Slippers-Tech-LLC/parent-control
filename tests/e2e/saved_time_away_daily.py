"""Case 272: save and use approved time at the station while daily time waits."""

from accessible_ui import NAMED_CHILD_OPERATIONS
from countdown import CountdownSample
from installed_journey import InstalledJourney, JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, fresh_desktop, lock_challenge, parent_management,
                            prefixed_stages, rejected_gdm_return)
from private_artifacts import require
from real_interval import interval_action, wait_until
from saved_time_fresh_login import deferred_approval
from saved_time_kiosk_pause_reuse import approved_time, leave_child
from saved_time_retained_unlock import (MINIMUM_RUNNING_SECONDS, SECONDS_MARGIN, TRANSFER_LEAD_SECONDS,
                                       check_game_time, elapsed_interval, elapsed_result)
from session_control import IDLE_DELAY_SECONDS


DAILY_SECONDS = 1800
SAVED_SECONDS = 1200
REQUEST = ('child', 'parent', SAVED_SECONDS, False)
MAXIMUM_SECONDS = 3600
# Charging the time away to the wrong part differs by at least this long.
AWAY_SECONDS = 240


def station(prefix, **after):
    """Approved time at a fresh station entry, then the named later stages."""
    return {**approved_time(prefix),
            **{f'{prefix}-{stage.replace("_", "-")}': 'ui:' + operation for stage, operation in after.items()}}


CLOSE = {'cancel': 'kiosk-request-cancel', 'returned': 'gdm-station-returned'}
SIGNED_OUT = {
    **fresh_desktop('parent'), **parent_management(),
    'allowance-configured': 'ui:time-explanation-setup-thirty-read',
    'repeat-desktop': 'ui:desktop', 'switch-user': 'system:parent-switch-user',
    'gdm-switched': 'ui:gdm-returned',
    **station('allowance', use='kiosk-use-allowance', returned='gdm-station-returned'),
    **station('save', request_tab='kiosk-saved-tab-request'),
    **deferred_approval('save'),
    'saved-read': 'ui:kiosk-saved-read', 'saved-cancel': 'ui:kiosk-request-cancel',
    'saved-returned': 'ui:gdm-station-returned',
    **prefixed_stages('wrong', {stage: tag for stage, tag in fresh_desktop('child').items() if stage != 'desktop'}),
    **prefixed_stages('wrong', rejected_gdm_return()),
    **station('kept', **CLOSE),
}
SIGN_IN = {
    **prefixed_stages('fresh', desktop_entry('child', source='gdm', entry='fresh')),
    'fresh-countdown': 'ui:child-countdown-present', 'fresh-session': 'system:child-entry-same',
}
AWAY = {
    **leave_child('away'),
    **station('away', reread='kiosk-saved-read', pause='kiosk-saved-pause', use='kiosk-saved-use',
              use_returned='gdm-station-returned'),
    **prefixed_stages('retained', desktop_entry('child', source='gdm', entry='retained')),
    'retained-countdown': 'ui:child-countdown-present', 'idle-delay': 'system:child-idle-delay',
    **leave_child('again'),
    **station('again'),
}
KEY_PRESS = {
    'again-pause': 'ui:kiosk-saved-pause', 'again-cancel': 'ui:kiosk-request-cancel',
    'again-returned': 'ui:gdm-station-returned',
    'touched-enter-locked': 'system:child-enter-locked',
    **lock_challenge('touched-', account='child'),
    'touched-return-greeter': 'system:child-return-greeter', 'touched-greeter': 'ui:gdm-returned',
    **station('counting', idle_read='kiosk-saved-read', **CLOSE),
    'unlock-enter-locked': 'system:child-enter-locked',
    **prefixed_stages('unlock', desktop_entry('child', source='locked', entry='lock')),
    'unlock-countdown': 'ui:child-countdown-present',
    **leave_child('short'),
    **station('short', spent_read='kiosk-saved-read', **CLOSE),
}
GROUPS = (SIGNED_OUT, SIGN_IN, AWAY, KEY_PRESS)
SCREENS = {stage: tag for screens in GROUPS for stage, tag in screens.items()}
LOGIN_STAGES = {*fresh_desktop('parent'), *prefixed_stages('wrong', rejected_gdm_return()),
                *(stage for prefix in ('wrong', 'fresh', 'retained')
                  for stage in prefixed_stages(prefix, fresh_desktop('child')))}
PLAN = JourneyPlan(
    prefix='saved-time-away-daily', worker_mode='saved_time_away_daily', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: f'step-{index}' for index, screens in enumerate(GROUPS, 1) for stage in screens},
            'installed-greeter': 'start'},
    advance_after={'kept-returned': 'step-2', 'fresh-session': 'step-3', 'again-read': 'step-4'},
    stage_actions={'away-read': 'away', 'away-use-returned': 'away', 'counting-read': 'idle',
                   'short-read': 'spend'},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES),
    challenges={'parent-login': ('parent', 'recipient-qualified', 'recipient-rechecked'),
                **{prefix: ('child', f'{prefix}-child-recipient-qualified', f'{prefix}-child-recipient-rechecked')
                   for prefix in ('wrong', 'fresh', 'retained')}},
    balance_checks={'allowance-configured': DAILY_SECONDS},
    kiosk_request=REQUEST,
    ordinary_daytime=True,
    assertions_after={'kept-read': 'overlay-approval-applies',
                      'fresh-countdown': 'approved-time-action-result',
                      'away-reread': 'lock-follows-pause',
                      'again-read': 'saved-balance-conserved',
                      'short-spent-read': 'later-time-result'},
)
ACTIONS = {'allowance-paused': 'use_allowance', 'saved': 'use_saved', 'fixed': 'pause'}
TIMERS = {'allowance-read': 'allowance-paused', 'save-read': 'allowance-paused', 'saved-read': 'saved',
          'kept-read': 'saved', 'away-read': 'fixed', 'away-reread': 'fixed', 'away-pause': 'saved',
          'again-read': 'fixed', 'again-pause': 'saved', 'counting-read': 'fixed',
          'counting-idle-read': 'saved', 'short-read': 'fixed', 'short-spent-read': 'allowance-paused'}


def check_decrease(decrease, low, high, error):
    require(low - SECONDS_MARGIN <= decrease <= high + SECONDS_MARGIN, error)


class SavedTimeAwayDailyJourney(InstalledJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan, actions={
            'away': interval_action(AWAY_SECONDS), 'idle': interval_action(IDLE_DELAY_SECONDS + 60),
            'spend': self.spend} if actions is None else actions)
        self.session = None
        # Both parts of the last card, and when it was read or its button used.
        self.daily = self.grant = self.bounds = None
        # The last desktop visit: its sign-in, its countdown and its longest duration.
        self.entering = self.countdown = self.desktop_seconds = None

    @staticmethod
    def spend(journey, guard):
        wait_until(journey, guard, journey.bounds[1] / 1e9 + journey.grant + SECONDS_MARGIN)

    def elapsed(self, since):
        return elapsed_interval(since, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        session = observed.get('system', {}).get('session_sha256')
        if session is not None:
            require(self.session in (None, session), 'saved-time:retained-session-replaced')
            self.session = session

        if stage == 'wrong-denied-return-ready':
            require(observed['ui']['return_state'] != 'rejected-prompt', 'saved-time:wrong-password-time-denial')
        elif stage in ('fresh-child-recipient-rechecked', 'retained-child-recipient-rechecked'):
            self.entering = self.ui.read_bounds
            # The child was away from Use saved time until the retained sign-in.
            require(stage.startswith('fresh') or self.elapsed(self.bounds)[0] >= AWAY_SECONDS,
                    'saved-time:away-interval')
        elif stage in ('away-greeter', 'again-greeter'):
            self.desktop_seconds = self.elapsed(self.entering)[1]
        elif stage == 'away-use':
            require(observed['ui']['saved_time']['remaining_seconds'] == self.daily + self.grant,
                    'saved-time:wrong-redemption-balance')
            self.bounds = self.ui.read_bounds
        elif stage in ('fresh-countdown', 'retained-countdown', 'unlock-countdown'):
            sample = CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])
            seconds = sample.countdown.seconds
            low, high = self.elapsed(self.bounds)
            decrease = self.daily + self.grant - seconds
            # Only the retained sign-in follows a grant that was already running.
            check_decrease(decrease, low if stage == 'retained-countdown' else 0, high,
                           'saved-time:entry-countdown')
            self.countdown = seconds, self.ui.read_bounds
            observed['comparison'] = {'total_decrease_seconds': decrease,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
        elif stage in TIMERS:
            value = observed['ui']['saved_time']
            self.check_card(stage, value['time'] if stage.endswith('-pause') else value, observed)

    def check_card(self, stage, value, observed):
        timer = TIMERS[stage]
        require(value['child'] == 'fixture-child' and value['timer_state'] == timer
                and [name for name, offered in value['actions'].items() if offered] == [ACTIONS[timer]],
                'saved-time:approved-time-state')
        if stage == 'away-reread':
            check_game_time(value, control='pause', wording='ordinary')
        elif stage == 'away-pause':
            check_game_time(value, control='saved', wording='ordinary')
        grant = value['grant_seconds']
        daily = value['remaining_seconds'] - grant
        if stage in ('allowance-read', 'save-read'):
            require((daily, grant) == (DAILY_SECONDS, 0), 'saved-time:initial-balance')
        elif stage in ('saved-read', 'kept-read'):
            require((daily, grant) == (DAILY_SECONDS, SAVED_SECONDS), 'saved-time:saved-balance')
        else:
            low, high = self.elapsed(self.bounds)
            daily_spent, grant_spent = self.daily - daily, self.grant - grant
            if stage in ('away-read', 'again-read', 'short-read'):
                # Daily allowance ticks in the desktop, then the running grant on the way here.
                seconds, since = self.countdown
                check_decrease(seconds - daily - grant, *self.elapsed(since), 'saved-time:away-total')
                if stage != 'short-read':
                    check_decrease(daily_spent, 0, self.desktop_seconds, 'saved-time:desktop-daily')
            elif stage in ('counting-read', 'counting-idle-read'):
                # GNOME counts daily allowance after the key press, until it is idle again.
                require(grant == self.grant, 'saved-time:key-press-changed-saved-time')
                check_decrease(daily_spent, 0, high, 'saved-time:key-press-daily')
            else:
                check_decrease(daily_spent, 0, 0, 'saved-time:away-daily')
                if stage == 'short-spent-read':
                    require(grant == 0, 'saved-time:grant-still-adds-time')
                else:
                    lead = TRANSFER_LEAD_SECONDS if stage.endswith('-pause') else 0
                    check_decrease(grant_spent, low + lead, high + lead, 'saved-time:away-grant')
            observed['comparison'] = {'daily_decrease_seconds': daily_spent, 'grant_decrease_seconds': grant_spent,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
        # The last grant is meant to run out.
        require(grant == 0 or stage == 'short-read' or grant >= MINIMUM_RUNNING_SECONDS, 'saved-time:short-grant')
        self.daily, self.grant, self.bounds = daily, grant, self.ui.read_bounds


def execute(recorder, context):
    record_installed_journey(recorder, context, PLAN, timeout=MAXIMUM_SECONDS,
                             journey_type=SavedTimeAwayDailyJourney)


E2E_CASES = {'saved-time-away-daily': execute}
