"""E2E-024: extend the running timer without losing the child's game."""
from copy import deepcopy
from dataclasses import replace

from accessible_ui import GAME_OPERATIONS, countdown_seconds
from countdown import CountdownSample
from grant_only_profile import GrantOnlyProfileJourney
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (daily_dominant_time_profile, desktop_entry, fresh_desktop,
                            game_usable_app, grant_only_time_profile, overlay_entry, prefixed_stages)
from native_fixtures import check_catalogue, fixture_actions
from natural_expiry_observation import await_natural_expiry
from private_artifacts import require
from real_interval import wait_until
from request_composition import KioskRequestJourney, _estimate_read_bounds
from request_flow import approval_and_return
from time_profiles_dominant import DailyDominantProfileJourney, profile_kiosk_requests
from ui_observations import AppRowsObservation, SettingsObservation


DAILY_MINUTES = 15
FULLSCREEN_DAILY_MINUTES = 10
FULLSCREEN_INITIAL_GRANT_SECONDS = 480
ADDITIONAL_SECONDS = 75
NATURAL_EXPIRY_MAXIMUM_SECONDS = 1500
PROFILE = {
    **daily_dominant_time_profile(grant_seconds=600, daily_minutes=DAILY_MINUTES, finish='parent'),
    'game-apps': 'ui:parent-apps-page', 'game-policy': 'ui:parent-app-rows',
    'dominant-switch': 'system:parent-switch-user', 'dominant-gdm': 'ui:gdm-returned',
}
ENTRY = prefixed_stages('child-entry', desktop_entry('child', source='gdm', entry='fresh'))
PLAY = {**ENTRY, 'before-countdown': 'ui:child-countdown-present',
        **prefixed_stages('play', {**game_usable_app(level=1, mode='windowed'),
                                  'capture': 'ui:game-activity'})}
REQUEST = approval_and_return(prefix='new', entry='new', child='fixture-child',
    approver='fixture-parent', duration_seconds=ADDITIONAL_SECONDS, allow_soft=False)
FINISH = {'returned-game': 'ui:game-activity', 'resume': 'ui:game-resume',
          'resumed': 'ui:game-resumed', 'resumed-capture': 'ui:game-resumed-activity',
          'natural-expiry': 'ui:game-resumed-activity',
          'lock-input-ready': 'ui:child-natural-expiry-lock-ready',
          'lock-result': 'ui:child-natural-expiry-lock-result'}
SCREENS = {**PROFILE, **PLAY, **REQUEST, **FINISH}
LOGINS = {'': ('parent', 'parent-login'), 'profile-return-': ('parent', 'profile-return'),
          'child-entry-': ('child', 'child-entry')}
LOGIN_STAGES = {prefix + stage for prefix, (role, _identity) in LOGINS.items()
                for stage in fresh_desktop(role)}
PLAN = JourneyPlan(
    prefix='game-time-extension', worker_mode='game_time_extension', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: phase for phase, screens in (
                ('step-1', {**PROFILE, **PLAY}), ('step-2', REQUEST), ('step-3', FINISH))
               for stage in screens}, 'installed-greeter': 'start'},
    advance_after={'play-capture': 'step-2', 'countdown': 'step-3'},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES
                     or stage in ('natural-expiry', 'lock-input-ready', 'lock-result')),
    challenges={identity: (role, prefix + ('recipient-qualified' if role == 'parent'
                                          else 'child-recipient-qualified'),
                          prefix + ('recipient-rechecked' if role == 'parent'
                                    else 'child-recipient-rechecked'))
                for prefix, (role, identity) in LOGINS.items()},
    stage_actions={'desktop': 'native-verify', 'natural-expiry': 'natural-expiry'},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in GAME_OPERATIONS},
    settings_checks={'dominant-settings': SettingsObservation(
        'fixture-child', True, (f'{DAILY_MINUTES} minutes',))},
    overlay_request=('child', 'parent', ADDITIONAL_SECONDS, False),
    kiosk_request=('child', 'parent', ADDITIONAL_SECONDS, False),
    kiosk_requests=profile_kiosk_requests(PROFILE, 600),
    activity_entries={'natural-expiry': 'resumed-capture'},
    activity_checks={'returned-game': ('play-capture', 'same'),
                     'natural-expiry': ('resumed-capture', 'same')},
    assertions_after={'lock-result': 'visible-result'},
)


