"""Case 194: both local approval screens and revocation in one offline lifetime."""
from copy import deepcopy

from access_choices import AccessChoiceJourney
from accessible_ui import KIOSK_BOUND_OPERATIONS, MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS
from calendar_fixture import preset_ordinary_daytime
from countdown import CountdownSample, await_countdown_progress
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, desktop_return, fresh_desktop, native_usable_app,
                            parent_management, prefixed_stages, retained_parent_entry)
from journey_checks import require_zero_grant
from named_app_set import APPS, named_app_set
from native_fixtures import fixture_actions
from private_artifacts import require
from request_composition import KioskRequestJourney, _estimate_read_bounds
from request_flow import approval_and_return
from vm_internet import InternetIsolation, internet_result, restore
from watch_activity import operation


OVERLAY_SECONDS = 900
STATION_SECONDS = 1200
SECOND_NS = 1_000_000_000
CHOICES = dict(child='fixture-child', approver='fixture-parent', allow_soft=True)
OVERLAY_REQUEST = ('child', 'parent', OVERLAY_SECONDS, True)
STATION_REQUEST = ('child', 'parent', STATION_SECONDS, True)
PREPARATION = {
    **fresh_desktop('parent'), **parent_management(),
    'offline-enter': 'ui:parent-window',
    'allowance': 'ui:time-explanation-setup-thirty-read',
    **named_app_set(source='desktop', entry='same-user', window='retained',
                    child='child', apps=APPS, prefix='rules'),
}


def app_results(prefix, *, retained):
    screens = {}
    if retained:
        screens.update(prefixed_stages(prefix + '-allowed', native_usable_app(
            'command', child='child', role='A', desktop_observation=False)))
        screens[prefix + '-allowed-capture'] = 'ui:overlay-native-activity'
    # H and S share the secondary fixture slot. Check H before opening S.
    screens[prefix + '-hard-denied'] = 'ui:overlay-native-hard-command-blocked'
    screens.update(prefixed_stages(prefix + '-soft', native_usable_app(
        'command', child='child', role='S', desktop_observation=False)))
    if retained:
        screens[prefix + '-soft-capture'] = 'ui:overlay-native-policy-soft-activity'
    else:
        screens.update({prefix + '-soft-close': 'ui:overlay-native-soft-close',
                        prefix + '-soft-closed': 'ui:overlay-native-soft-closed'})
    return screens


OVERLAY = {
    **prefixed_stages('child', desktop_entry('child', source='gdm', entry='fresh')),
    'before-countdown': 'ui:child-countdown-present',
    'overlay-launch': 'ui:child-command-launch',
    **prefixed_stages('overlay', approval_and_return(prefix='open', entry='open',
        duration_seconds=OVERLAY_SECONDS, **CHOICES)),
    **app_results('first', retained=False),
}
STATION = {
    **desktop_return('logout', account='child', action='logout'),
    **prefixed_stages('station-parent', desktop_entry('parent', source='gdm', entry='retained')),
    **prefixed_stages('station-balance', retained_parent_entry(source='same-user', desktop_observation=False)),
    'station-before-approval': 'ui:revoke-balances',
    **desktop_return('station-parent-leave', account='parent'),
    **prefixed_stages('station', approval_and_return(prefix='open', entry='new',
        surface='kiosk', child_entry='fresh', duration_seconds=STATION_SECONDS, **CHOICES)),
    **app_results('second', retained=True),
}
REVOCATION = {
    **prefixed_stages('parent-return', desktop_entry('parent', source='desktop',
        entry='retained', source_account='child')),
    **prefixed_stages('supplied', retained_parent_entry(source='same-user', desktop_observation=False)),
    'before-revoke': 'ui:revoke-saved-balances',
    'revoke-open': 'ui:revoke-open', 'revoke-confirm': 'ui:revoke-confirm',
    'after-revoke': 'ui:revoke-cleared-balances',
    **prefixed_stages('child-return', desktop_entry('child', source='desktop',
        entry='retained', source_account='parent')),
    'soft-closed': 'ui:overlay-native-policy-soft-closed',
    'allowed-retained': 'ui:overlay-native-activity',
    'allowed-submit': 'ui:overlay-native-resubmit',
    'allowed-submitted': 'ui:overlay-native-submitted',
    'soft-denied': 'ui:overlay-native-soft-command-blocked',
    'hard-denied': 'ui:overlay-native-hard-command-blocked',
    'offline-restore': 'ui:fresh-child-desktop',
}
SCREENS = {**PREPARATION, **OVERLAY, **STATION, **REVOCATION}
LOGINS = {'': ('parent', 'parent-login'), 'child-': ('child', 'child'),
          'station-parent-': ('parent', 'station-parent'),
          'station-fresh-': ('child', 'station-fresh'),
          'parent-return-': ('parent', 'parent-return'),
          'child-return-': ('child', 'child-return')}
