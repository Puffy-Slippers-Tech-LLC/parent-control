"""Cases 274-276: midnight with a saved grant, a running grant and Rest of the day."""

from functools import partial

from accessible_ui import NAMED_CHILD_OPERATIONS
from calendar_fixture import SAVED_TIME_LEAD_MINUTES, preset_ordinary_midnight
from countdown import CountdownSample
from installed_journey import InstalledJourney, JourneyPlan, record_installed_journey
from journey_blocks import (daily_time_profile, desktop_entry, fresh_desktop, native_activity_entry,
                            native_activity_resume, overlay_entry, prefixed_stages)
from native_fixtures import fixture_actions
from natural_expiry_observation import await_natural_expiry
from private_artifacts import require
from real_interval import wait_until
from saved_time_away_daily import CLOSE, check_decrease, station
from saved_time_kiosk_pause_reuse import leave_child
from saved_time_overlay_daily import approved_time, overlay_request, save_at_station
from saved_time_retained_unlock import (EXPIRY_OPTIONS, MINIMUM_RUNNING_SECONDS, SECONDS_MARGIN,
                                       check_game_time, elapsed_interval, elapsed_result)


# Daily minutes and the one request of each history.
SAVED_SECONDS = 900
GRANT_SECONDS = 7200
# Leave room for sign-in and approval so the midnight grant outlasts daily time.
HISTORIES = {'saved': (10, SAVED_SECONDS), 'running': (30, GRANT_SECONDS), 'rest': (10, 0)}
MAXIMUM_SECONDS = 3600
# A daily allowance that did not renew differs by at least this long.
PLAYED_SECONDS = 240
# The open station reads the balance again every 30 seconds.
AFTER_MIDNIGHT_SECONDS = {'saved': 45, 'running': 5, 'rest': 5}


def signed_in(history):
    return {
        **daily_time_profile(source='gdm', entry='fresh', window='new', initial_enabled=False,
                             minutes=HISTORIES[history][0]),
        **prefixed_stages('fresh', desktop_entry('child', source='gdm', entry='fresh')),
        'fresh-session': 'system:child-entry-same',
        **native_activity_entry('activity', child='child'),
    }


OVERLAY_CLOSE = {'cancel': 'ui:overlay-request-cancel', 'closed': 'ui:overlay-desktop'}
# Daily time runs out, then the station saves a grant; entering after midnight starts it.
SAVED = (
    {**signed_in('saved'), 'fresh-countdown': 'ui:child-countdown-present',
     'fresh-expiry': 'ui:overlay-native-activity',
     'fresh-return-greeter': 'system:child-return-greeter', 'fresh-greeter': 'ui:gdm-returned',
     'fresh-locked': 'system:child-retained-locked', **station('save')},
    save_at_station('save'),
    {**save_at_station('save', renewed_read='kiosk-saved-read', **CLOSE),
     **prefixed_stages('entered', desktop_entry('child', source='gdm', entry='retained')),
     'entered-countdown': 'ui:child-countdown-present'},
    {**leave_child('leave'), **station('started', **CLOSE)},
)


def playing(history):
    """Riley stays in the desktop across midnight."""
    return (
        {**signed_in(history),
         **overlay_entry('reopen', 'command', form_operation='request-overlay-riley-ready'),
         **overlay_request('request', ('child', 'parent', HISTORIES[history][1], False)),
         'request-returned': 'ui:overlay-desktop',
         'approved-countdown': 'ui:child-countdown-present'},
        {**approved_time('before'), **prefixed_stages('before', OVERLAY_CLOSE)},
        {'crossed-session': 'system:child-entry-same', 'crossed-countdown': 'ui:child-countdown-present'},
        {**native_activity_resume('continued', child='child'),
         **approved_time('after'), **prefixed_stages('after', OVERLAY_CLOSE)},
    )


ASSERTIONS = ('overlay-approval-applies', 'approved-time-action-result', 'lock-follows-pause',
              'saved-balance-conserved', 'later-time-result')
RECIPIENTS = {'parent': ('recipient-qualified', 'recipient-rechecked'),
              'child': ('child-recipient-qualified', 'child-recipient-rechecked')}