class GameTimeExtensionChecks:
    def __init__(self, context, progress, plan, *, actions=None, **profile):
        super().__init__(context, progress, plan, actions=actions if actions is not None else {
            **fixture_actions(include_refusal=False, profile='game'),
            'natural-expiry': self.natural_expiry}, **profile)
        self.original_countdown = self.extended_countdown = None
        self.estimate_end_ns = None

    def check_estimate(self, observed):
        # Compare the game request with the Parent profile sampled for this case.
        pass

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'game-policy':
            observed['comparison'] = check_catalogue(
                AppRowsObservation.from_rows(observed['ui']['apps']['rows']), profile='game')
        if stage in ('before-countdown', 'countdown'):
            sample = CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])
            if stage == 'before-countdown':
                require(self.original_countdown is None, 'game-time-extension:countdown-replay')
                self.original_countdown = sample
            else:
                original = self.original_countdown
                require(self.extended_countdown is None and self.estimate_end_ns is not None
                        and self.estimate_end_ns <= sample.guest_read_bounds[0],
                        'game-time-extension:countdown-order')
                minimum, maximum = self.check_countdown_change(original, sample, ADDITIONAL_SECONDS)
                require(maximum - minimum + 4 < ADDITIONAL_SECONDS, 'game-time-extension:addition-unobservable')
                observed['comparison'] = {'added_seconds': ADDITIONAL_SECONDS,
                                          'elapsed_interval_seconds': [minimum, maximum]}
                self.extended_countdown = sample

    def check_request(self, stage, observed):
        super().check_request(stage, observed)
        if stage == 'new-estimate':
            choice = observed['ui']['valid_choice']
            start, end = _estimate_read_bounds(choice, 'game-time-extension:estimate-read-bounds')
            require(self.original_countdown is not None and self.estimate_end_ns is None
                    and self.original_countdown.guest_read_bounds[1] <= start,
                    'game-time-extension:estimate-order')
            self.estimate_end_ns = end
            observed['comparison'] = self.check_request_time(
                choice, tuple(self.ui.read_bounds), additional_seconds=ADDITIONAL_SECONDS)

    @staticmethod
    def check_countdown_change(original, current, additional_seconds):
        require(original is not None and original.boot_sha256 == current.boot_sha256,
                'game-time-extension:countdown-order')
        minimum = (current.guest_read_bounds[0] - original.guest_read_bounds[1]) / 1e9
        maximum = (current.guest_read_bounds[1] - original.guest_read_bounds[0]) / 1e9
        changed = current.countdown.seconds - original.countdown.seconds
        require(0 <= minimum <= maximum <= 300
                and additional_seconds - maximum - 2 <= changed <= additional_seconds - minimum + 2,
                'game-time-extension:countdown-change')
        return minimum, maximum

    @staticmethod
    def natural_expiry(journey, guard):
        initial = journey.extended_countdown
        require(initial is not None, 'game-time-extension:missing-countdown')
        high = countdown_seconds(initial.countdown.text)[1]
        if high > NATURAL_EXPIRY_MAXIMUM_SECONDS:
            # The windowed profile can initially exceed the qualified lock
            # observer's range. Keep the original expiry while it counts down.
            wait_until(journey, guard, initial.read_bounds[1] / 1e9 + high - NATURAL_EXPIRY_MAXIMUM_SECONDS + 2)
            guard()
            value = journey.ui.observe('child-countdown-present')
            current = CountdownSample.from_ui(value, boot_sha256=journey.ui.boot_proof)
            journey.check_countdown_change(initial, current, 0)
            initial = current
        return await_natural_expiry(journey, guard, initial,
            journey.activity_observations['resumed-capture'], maximum_seconds=NATURAL_EXPIRY_MAXIMUM_SECONDS)


class GameTimeExtensionJourney(GameTimeExtensionChecks, DailyDominantProfileJourney,
                               KioskRequestJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan, daily_minutes=DAILY_MINUTES, actions=actions)


FULLSCREEN_PROFILE = {
    **{stage: operation for stage, operation in grant_only_time_profile(
        source='gdm', entry='fresh', window='new', initial_enabled=False, revoke_first=False,
        duration_seconds=FULLSCREEN_INITIAL_GRANT_SECONDS, request_initial='observed',
        daily_minutes=FULLSCREEN_DAILY_MINUTES, allow_soft=False).items()
       if stage not in ('profile-final-switch', 'profile-final-gdm')},
    'game-apps': 'ui:parent-apps-page', 'game-policy': 'ui:parent-app-rows',
    'profile-final-switch': 'system:parent-switch-user', 'profile-final-gdm': 'ui:gdm-returned',
}
FULLSCREEN_PLAY = {**ENTRY, 'before-countdown': 'ui:child-countdown-present',
    **prefixed_stages('play', {**game_usable_app(level=1, mode='fullscreen'),
                              'capture': 'ui:game-fullscreen-activity'})}
FULLSCREEN_REQUEST = {**overlay_entry('new', 'panel', form_operation='overlay-grant-480-form'),
                      **{stage: operation for stage, operation in REQUEST.items()
                         if stage not in ('new-launch', 'new-form', 'returned', 'countdown')},
                      # Fullscreen hides Activities. Verify the child session
                      # and wait for the overlay to exit before reading time.
                      'returned': 'system:child-desktop-identity',
                      'overlay-closed': 'ui:overlay-closed',
                      'countdown': REQUEST['countdown']}
