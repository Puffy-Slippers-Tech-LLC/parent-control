"""Case 271: the child overlay's explanations, and saved time started by entering the desktop."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from accessible_ui import (KIOSK_BOUND_OPERATIONS, MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS,
                           OVERLAY_BOUND_OPERATIONS)
from countdown import CountdownSample
from guest_observations import calendar_epoch_bounds
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, desktop_return, fresh_desktop, native_blocked_app,
                            native_usable_app, overlay_entry, parent_management, prefixed_stages,
                            retained_parent_entry)
from named_app_set import named_app_set
from native_fixtures import fixture_actions
from policy_edits import AppPolicyJourney
from private_artifacts import require
from request_flow import overlay_authentication, prepared_request
from saved_time_away_daily import CLOSE, check_decrease, station
from saved_time_fresh_login import deferred_approval
from saved_time_retained_unlock import (MINIMUM_RUNNING_SECONDS, SECONDS_MARGIN, check_game_time,
                                       elapsed_interval, elapsed_result)


DAILY_SECONDS = 1800
SAVED_SECONDS = 900
MORE_SECONDS = 600
SAVE = ('child', 'parent', SAVED_SECONDS, True)
MORE = ('child', 'parent', MORE_SECONDS, True)
REST_OF_DAY = ('child', 'parent', 0, False)
OTHER_CHOICE = ('child', 'parent', 0, True)
# Stage prefixes whose request is not the first one.
REQUESTS = {'waiting': MORE, 'more': MORE, 'deadline': REST_OF_DAY, 'rest': REST_OF_DAY, 'choice': OTHER_CHOICE}
# Both apps start Soft. Parent hardens H while the time is saved.
APPS = ((MATCH_APPS['H'], 'match-hard-precise', 'conditional'),
        (MATCH_APPS['S'], 'match-soft-wildcard', 'conditional'))
MAXIMUM_SECONDS = 3600


def overlay_request(prefix, request):
    """One bound overlay request through its Shell approval."""
    _child, _approver, seconds, soft = request
    return prefixed_stages(prefix, {
        **prepared_request(prefix='new', entry='open', initial='observed', surface='overlay',
                           child='fixture-child', approver='fixture-parent',
                           duration_seconds=seconds, allow_soft=soft),
        **overlay_authentication(result='approval', prefix='approval'),
    })


def approved_time(prefix):
    return {**overlay_entry(prefix, 'command', form_operation='request-overlay-riley-ready'),
            prefix + '-tab': 'ui:overlay-saved-tab-approved',
            prefix + '-read': 'ui:overlay-saved-read'}


def pause_first(prefix):
    """The running timer explains Request & Use Later; pausing it signs the child out."""
    return {**approved_time(prefix), **prefixed_stages(prefix, {
        'choices': 'ui:overlay-request-select', 'pause-first': 'ui:overlay-saved-pause-first',
        'approved-tab': 'ui:overlay-saved-tab-approved', 'reread': 'ui:overlay-saved-read',
        'pause': 'ui:overlay-allowance-pause', 'confirm': 'ui:overlay-allowance-logout-confirm',
        'returned': 'ui:gdm-returned',
    })}


def save_at_station(prefix, **after):
    """Approved time, one Request & Use Later approval and the saved amount, then the named later stages."""
    return {**station(prefix, request_tab='kiosk-saved-tab-request'), **deferred_approval(prefix),
            **station(prefix, saved_read='kiosk-saved-read', **after)}


def sign_in(prefix):
    return {**prefixed_stages(prefix, fresh_desktop('child')),
            prefix + '-session': 'system:child-entry-same'}


# Daily allowance running alone, then the first minutes saved at the station.
ALONE = {
    **fresh_desktop('parent'), **parent_management(),
    'allowance-configured': 'ui:time-explanation-setup-thirty-read',
    **named_app_set(source='desktop', entry='same-user', window='retained',
                    child='child', apps=APPS, prefix='rules'),
    **sign_in('fresh'), **prefixed_stages('excluded', native_blocked_app('S', child='child')),
    **pause_first('initial'), **save_at_station('save', **CLOSE),
}
# Signing in starts the saved grant: S opens only while approved time is in use.
ENTER = {
    **prefixed_stages('edit', desktop_entry('parent', source='gdm', entry='retained')),
    **prefixed_stages('edit', retained_parent_entry(source='same-user', desktop_observation=False)),
    'edit-apps': 'ui:parent-apps-page',
    'edit-save': 'ui:access-hard-permanent', 'edit-access': 'ui:access-hard-row',
    'edit-match': 'ui:match-hard-row', 'edit-soft-access': 'ui:access-soft-row',
    **desktop_return('leave', account='parent'),
    **sign_in('entered'), 'entered-countdown': 'ui:child-countdown-present',
    **prefixed_stages('soft', native_usable_app('command', child='child', role='S')),
    'soft-close': 'ui:overlay-native-soft-close', 'soft-closed': 'ui:overlay-native-soft-closed',
    **prefixed_stages('hard', native_blocked_app('H', child='child')),
}
# The same with that grant waiting behind daily allowance.
WAITING = {
    **pause_first('waiting'), **save_at_station('more', **CLOSE),
    **sign_in('again'), 'again-countdown': 'ui:child-countdown-present',
}
REST = {
    **overlay_entry('reopen', 'command', form_operation='request-overlay-riley-ready'),
    **overlay_request('deadline', REST_OF_DAY),
    'deadline-returned': 'ui:overlay-desktop', 'deadline-countdown': 'ui:child-countdown-present',
    **prefixed_stages('kept', native_usable_app('command', child='child', role='S')),
    'kept-close': 'ui:overlay-native-soft-close', 'kept-closed': 'ui:overlay-native-soft-closed',
    **approved_time('rest'),
    'rest-explanation': 'ui:overlay-saved-deadline-explanation',
    'rest-choices': 'ui:overlay-request-select',
    'rest-later': 'ui:overlay-saved-deadline-later', 'rest-now': 'ui:overlay-saved-deadline-now',
    'rest-approved-tab': 'ui:overlay-saved-tab-approved', 'rest-reread': 'ui:overlay-saved-read',
    **overlay_request('choice', OTHER_CHOICE),
    'choice-returned': 'ui:overlay-desktop', 'choice-countdown': 'ui:child-countdown-present',
    'choice-session': 'system:child-entry-same',
    **prefixed_stages('included', native_usable_app('command', child='child', role='S')),
    'included-close': 'ui:overlay-native-soft-close', 'included-closed': 'ui:overlay-native-soft-closed',
    **approved_time('final'),
    'final-cancel': 'ui:overlay-request-cancel', 'final-closed': 'ui:overlay-desktop',
}
GROUPS = (ALONE, ENTER, WAITING, REST)
SCREENS = {stage: tag for screens in GROUPS for stage, tag in screens.items()}
LOGINS = {'': 'parent', 'fresh-': 'child', 'edit-': 'parent', 'entered-': 'child', 'again-': 'child'}
INVOCATIONS = {
    *(prefix + stage for prefix, account in LOGINS.items() for stage in fresh_desktop(account)),
    *(stage for prefix in ('initial', 'waiting', 'reopen', 'rest', 'final')
      for stage in overlay_entry(prefix, 'command')),
}
RECIPIENTS = {'parent': ('recipient-qualified', 'recipient-rechecked'),
              'child': ('child-recipient-qualified', 'child-recipient-rechecked')}


def bound_requests(operations):
    return {stage: REQUESTS[stage.split('-', 1)[0]] for stage, tag in SCREENS.items()
            if stage.split('-', 1)[0] in REQUESTS and tag.removeprefix('ui:') in operations}


PLAN = JourneyPlan(
    prefix='saved-time-overlay-daily', worker_mode='saved_time_overlay_daily', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: f'step-{index}' for index, screens in enumerate(GROUPS, 1) for stage in screens},
            'installed-greeter': 'start'},
    advance_after={'save-returned': 'step-2', 'hard-command': 'step-3', 'again-countdown': 'step-4'},
    stage_actions={'desktop': 'native-verify'},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    invocations=tuple(stage for stage in SCREENS if stage in INVOCATIONS),
    challenges={prefix.removesuffix('-') or 'parent-login': (
                    account, *(prefix + recipient for recipient in RECIPIENTS[account]))
                for prefix, account in LOGINS.items()},
    balance_checks={'allowance-configured': DAILY_SECONDS},
    match_checks={'rules-saved-h-match': (MATCH_APPS['H'], MATCH_RULES[3]),
                  'rules-saved-s-match': (MATCH_APPS['S'], MATCH_RULES[4]),
                  'edit-match': (MATCH_APPS['H'], MATCH_RULES[3])},
    access_checks={'rules-saved-h-access': (MATCH_APPS['H'], 'conditional'),
                   'rules-saved-s-access': (MATCH_APPS['S'], 'conditional'),
                   'edit-access': (MATCH_APPS['H'], 'permanent'),
                   'edit-soft-access': (MATCH_APPS['S'], 'conditional')},
    ordinary_daytime=True,
    overlay_request=SAVE, kiosk_request=SAVE,
    overlay_requests=bound_requests(OVERLAY_BOUND_OPERATIONS),
    kiosk_requests=bound_requests(KIOSK_BOUND_OPERATIONS),
    assertions_after={'save-saved-read': 'overlay-approval-applies',
                      'hard-command': 'approved-time-action-result',
                      'again-session': 'lock-follows-pause',
                      'again-countdown': 'saved-balance-conserved',
                      'final-read': 'later-time-result'},
)
# The card and its only button at each reading.
CARDS = {**dict.fromkeys(('initial-read', 'initial-reread'), ('allowance-running', 'pause')),
         **dict.fromkeys(('waiting-read', 'waiting-reread'), ('fixed', 'pause')),
         'save-read': ('allowance-paused', 'use_allowance'),
         **dict.fromkeys(('save-saved-read', 'more-read', 'more-saved-read'), ('saved', 'use_saved')),
         **dict.fromkeys(('rest-read', 'rest-explanation', 'rest-reread', 'final-read'), ('deadline', 'pause'))}


class SavedTimeOverlayDailyJourney(AppPolicyJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan,
                         actions=fixture_actions(include_refusal=False) if actions is None else actions)
        self.session = None
        # The last total and grant, with the clock bracket for measuring use.
        self.total = self.grant = self.bounds = None
        self.game = self.game_bounds = None
        self.sign_in_start = None
        self.clock = self.midnight_epoch_ns = None

    def elapsed(self):
        return elapsed_interval(self.bounds, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)

    def check_midnight(self, bounds, seconds):
        start, end = calendar_epoch_bounds(self.clock, bounds)
        low = (start - self.midnight_epoch_ns) / 1e9 + seconds
        high = (end - self.midnight_epoch_ns) / 1e9 + seconds
        require(low <= SECONDS_MARGIN and high >= -SECONDS_MARGIN, 'saved-time:midnight-end')
        return {'midnight_offset_seconds': elapsed_result(low, high)}

    def check_game_countdown(self, seconds, bounds):
        low, high = elapsed_interval(self.game_bounds, bounds, maximum_seconds=MAXIMUM_SECONDS)
        require(seconds >= MINIMUM_RUNNING_SECONDS, 'saved-time:short-game-time')
        check_decrease(self.game - seconds, low, high, 'saved-time:game-countdown')
        return {'game_decrease_seconds': self.game - seconds,
                'elapsed_interval_seconds': elapsed_result(low, high)}

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if self.plan.screen_tags.get(stage) == 'system:child-entry-same':
            session = observed['system']['session_sha256']
            # Only Rest of the day keeps the session; every Pause timer signed the child out.
            require((session == self.session) is (stage == 'choice-session'), 'saved-time:session')
            self.session = session
        elif stage in ('entered-child-recipient-rechecked', 'again-child-recipient-rechecked'):
            self.sign_in_start = self.ui.read_bounds[1]
        elif stage in ('entered-desktop', 'again-desktop'):
            # Both clocks resume between the last sign-in guard and the usable desktop read.
            self.bounds = self.game_bounds = (self.sign_in_start, self.ui.read_bounds[1])
        elif stage in ('deadline-new-estimate', 'choice-new-estimate'):
            require(observed['ui']['valid_choice']['estimate'] == {'kind': 'midnight'},
                    'saved-time:rest-of-day-estimate')
            if self.clock is None:
                self.clock = observed['calendar'] = self.vm.local_calendar()
                require(self.clock['boot_sha256'] == observed['boot_sha256'], 'saved-time:calendar-boot')
                local = datetime.fromtimestamp(self.clock['epoch_ns'] / 1e9, ZoneInfo(self.clock['timezone']))
                midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                self.midnight_epoch_ns = int(midnight.timestamp()) * 1_000_000_000
        elif stage in ('entered-countdown', 'again-countdown', 'deadline-countdown', 'choice-countdown'):
            sample = CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])
            require(sample.countdown.tooltip.startswith('• Game time remaining: '), 'saved-time:panel-game-time')
            seconds = sample.countdown.seconds
            if stage == 'choice-countdown':
                observed['comparison'] = self.check_midnight(sample.guest_read_bounds, seconds)
            else:
                observed['comparison'] = self.check_game_countdown(seconds, sample.read_bounds)
                self.game, self.game_bounds = seconds, sample.read_bounds
        elif stage in CARDS:
            value = observed['ui']['saved_time']
            for card in (value['before'], value['after']) if stage == 'rest-explanation' else (value,):
                self.check_card(stage, card, observed)

    def check_card(self, stage, value, observed):
        timer, action = CARDS[stage]
        require(value['child'] == 'fixture-child' and value['timer_state'] == timer
                and [name for name, offered in value['actions'].items() if offered] == [action],
                'saved-time:approved-time-state')
        needs_game = timer != 'allowance-paused' and timer != 'allowance-running'
        game = check_game_time(value, control='pause' if action == 'pause' else 'saved',
                               wording='screen-lock' if needs_game else 'ordinary')
        if timer == 'deadline':
            require(value['deadline'] == '00:00', 'saved-time:rest-of-day-deadline')
            stamp = value['observed_monotonic_ns']
            observed['comparison'] = self.check_midnight((stamp, stamp), value['remaining_seconds'])
            if stage == 'final-read':
                self.check_midnight((stamp, stamp), game)
            else:
                self.check_game_countdown(game, self.ui.read_bounds)
            return
        total, grant = value['remaining_seconds'], value['grant_seconds']
        daily = total - grant
        require(daily >= MINIMUM_RUNNING_SECONDS, 'saved-time:short-daily')
        if stage == 'initial-read':
            require((grant, daily <= DAILY_SECONDS) == (0, True), 'saved-time:initial-balance')
        elif stage.endswith('-saved-read'):
            # Nothing counts at sign-in, and the saved grant has no clock.
            added = SAVED_SECONDS if stage == 'save-saved-read' else MORE_SECONDS
            require(grant == self.grant + added, 'saved-time:saved-addition')
            require(game == self.game + added, 'saved-time:saved-game-addition')
            check_decrease(self.total + added - total, 0, 0, 'saved-time:daily-at-sign-in')
        else:
            low, high = self.elapsed()
            # An explanation changes nothing, and a sign-out only stops the counting.
            check_decrease(self.total - total, 0 if timer in ('allowance-paused', 'saved') else low, high,
                           'saved-time:total')
            # Daily allowance is used first, so the waiting grant is still whole.
            check_decrease(self.grant - grant, 0, 0, 'saved-time:grant')
            if needs_game:
                if timer == 'saved':
                    # The game clock stops during the bracket that includes sign-out.
                    require(game >= MINIMUM_RUNNING_SECONDS, 'saved-time:short-saved-game-time')
                    check_decrease(self.game - game, 0, high, 'saved-time:paused-game-time')
                else:
                    self.check_game_countdown(game, self.ui.read_bounds)
            observed['comparison'] = {'total_decrease_seconds': self.total - total,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
        self.total, self.grant, self.bounds = total, grant, self.ui.read_bounds
        self.game, self.game_bounds = game, self.ui.read_bounds


def execute(recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-068/saved-time-overlay-daily'
    record_installed_journey(recorder, context, PLAN, timeout=MAXIMUM_SECONDS,
                             journey_type=SavedTimeOverlayDailyJourney)


E2E_CASES = {'saved-time-overlay-daily': execute}
