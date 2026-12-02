"""Case 273: daily time runs out alone, beside a saved grant and before a waiting one."""

from accessible_ui import NAMED_CHILD_OPERATIONS, countdown_seconds
from countdown import CountdownSample
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (daily_time_profile, desktop_entry, fresh_desktop, native_activity_entry,
                            overlay_entry, prefixed_stages, rejected_gdm_return, retained_parent_entry)
from native_fixtures import fixture_actions
from natural_expiry_observation import await_natural_expiry
from policy_edits import AppPolicyJourney
from private_artifacts import require
from real_interval import wait_until
from saved_time_away_daily import CLOSE, check_decrease, station
from saved_time_overlay_daily import approved_time, overlay_request
from saved_time_retained_unlock import (EXPIRY_OPTIONS, MINIMUM_RUNNING_SECONDS, SECONDS_MARGIN,
                                       elapsed_interval, elapsed_result, time_restriction)


# The daily limit, then what each raise adds to it.
DAILY_SECONDS = 360
FIRST_RAISE_SECONDS = 840
SECOND_RAISE_SECONDS = 600
SAVED_SECONDS = 900
REQUEST = ('child', 'parent', SAVED_SECONDS, False)
MAXIMUM_SECONDS = 5400


def lock_checks(prefix):
    """A naturally locked screen refuses normal input and the unlock."""
    return {prefix + '-lock-ready': 'ui:child-natural-expiry-lock-ready',
            prefix + '-lock-result': 'ui:child-natural-expiry-lock-result',
            **time_restriction(prefix)}


# Daily time alone, then a raised limit and a grant saved during play.
SAVE = {
    **daily_time_profile(source='gdm', entry='fresh', window='new', initial_enabled=False, minutes=6),
    **prefixed_stages('fresh', desktop_entry('child', source='gdm', entry='fresh')),
    'fresh-session': 'system:child-entry-same',
    **native_activity_entry('activity', child='child'),
    'alone-expiry': 'ui:child-countdown-present',
    **lock_checks('alone'),
    **station('empty', **CLOSE),
    **prefixed_stages('raise', desktop_entry('parent', source='gdm', entry='retained')),
    **prefixed_stages('raise', retained_parent_entry(source='same-user', desktop_observation=False)),
    'raise-configured': 'ui:time-explanation-daily-20-on-read',
    **prefixed_stages('raised', desktop_entry('child', source='desktop', entry='retained',
                                             source_account='parent')),
    'raised-countdown': 'ui:child-countdown-present',
    **overlay_entry('save-reopen', 'command', form_operation='request-overlay-riley-ready'),
    **overlay_request('save', REQUEST, deferred=True),
    'saved-read': 'ui:overlay-saved-read',
    'saved-cancel': 'ui:overlay-request-cancel', 'saved-closed': 'ui:overlay-desktop',
}
# Daily time runs out beside the saved grant, which only the station starts.
USED_UP = {
    'saved-expiry': 'ui:overlay-native-activity',
    'saved-return-greeter': 'system:child-return-greeter', 'saved-greeter': 'ui:gdm-returned',
    'saved-locked': 'system:child-retained-locked',
    **prefixed_stages('refused', desktop_entry('child', source='gdm', entry='retained',
                                              expected='time-denied')),
    **prefixed_stages('refused', rejected_gdm_return()),
    **station('used-up', use='kiosk-saved-use', returned='gdm-station-returned'),
    **prefixed_stages('redeemed', desktop_entry('child', source='gdm', entry='retained')),
    'redeemed-countdown': 'ui:child-countdown-present',
}
# A raised limit while the grant runs, then daily time runs out before it.
RAISED = {
    **prefixed_stages('add', retained_parent_entry(source='child-desktop')),
    'add-configured': 'ui:time-explanation-enabled-thirty-read',
    **prefixed_stages('added', desktop_entry('child', source='desktop', entry='retained',
                                            source_account='parent')),
    **approved_time('waiting'),
    'waiting-cancel': 'ui:overlay-request-cancel', 'waiting-closed': 'ui:overlay-desktop',
    'continued-session': 'system:child-entry-same',
    **approved_time('continued'),
    'continued-cancel': 'ui:overlay-request-cancel', 'continued-closed': 'ui:overlay-desktop',
}
ENDED = {
    'ended-expiry': 'ui:child-countdown-present',
    **lock_checks('ended'),
    **station('spent', **CLOSE), 'spent-read': 'ui:kiosk-saved-read-after-recovery',
}
GROUPS = (SAVE, USED_UP, RAISED, ENDED)
SCREENS = {stage: tag for screens in GROUPS for stage, tag in screens.items()}
LOGINS = {'': 'parent', 'fresh-': 'child', 'raise-': 'parent', 'raised-': 'child', 'refused-': 'child',
          'redeemed-': 'child', 'add-': 'parent', 'added-': 'child'}
