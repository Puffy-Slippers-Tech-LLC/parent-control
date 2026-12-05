"""FLOW18: soft-app time running with the soft-blocked app open and total time beyond it.

Approve eight minutes with soft apps on top of a ten-minute daily allowance.
The Parent readback shows the total well beyond soft-app time. Finish on the
child desktop with S open and the panel counting soft-app time down to the
lock. The consumer owns the lock and everything after it.
"""
from accessible_ui import MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS
from calendar_fixture import preset_ordinary_daytime
from countdown import CountdownSample
from grant_only_profile import GrantOnlyProfileJourney
from installed_journey import JourneyPlan
from journey_blocks import (desktop_entry, fresh_desktop, grant_only_time_profile,
                            native_usable_app, prefixed_stages)
from named_app_set import APPS, named_app_set
from native_fixtures import fixture_actions
from policy_edits import AppPolicyJourney
from private_artifacts import require


DAILY_MINUTES = 10
SOFT_APP_SECONDS = 480
# Time allowance in the approved-time cases: E2E-Scenario-Recipes.md.
SECONDS_MARGIN = 90
# Whatever could run out still has this much at the start of a step.
MINIMUM_RUNNING_SECONDS = 180
# The wrong outcome, total time shown instead of soft-app time, differs by this much.
OUTCOME_SECONDS = 240


def elapsed_interval(before, after, *, maximum_seconds=3600):
    """Bracket elapsed time between events observed within two controller reads."""
    low = (after[0] - before[1]) / 1e9
    high = (after[1] - before[0]) / 1e9
    require(0 < low <= high <= maximum_seconds, 'flow18:read-interval')
    return low, high


def daily_soft_profile():
    """Finite FLOW18 declaration, from fresh app-policy setup to the child witness."""
    return {
        **named_app_set(source='gdm', entry='fresh', window='new', child='child',
                        apps=APPS, prefix='apps', finish='parent'),
        **grant_only_time_profile(source='desktop', entry='same-user', window='retained',
            initial_enabled=False, revoke_first=False, daily_minutes=DAILY_MINUTES,
            duration_seconds=SOFT_APP_SECONDS, request_initial='default'),
        **prefixed_stages('first-child', desktop_entry('child', source='gdm', entry='fresh')),
        **prefixed_stages('soft', native_usable_app('command', child='child', role='S')),
        'soft-capture': 'ui:overlay-native-policy-soft-activity',
        'positive-child-witness': 'ui:child-countdown-present',
    }


def login_challenges(logins):
    """GDM recipient proofs for each prefixed fresh or retained entry."""
    role = {'parent': '', 'child': 'child-', 'other-child': 'standard-'}
    return {prefix: (account, f'{prefix}-{role[account]}recipient-qualified',
                     f'{prefix}-{role[account]}recipient-rechecked')
            for prefix, account in logins.items()}


SCREENS = daily_soft_profile()
LOGINS = {'profile-return': 'parent', 'first-child': 'child'}
LOGIN_STAGES = {f'{prefix}-{stage}' for prefix, account in LOGINS.items()
                for stage in fresh_desktop(account)}
PLAN = JourneyPlan(
    prefix='daily-soft-profile', worker_mode='daily_soft_profile', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: 'step-1' for stage in SCREENS}, 'installed-greeter': 'start'},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES),
    challenges=login_challenges(LOGINS),
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    match_checks={f'apps-saved-{role}-match': (MATCH_APPS[role.upper()], MATCH_RULES[index])
                  for role, index in (('a', 0), ('h', 3), ('s', 4))},
    access_checks={f'apps-saved-{role}-access': (MATCH_APPS[role.upper()], access)
                   for role, access in (('a', 'allowed'), ('h', 'permanent'), ('s', 'conditional'))},
    stage_actions={'setup-detached': 'daytime-window', 'desktop': 'native-verify'},
    assertions_after={'positive-child-witness': 'soft-app-time-left-total-beyond'},
)


class DailySoftProfileJourney(GrantOnlyProfileJourney, AppPolicyJourney):
    """Soft-app time from the approval; total time from the Parent readback."""
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        if actions is None:
            actions = fixture_actions(include_refusal=False, profile='activity')
        super().__init__(context, progress, plan, daily_minutes=DAILY_MINUTES,
                         grant_seconds=SOFT_APP_SECONDS,
                         actions={**actions, 'daytime-window': self.prepare_daytime})
        self.soft_started = None
        self.total = None
        self.witness = None

    @staticmethod
    def prepare_daytime(journey, guard):
        preset = preset_ordinary_daytime(journey, guard)
        clock = journey.vm.local_calendar()
        elapsed_ns = clock['epoch_ns'] - preset['target_epoch_ns']
        # Noon on the verified ordinary day leaves twelve hours to midnight.
        # Keep an hour for the whole journey and every approval in it.
        remaining = (12 * 3600 * 10**9 - elapsed_ns) // 10**9
        require(clock['timezone'] == preset['timezone'] and elapsed_ns >= 0
                and remaining >= 3600, 'flow18:midnight-margin')
        guard()
        return {'seconds_before_midnight': remaining}

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'profile-request-approval-success':
            # Soft-app time started before this read ended.
            self.soft_started = tuple(self.ui.read_bounds)
        if stage == 'positive-child-witness':
            require(self.soft_started is not None and self.total is not None, 'flow18:missing-approval')
            sample = CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])
            low, high = elapsed_interval(self.soft_started, sample.read_bounds)
            seconds = sample.countdown.seconds
            total, bounds = self.total
            _, since_balance = elapsed_interval(bounds, sample.read_bounds)
            require(MINIMUM_RUNNING_SECONDS <= seconds
                    and SOFT_APP_SECONDS - high - SECONDS_MARGIN <= seconds
                        <= SOFT_APP_SECONDS - low + SECONDS_MARGIN
                    and total - since_balance - seconds >= OUTCOME_SECONDS,
                    'flow18:soft-app-countdown')
            self.witness = sample
            observed['comparison'] = {'soft_app_seconds': seconds,
                                      'elapsed_interval_seconds': [round(low, 3), round(high, 3)],
                                      'total_seconds_at_parent': total}

    def check_combined_balances(self, balances, elapsed, precision):
        result = super().check_combined_balances(balances, elapsed, precision)
        total = balances['total']['seconds']
        # Total time must outlast soft-app time, so the lock comes from soft-app time.
        require(total - precision - SOFT_APP_SECONDS >= OUTCOME_SECONDS, 'flow18:total-beyond-soft-app-time')
        self.total = (total - precision, tuple(self.ui.read_bounds))
        return result
