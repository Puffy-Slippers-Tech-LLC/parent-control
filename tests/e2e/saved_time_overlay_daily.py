"""Case 271: save and use approved time alongside daily time from the child overlay."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from accessible_ui import MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS, OVERLAY_BOUND_OPERATIONS
from countdown import CountdownSample
from guest_observations import calendar_epoch_bounds
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, fresh_desktop, native_blocked_app, native_usable_app,
                            overlay_entry, parent_management, prefixed_stages, retained_parent_entry)
from named_app_set import named_app_set
from native_fixtures import fixture_actions
from policy_edits import AppPolicyJourney
from private_artifacts import require
from request_composition import _estimate_read_bounds
from request_flow import overlay_authentication, prepared_request
from saved_time_retained_unlock import SECONDS_MARGIN, TRANSFER_LEAD_SECONDS, elapsed_interval, elapsed_result


DAILY_SECONDS = 1800
SAVED_SECONDS = 900
DEFERRED_SECONDS = 60
IMMEDIATE_SECONDS = 120
REQUESTS = {'save': ('child', 'parent', SAVED_SECONDS, True),
            'defer': ('child', 'parent', DEFERRED_SECONDS, True),
            'more': ('child', 'parent', IMMEDIATE_SECONDS, False),
            'deadline': ('child', 'parent', 0, False)}
# Both apps start Soft. Parent hardens H while the time is saved.
APPS = ((MATCH_APPS['H'], 'match-hard-precise', 'conditional'),
        (MATCH_APPS['S'], 'match-soft-wildcard', 'conditional'))
MAXIMUM_SECONDS = 3600


def overlay_request(prefix, *, open_operation='ui:overlay-shell-open',
                    result='ui:overlay-approval-success'):
    """One bound overlay request through its Shell approval."""
    _child, _approver, seconds, soft = REQUESTS[prefix]
    stages = {
        **prepared_request(prefix='new', entry='open', initial='observed', surface='overlay',
                           child='fixture-child', approver='fixture-parent',
                           duration_seconds=seconds, allow_soft=soft),
        **overlay_authentication(result='approval', prefix='approval'),
    }
    stages['approval-open'] = open_operation
    stages['approval-success'] = result
    return prefixed_stages(prefix, stages)


def approved_time(prefix):
    return {**overlay_entry(prefix, 'command', form_operation='request-overlay-riley-ready'),
            prefix + '-tab': 'ui:overlay-saved-tab-approved',
            prefix + '-read': 'ui:overlay-saved-read'}


SETUP = {
    **fresh_desktop('parent'), **parent_management(),
    'allowance-configured': 'ui:time-explanation-setup-thirty-read',
    **named_app_set(source='desktop', entry='same-user', window='retained',
                    child='child', apps=APPS, prefix='rules'),
    **prefixed_stages('fresh', fresh_desktop('child')),
    'fresh-session': 'system:child-entry-same',
}
SAVE = {
    **approved_time('initial'),
    'initial-pause': 'ui:overlay-allowance-pause',
    'initial-confirm': 'ui:overlay-allowance-logout-confirm',
    **prefixed_stages('allowance-return', fresh_desktop('child')),
    'allowance-return-session': 'system:child-entry-same',
    **overlay_entry('save-reopen', 'command', form_operation='request-overlay-riley-ready'),
    **overlay_request('save', open_operation='ui:overlay-saved-shell-open',
                      result='ui:overlay-saved-approval-success'),
    'saved-read': 'ui:overlay-saved-read',
    'saved-unlocked': 'system:child-entry-same',
    'saved-cancel': 'ui:overlay-request-cancel', 'saved-closed': 'ui:overlay-desktop',
}
REDEEM = {
    **prefixed_stages('edit', retained_parent_entry(source='child-desktop')),
    'edit-apps': 'ui:parent-apps-page',
    'edit-save': 'ui:access-hard-permanent', 'edit-access': 'ui:access-hard-row',
    'edit-match': 'ui:match-hard-row', 'edit-soft-access': 'ui:access-soft-row',
    **prefixed_stages('child-return', desktop_entry('child', source='desktop', entry='retained',
                                                 source_account='parent')),
    'before-countdown': 'ui:child-countdown-present',
    **approved_time('use'),
    'use-saved': 'ui:overlay-saved-use',
    'used-countdown': 'ui:child-countdown-present',
    **prefixed_stages('soft', native_usable_app('command', child='child', role='S')),
    'soft-close': 'ui:overlay-native-soft-close', 'soft-closed': 'ui:overlay-native-soft-closed',
    **prefixed_stages('hard', native_blocked_app('H', child='child')),
}
DEFER = {
    **approved_time('defer'),
    'defer-request-tab': 'ui:overlay-saved-tab-request',
    **overlay_request('defer', open_operation='ui:overlay-saved-lock-shell-open',
                      result='ui:overlay-saved-approval-paused'),
    **prefixed_stages('relock', desktop_entry('child', source='locked', entry='lock')),
    'relock-closed': 'ui:overlay-desktop',
    'daily-countdown': 'ui:child-countdown-present',
    **approved_time('after'),
}
IMMEDIATE = {
    'after-request-tab': 'ui:overlay-saved-tab-request',
    **overlay_request('more'),
    'more-returned': 'ui:overlay-desktop',
    'more-countdown': 'ui:child-countdown-present',
    **approved_time('combined'),
    'combined-request-tab': 'ui:overlay-saved-tab-request',
    **overlay_request('deadline'),
    'deadline-returned': 'ui:overlay-desktop',
    'deadline-before-countdown': 'ui:child-countdown-present',
    **overlay_entry('deadline', 'command', form_operation='request-overlay-riley-ready'),
    'deadline-tab': 'ui:overlay-saved-tab-approved',
    'deadline-explanation': 'ui:overlay-saved-deadline-explanation',
    'deadline-cancel': 'ui:overlay-request-cancel', 'deadline-closed': 'ui:overlay-desktop',
    'deadline-unlocked': 'system:child-entry-same',
    'deadline-countdown': 'ui:child-countdown-present',
}
GROUPS = ({**SETUP, **SAVE}, REDEEM, DEFER, IMMEDIATE)
SCREENS = {stage: tag for screens in GROUPS for stage, tag in screens.items()}
LOGINS = {'': 'parent', 'fresh-': 'child', 'allowance-return-': 'child',
          'edit-': 'parent', 'child-return-': 'child'}
LOGIN_STAGES = {prefix + stage for prefix, account in LOGINS.items() for stage in fresh_desktop(account)}
OVERLAY_ENTRIES = {stage for prefix in ('initial', 'save-reopen', 'use', 'defer', 'after', 'combined', 'deadline')
                   for stage in overlay_entry(prefix, 'command')}
RECIPIENTS = {'parent': ('recipient-qualified', 'recipient-rechecked'),
              'child': ('child-recipient-qualified', 'child-recipient-rechecked')}
PLAN = JourneyPlan(
    prefix='saved-time-overlay-daily', worker_mode='saved_time_overlay_daily', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: f'step-{index}' for index, screens in enumerate(GROUPS, 1) for stage in screens},
            'installed-greeter': 'start'},
    advance_after={'saved-closed': 'step-2', 'hard-command': 'step-3', 'after-read': 'step-4'},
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
    overlay_request=REQUESTS['save'],
    overlay_requests={stage: REQUESTS[stage.split('-', 1)[0]] for stage, tag in SCREENS.items()
                      if stage.split('-', 1)[0] in ('defer', 'more', 'deadline')
                      and tag.removeprefix('ui:') in OVERLAY_BOUND_OPERATIONS},
    assertions_after={'saved-unlocked': 'overlay-approval-applies',
                      'hard-command': 'approved-time-action-result',
                      'relock-unlock-desktop': 'lock-follows-pause',
                      'after-read': 'saved-balance-conserved',
                      'deadline-countdown': 'later-time-result'},
)


class SavedTimeOverlayDailyJourney(AppPolicyJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan,
                         actions=fixture_actions(include_refusal=False) if actions is None else actions)
        self.session = None
        self.countdown = None
        self.approved = None
        self.resume = None
        self.deferral_ready = None
        self.usage_started_ns = None
        self.more_estimate = None
        self.deadline_clock = None
        self.midnight_epoch_ns = None
        self.deadline_before = None

    def sample(self, observed):
        return CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])

    def compare_dock(self, value, error, *, running=False):
        """Read the same public total in the dock and Approved time."""
        countdown = self.countdown
        low, high = elapsed_interval(countdown.read_bounds, self.ui.read_bounds,
                                     maximum_seconds=MAXIMUM_SECONDS)
        decrease = countdown.countdown.seconds - value['remaining_seconds']
        require((low if running else 0) - SECONDS_MARGIN <= decrease <= high + SECONDS_MARGIN, error)
        return {'dock_seconds': countdown.countdown.seconds, 'approved_seconds': value['remaining_seconds'],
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
            self.usage_started_ns = self.ui.read_bounds[0]
        elif stage == 'allowance-return-session':
            require(self.session is not None and system['session_sha256'] != self.session,
                    'saved-time:allowance-logout-retained-the-old-session')
            self.session = system['session_sha256']
        elif stage in ('saved-unlocked', 'child-return-entry-guard', 'relock-entry-guard',
                       'deadline-unlocked'):
            require(self.session is not None and system['session_sha256'] == self.session,
                    'saved-time:overlay-session-replaced')

        ui = observed.get('ui', {})
        value = ui.get('saved_time')
        if value is not None and 'actions' in value:
            require(value['child'] == 'fixture-child' and value['remaining_seconds'] > 0,
                    'saved-time:approved-time-unusable')
        if stage == 'initial-read':
            require(value['state'] == 'empty' and value['timer_state'] == 'allowance-running'
                    and value['remaining_seconds'] <= DAILY_SECONDS
                    and value['actions']['pause'] and not value['actions']['use_saved'],
                    'saved-time:initial-balances')
            self.approved = value['remaining_seconds'], self.ui.read_bounds
        elif stage in ('saved-read', 'use-read'):
            before, bounds = self.approved
            _low, high = elapsed_interval(bounds, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)
            added = SAVED_SECONDS if stage == 'saved-read' else 0
            total = value['remaining_seconds']
            require(value['state'] == 'ready' and value['timer_state'] == 'saved'
                    and SAVED_SECONDS < total <= DAILY_SECONDS + SAVED_SECONDS
                    and before + added - high - SECONDS_MARGIN <= total <= before + added + SECONDS_MARGIN
                    and value['actions']['use_saved'] and not value['actions']['pause'],
                    'saved-time:deferred-balance')
            if stage == 'use-read':
                observed['comparison'] = self.compare_dock(value, 'saved-time:paused-dock-total')
            self.approved = total, self.ui.read_bounds
        elif stage in ('child-return-child-recipient-rechecked', 'relock-lock-recipient-rechecked'):
            self.resume = self.ui.read_bounds
        elif stage in ('before-countdown', 'daily-countdown'):
            self.countdown = self.sample(observed)
        elif stage == 'use-saved':
            before, bounds = self.approved
            _low, high = elapsed_interval(bounds, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)
            require(value['used'] and 0 <= before - value['remaining_seconds'] <= high + SECONDS_MARGIN,
                    'saved-time:wrong-redemption-balance')
        elif stage == 'used-countdown':
            # Starting the timer makes saved time usable. The display already included it.
            before, _ = self.approved
            current = self.sample(observed)
            # A new timer accounts for daily use in the current open session.
            low, high = elapsed_interval(self.resume, current.read_bounds, maximum_seconds=MAXIMUM_SECONDS)
            decrease = before - current.countdown.seconds
            require(-SECONDS_MARGIN <= decrease <= high + SECONDS_MARGIN,
                    'saved-time:overlay-redemption-countdown')
            observed['comparison'] = {'decrease_seconds': decrease,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
            self.countdown = current
        elif stage == 'defer-read':
            require(value['state'] == 'ready' and value['timer_state'] == 'fixed'
                    and value['actions']['pause'] and not value['actions']['use_saved'],
                    'saved-time:redeemed-grant-running')
            observed['comparison'] = self.compare_dock(value, 'saved-time:redeemed-dock-total', running=True)
            self.approved = value['remaining_seconds'], self.ui.read_bounds
        elif stage == 'defer-approval-submit-ready':
            self.deferral_ready = self.ui.read_bounds
        elif stage == 'after-read':
            before, bounds = self.approved
            # The running total decreases at least until approval is ready. The
            # final read also brackets cutover and any daily use after unlock.
            low, _ = elapsed_interval(bounds, self.deferral_ready, maximum_seconds=MAXIMUM_SECONDS)
            _, high = elapsed_interval(bounds, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)
            high += TRANSFER_LEAD_SECONDS
            total = value['remaining_seconds']
            require(value['state'] == 'ready' and value['timer_state'] == 'saved'
                    and before + DEFERRED_SECONDS - high - SECONDS_MARGIN <= total
                    <= before + DEFERRED_SECONDS - low + SECONDS_MARGIN
                    and value['actions']['use_saved'] and not value['actions']['pause'],
                    'saved-time:overlay-deferral-conservation')
            observed['comparison'] = self.compare_dock(value, 'saved-time:after-lock-dock-total')
            self.approved = total, self.ui.read_bounds
        elif stage == 'more-new-estimate':
            # Approved time can still reflect recorded use from before a
            # completed interval. The fresh request can also cap daily time
            # using the child's native countdown.
            before, _ = self.approved
            choice = ui['valid_choice']
            estimate = choice['estimate']
            remaining = estimate['seconds'] - IMMEDIATE_SECONDS
            possible_usage = (self.ui.read_bounds[1] - self.usage_started_ns) / 1e9
            require(estimate['kind'] == 'fixed' and choice['request']['duration_seconds'] == IMMEDIATE_SECONDS
                    and 0 < possible_usage <= MAXIMUM_SECONDS and remaining > DAILY_SECONDS
                    and before - possible_usage - SECONDS_MARGIN <= remaining <= before + SECONDS_MARGIN,
                    'saved-time:immediate-approval-estimate')
            self.more_estimate = estimate['seconds'], _estimate_read_bounds(choice)
        elif stage == 'more-countdown':
            estimate, bounds = self.more_estimate
            current = self.sample(observed)
            low, high = elapsed_interval(bounds, current.guest_read_bounds, maximum_seconds=MAXIMUM_SECONDS)
            decrease = estimate - current.countdown.seconds
            require(low - SECONDS_MARGIN <= decrease <= high + SECONDS_MARGIN,
                    'saved-time:immediate-approval-countdown')
            observed['comparison'] = {'estimate_seconds': estimate, 'decrease_seconds': decrease,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
            self.countdown = current
        elif stage == 'combined-read':
            require(value['state'] == 'ready' and value['timer_state'] == 'fixed'
                    and value['actions']['pause'] and not value['actions']['use_saved'],
                    'saved-time:immediate-approval-combined')
            observed['comparison'] = self.compare_dock(value, 'saved-time:combined-dock-total', running=True)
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