INVOCATIONS = {
    *(prefix + stage for prefix, account in LOGINS.items()
      for stage in fresh_desktop(account, 'time-denied' if prefix == 'refused-' else 'success')),
    *prefixed_stages('refused', rejected_gdm_return()),
    *(stage for prefix in ('save-reopen', 'waiting', 'continued') for stage in overlay_entry(prefix, 'command')),
    *(f'{prefix}-{stage}' for prefix in ('alone', 'ended') for stage in ('expiry', 'lock-ready', 'lock-result')),
}
RECIPIENTS = {'parent': ('recipient-qualified', 'recipient-rechecked'),
              'child': ('child-recipient-qualified', 'child-recipient-rechecked')}
PLAN = JourneyPlan(
    prefix='saved-time-runs-out', worker_mode='saved_time_runs_out', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: f'step-{index}' for index, screens in enumerate(GROUPS, 1) for stage in screens},
            'installed-greeter': 'start'},
    advance_after={'saved-closed': 'step-2', 'redeemed-countdown': 'step-3', 'continued-closed': 'step-4'},
    stage_actions={'desktop': 'native-verify', 'empty-returned': 'expiry-interval',
                   'waiting-closed': 'daily-runs-out',
                   **{stage: 'natural-expiry' for stage in ('alone-expiry', 'saved-expiry', 'ended-expiry')}},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    invocations=tuple(stage for stage in SCREENS if stage in INVOCATIONS),
    challenges={prefix.removesuffix('-') or 'parent-login': (
                    account, *(prefix + recipient for recipient in RECIPIENTS[account]))
                for prefix, account in LOGINS.items()},
    activity_entries={stage: 'activity-capture' for stage in ('alone-expiry', 'ended-expiry')},
    activity_checks={'saved-expiry': ('activity-capture', 'same')},
    balance_checks={'profile-configured': DAILY_SECONDS},
    ordinary_daytime=True,
    # The station only reads the same child; both surfaces share one binding.
    overlay_request=REQUEST, kiosk_request=REQUEST,
    assertions_after={'saved-read': 'overlay-approval-applies',
                      'redeemed-countdown': 'approved-time-action-result',
                      'waiting-read': 'saved-balance-conserved',
                      'continued-read': 'lock-follows-pause',
                      'spent-read': 'later-time-result'},
)
# The card and its only button at each reading.
CARDS = {'empty-read': ('none', 'request_more'), 'saved-read': ('fixed', 'pause'),
         'used-up-read': ('saved', 'use_saved'), 'waiting-read': ('fixed', 'pause'),
         'continued-read': ('fixed', 'pause'), 'spent-read': ('none', 'request_more')}


