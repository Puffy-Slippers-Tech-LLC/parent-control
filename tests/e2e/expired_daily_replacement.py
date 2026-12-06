"""Replace an away-expired grant with daily time left, then return to the child."""
from functools import partial
import time

from accessible_ui import MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS, countdown_seconds
from countdown import CountdownObservation
from daily_soft_profile import SECONDS_MARGIN
from grant_only_profile import GrantOnlyProfileJourney
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (custom_allowance, desktop_entry, desktop_return, fresh_desktop,
                            grant_only_time_profile, native_activity_resume,
                            native_usable_app, prefixed_stages)
from kiosk_approved_flow import obtain_time
from named_app_set import APPS, named_app_set
from native_fixtures import fixture_actions
from policy_edits import AppPolicyJourney
from private_artifacts import require
from real_interval import interval_toward


GRANT_SECONDS = 600
RECOVERY_SECONDS = 1200
DAILY_MINUTES = 30
LOGINS = {
    'setup-return': ('parent', 'retained'),
    'original-entry': ('child', 'fresh'),
    'expired-parent': ('parent', 'retained'),
}


def enter(prefix):
    role, entry = LOGINS[prefix]
    return prefixed_stages(prefix, desktop_entry(role, source='gdm', entry=entry))


PREPARATION = {
    **named_app_set(source='gdm', entry='fresh', window='new', child='child',
                    apps=APPS, prefix='rules'),
    **enter('setup-return'),
    **grant_only_time_profile(source='desktop', entry='same-user', window='retained',
        initial_enabled=False, revoke_first=False, duration_seconds=GRANT_SECONDS,
        request_initial='default', balance_readback=False),
    **enter('original-entry'),
    'original-countdown': 'ui:child-countdown-present',
    **prefixed_stages('original-soft', native_usable_app('command', child='child', role='S')),
    'original-capture': 'ui:overlay-native-policy-soft-activity',
}


def replacement_plan(*, retained, allow_soft):
    logins = {**LOGINS, 'replacement-child': ('child', 'retained' if retained else 'fresh')}
    departure = desktop_return('original-leave', account='child',
                               action='switch-user' if retained else 'logout')
    if retained:
        departure['original-session'] = 'system:child-retained-locked'
        if allow_soft:
            retained_work = {
                **native_activity_resume('original-soft-return', child='child', binding='policy-soft'),
                'original-soft-return-close': 'ui:overlay-native-soft-close',
                'original-soft-return-closed': 'ui:overlay-native-soft-closed',
            }
            activity_checks = {'original-soft-return-opened': ('original-capture', 'same')}
        else:
            retained_work = {'original-soft-closed': 'ui:overlay-native-policy-soft-closed'}
            activity_checks = {'original-soft-closed': ('original-capture', 'closed')}
    else:
        retained_work = {}
        activity_checks = {}
    expiry = {
        **departure,
        'expiry-wait-first': 'ui:gdm-returned',
        'expiry-wait-last': 'ui:gdm-returned',
        **enter('expired-parent'),
        'expired-daily-page': 'ui:parent-screen-page',
        **custom_allowance('expired-daily', DAILY_MINUTES),
        'expired-balances': 'ui:revoke-saved-balances',
        **desktop_return('expired-parent-leave', account='parent'),
    }
    replacement = {
        **obtain_time(initial='observed', child='fixture-child', approver='fixture-parent',
                      duration_seconds=RECOVERY_SECONDS, allow_soft=allow_soft, exit='automatic'),
        **prefixed_stages('replacement-child', desktop_entry(
            'child', source='gdm', entry=logins['replacement-child'][1])),
        'replacement-countdown': 'ui:child-countdown-present',
        **retained_work,
        'hard-denied': 'ui:overlay-native-hard-command-blocked',
        **(prefixed_stages('soft', native_usable_app('command', child='child', role='S'))
           if allow_soft else {'soft-denied': 'ui:overlay-native-soft-command-blocked'}),
        **prefixed_stages('allowed', native_usable_app('command', child='child', role='A')),
    }
    screens = {**PREPARATION, **expiry, **replacement}
    login_stages = {prefix + '-' + stage for prefix, (role, _entry) in logins.items()
                    for stage in fresh_desktop(role)}
    return JourneyPlan(
        prefix='expired-daily-replacement',
        worker_mode='expired_daily_replacement_retained' if retained else 'expired_daily_replacement',
        screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup',
                **{stage: phase for phase, group in (
                    ('step-1', PREPARATION), ('step-2', expiry), ('step-3', replacement))
                   for stage in group}, 'installed-greeter': 'start'},
        advance_after={'original-capture': 'step-2', 'expired-parent-leave-gdm-switched': 'step-3'},
        stage_actions={'desktop': 'native-verify', 'expiry-wait-first': 'real-interval',
                       'expiry-wait-last': 'real-interval'},
        invocations=tuple(stage for stage in screens if stage in login_stages),
        challenges={prefix: (role, challenge + '-recipient-qualified', challenge + '-recipient-rechecked')
                    for prefix, (role, _entry) in logins.items()
                    for challenge in (prefix + ('-child' if role == 'child' else ''),)},
        child_bindings={stage: 'child' for stage, tag in screens.items()
                        if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
        kiosk_request=('child', 'parent', RECOVERY_SECONDS, allow_soft),
        ordinary_daytime=True,
        match_checks={f'rules-saved-{role.lower()}-match': (MATCH_APPS[role], rule)
                      for role, rule in (('A', MATCH_RULES[0]), ('H', MATCH_RULES[3]),
                                         ('S', MATCH_RULES[4]))},
        access_checks={f'rules-saved-{role.lower()}-access': (MATCH_APPS[role], access)
                       for role, access in (('A', 'allowed'), ('H', 'permanent'), ('S', 'conditional'))},
        activity_entries={'replacement-child-entry-guard': 'original-capture'} if retained else {},
        activity_checks=activity_checks,
        assertions_after={'allowed-submitted': 'visible-result'},
    )