def midnight_plan(history, groups, *, logins, overlays, assertions, stage_actions, **options):
    minutes, seconds = HISTORIES[history]
    screens, phases = {}, {'ready': 'setup', 'setup-detached': 'setup'}
    for index, group in enumerate(groups, 1):
        screens.update(group)
        for stage in group:
            phases.setdefault(stage, f'step-{index}')
    phases['installed-greeter'] = 'start'
    stages = list(screens)
    advance = {stage: phases[following] for stage, following in zip(stages, stages[1:])
               if phases[following] != phases[stage] and phases[stage] != 'start'}
    logins = {'': 'parent', 'fresh-': 'child', **logins}
    invocations = {*(prefix + stage for prefix, account in logins.items() for stage in fresh_desktop(account)),
                   *(stage for prefix in overlays for stage in overlay_entry(prefix, 'command'))}
    binding = ('child', 'parent', seconds, False)
    return JourneyPlan(
        prefix='saved-time-midnight-' + history, worker_mode='saved_time_midnight_' + history,
        screen_tags=screens, phases=phases, advance_after=advance,
        stage_actions={'setup-detached': 'calendar-window', 'desktop': 'native-verify', **stage_actions},
        child_bindings={stage: 'child' for stage, tag in screens.items()
                        if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
        invocations=tuple(stage for stage in screens if stage in invocations),
        challenges={prefix.removesuffix('-') or 'parent-login': (
                        account, *(prefix + recipient for recipient in RECIPIENTS[account]))
                    for prefix, account in logins.items()},
        balance_checks={'profile-configured': minutes * 60},
        # Each history requests on one surface; both share one binding.
        overlay_request=binding, kiosk_request=binding,
        assertions_after=dict(zip(assertions, ASSERTIONS)), **options)


PLANS = {
    'saved': midnight_plan('saved', SAVED, logins={'entered-': 'child'}, overlays=(),
        stage_actions={'fresh-expiry': 'natural-expiry', 'save-saved-read': 'midnight'},
        activity_checks={'fresh-expiry': ('activity-capture', 'same')},
        assertions=('save-read', 'save-saved-read', 'save-renewed-read', 'entered-countdown', 'started-read')),
    **{history: midnight_plan(history, playing(history), logins={}, overlays=('reopen', 'before', 'after'),
        stage_actions={'before-closed': 'midnight'},
        activity_checks={'continued-opened': ('activity-capture', 'same')},
        assertions=('approved-countdown', 'before-read', 'crossed-session', 'crossed-countdown', 'after-read'))
       for history in ('running', 'rest')},
}
# The card and its only button at each reading.
CARDS = {
    'saved': {'save-read': ('none', 'request_more'), 'save-saved-read': ('saved', 'use_saved'),
              'save-renewed-read': ('saved', 'use_saved'), 'started-read': ('fixed', 'pause')},
    'running': {'before-read': ('fixed', 'pause'), 'after-read': ('fixed', 'pause')},
    'rest': {'before-read': ('deadline', 'pause'), 'after-read': ('allowance-running', 'pause')},
}


class SavedTimeMidnightJourney(InstalledJourney):
    def __init__(self, context, progress, plan, *, actions=None):
        self.history = plan.prefix.rpartition('-')[2]
        super().__init__(context, progress, plan, actions={
            **fixture_actions(include_refusal=False),
            'calendar-window': self.declare_window, 'midnight': self.cross_midnight,
            **({'natural-expiry': self.natural_expiry} if self.history == 'saved' else {}),
        } if actions is None else actions)
        self.daily_seconds = HISTORIES[self.history][0] * 60
        # The guest's midnight, also as bounds on the controller's clock.
        self.boundary = self.midnight = None
        self.session = None
        # The last sign-in, the first work after it, and the countdown that predicts the lock.
        self.entering = self.activity = self.expiry_sample = None
        # The last total, its daily part, and when they were read.
        self.total = self.daily = self.bounds = None
        # When the running time ends, as bounds on the controller's clock.
        self.end = None

    def read_midnight(self):
        clock = self.vm.local_calendar(boundary_epoch_ns=self.boundary)
        remaining = self.boundary - clock['epoch_ns']
        bounds = clock['monotonic_start_ns'] + remaining, clock['monotonic_end_ns'] + remaining
        # NTP is off, so a later reading may differ by the clocks' own drift only.
        require(self.midnight is None or (bounds[0] <= self.midnight[1] + 2_000_000_000
                                          and bounds[1] >= self.midnight[0] - 2_000_000_000),
                'midnight:clock-changed')
        self.midnight = bounds
        return clock

    @staticmethod
    def declare_window(journey, guard):
        require(journey.boundary is None, 'midnight:window-replayed')
        preparation = preset_ordinary_midnight(journey, guard)
        journey.boundary = preparation['target_epoch_ns'] + SAVED_TIME_LEAD_MINUTES * 60_000_000_000
        return {'preparation': preparation, 'midnight_epoch_ns': journey.boundary,
                'clock': journey.read_midnight()}

    @staticmethod
    def cross_midnight(journey, guard):
        require(journey.bounds[1] < journey.midnight[0], 'midnight:read-too-late')
        wait_until(journey, guard, journey.midnight[1] / 1e9 + AFTER_MIDNIGHT_SECONDS[journey.history])
        clock = journey.read_midnight()
        require(clock['epoch_ns'] >= journey.boundary, 'midnight:not-crossed')
        return {'clock': clock}

    @staticmethod
    def natural_expiry(journey, guard):
        return await_natural_expiry(journey, guard, journey.expiry_sample,
                                    journey.activity_observations['activity-capture'], **EXPIRY_OPTIONS)

    def elapsed(self, since):
        return elapsed_interval(since, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)

    def check_end(self, observed, seconds, expected, error):
        """The displayed total ends at the expected time, whenever it is read."""
        low = (self.ui.read_bounds[0] - expected[1]) / 1e9 + seconds
        high = (self.ui.read_bounds[1] - expected[0]) / 1e9 + seconds
        observed['comparison'] = {'end_offset_seconds': elapsed_result(low, high)}
        require(low <= SECONDS_MARGIN and high >= -SECONDS_MARGIN, error)

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        session = observed.get('system', {}).get('session_sha256')
        if session is not None and self.plan.screen_tags[stage].startswith('system:child-'):
            require(self.session in (None, session), 'midnight:session-replaced')
            self.session = session

        if stage in ('fresh-child-recipient-rechecked', 'entered-child-recipient-rechecked'):
            self.entering = self.ui.read_bounds
        elif stage == 'activity-capture':
            self.activity = self.ui.read_bounds
        elif stage.endswith('-countdown'):
            sample = CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])
            self.check_countdown(stage, sample, observed)
        elif stage in CARDS[self.history]:
            value = observed['ui']['saved_time']
            timer, action = CARDS[self.history][stage]
            require(value['child'] == 'fixture-child' and value['timer_state'] == timer
                    and [name for name, offered in value['actions'].items() if offered] == [action],
                    'midnight:approved-time-state')
            if stage == 'save-renewed-read':
                check_game_time(value, control='saved', wording='ordinary')
            elif self.history == 'running' and stage == 'after-read':
                check_game_time(value, control='pause', wording='ordinary')
            elif timer == 'deadline':
                check_game_time(value, control=None, wording=None)
            check = self.check_saved_card if self.history == 'saved' else self.check_playing_card
            check(stage, value['remaining_seconds'], value['grant_seconds'], observed)

    def check_countdown(self, stage, sample, observed):
        seconds = sample.countdown.seconds
        if stage == 'fresh-countdown':
            # Daily time and the station visit after it must end before midnight.
            require(MINIMUM_RUNNING_SECONDS <= seconds <= self.daily_seconds
                    and self.ui.read_bounds[1] / 1e9 + seconds + MINIMUM_RUNNING_SECONDS
                        <= self.midnight[0] / 1e9, 'midnight:daily-window')
            self.expiry_sample = sample
        elif stage == 'entered-countdown':
            _low, high = self.elapsed(self.bounds)
            check_decrease(self.total - seconds, 0, high, 'midnight:entry-countdown')
        elif stage == 'approved-countdown':
            if self.history == 'rest':
                self.end = self.midnight
                self.check_end(observed, seconds, self.end, 'midnight:rest-of-day-end')
            else:
                self.end = tuple(bound + seconds * 1_000_000_000 for bound in self.ui.read_bounds)
        else:
            if self.history == 'rest':
                self.end = tuple(bound + self.daily_seconds * 1_000_000_000 for bound in self.midnight)
            self.check_end(observed, seconds, self.end, 'midnight:countdown-after-midnight')
        self.total, self.bounds = seconds, self.ui.read_bounds

    def check_saved_card(self, stage, total, grant, observed):
        if stage == 'save-read':
            require(total == 0, 'midnight:time-left')
            return
        daily = total - grant
        observed['comparison'] = {'daily_seconds': daily, 'grant_seconds': grant}
        if stage == 'started-read':
            check_decrease(self.total - total, *self.elapsed(self.bounds), 'midnight:started-total')
            check_decrease(self.daily_seconds - daily, 0, self.elapsed(self.entering)[1], 'midnight:started-daily')
            require(grant >= MINIMUM_RUNNING_SECONDS, 'midnight:started-grant')
            return
        require(grant == SAVED_SECONDS, 'midnight:saved-balance')
        if stage == 'save-saved-read':
            require(daily == 0, 'midnight:daily-left')
        else:
            check_decrease(self.daily_seconds - daily, 0, 0, 'midnight:daily-not-renewed')
        self.total, self.bounds = total, self.ui.read_bounds

    def check_playing_card(self, stage, total, grant, observed):
        self.check_end(observed, total, self.end, 'midnight:approved-time-end')
        daily = total - grant
        observed['comparison'].update(daily_seconds=daily, grant_seconds=grant)
        if stage == 'before-read':
            require(self.midnight[0] - self.activity[1] >= PLAYED_SECONDS * 1_000_000_000, 'midnight:short-play')
            if self.history == 'running':
                check_decrease(GRANT_SECONDS - grant, 0, 0, 'midnight:running-grant')
                check_decrease(self.daily_seconds - daily, self.elapsed(self.activity)[0],
                               self.elapsed(self.entering)[1], 'midnight:daily-before')
        else:
            check_decrease(self.daily_seconds - daily, *self.elapsed(self.midnight), 'midnight:daily-not-renewed')
            require(self.history == 'running' or grant == 0, 'midnight:grant-after-rest-of-day')
        self.total, self.bounds = total, self.ui.read_bounds


def execute(history, recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-068/saved-time-midnight-' + history
    record_installed_journey(recorder, context, PLANS[history], timeout=MAXIMUM_SECONDS,
                             journey_type=SavedTimeMidnightJourney)


E2E_CASES = {'saved-time-midnight-' + history: partial(execute, history) for history in PLANS}
