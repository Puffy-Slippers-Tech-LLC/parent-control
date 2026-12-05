"""Panel approval's two parent/app choices; later requests authenticate anew."""
from copy import deepcopy
from dataclasses import replace
import time

from access_choices import AccessChoiceJourney
from accessible_ui import MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS
from grant_only_profile import GrantOnlyProfileJourney
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, fresh_desktop, grant_only_time_profile,
                            native_usable_app, prefixed_stages)
from named_app_set import APPS, named_app_set
from native_fixtures import fixture_actions
from private_artifacts import require
from request_composition import KioskRequestJourney
from request_flow import approval_and_return, overlay_authentication, prepared_request


PROFILE_GRANT_SECONDS = 20 * 60
REQUEST_SECONDS = 5 * 60
MIN_GAME_TIME_SECONDS = 3 * 60
CHOICES = dict(child='fixture-child', approver='fixture-parent',
               duration_seconds=REQUEST_SECONDS, allow_soft=False)
RETURN = prefixed_stages('rules-return', desktop_entry('parent', source='gdm', entry='retained'))
CHILD = prefixed_stages('child-entry', desktop_entry('child', source='gdm', entry='fresh'))
SCREENS = {
    **named_app_set(source='gdm', entry='fresh', window='new', child='child',
                    apps=APPS, prefix='rules'),
    **RETURN,
    **grant_only_time_profile(source='desktop', entry='same-user', window='retained',
        initial_enabled=False, revoke_first=False, duration_seconds=PROFILE_GRANT_SECONDS,
        request_initial='default', daily_minutes=30),
    **CHILD,
    **prefixed_stages('soft-use', native_usable_app('command', child='child', role='S')),
    'soft-capture': 'ui:overlay-native-policy-soft-activity',
    'panel-ready': 'ui:overlay-panel-ready', 'panel-launch': 'ui:overlay-panel-launch-fresh',
    **{stage: operation for stage, operation in
       approval_and_return(prefix='open', entry='open', **CHOICES).items() if stage != 'countdown'},
    # Either approval keeps the soft-app time left. The original activity
    # survives; closing it frees the fixture's shared secondary window slot
    # for the hard denial and a new soft launch.
    'soft-retained': 'ui:overlay-native-policy-soft-activity',
    'soft-close': 'ui:overlay-native-soft-close',
    'soft-finished': 'ui:overlay-native-soft-closed',
    'countdown': 'ui:child-countdown-present',
    'hard-denied': 'ui:overlay-native-hard-command-blocked',
    **prefixed_stages('soft-relaunch', {
        **native_usable_app('command', child='child', role='S', desktop_observation=False),
        'close': 'ui:overlay-native-soft-close',
        'closed': 'ui:overlay-native-soft-closed',
    }),
    'repeat-ready': 'ui:fresh-child-desktop',
    **prefixed_stages('later', {
        **prepared_request(prefix='new', entry='new', initial='observed', surface='overlay', **CHOICES),
        **overlay_authentication(result='cancel', prefix='shell'),
        'preserved': 'ui:overlay-request-estimate',
        'cancel': 'ui:overlay-request-cancel', 'returned': 'ui:overlay-desktop',
    }),
}
LOGINS = {'rules-return-': ('parent', 'rules-return'),
          'profile-return-': ('parent', 'profile-return'), 'child-entry-': ('child', 'child-entry')}
LOGIN_STAGES = {prefix + stage for prefix, (role, _challenge) in LOGINS.items()
                for stage in fresh_desktop(role)}