LOGIN_STAGES = {prefix + stage for prefix, (role, _identity) in LOGINS.items()
                for stage in fresh_desktop(role)}
PLAN = JourneyPlan(
    prefix='offline-approvals', worker_mode='offline_approvals', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: phase for group, phase in ((PREPARATION, 'step-1'), (OVERLAY, 'step-2'),
                (STATION, 'step-3'), (REVOCATION, 'step-4')) for stage in group},
            'installed-greeter': 'start'},
    advance_after={'installed-greeter': 'step-1', 'rules-gdm-switched': 'step-2',
                   'first-soft-closed': 'step-3', 'second-soft-capture': 'step-4'},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES),
    challenges={identity: (role, prefix + ('recipient-qualified' if role == 'parent'
                                         else 'child-recipient-qualified'),
                          prefix + ('recipient-rechecked' if role == 'parent'
                                    else 'child-recipient-rechecked'))
                for prefix, (role, identity) in LOGINS.items()},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.startswith('ui:') and tag[3:] in NAMED_CHILD_OPERATIONS},
    stage_actions={'setup-detached': 'daytime-window', 'desktop': 'native-verify',
                   'offline-enter': 'offline',
                   'station-countdown': 'ticks',
                   'offline-restore': 'online'},
    balance_checks={'allowance': 1800},
    match_checks={'rules-saved-' + role.lower() + '-match': (MATCH_APPS[role], rule)
                  for role, rule in (('A', MATCH_RULES[0]), ('H', MATCH_RULES[3]), ('S', MATCH_RULES[4]))},
    access_checks={'rules-saved-' + role.lower() + '-access': (MATCH_APPS[role], access)
                   for role, access in (('A', 'allowed'), ('H', 'permanent'), ('S', 'conditional'))},
    # The two surface defaults match. Only the station operations use the second amount.
    overlay_request=OVERLAY_REQUEST, kiosk_request=OVERLAY_REQUEST,
    kiosk_requests={stage: STATION_REQUEST for stage, tag in STATION.items()
                    if tag.startswith('ui:') and tag[3:] in KIOSK_BOUND_OPERATIONS},
    activity_checks={'soft-closed': ('second-soft-capture', 'closed'),
                     'allowed-retained': ('second-allowed-capture', 'same')},
    assertions_after={'first-soft-closed': 'overlay-result',
                      'second-soft-capture': 'kiosk-result', 'hard-denied': 'visible-result'},
)


def offline(journey, guard):
    with operation('Removing Internet access before local policy and approvals'):
        guard()
        require(not hasattr(journey, 'online_before'), 'offline-approvals:isolation-replay')
        journey.online_before = internet_result(journey.transport)
        require(any(probe['reachable'] for probe in journey.online_before['probes']),
                'offline-approvals:online-entry')
        InternetIsolation(journey.context.lease).enter(journey.transport)
        guard()
        result = internet_result(journey.transport)
        require(result['ipv6_default_route'] == journey.online_before['ipv6_default_route']
                and not any(probe['reachable'] for probe in result['probes']),
                'offline-approvals:offline-entry')
        return {'before': journey.online_before, 'offline': result}


def online(journey, guard):
    with operation('Restoring Internet after the final child app results'):
        guard()
        result = internet_result(journey.transport)
        require(not any(probe['reachable'] for probe in result['probes']),
                'offline-approvals:offline-through-final-result')
        restore(journey.context.lease)
        guard()
        after = internet_result(journey.transport)
        require(after['ipv6_default_route'] == journey.online_before['ipv6_default_route']
                and all(not before['reachable'] or current['reachable'] for before, current in
                    zip(journey.online_before['probes'], after['probes'], strict=True)),
                'offline-approvals:online-recovery')
        return {'offline_final': result, 'online_after': after}


def ticks(journey, guard):
    before = journey.latest_countdown
    current, result = await_countdown_progress(journey, guard, before,
        precision_seconds=60, tolerance_seconds=2, max_elapsed_seconds=180)
    journey.latest_countdown = current
    return result