class SavedTimeRunsOutJourney(AppPolicyJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan, actions={
            **fixture_actions(include_refusal=False, profile='activity'),
            'natural-expiry': self.natural_expiry, 'expiry-interval': self.expiry_interval,
            'daily-runs-out': self.daily_runs_out,
        } if actions is None else actions)
        self.session = None
        # The countdown that predicts the next lock.
        self.expiry_sample = None
        # The last total, its daily part, and when they were read.
        self.total = self.daily = self.bounds = None
        # When Riley came back after the second raise.
        self.returned = None

    @staticmethod
    def natural_expiry(journey, guard):
        return await_natural_expiry(journey, guard, journey.expiry_sample,
                                    journey.activity_observations['activity-capture'], **EXPIRY_OPTIONS)

    @staticmethod
    def expiry_interval(journey, guard):
        """The next countdown sample must follow the whole interval of the first lock."""
        _low, high = countdown_seconds(journey.expiry_sample.countdown.text)
        wait_until(journey, guard, journey.bounds[1] / 1e9 + high + SECONDS_MARGIN)

    @staticmethod
    def daily_runs_out(journey, guard):
        wait_until(journey, guard, journey.bounds[1] / 1e9 + journey.daily + SECONDS_MARGIN)

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if self.plan.screen_tags.get(stage, '').startswith('system:child-'):
            session = observed['system'].get('session_sha256')
            if session is not None:
                require(self.session in (None, session), 'saved-time:retained-session-replaced')
                self.session = session

        if stage in ('alone-expiry', 'raised-countdown', 'redeemed-countdown', 'ended-expiry'):
            self.check_countdown(stage, observed)
        elif stage in CARDS:
            self.check_card(stage, observed)
        elif stage == 'added-child-recipient-rechecked':
            self.returned = self.ui.read_bounds
        elif stage == 'used-up-use':
            require(observed['ui']['saved_time']['remaining_seconds'] == SAVED_SECONDS,
                    'saved-time:wrong-redemption-balance')
            self.total, self.bounds = SAVED_SECONDS, self.ui.read_bounds

    def elapsed(self, observed):
        low, high = elapsed_interval(self.bounds, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)
        observed['comparison'] = {'elapsed_interval_seconds': elapsed_result(low, high)}
        return low, high

    def check_countdown(self, stage, observed):
        sample = CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])
        seconds = sample.countdown.seconds
        if stage == 'alone-expiry':
            require(0 < seconds <= DAILY_SECONDS, 'saved-time:daily-countdown')
        else:
            low, high = self.elapsed(observed)
            if stage == 'raised-countdown':
                # GNOME can count from the lock on, after the key presses there.
                require(seconds >= MINIMUM_RUNNING_SECONDS, 'saved-time:short-daily')
                check_decrease(FIRST_RAISE_SECONDS - seconds, 0, high - self.total, 'saved-time:first-raise')
            else:
                check_decrease(self.total - seconds, low, high, 'saved-time:running-countdown')
        # The panel includes a saved grant, so the next lock is predicted before one exists.
        self.expiry_sample = sample
        self.total, self.bounds = seconds, self.ui.read_bounds

    def check_card(self, stage, observed):
        value = observed['ui']['saved_time']
        timer, action = CARDS[stage]
        require(value['child'] == 'fixture-child' and value['timer_state'] == timer
                and [name for name, offered in value['actions'].items() if offered] == [action],
                'saved-time:approved-time-state')
        if timer == 'none':
            require(value['state'] == 'empty' and value['remaining_seconds'] == 0, 'saved-time:time-left')
            return
        grant = value['grant_seconds']
        daily = value['remaining_seconds'] - grant
        if stage == 'used-up-read':
            require((daily, grant) == (0, SAVED_SECONDS), 'saved-time:saved-after-lock')
            return
        low, high = self.elapsed(observed)
        observed['comparison'].update(daily_seconds=daily, grant_seconds=grant)
        if stage == 'saved-read':
            require(grant == SAVED_SECONDS, 'saved-time:saved-balance')
            check_decrease(self.total - daily, low, high, 'saved-time:daily-beside-saved')
            return
        if stage == 'waiting-read':
            # The grant ran alone until Riley came back to the added daily time.
            require(MINIMUM_RUNNING_SECONDS <= daily <= SECOND_RAISE_SECONDS + SECONDS_MARGIN,
                    'saved-time:second-raise')
            away, _high = elapsed_interval(self.bounds, self.returned, maximum_seconds=MAXIMUM_SECONDS)
            check_decrease(self.total - grant, away, high, 'saved-time:raise-changed-grant')
        else:
            require(daily == 0, 'saved-time:daily-left')
            check_decrease(self.total - grant, low, high, 'saved-time:continued-total')
        require(grant >= MINIMUM_RUNNING_SECONDS, 'saved-time:short-grant')
        self.total, self.daily, self.bounds = value['remaining_seconds'], daily, self.ui.read_bounds


def execute(recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-068/saved-time-runs-out'
    record_installed_journey(recorder, context, PLAN, timeout=MAXIMUM_SECONDS,
                             journey_type=SavedTimeRunsOutJourney)


E2E_CASES = {'saved-time-runs-out': execute}
