"""Case 271: save and use approved time alongside daily time from the child overlay."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from accessible_ui import MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS, OVERLAY_BOUND_OPERATIONS
from countdown import CountdownSample
from guest_observations import calendar_epoch_bounds
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, fresh_desktop, native_blocked_app, native_usable_app,
                            overlay_entry, parent_management, prefixed_stages, retained_parent_entry,
                            station_entry)
from named_app_set import named_app_set
from native_fixtures import fixture_actions
from policy_edits import AppPolicyJourney
from private_artifacts import require
from request_flow import overlay_authentication, prepared_request
from saved_time_retained_unlock import SECONDS_MARGIN, elapsed_interval, elapsed_result


DAILY_SECONDS = 1800
SAVED_SECONDS = 900
DEFERRED_SECONDS = 300
IMMEDIATE_SECONDS = 600
REQUESTS = {'save': ('child', 'parent', SAVED_SECONDS, True),
            'defer': ('child', 'parent', DEFERRED_SECONDS, True),
            'more': ('child', 'parent', IMMEDIATE_SECONDS, False),
            'deadline': ('child', 'parent', 0, False)}
# Both apps start Soft. Parent hardens H while the time is saved.
APPS = ((MATCH_APPS['H'], 'match-hard-precise', 'conditional'),
        (MATCH_APPS['S'], 'match-soft-wildcard', 'conditional'))
MAXIMUM_SECONDS = 3600


def overlay_request(prefix, request, *, deferred=False):
    """One bound overlay request through its Shell approval."""
    _child, _approver, seconds, soft = request
    stages = {
        **prepared_request(prefix='new', entry='open', initial='observed', surface='overlay',
                           child='fixture-child', approver='fixture-parent',
                           duration_seconds=seconds, allow_soft=soft),
        **overlay_authentication(result='approval', prefix='approval'),
    }
    stages['approval-open'] = 'ui:overlay-saved-shell-open' if deferred else 'ui:overlay-shell-open'
    stages['approval-success'] = 'ui:overlay-saved-approval-success' if deferred else 'ui:overlay-approval-success'
    return prefixed_stages(prefix, stages)


def approved_time(prefix):
    return {**overlay_entry(prefix, 'command', form_operation='request-overlay-riley-ready'),
            prefix + '-tab': 'ui:overlay-saved-tab-approved',
            prefix + '-read': 'ui:overlay-saved-read'}


def sign_out(prefix):
    """Pause timer on the open Approved time page, confirmed as a logout."""
    return {prefix + '-pause': 'ui:overlay-allowance-pause',
            prefix + '-confirm': 'ui:overlay-allowance-logout-confirm'}


def sign_in(prefix):
    return {**prefixed_stages(prefix, fresh_desktop('child')),
            prefix + '-session': 'system:child-entry-same'}


SETUP = {
    **fresh_desktop('parent'), **parent_management(),
    'allowance-configured': 'ui:time-explanation-setup-thirty-read',
    **named_app_set(source='desktop', entry='same-user', window='retained',
                    child='child', apps=APPS, prefix='rules'),
    **sign_in('fresh'),
}
# Daily allowance running alone, then with a one-time grant saved during play.
SAVE = {
    **approved_time('initial'), **sign_out('initial'), **sign_in('allowance-return'),
    **overlay_entry('save-reopen', 'command', form_operation='request-overlay-riley-ready'),
    **overlay_request('save', REQUESTS['save'], deferred=True),
    'saved-read': 'ui:overlay-saved-read',
    'saved-unlocked': 'system:child-entry-same',
    'saved-cancel': 'ui:overlay-request-cancel', 'saved-closed': 'ui:overlay-desktop',
}
# Unlocking starts the saved grant: S opens only while approved time is in use.
ENTER = {
    **prefixed_stages('edit', retained_parent_entry(source='child-desktop')),
    'edit-apps': 'ui:parent-apps-page',
    'edit-save': 'ui:access-hard-permanent', 'edit-access': 'ui:access-hard-row',
    'edit-match': 'ui:match-hard-row', 'edit-soft-access': 'ui:access-soft-row',
    **prefixed_stages('child-return', desktop_entry('child', source='desktop', entry='retained',
                                                 source_account='parent')),
    'entered-countdown': 'ui:child-countdown-present',
    **approved_time('entered'),
    'entered-cancel': 'ui:overlay-request-cancel', 'entered-closed': 'ui:overlay-desktop',
    **prefixed_stages('soft', native_usable_app('command', child='child', role='S')),
    'soft-close': 'ui:overlay-native-soft-close', 'soft-closed': 'ui:overlay-native-soft-closed',
    **prefixed_stages('hard', native_blocked_app('H', child='child')),
}
# The running grant moves into the saved one without a lock. Sign out from there.
DEFER = {
    **approved_time('defer'),
    'defer-request-tab': 'ui:overlay-saved-tab-request',
    **overlay_request('defer', REQUESTS['defer'], deferred=True),
    'after-unlocked': 'system:child-entry-same',
    'after-cancel': 'ui:overlay-request-cancel', 'after-closed': 'ui:overlay-desktop',
    'after-countdown': 'ui:child-countdown-present',
    **approved_time('after'), **sign_out('after'), **sign_in('saved-return'),
    'saved-return-countdown': 'ui:child-countdown-present',
}
# A grant waiting behind daily allowance is saved before the sign-out.
WAITING = {
    **approved_time('resumed'),
    'resumed-request-tab': 'ui:overlay-saved-tab-request',
    **overlay_request('more', REQUESTS['more']),
    'more-returned': 'ui:overlay-desktop',
    'more-countdown': 'ui:child-countdown-present',
    **approved_time('waiting'), **sign_out('waiting'),
    'waiting-returned': 'ui:gdm-returned',
    **prefixed_stages('station', station_entry()),
    'station-child': 'ui:kiosk-request-child',
    'station-tab': 'ui:kiosk-saved-tab-approved',
    'station-read': 'ui:kiosk-saved-read',
    'station-cancel': 'ui:kiosk-request-cancel',
    'station-returned': 'ui:gdm-station-returned',
    **sign_in('waiting-return'),
    'waiting-return-countdown': 'ui:child-countdown-present',
}
MIDNIGHT = {
    **overlay_entry('deadline-reopen', 'command', form_operation='request-overlay-riley-ready'),
    **overlay_request('deadline', REQUESTS['deadline']),
    'deadline-returned': 'ui:overlay-desktop',
    'deadline-before-countdown': 'ui:child-countdown-present',
    **overlay_entry('deadline', 'command', form_operation='request-overlay-riley-ready'),
    'deadline-tab': 'ui:overlay-saved-tab-approved',
    'deadline-explanation': 'ui:overlay-saved-deadline-explanation',
    'deadline-cancel': 'ui:overlay-request-cancel', 'deadline-closed': 'ui:overlay-desktop',
    'deadline-unlocked': 'system:child-entry-same',
    'deadline-countdown': 'ui:child-countdown-present',
}
GROUPS = ({**SETUP, **SAVE}, ENTER, DEFER, {**WAITING, **MIDNIGHT})
SCREENS = {stage: tag for screens in GROUPS for stage, tag in screens.items()}
LOGINS = {'': 'parent', 'fresh-': 'child', 'allowance-return-': 'child',
          'edit-': 'parent', 'child-return-': 'child', 'saved-return-': 'child',
          'waiting-return-': 'child'}
LOGIN_STAGES = {prefix + stage for prefix, account in LOGINS.items() for stage in fresh_desktop(account)}
OVERLAY_ENTRIES = {stage for prefix in ('initial', 'save-reopen', 'entered', 'defer', 'after', 'resumed',
                                        'waiting', 'deadline-reopen', 'deadline')
                   for stage in overlay_entry(prefix, 'command')}
RECIPIENTS = {'parent': ('recipient-qualified', 'recipient-rechecked'),
              'child': ('child-recipient-qualified', 'child-recipient-rechecked')}
PLAN = JourneyPlan(
    prefix='saved-time-overlay-daily', worker_mode='saved_time_overlay_daily', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: f'step-{index}' for index, screens in enumerate(GROUPS, 1) for stage in screens},
            'installed-greeter': 'start'},
    advance_after={'saved-closed': 'step-2', 'hard-command': 'step-3', 'saved-return-countdown': 'step-4'},
    stage_actions={'desktop': 'native-verify'},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES or stage in OVERLAY_ENTRIES),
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
    # The station only reads the same child; both surfaces share one binding.
    overlay_request=REQUESTS['save'], kiosk_request=REQUESTS['save'],
    overlay_requests={stage: REQUESTS[stage.split('-', 1)[0]] for stage, tag in SCREENS.items()
                      if stage.split('-', 1)[0] in ('defer', 'more', 'deadline')
                      and tag.removeprefix('ui:') in OVERLAY_BOUND_OPERATIONS},
    assertions_after={'saved-unlocked': 'overlay-approval-applies',
                      'hard-command': 'approved-time-action-result',
                      'saved-return-session': 'lock-follows-pause',
                      'saved-return-countdown': 'saved-balance-conserved',
                      'deadline-countdown': 'later-time-result'},
)


class SavedTimeOverlayDailyJourney(AppPolicyJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan,
                         actions=fixture_actions(include_refusal=False) if actions is None else actions)
        self.session = None
        self.total = None
        self.deadline_clock = None
        self.midnight_epoch_ns = None
        self.deadline_before = None

    def sample(self, observed):
        return CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])

    def check_total(self, seconds, error, *, added=0, away=False):
        """Compare a total with the previous one, less the time that counted.

        The dock and Approved time show the same total, so either can follow the
        other. Only part of an interval with the child away could count.
        """
        before, bounds = self.total
        low, high = elapsed_interval(bounds, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)
        decrease = before + added - seconds
        require((0 if away else low) - SECONDS_MARGIN <= decrease <= high + SECONDS_MARGIN, error)
        self.total = seconds, self.ui.read_bounds
        return {'before_seconds': before, 'added_seconds': added, 'after_seconds': seconds,
                'elapsed_interval_seconds': elapsed_result(low, high)}

    def check_midnight(self, bounds, seconds, error):
        start, end = calendar_epoch_bounds(self.deadline_clock, bounds)
        low = (start - self.midnight_epoch_ns) / 1e9 + seconds
        high = (end - self.midnight_epoch_ns) / 1e9 + seconds
        require(low <= SECONDS_MARGIN and high >= -SECONDS_MARGIN, error)
        return elapsed_result(low, high)

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        system = observed.get('system', {})
        if stage == 'fresh-session':
            self.session = system['session_sha256']
        elif stage in ('allowance-return-session', 'saved-return-session', 'waiting-return-session'):
            require(self.session is not None and system['session_sha256'] != self.session,
                    'saved-time:pause-retained-the-old-session')
            self.session = system['session_sha256']
        elif stage in ('saved-unlocked', 'child-return-entry-guard', 'after-unlocked', 'deadline-unlocked'):
            require(self.session is not None and system['session_sha256'] == self.session,
                    'saved-time:overlay-session-replaced')

        ui = observed.get('ui', {})
        value = ui.get('saved_time')
        if value is not None and 'actions' in value:
            # Daily allowance ticks on the open desktop, so Pause timer is the only
            # action there. At the station nothing ticks after the sign-out.
            state = {'initial-read': 'allowance-running', 'station-read': 'saved'}.get(stage, 'fixed')
            require(value['child'] == 'fixture-child' and value['timer_state'] == state
                    and value['actions']['use_saved'] is (state == 'saved')
                    and value['actions']['pause'] is (state != 'saved'), 'saved-time:approved-time-state')
        if stage == 'initial-read':
            require(value['remaining_seconds'] <= DAILY_SECONDS, 'saved-time:initial-balance')
            self.total = value['remaining_seconds'], self.ui.read_bounds
        elif stage == 'saved-read':
            observed['comparison'] = self.check_total(value['remaining_seconds'],
                'saved-time:deferred-balance', added=SAVED_SECONDS, away=True)
        elif stage in ('entered-countdown', 'saved-return-countdown', 'waiting-return-countdown'):
            observed['comparison'] = self.check_total(self.sample(observed).countdown.seconds,
                                                      'saved-time:entry-countdown', away=True)
        elif stage in ('entered-read', 'defer-read', 'after-read', 'resumed-read', 'waiting-read'):
            observed['comparison'] = self.check_total(value['remaining_seconds'], 'saved-time:running-total')
        elif stage == 'after-countdown':
            # The running grant and the new minutes are saved beside daily allowance.
            observed['comparison'] = self.check_total(self.sample(observed).countdown.seconds,
                'saved-time:overlay-deferral-conservation', added=DEFERRED_SECONDS)
        elif stage == 'more-new-estimate':
            choice = ui['valid_choice']
            require(choice['estimate']['kind'] == 'fixed'
                    and choice['request']['duration_seconds'] == IMMEDIATE_SECONDS,
                    'saved-time:immediate-approval-estimate')
            observed['comparison'] = self.check_total(choice['estimate']['seconds'],
                'saved-time:immediate-approval-estimate', added=IMMEDIATE_SECONDS)
        elif stage == 'more-countdown':
            observed['comparison'] = self.check_total(self.sample(observed).countdown.seconds,
                                                      'saved-time:immediate-approval-countdown')
        elif stage == 'station-read':
            # The grant was saved before the sign-out stopped daily allowance.
            observed['comparison'] = self.check_total(value['remaining_seconds'],
                                                      'saved-time:waiting-grant-saved', away=True)
        elif stage == 'deadline-new-estimate':
            require(ui['valid_choice']['estimate'] == {'kind': 'midnight'}, 'saved-time:deadline-estimate')
            clock = self.vm.local_calendar()
            require(clock['boot_sha256'] == observed['boot_sha256'], 'saved-time:deadline-boot')
            local = datetime.fromtimestamp(clock['epoch_ns'] / 1e9, ZoneInfo(clock['timezone']))
            midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            self.deadline_clock = clock
            self.midnight_epoch_ns = int(midnight.timestamp()) * 1_000_000_000
            observed['calendar'] = clock
        elif stage == 'deadline-explanation':
            before, after = value['before'], value['after']
            offsets = []
            for state in (before, after):
                require(state['child'] == 'fixture-child' and state['timer_state'] == 'deadline',
                        'saved-time:deadline-approved-time')
                stamp = state['observed_monotonic_ns']
                offsets.append(self.check_midnight((stamp, stamp), state['remaining_seconds'],
                                                    'saved-time:deadline-approved-time'))
            observed['comparison'] = {'midnight_offset_intervals_seconds': offsets}
        elif stage in ('deadline-before-countdown', 'deadline-countdown'):
            sample = self.sample(observed)
            countdown = sample.countdown
            end_ns = countdown.observed_monotonic_ns + countdown.seconds * 1_000_000_000
            observed['comparison'] = {'midnight_offset_interval_seconds': self.check_midnight(
                sample.guest_read_bounds, countdown.seconds, 'saved-time:deadline-desktop-countdown')}
            if stage == 'deadline-before-countdown':
                self.deadline_before = end_ns
            else:
                shift = (end_ns - self.deadline_before) / 1e9
                require(abs(shift) <= SECONDS_MARGIN, 'saved-time:deadline-explanation-changed-end')
                observed['comparison']['deadline_shift_seconds'] = round(shift, 3)


def execute(recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-068/saved-time-overlay-daily'
    record_installed_journey(recorder, context, PLAN, timeout=3600,
                             journey_type=SavedTimeOverlayDailyJourney)


E2E_CASES = {'saved-time-overlay-daily': execute}
