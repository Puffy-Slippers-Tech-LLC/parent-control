"""Case 270: pause from the child overlay, then use the saved time at the kiosk."""

from accessible_ui import KIOSK_BOUND_OPERATIONS, MATCH_APPS, MATCH_RULES, NAMED_CHILD_OPERATIONS
from countdown import CountdownSample
from grant_only_profile import GrantOnlyProfileJourney
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, fresh_desktop, grant_only_time_profile, native_activity_entry,
                            native_activity_resume, native_blocked_app, native_usable_app, overlay_entry,
                            prefixed_stages)
from named_app_set import named_app_set
from native_fixtures import fixture_actions
from natural_expiry_observation import await_natural_expiry
from policy_edits import AppPolicyJourney
from private_artifacts import require
from real_interval import interval_action
from request_flow import approval_and_return
from saved_time_retained_unlock import (EXPIRY_OPTIONS, MINIMUM_RUNNING_SECONDS, SECONDS_MARGIN,
                                       TRANSFER_LEAD_SECONDS, approved_time, check_game_time,
                                       check_paused_balance, elapsed_interval, elapsed_result)


KIOSK_GRANT_SECONDS = 1200
INITIAL_REQUEST = ('child', 'parent', KIOSK_GRANT_SECONDS, False)
OVERLAY_SECONDS = 900
OVERLAY_REQUEST = ('child', 'parent', OVERLAY_SECONDS, True)
MAXIMUM_SECONDS = KIOSK_GRANT_SECONDS + OVERLAY_SECONDS
MINIMUM_TOTAL_BEYOND_GAME_SECONDS = 4 * 60
# Reveal the lock well after the paused grant's five-second transfer boundary.
SHIELD_WAIT_SECONDS = 30
STABLE_WAIT_SECONDS = 15
APPS = ((MATCH_APPS['A'], 'match-precise', 'allowed'),
        (MATCH_APPS['S'], 'match-soft-wildcard', 'conditional'))

APPROVE = {
    **named_app_set(source='gdm', entry='fresh', window='new', child='child',
                    apps=APPS, prefix='rules', finish='parent'),
    **grant_only_time_profile(source='desktop', entry='same-user', window='retained',
        initial_enabled=False, revoke_first=False, duration_seconds=KIOSK_GRANT_SECONDS,
        request_initial='observed', balance_readback=False, allow_soft=False),
    **prefixed_stages('fresh', desktop_entry('child', source='gdm', entry='fresh')),
    **native_activity_entry('activity', child='child'),
    **approval_and_return(prefix='new', entry='new', child='fixture-child', approver='fixture-parent',
                          duration_seconds=OVERLAY_SECONDS, allow_soft=True),
}
OVERLAY_ENTRY = overlay_entry('saved', 'command', form_operation='request-overlay-riley-ready')
PAUSE = {
    **prefixed_stages('soft', native_usable_app('command', child='child', role='S')),
    'soft-capture': 'ui:overlay-native-policy-soft-activity',
    **OVERLAY_ENTRY,
    'approved-tab': 'ui:overlay-saved-tab-approved',
    'running-read': 'ui:overlay-saved-read',
    'pause-open': 'ui:overlay-saved-pause',
    'pause-cancelled': 'ui:overlay-saved-lock-cancel',
    'cancel-unlocked': 'system:child-entry-same',
    'pause-reopen': 'ui:overlay-saved-pause',
    'pause-confirmed': 'ui:overlay-saved-lock-confirm',
}
STATION = {
    **prefixed_stages('shield', desktop_entry('child', source='locked', entry='lock',
                                            expected='time-denied')),
    'shield-return-greeter': 'system:child-return-greeter',
    'shield-returned': 'ui:gdm-returned',
    'shield-retained-locked': 'system:child-retained-locked',
    **approved_time('station'),
    'station-reread': 'ui:kiosk-saved-read',
    'use-saved': 'ui:kiosk-saved-use',
    'use-returned': 'ui:gdm-station-returned',
}
UNLOCK = {
    **prefixed_stages('retained', desktop_entry('child', source='gdm', entry='retained')),
    'redeemed-countdown': 'ui:child-countdown-present',
    'redeemed-identity': 'system:child-entry-same',
    **native_activity_resume('resume-soft', child='child', binding='policy-soft'),
    'soft-retained': 'ui:overlay-native-policy-soft-activity',
}
FINAL_OVERLAY = overlay_entry('normal', 'command', form_operation='request-overlay-riley-ready')
EXPIRE = {
    'natural-expiry': 'ui:child-countdown-present',
    'lock-input-ready': 'ui:child-natural-expiry-lock-ready',
    'lock-result': 'ui:child-natural-expiry-lock-result',
    'expired-return-greeter': 'system:child-return-greeter',
    'expired-returned': 'ui:gdm-returned',
    'expired-retained-locked': 'system:child-retained-locked',
    **approved_time('expired'),
    'pause-expired': 'ui:kiosk-saved-pause',
    'use-expired': 'ui:kiosk-saved-use',
    'use-expired-returned': 'ui:gdm-station-returned',
    **prefixed_stages('normal', desktop_entry('child', source='gdm', entry='retained')),
    'normal-identity': 'system:child-entry-same',
    'soft-closed': 'ui:overlay-native-policy-soft-closed',
    **prefixed_stages('blocked-soft', native_blocked_app('S', child='child')),
    **FINAL_OVERLAY,
    'normal-approved-tab': 'ui:overlay-saved-tab-approved',
    'normal-read': 'ui:overlay-saved-read',
    'normal-cancel': 'ui:overlay-request-cancel',
    'normal-returned': 'ui:overlay-desktop',
}
GROUPS = (APPROVE, PAUSE, STATION, {**UNLOCK, **EXPIRE})
SCREENS = {stage: tag for screens in GROUPS for stage, tag in screens.items()}
LOGIN_STAGES = {*fresh_desktop('parent'),
                *(f'{prefix}-{stage}' for prefix in ('fresh', 'retained', 'normal')
                  for stage in fresh_desktop('child'))}