class ExpiredDailyReplacementJourney(GrantOnlyProfileJourney, AppPolicyJourney):
    def __init__(self, context, progress, plan, *, actions=None):
        # Arm the original-deadline observer before any real approval.
        self.original_deadline_ns = None
        self.daily_balance = None
        self.replacement_started = None
        self.replacement_estimate = None
        self.original_session = None
        super().__init__(context, progress, plan, grant_seconds=GRANT_SECONDS,
            actions=actions if actions is not None else {
                **fixture_actions(include_refusal=False, profile='activity'),
                'real-interval': self.remaining_interval})

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'profile-request-approval-success':
            require(self.original_deadline_ns is None, 'expired-daily:approval-replay')
            # Issuance precedes this public success. With zero daily time and
            # no allowance edit during the grant, only its approved minutes
            # contribute to the deadline. Use the latest possible end + slack.
            self.original_deadline_ns = time.monotonic_ns() + (GRANT_SECONDS + 2) * 1_000_000_000
        if stage == 'original-countdown':
            value = CountdownObservation.from_value(observed['ui']['countdown'], present=True)
            require(countdown_seconds(value.text)[0] >= 300, 'expired-daily:initial-margin')
        if stage in ('original-leave-gdm-switched', 'original-leave-gdm-logged-out'):
            # The original grant could not start before its approval prompt.
            require(self.approval_started is not None
                    and time.monotonic_ns() - self.approval_started < GRANT_SECONDS * 1_000_000_000,
                    'expired-daily:departure-after-expiry')
        if stage == 'expired-daily-page':
            require(self.original_deadline_ns is not None
                    and time.monotonic_ns() >= self.original_deadline_ns,
                    'expired-daily:allowance-before-expiry')
        if stage == 'expired-balances':
            value = observed['ui']['revoke_cancel']
            require(value['settings'] == {'child': 'fixture-child', 'limit_enabled': True,
                                         'allowance': [f'{DAILY_MINUTES} minutes']},
                    'expired-daily:saved-allowance')
            balance = value['balances']
            daily, grant, total = (balance[key]['seconds'] for key in ('daily', 'one_time', 'total'))
            precision = max(balance[key]['precision_seconds'] for key in ('daily', 'one_time', 'total'))
            require(daily >= 900 and abs(total - daily) <= precision, 'expired-daily:daily-margin')
            require(grant == 0, 'expired-daily:original-grant-not-expired')
            self.daily_balance = daily
            observed['comparison'] = {'daily_positive_original_grant_expired': True}
        if stage == 'original-session':
            self.original_session = observed['system']['session_sha256']
        if stage == 'replacement-child-entry-guard' and self.plan.activity_entries:
            require(self.original_session is not None
                    and observed['system']['session_sha256'] == self.original_session,
                    'expired-daily:retained-session-replaced')
            observed['comparison'] = {'same_retained_child_session': True}
        if stage == 'new-estimate':
            value = observed['ui']['valid_choice']
            require(all(value['request'][key] == expected for key, expected in {
                    'child': 'fixture-child', 'approver': 'fixture-parent',
                    'duration_seconds': RECOVERY_SECONDS,
                    'allow_soft': self.plan.kiosk_request[3]}.items())
                    and value['estimate']['kind'] == 'fixed'
                    and value['estimate']['seconds'] > RECOVERY_SECONDS + 900,
                    'expired-daily:replacement-choices')
            require(self.daily_balance is not None, 'expired-daily:missing-expired-balance')
            require(abs(value['estimate']['seconds'] - self.daily_balance - RECOVERY_SECONDS)
                    <= SECONDS_MARGIN, 'expired-daily:replacement-arithmetic')
            self.replacement_estimate = value['estimate']['seconds']
            self.replacement_started = value['observed_monotonic_ns']
        if stage == 'replacement-countdown':
            require(self.replacement_estimate is not None, 'expired-daily:missing-replacement')
            value = CountdownObservation.from_value(observed['ui']['countdown'], present=True)
            expected = RECOVERY_SECONDS if self.plan.kiosk_request[3] else self.replacement_estimate
            elapsed = (value.observed_monotonic_ns - self.replacement_started) / 1e9
            require(0 < elapsed <= 300
                    and expected - elapsed - SECONDS_MARGIN <= value.seconds <= expected + SECONDS_MARGIN,
                    'expired-daily:replacement-countdown')
            observed['comparison'] = {'countdown_seconds': value.seconds}

    @staticmethod
    def remaining_interval(journey, guard):
        require(journey.original_deadline_ns is not None, 'expired-daily:missing-deadline')
        return interval_toward(journey, guard, journey.original_deadline_ns)


def execute(recorder, context, *, variant, plan):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-025/' + variant
    record_installed_journey(recorder, context, plan, timeout=3000,
                             journey_type=ExpiredDailyReplacementJourney)


E2E_CASES = {
    variant: partial(execute, variant=variant,
                     plan=replacement_plan(retained=retained, allow_soft=allow_soft))
    for variant, retained, allow_soft in (
        ('excluded-retained-unlock', True, False),
        ('included-new-login', False, True),
        ('included-retained-unlock', True, True),
    )
}
