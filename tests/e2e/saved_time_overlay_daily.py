"""Case 271: save and use approved time alongside daily time from the child overlay."""

from accessible_ui import MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS, OVERLAY_BOUND_OPERATIONS
from countdown import CountdownSample
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, fresh_desktop, native_blocked_app, native_usable_app,
                            overlay_entry, parent_management, prefixed_stages, retained_parent_entry)
from named_app_set import named_app_set
from native_fixtures import fixture_actions
from policy_edits import AppPolicyJourney
from private_artifacts import require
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
    'initial-request-tab': 'ui:overlay-saved-tab-request',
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
LOGINS = {'': 'parent', 'fresh-': 'child', 'edit-': 'parent', 'child-return-': 'child'}
LOGIN_STAGES = {prefix + stage for prefix, account in LOGINS.items() for stage in fresh_desktop(account)}
OVERLAY_ENTRIES = {stage for prefix in ('initial', 'use', 'defer', 'after', 'combined', 'deadline')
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
        self.unlocked = None
        self.expected_saved = None
        self.saved = None
        self.immediate_approval = None
        self.midnight_ns = None
        self.deadline_before = None

    def sample(self, observed):
        return CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        system = observed.get('system', {})
        if stage == 'fresh-session':
            self.session = system['session_sha256']
        elif stage in ('saved-unlocked', 'child-return-entry-guard', 'relock-entry-guard',
                       'deadline-unlocked'):
            require(self.session is not None and system['session_sha256'] == self.session,
                    'saved-time:overlay-session-replaced')

        ui = observed.get('ui', {})
        value = ui.get('saved_time')
        if value is not None and 'actions' in value:
            require(value['child'] == 'fixture-child' and type(value['daily_seconds']) is int
                    and 0 < value['daily_seconds'] <= DAILY_SECONDS, 'saved-time:daily-time-unusable')
        if stage == 'initial-read':
            require(value['running_seconds'] == 0 and value['saved_seconds'] == 0
                    and not value['actions']['pause'] and not value['actions']['use_saved'],
                    'saved-time:initial-balances')
        elif stage in ('saved-read', 'use-read'):
            # A deferred approval saves exactly its minutes, beside daily time.
            require(value['state'] == 'ready' and value['saved_seconds'] == SAVED_SECONDS
                    and value['running_seconds'] == 0 and value['actions']['use_saved']
                    and not value['actions']['pause'], 'saved-time:deferred-balance')
        elif stage in ('before-countdown', 'daily-countdown'):
            self.countdown = self.sample(observed)
        elif stage == 'use-saved':
            require(value['saved_seconds'] == SAVED_SECONDS, 'saved-time:wrong-redemption-balance')
        elif stage == 'used-countdown':
            # The saved seconds run beyond the remaining daily time.
            before, current = self.countdown, self.sample(observed)
            low, high = elapsed_interval(before.read_bounds, current.read_bounds,
                                         maximum_seconds=MAXIMUM_SECONDS)
            increase = current.countdown.seconds - before.countdown.seconds
            require(SAVED_SECONDS - high - SECONDS_MARGIN <= increase <= SAVED_SECONDS + SECONDS_MARGIN,
                    'saved-time:overlay-redemption-countdown')
            observed['comparison'] = {'increase_seconds': increase,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
        elif stage == 'defer-read':
            seconds = value['running_seconds']
            require(value['state'] == 'ready' and value['saved_seconds'] == 0
                    and type(seconds) is int and 0 < seconds <= SAVED_SECONDS + SECONDS_MARGIN
                    and value['actions']['pause'] and not value['actions']['use_saved'],
                    'saved-time:redeemed-grant-running')
        elif stage == 'defer-approval-success':
            # The grant and daily allowance both count down between redemption
            # and the lock. At the lock, completed usage catches up with the
            # active interval. Bracket the transfer using the redeemed balance,
            # the approval observation and the five-second transfer boundary.
            started, ended = self.ui.read_bounds
            approval = (ended - started) / 1e9
            self.expected_saved = (DEFERRED_SECONDS + SAVED_SECONDS - TRANSFER_LEAD_SECONDS
                                   - approval - SECONDS_MARGIN,
                                   DEFERRED_SECONDS + SAVED_SECONDS + SECONDS_MARGIN)
            observed['comparison'] = {'redeemed_seconds': SAVED_SECONDS,
                                      'approval_interval_seconds': round(approval, 3)}
        elif stage == 'relock-unlock-desktop':
            self.unlocked = self.ui.read_bounds
        elif stage == 'after-read':
            saved = value['saved_seconds']
            low, high = self.expected_saved
            require(value['state'] == 'ready' and value['running_seconds'] == 0
                    and type(saved) is int and low <= saved <= high
                    and value['actions']['use_saved'] and not value['actions']['pause'],
                    'saved-time:overlay-deferral-conservation')
            # Password unlock restores daily time only; saved time stays out of
            # the countdown. The lock completed the usage record, so both the
            # countdown and displayed daily time differ by at most the time since unlock.
            countdown = self.countdown
            _low, since_unlock = elapsed_interval(self.unlocked, self.ui.read_bounds,
                                                  maximum_seconds=MAXIMUM_SECONDS)
            daily = value['daily_seconds']
            require(abs(countdown.countdown.seconds - daily) <= since_unlock + SECONDS_MARGIN,
                    'saved-time:daily-only-countdown')
            self.saved = saved
            observed['comparison'] = {'saved_seconds': saved, 'expected_saved_seconds': [round(low, 3), high],
                                      'daily_seconds': daily,
                                      'countdown_seconds': countdown.countdown.seconds,
                                      'since_unlock_seconds': round(since_unlock, 3)}
        elif stage == 'more-approval-success':
            self.immediate_approval = self.ui.read_bounds
        elif stage == 'more-countdown':
            before, current = self.countdown, self.sample(observed)
            # The bracket must still distinguish the saved credit from two minutes alone.
            low, high = current.elapsed_since(before, max_elapsed_seconds=self.saved - 2 * SECONDS_MARGIN - 1)
            combined = self.saved + IMMEDIATE_SECONDS
            increase = current.countdown.seconds - before.countdown.seconds
            require(combined - high - SECONDS_MARGIN <= increase <= combined + SECONDS_MARGIN,
                    'saved-time:immediate-approval-countdown')
            observed['comparison'] = {'combined_seconds': combined, 'increase_seconds': increase,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
        elif stage == 'combined-read':
            combined = self.saved + IMMEDIATE_SECONDS
            low, high = elapsed_interval(self.immediate_approval, self.ui.read_bounds,
                                         maximum_seconds=MAXIMUM_SECONDS)
            seconds = value['running_seconds']
            require(value['state'] == 'ready' and value['saved_seconds'] == 0
                    and type(seconds) is int and 0 < seconds
                    and combined - high - SECONDS_MARGIN <= seconds <= combined + SECONDS_MARGIN
                    and value['actions']['pause'] and not value['actions']['use_saved'],
                    'saved-time:immediate-approval-combined')
            observed['comparison'] = {'combined_seconds': combined, 'running_seconds': seconds,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
        elif stage == 'deadline-new-estimate':
            estimate = ui['valid_choice']
            self.midnight_ns = (estimate['observed_monotonic_ns']
                                + estimate['seconds_until_midnight'] * 1_000_000_000)
        elif stage == 'deadline-explanation':
            before, after = value['before'], value['after']
            require(all(state['child'] == 'fixture-child' and 0 < state['daily_seconds'] <= DAILY_SECONDS
                        for state in (before, after)), 'saved-time:deadline-daily-balance')
        elif stage in ('deadline-before-countdown', 'deadline-countdown'):
            countdown = self.sample(observed).countdown
            end_ns = countdown.observed_monotonic_ns + countdown.seconds * 1_000_000_000
            offset = (end_ns - self.midnight_ns) / 1e9
            require(abs(offset) <= SECONDS_MARGIN, 'saved-time:deadline-desktop-countdown')
            observed['comparison'] = {'midnight_offset_seconds': round(offset, 3)}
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