STEP2 = tuple(SCREENS).index('open-choices')
STEP3 = tuple(SCREENS).index('approval-qualified')
PLAN = JourneyPlan(
    prefix='panel-request-case', worker_mode='panel_request_case', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: 'step-1' if index < STEP2 else 'step-2' if index < STEP3 else 'step-3'
               for index, stage in enumerate(SCREENS)}, 'installed-greeter': 'start'},
    advance_after={'panel-launch': 'step-2', 'approval-open': 'step-3'},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES),
    challenges={identity: (role, prefix + ('recipient-qualified' if role == 'parent' else 'child-recipient-qualified'),
                          prefix + ('recipient-rechecked' if role == 'parent' else 'child-recipient-rechecked'))
                for prefix, (role, identity) in LOGINS.items()},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.startswith('ui:') and tag[3:] in NAMED_CHILD_OPERATIONS},
    stage_actions={'desktop': 'native-verify'},
    balance_checks={'profile-daily': 1800},
    match_checks={'rules-saved-' + role.lower() + '-match': (MATCH_APPS[role], rule)
                  for role, rule in (('A', MATCH_RULES[0]), ('H', MATCH_RULES[3]), ('S', MATCH_RULES[4]))},
    access_checks={'rules-saved-' + role.lower() + '-access': (MATCH_APPS[role], access)
                   for role, access in (('A', 'allowed'), ('H', 'permanent'), ('S', 'conditional'))},
    overlay_request=('child', 'parent', REQUEST_SECONDS, False),
    countdown_checks={'countdown': ('open-estimate', 'estimate', 1, 300)},
    activity_checks={'soft-retained': ('soft-capture', 'same')},
    request_checks={'later-preserved': ('later-new-estimate', 'panel-request:cancel-changed-form',
                                        'preserved_choices')},
    assertions_after={'later-returned': 'visible-result'},
)
INCLUDED_PLAN = replace(PLAN, overlay_request=('child', 'other-parent', REQUEST_SECONDS, True))


class PanelRequestJourney(GrantOnlyProfileJourney, KioskRequestJourney, AccessChoiceJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan, daily_minutes=30,
                         grant_seconds=PROFILE_GRANT_SECONDS, actions=actions)
        self.profile_approved_at = None
        self.request_ready_at = None
        self.prompt_soft_app_seconds = None

    def check_estimate(self, observed):
        # The first approval compares the independent Parent balance and child
        # countdown. Later readbacks prove preserved choices after Cancel;
        # the pre-approval Parent balance no longer describes that new grant.
        if not self.countdowns:
            super().check_estimate(observed)

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'profile-request-approval-success':
            self.profile_approved_at = time.monotonic_ns()
        elif stage == 'profile-balance':
            self.balance = deepcopy(observed['ui']['revoke_cancel']['balances'])
        elif stage in ('panel-ready', 'open-estimate', 'approval-open', 'repeat-ready'):
            # Game time from the first approval must last through every later
            # step on the child's desktop. Soft apps allowed add the request.
            now = time.monotonic_ns()
            require(self.approval_started is not None and self.profile_approved_at is not None,
                    'panel-request:missing-profile-approval')
            added = REQUEST_SECONDS if self.plan.overlay_request[3] else 0
            minimum_left = PROFILE_GRANT_SECONDS - (now - self.approval_started) / 1e9
            require(minimum_left + (added if stage == 'repeat-ready' else 0) >= MIN_GAME_TIME_SECONDS,
                    'panel-request:game-time-margin')
        if stage == 'open-estimate':
            self.request_ready_at = now
            require(observed['ui']['valid_choice']['estimate']['seconds'] >= 900,
                    'panel-request:approval-margin')
        elif stage == 'approval-open':
            require(self.request_ready_at is not None, 'panel-request:missing-estimate')
            # The grant began during kiosk authentication. The next prompt
            # sampled its remainder after the request was ready and before
            # this opening read. Allow the prompt's nearest-minute rounding.
            # Without soft apps the prompt shows that remainder, which stays.
            maximum_left = PROFILE_GRANT_SECONDS - (self.request_ready_at - self.profile_approved_at) / 1e9
            total = observed['ui']['approval']['soft_app_seconds']
            require(added + minimum_left - 30 <= total <= added + maximum_left + 30,
                    'panel-request:soft-app-prompt-total')
            self.prompt_soft_app_seconds = total

    def expected_countdown(self, stage, estimated, observed_monotonic_ns):
        # After the approval the panel counts the soft-app time the prompt showed.
        require(stage == 'countdown' and self.prompt_soft_app_seconds is not None,
                'panel-request:missing-prompt-time')
        return self.prompt_soft_app_seconds


def execute(recorder, context, plan=PLAN):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = ('E2E-012/included-second' if plan is INCLUDED_PLAN
                              else 'E2E-012/excluded-first')
    record_installed_journey(recorder, context, plan, timeout=2400,
        journey_type=PanelRequestJourney,
        actions=fixture_actions(include_refusal=False))


def execute_included(recorder, context):
    execute(recorder, context, INCLUDED_PLAN)


E2E_CASES = {'excluded-first': execute, 'included-second': execute_included}