FULLSCREEN_FINISH = {**FINISH, 'returned-game': 'ui:game-fullscreen-activity'}
FULLSCREEN_SCREENS = {**FULLSCREEN_PROFILE, **FULLSCREEN_PLAY,
                      **FULLSCREEN_REQUEST, **FULLSCREEN_FINISH}
FULLSCREEN_PLAN = replace(PLAN, worker_mode='game_time_extension_fullscreen',
    screen_tags=FULLSCREEN_SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
        **{stage: phase for phase, screens in (
            ('step-1', {**FULLSCREEN_PROFILE, **FULLSCREEN_PLAY}),
            ('step-2', FULLSCREEN_REQUEST), ('step-3', FULLSCREEN_FINISH)) for stage in screens},
        'installed-greeter': 'start'},
    invocations=tuple(stage for stage in FULLSCREEN_SCREENS if stage in LOGIN_STAGES
        or stage in ('new-panel', 'new-launch', 'new-form',
                     'natural-expiry', 'lock-input-ready', 'lock-result')),
    settings_checks={},
    kiosk_requests=profile_kiosk_requests(FULLSCREEN_PROFILE, FULLSCREEN_INITIAL_GRANT_SECONDS),
    child_bindings={stage: 'child' for stage, tag in FULLSCREEN_SCREENS.items()
                    if tag.removeprefix('ui:') in GAME_OPERATIONS})


class GrantDominantGameTimeExtensionJourney(GameTimeExtensionChecks, GrantOnlyProfileJourney,
                                           KioskRequestJourney):
    def __init__(self, context, progress, plan=FULLSCREEN_PLAN, *, actions=None):
        super().__init__(context, progress, plan, actions=actions,
                         daily_minutes=FULLSCREEN_DAILY_MINUTES,
                         grant_seconds=FULLSCREEN_INITIAL_GRANT_SECONDS)
        self.parent_balance = None

    def check_combined_balances(self, balances, elapsed, precision):
        require(self.daily_before_approval is not None, 'game-time-extension:missing-daily-baseline')
        baseline = self.daily_before_approval
        margin = precision + baseline['precision_seconds'] + 2
        daily, grant, total = (balances[key]['seconds'] for key in ('daily', 'one_time', 'total'))
        require(daily - precision >= 300 and grant - precision > 90
                and abs(daily - baseline['seconds']) <= margin
                and self.grant_seconds - elapsed - margin <= grant <= self.grant_seconds + margin
                and total == daily + grant, 'game-time-extension:grant-dominant-parent')
        self.parent_balance = (deepcopy(balances), tuple(self.ui.read_bounds))
        return {'positive_daily_grant_dominant': True,
                'daily_before_approval_seconds': baseline['seconds'],
                'additional_seconds': self.grant_seconds, 'elapsed_seconds': elapsed,
                'rounding_margin_seconds': margin}

    def check_request_time(self, choice, bounds, *, additional_seconds):
        require(self.parent_balance is not None, 'game-time-extension:missing-parent-balance')
        balance, earlier = self.parent_balance
        low, high = DailyDominantProfileJourney.elapsed(earlier, bounds)
        daily, grant = (balance[key]['seconds'] for key in ('daily', 'one_time'))
        precision = max(balance[key]['precision_seconds'] for key in ('daily', 'one_time')) + 2
        request = choice['request']
        require(request['child'] == balance['child']
                and request['duration_seconds'] == additional_seconds
                and choice['estimate']['kind'] == 'fixed',
                'game-time-extension:grant-dominant-request-binding')
        daily_low, grant_low = daily - high - precision, grant - high - precision
        daily_high, grant_high = daily + precision, grant - low + precision
        base = choice['estimate']['seconds'] - additional_seconds
        require(daily_low >= 300 and grant_low > 90
                and daily_low + grant_low <= base <= daily_high + grant_high,
                'game-time-extension:grant-dominant-request')
        return {'grant_dominant_at_request': True, 'elapsed_interval_seconds': [low, high],
                'original_daily_lower_seconds': daily_low,
                'original_grant_lower_seconds': grant_low,
                'original_grant_upper_seconds': grant_high, 'estimate_base_seconds': base}


def execute(recorder, context):
    from e2e_fixture_preparation import GAME_SUBSETS
    context.fixture_subsets = GAME_SUBSETS
    context.fixture_caller = 'E2E-024/daily-dominant-windowed'
    record_installed_journey(recorder, context, PLAN, timeout=3600,
                             journey_type=GameTimeExtensionJourney)


def execute_fullscreen(recorder, context):
    from e2e_fixture_preparation import GAME_SUBSETS
    context.fixture_subsets = GAME_SUBSETS
    context.fixture_caller = 'E2E-024/grant-dominant-fullscreen'
    record_installed_journey(recorder, context, FULLSCREEN_PLAN, timeout=3600,
                             journey_type=GrantDominantGameTimeExtensionJourney)


E2E_CASES = {'daily-dominant-windowed': execute, 'grant-dominant-fullscreen': execute_fullscreen}