class OfflineApprovalsJourney(KioskRequestJourney, AccessChoiceJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan, actions=actions)
        self.estimates = {}
        self.approvals = {}
        self.before_countdown = None
        self.latest_countdown = None
        self.saved_policy = None
        self.station_balance = None
        self.revoke_read_started_ns = None

    def check_estimate(self, observed):
        choice = observed.get('ui', {}).get('valid_choice')
        if choice is None:
            return
        require(choice['request']['child'] == CHOICES['child']
                and choice['estimate']['kind'] == 'fixed', 'offline-approvals:estimate-child')
        if choice['request']['surface'] == 'child-overlay':
            return super().check_estimate(observed)
        # Signed-out daily time is the floor while the live timer elapses.
        daily, total, read_start, read_end = self.station_balance
        start, end = _estimate_read_bounds(choice)
        least_elapsed = (start - read_end) / 1e9
        most_elapsed = (end - read_start) / 1e9
        base = choice['estimate']['seconds'] - STATION_SECONDS
        require(0 <= least_elapsed <= most_elapsed <= 600
                and max(daily, total - most_elapsed) - 2 <= base
                <= max(daily, total - least_elapsed) + 2, 'offline-approvals:estimate-increment')

    def check_overlay_grant(self, balances):
        earlier = self.before_countdown.countdown
        estimate = self.estimates['overlay']
        estimate_start, estimate_end = _estimate_read_bounds(estimate)
        _, approval_start, approval_end = self.approvals['overlay']
        start, end = balances['read_started_ns'], balances['observed_monotonic_ns']
        daily, grant, total = (balances[key]['seconds'] for key in ('daily', 'one_time', 'total'))
        require(earlier.observed_monotonic_ns <= estimate_start <= estimate_end
                <= approval_start <= approval_end <= start <= end, 'offline-approvals:overlay-order')

        # Before approval, daily use can consume at most the elapsed time.
        # After approval, the running total deadline continues through sign-out.
        added_to_daily = earlier.seconds + OVERLAY_SECONDS
        estimated = estimate['estimate']['seconds']
        earliest_end = max(earlier.observed_monotonic_ns + added_to_daily * SECOND_NS,
                           estimate_start + estimated * SECOND_NS)
        latest_end = approval_end + min(added_to_daily, estimated) * SECOND_NS
        margin = 2 * SECOND_NS
        require(latest_end - earliest_end + end - start + 2 * margin < OVERLAY_SECONDS * SECOND_NS,
                'offline-approvals:overlay-addition-unobservable')
        require(daily > 0 and grant > 0 and end + total * SECOND_NS >= earliest_end - margin
                and start + total * SECOND_NS <= latest_end + margin,
                'offline-approvals:first-grant-retained')
        self.station_balance = daily, total, start, end

    def check_station_grant(self, balances):
        daily, total, read_start, read_end = self.station_balance
        _, approval_start, approval_end = self.approvals['station']
        # Compare expiry brackets so time spent returning to the desktop and
        # exercising apps cannot count against the granted addition.
        earliest_base_end = max(approval_start + daily * 1e9, read_start + total * 1e9)
        latest_base_end = max(approval_end + daily * 1e9, read_end + total * 1e9)
        observed_timer = balances['total']['seconds'] * 1e9
        earliest_end = self.revoke_read_started_ns + observed_timer
        latest_end = balances['observed_monotonic_ns'] + observed_timer
        added = STATION_SECONDS * SECOND_NS
        margin = 2_000_000_000  # Whole-second balances and grant issuance.
        require(0 < read_end <= approval_start <= approval_end <= self.revoke_read_started_ns
                <= balances['observed_monotonic_ns'], 'offline-approvals:station-order')
        require(latest_base_end - earliest_base_end + latest_end - earliest_end + 2 * margin < added,
                'offline-approvals:station-addition-unobservable')
        require(earliest_end <= latest_base_end + added + margin
                and latest_end >= earliest_base_end + added - margin,
                'offline-approvals:station-added-time')

    def check_game_countdown(self, surface, current):
        estimate_start, estimate_end = _estimate_read_bounds(self.estimates[surface])
        prompt_seconds, approval_start, approval_end = self.approvals[surface]
        sample = current.countdown
        now = sample.observed_monotonic_ns
        require(estimate_end <= approval_start <= approval_end <= current.guest_read_bounds[0]
                and 0 < now - estimate_start <= 300 * SECOND_NS,
                'offline-approvals:countdown-order')
        if surface == 'overlay':
            require(0 < now - self.before_countdown.countdown.observed_monotonic_ns <= 600 * SECOND_NS,
                    'offline-approvals:overlay-elapsed')
            # No prior game time. The prompt amount starts during approval.
            earliest, latest, margin = approval_start, approval_end, 2
        else:
            # The prompt rounds existing game time to the nearest minute.
            # It was calculated after the form estimate and before the open checkpoint returned.
            earliest, latest, margin = estimate_end, approval_start, 32
            earlier = self.latest_countdown.countdown
            elapsed = (now - earlier.observed_monotonic_ns) / SECOND_NS
            require(0 < elapsed and abs(sample.seconds - (earlier.seconds + STATION_SECONDS - elapsed)) <= 2,
                    'offline-approvals:game-time-continued')
        lower = prompt_seconds - (now - earliest) / SECOND_NS - margin
        upper = prompt_seconds - (now - latest) / SECOND_NS + margin
        require(sample.seconds > 0 and lower <= sample.seconds <= upper,
                'offline-approvals:game-countdown-mismatch')
        return {'prompt_soft_app_seconds': prompt_seconds,
                'game_time_bounds_seconds': [round(lower, 3), round(upper, 3)]}

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        value = observed.get('ui', {})
        if stage == 'installed-greeter':
            clock = self.vm.local_calendar()
            noon = self.steps[1]['fixture']['target_epoch_ns']
            require(0 <= clock['epoch_ns'] - noon < 11 * 3600 * 1e9,
                    'offline-approvals:midnight-margin')
        elif stage == 'allowance':
            require_zero_grant(value['time_explanation'])
            require(value['time_explanation']['daily']['seconds'] >= 900,
                    'offline-approvals:daily-margin')
        elif stage == 'station-before-approval':
            self.check_overlay_grant(value['revoke_cancel']['balances'])
            observed.setdefault('comparison', {})['overlay_added_seconds'] = OVERLAY_SECONDS
        elif stage in ('overlay-approval-open', 'station-approval-open'):
            surface = stage.split('-')[0]
            seconds = value['approval']['soft_app_seconds']
            require(seconds == OVERLAY_SECONDS if surface == 'overlay'
                    else seconds > STATION_SECONDS and (seconds - STATION_SECONDS) % 60 == 0,
                    'offline-approvals:prompt-game-time')
            self.approvals[surface] = seconds, self.vm.local_calendar()['guest_monotonic_end_ns']
        elif stage in ('overlay-approval-success', 'station-approval-success'):
            surface = stage.split('-')[0]
            self.approvals[surface] += (self.vm.local_calendar()['guest_monotonic_end_ns'],)
        elif stage == 'supplied-parent-retained':
            self.revoke_read_started_ns = self.vm.local_calendar()['guest_monotonic_end_ns']
        if stage in ('overlay-open-estimate', 'station-open-estimate'):
            self.estimates[stage.split('-')[0]] = deepcopy(value['valid_choice'])
        if stage == 'before-countdown':
            self.before_countdown = CountdownSample.from_ui(value, boot_sha256=self.ui.boot_proof)
        if stage in ('overlay-countdown', 'station-countdown'):
            current = CountdownSample.from_ui(value, boot_sha256=self.ui.boot_proof)
            observed.setdefault('comparison', {}).update(self.check_game_countdown(stage.split('-')[0], current))
            self.latest_countdown = current
        if stage in ('before-revoke', 'after-revoke'):
            policy = value['revoke_cancel']
            balances = policy['balances']
            require(policy['settings'] == {'child': CHOICES['child'], 'limit_enabled': True,
                    'allowance': ['30 minutes']} and balances['daily']['seconds'] > 0,
                    'offline-approvals:daily-preserved')
            if stage == 'before-revoke':
                require(balances['one_time']['seconds'] > 0, 'offline-approvals:grant-before-revoke')
                self.check_station_grant(balances)
                observed.setdefault('comparison', {})['station_added_seconds'] = STATION_SECONDS
                self.saved_policy = deepcopy(policy)
            else:
                require_zero_grant(balances)
                require(all(policy[key] == self.saved_policy[key] for key in ('settings', 'apps', 'rules')),
                        'offline-approvals:policy-preserved')


def execute(recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-043/both-surfaces'
    record_installed_journey(recorder, context, PLAN, timeout=3600,
        journey_type=OfflineApprovalsJourney,
        actions={**fixture_actions(include_refusal=False), 'daytime-window': preset_ordinary_daytime,
                 'offline': offline, 'online': online, 'ticks': ticks})


E2E_CASES = {'both-surfaces': execute}