PLAN = JourneyPlan(
    prefix='saved-time-overlay-pause', worker_mode='saved_time_overlay_pause', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: f'step-{index}' for index, screens in enumerate(GROUPS, 1) for stage in screens},
            'installed-greeter': 'start'},
    advance_after={'countdown': 'step-2', 'pause-confirmed': 'step-3', 'use-returned': 'step-4'},
    stage_actions={'desktop': 'native-verify', 'pause-confirmed': 'shield-wait',
                   'station-read': 'saved-wait', 'natural-expiry': 'natural-expiry'},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    match_checks={'rules-saved-a-match': (MATCH_APPS['A'], MATCH_RULES[0]),
                  'rules-saved-s-match': (MATCH_APPS['S'], MATCH_RULES[4])},
    access_checks={'rules-saved-a-access': (MATCH_APPS['A'], 'allowed'),
                   'rules-saved-s-access': (MATCH_APPS['S'], 'conditional')},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES or stage in OVERLAY_ENTRY
                      or stage in FINAL_OVERLAY or stage in ('natural-expiry', 'lock-input-ready', 'lock-result')),
    challenges={'parent-login': ('parent', 'recipient-qualified', 'recipient-rechecked'),
                'fresh': ('child', 'fresh-child-recipient-qualified', 'fresh-child-recipient-rechecked'),
                'retained': ('child', 'retained-child-recipient-qualified',
                             'retained-child-recipient-rechecked'),
                'normal': ('child', 'normal-child-recipient-qualified', 'normal-child-recipient-rechecked')},
    activity_entries={'retained-entry-guard': 'soft-capture', 'natural-expiry': 'activity-capture',
                      'normal-entry-guard': 'soft-capture'},
    activity_checks={'resume-soft-opened': ('soft-capture', 'same'),
                     'soft-retained': ('soft-capture', 'same'),
                     'soft-closed': ('soft-capture', 'closed')},
    # The station selects the same child; both surfaces share one binding.
    overlay_request=OVERLAY_REQUEST, kiosk_request=OVERLAY_REQUEST,
    kiosk_requests={stage: INITIAL_REQUEST for stage, tag in APPROVE.items()
                    if stage.startswith('profile-request-') and tag.removeprefix('ui:') in KIOSK_BOUND_OPERATIONS},
    assertions_after={'countdown': 'overlay-approval-applies',
                      'cancel-unlocked': 'approved-time-action-result',
                      'shield-time-denied': 'lock-follows-pause',
                      'station-reread': 'saved-balance-conserved',
                      'normal-returned': 'later-time-result'},
)
# The child's one desktop, identified while unlocked and compared at each later entry.
SESSION_STAGES = ('shield-entry-guard', 'shield-retained-locked', 'retained-entry-guard',
                  'redeemed-identity', 'expired-retained-locked', 'normal-entry-guard', 'normal-identity')


class SavedTimeOverlayPauseJourney(GrantOnlyProfileJourney, AppPolicyJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan, grant_seconds=KIOSK_GRANT_SECONDS, actions={
            **fixture_actions(include_refusal=False, profile='activity'),
            'shield-wait': interval_action(SHIELD_WAIT_SECONDS),
            'saved-wait': interval_action(STABLE_WAIT_SECONDS),
            'natural-expiry': self.natural_expiry,
        } if actions is None else actions)
        self.session = None
        self.running = None
        self.running_game = None
        self.expected_saved = None
        self.expected_game = None
        self.saved = None
        self.saved_game = None
        self.redemption = None
        self.expiry_sample = None

    @staticmethod
    def check_running(value):
        """A running grant at zero daily time, with nothing saved."""
        seconds = value['remaining_seconds']
        require(value['child'] == 'fixture-child' and value['state'] == 'ready'
                and value['timer_state'] == 'fixed'
                and MINIMUM_RUNNING_SECONDS <= seconds <= MAXIMUM_SECONDS
                and value['grant_seconds'] == seconds
                and value['actions']['pause'] and not value['actions']['use_saved'],
                'saved-time:overlay-running-grant')
        return seconds

    def check_running_game(self, value):
        seconds = self.check_running(value)
        games = check_game_time(value, control='pause', wording='screen-lock')
        require(MINIMUM_RUNNING_SECONDS <= games <= OVERLAY_SECONDS
                and seconds - games >= MINIMUM_TOTAL_BEYOND_GAME_SECONDS, 'saved-time:overlay-running-game-time')
        self.running_game = games, self.ui.read_bounds
        return seconds

    def check_redemption(self, seconds, bounds, saved):
        low, high = elapsed_interval(self.redemption, bounds, maximum_seconds=MAXIMUM_SECONDS)
        deduction = saved - seconds
        require(MINIMUM_RUNNING_SECONDS <= seconds and low - SECONDS_MARGIN <= deduction <= high + SECONDS_MARGIN,
                'saved-time:redemption-countdown')
        return {'deducted_seconds': deduction, 'elapsed_interval_seconds': elapsed_result(low, high)}

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        system = observed.get('system', {})
        if stage == 'cancel-unlocked':
            self.session = system['session_sha256']
        elif stage in SESSION_STAGES:
            require(self.session is not None and system['session_sha256'] == self.session,
                    'saved-time:overlay-session-replaced')

        ui = observed.get('ui', {})
        value = ui.get('saved_time')
        if stage == 'new-estimate':
            # The immediate overlay approval adds its minutes to the running kiosk grant.
            estimate = ui['valid_choice']['estimate']
            require(estimate['kind'] == 'fixed'
                    and OVERLAY_SECONDS + MINIMUM_TOTAL_BEYOND_GAME_SECONDS <= estimate['seconds'] <= MAXIMUM_SECONDS,
                    'saved-time:overlay-approval-estimate')
        elif stage == 'approval-open':
            require(ui['approval']['soft_app_seconds'] == OVERLAY_SECONDS,
                    'saved-time:overlay-approved-game-time')
        elif stage == 'countdown':
            current = CountdownSample.from_ui(ui, boot_sha256=observed['boot_sha256'])
            require(current.countdown.tooltip.startswith('• Game time remaining: ')
                    and MINIMUM_RUNNING_SECONDS <= current.countdown.seconds <= OVERLAY_SECONDS + SECONDS_MARGIN,
                    'saved-time:overlay-approval-countdown')
        elif stage == 'running-read':
            self.running = (self.check_running_game(value), self.ui.read_bounds)
        elif stage in ('pause-cancelled', 'pause-reopen'):
            if stage == 'pause-cancelled':
                # Cancel returns the full running-timer observation.
                require(value['cancelled'] is True, 'saved-time:overlay-cancel')
                seconds = self.check_running_game(value['time'])
            else:
                # Opening the guarded confirmation returns its sampled balance.
                require(value['confirmation'] == 'pause-and-lock', 'saved-time:overlay-pause-reopen')
                seconds = value['remaining_seconds']
            before, bounds = self.running
            low, high = elapsed_interval(bounds, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)
            decrease = before - seconds
            require(MINIMUM_RUNNING_SECONDS <= seconds <= MAXIMUM_SECONDS
                    and low - SECONDS_MARGIN <= decrease <= high + SECONDS_MARGIN,
                    'saved-time:overlay-grant-kept-running')
            observed['comparison'] = {'decrease_seconds': decrease,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
            self.running = (seconds, self.ui.read_bounds)
        elif stage == 'pause-confirmed':
            # The broker locks at confirmation and ends the grant five seconds later.
            before, bounds = self.running
            low, high = elapsed_interval(bounds, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)
            low += TRANSFER_LEAD_SECONDS
            high += TRANSFER_LEAD_SECONDS
            self.expected_saved = (before - high - SECONDS_MARGIN, before - low + SECONDS_MARGIN)
            games, bounds = self.running_game
            game_low, game_high = elapsed_interval(bounds, self.ui.read_bounds, maximum_seconds=OVERLAY_SECONDS)
            self.expected_game = (games - game_high - TRANSFER_LEAD_SECONDS - SECONDS_MARGIN,
                                  games - game_low - TRANSFER_LEAD_SECONDS + SECONDS_MARGIN)
            observed['comparison'] = {'running_before_seconds': before,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
        elif stage in ('station-read', 'station-reread'):
            saved = value['remaining_seconds']
            games = check_game_time(value, control='saved', wording='screen-lock')
            low, high = self.expected_saved
            game_low, game_high = self.expected_game
            require(value['child'] == 'fixture-child' and value['state'] == 'ready'
                    and value['timer_state'] == 'saved' and low <= saved <= high
                    and value['grant_seconds'] == saved and saved - games >= MINIMUM_TOTAL_BEYOND_GAME_SECONDS
                    and MINIMUM_RUNNING_SECONDS <= games <= OVERLAY_SECONDS and game_low <= games <= game_high
                    and value['actions']['use_saved'] and not value['actions']['pause'],
                    'saved-time:overlay-pause-conservation')
            if stage == 'station-read':
                self.saved, self.saved_game = saved, games
            else:
                require((saved, games) == (self.saved, self.saved_game), 'saved-time:changed-while-paused')
            observed['comparison'] = {'saved_seconds': saved, 'saved_game_seconds': games}
        elif stage in ('use-saved', 'use-expired'):
            require(value['used'] is True and value['remaining_seconds'] == self.saved,
                    'saved-time:wrong-redemption-balance')
            self.redemption = self.ui.read_bounds
        elif stage in ('redeemed-countdown', 'natural-expiry'):
            current = CountdownSample.from_ui(ui, boot_sha256=observed['boot_sha256'])
            require(current.countdown.tooltip.startswith('• Game time remaining: '),
                    'saved-time:redemption-game-countdown')
            observed['comparison'] = self.check_redemption(current.countdown.seconds, current.read_bounds,
                                                          self.saved_game)
            if stage == 'natural-expiry':
                self.expiry_sample = current
        elif stage == 'expired-read':
            seconds = self.check_running(value)
            check_game_time(value, control='saved', wording='game-open')
            observed['comparison'] = self.check_redemption(seconds, self.ui.read_bounds, self.saved)
            self.running = (seconds, self.ui.read_bounds)
        elif stage == 'pause-expired':
            observed['comparison'] = check_paused_balance(self.running, value, self.ui.read_bounds)
            check_game_time(value['time'], control='saved', wording='game-open')
            self.saved = observed['comparison']['saved_seconds']
        elif stage == 'normal-read':
            seconds = self.check_running(value)
            check_game_time(value, control='pause', wording='ordinary')
            observed['comparison'] = self.check_redemption(seconds, self.ui.read_bounds, self.saved)

    @staticmethod
    def natural_expiry(journey, guard):
        return await_natural_expiry(journey, guard, journey.expiry_sample,
                                    journey.activity_observations['activity-capture'], **EXPIRY_OPTIONS)


def execute(recorder, context):
    from e2e_fixture_preparation import ACTIVITY_SUBSETS
    context.fixture_subsets = ACTIVITY_SUBSETS
    context.fixture_caller = 'E2E-068/saved-time-overlay-pause'
    record_installed_journey(recorder, context, PLAN, timeout=3600,
                             journey_type=SavedTimeOverlayPauseJourney)


E2E_CASES = {'saved-time-overlay-pause': execute}
