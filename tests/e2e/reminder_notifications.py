"""Case 266: game-time warnings, then independent saved warnings during play, renewal and reboot."""
from copy import deepcopy

from countdown import CountdownSample
from daily_soft_profile import (PLAN as PROFILE_PLAN, SCREENS as PROFILE_SCREENS, SECONDS_MARGIN,
                                DailySoftProfileJourney, elapsed_interval)
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (custom_child_selection, desktop_entry, desktop_return, fresh_desktop,
                            native_activity_entry, overlay_entry, parent_management, prefixed_stages,
                            retained_parent_entry)
from kiosk_approved_flow import obtain_time
from native_fixtures import fixture_actions
from overlay_reminders import DEFAULTS
from private_artifacts import require


DEFAULT_GRANT_SECONDS = 240
# Keep five minutes at observer readiness, with three minutes available for
# returning from approval, desktop entry and the real game's launch and setup.
RENEWAL_GRANT_SECONDS = 480
SIGN_OUT_GRANT_SECONDS = 600
# Riley's S rule matches neither the native activity nor the game, so her
# later approvals leave soft apps off and her warnings count total time.
ALLOW_SOFT = False
# The panel tooltip's first line says which time the countdown is.
GAME_TOOLTIP, TOTAL_TOOLTIP = '• Game time remaining: ', '• Time remaining: '

# FLOW18 leaves Riley's English defaults untouched, with S open and soft-app
# time running. Close S, read the capsule, then follow the warnings to the lock.
GAME = {
    'soft-close': 'ui:overlay-native-soft-close', 'soft-closed': 'ui:overlay-native-soft-closed',
    **overlay_entry('game-capsule', 'command', form_operation='request-overlay-riley-ready'),
    **prefixed_stages('game-capsule', {'tab': 'ui:overlay-saved-tab-approved',
        'read': 'ui:overlay-saved-read', 'cancel': 'ui:overlay-request-cancel',
        'closed': 'ui:overlay-desktop'}),
    **native_activity_entry('game-activity', child='child'),
    'game-warning': 'ui:child-countdown-present',
    **prefixed_stages('game-unlock', desktop_entry('child', source='locked', entry='lock')),
    'game-unlocked-countdown': 'ui:child-countdown-present',
    **desktop_return('game-leave', account='child', action='logout'),
}
SCREENS = {
    **PROFILE_SCREENS, **GAME,
    # Parent's retained window clears the rest of the grant, then saves zero daily time.
    **prefixed_stages('zero-parent', desktop_entry('parent', source='gdm', entry='retained')),
    **prefixed_stages('zero', retained_parent_entry(source='same-user', desktop_observation=False)),
    'zero-revoke-open': 'ui:revoke-open', 'zero-revoke-confirm': 'ui:revoke-confirm',
    'riley-zero': 'ui:time-explanation-zero-read',
    'riley-policy-before': 'ui:overlay-language-policy',
    **custom_child_selection('jordan', 'existing'),
    'jordan-zero': 'ui:time-explanation-setup-zero-read',
    'jordan-policy-before': 'ui:kiosk-language-policy',
    'parent-logout': 'system:parent-logout', 'parent-greeter': 'ui:gdm-returned',
}
LOGINS = {'': 'parent', 'profile-return': 'parent', 'first-child': 'child', 'zero-parent': 'parent'}
ACTIONS = {'setup-detached': 'daytime-window', 'desktop': 'native-verify', 'game-warning': 'observe-game',
           'first-new-estimate': 'prepare-defaults',
           'enabled-new-estimate': 'prepare-custom',
           'disabled-new-estimate': 'disable-fullscreen',
           'after-new-estimate': 'check-persistence',
           'persistence-new-estimate': 'save-final-preferences'}
for name, seconds, entry in (('first', DEFAULT_GRANT_SECONDS, 'fresh'),
                             ('enabled', RENEWAL_GRANT_SECONDS, 'retained'),
                             ('disabled', RENEWAL_GRANT_SECONDS, 'retained')):
    SCREENS.update(prefixed_stages(name, obtain_time(initial='observed',
        child='fixture-child', approver='fixture-parent', duration_seconds=seconds,
        allow_soft=ALLOW_SOFT, exit='automatic')))
    prefix = name + '-riley'
    LOGINS[prefix] = 'child'
    SCREENS.update(prefixed_stages(prefix, desktop_entry('child', source='gdm', entry=entry)))
    if name == 'disabled':
        # The previous game still covers Shell's Activities control on return.
        SCREENS[prefix + '-desktop'] = 'system:child-desktop-identity'
    if name == 'first':
        SCREENS.update(native_activity_entry('activity', child='child'))
    SCREENS.update({name + '-warning': 'ui:child-countdown-present',
                    name + '-leave-lock': 'system:child-return-greeter',
                    name + '-greeter': 'ui:gdm-returned'})
    ACTIONS[name + '-warning'] = 'observe-' + name

# Save the final choices, then allow a normal sign-out from the retained game
# desktop. Rebooting with that desktop still locked left a Shell crash report.
SCREENS.update(prefixed_stages('persistence', obtain_time(initial='observed',
    child='fixture-child', approver='fixture-parent', duration_seconds=SIGN_OUT_GRANT_SECONDS,
    allow_soft=ALLOW_SOFT, exit='automatic')))
SCREENS.update({**prefixed_stages('persistence-riley', desktop_entry('child', source='gdm', entry='retained')),
                'persistence-riley-desktop': 'system:child-desktop-identity',
                'persistence-riley-logout': 'system:child-logout',
                'persistence-riley-gdm-logged-out': 'ui:gdm-returned',
                **prefixed_stages('reboot-parent', fresh_desktop('parent')),
                **prefixed_stages('reboot-parent', parent_management()),
                'sign-out-revoke-open': 'ui:revoke-open',
                'sign-out-revoke-confirm': 'ui:revoke-confirm',
                'sign-out-revoke-cleared': 'ui:revoke-cleared-balances',
                'reboot-requested': 'system:parent-desktop-identity',
                'reboot-greeter': 'ui:gdm-list'})
LOGINS.update({'persistence-riley': 'child', 'reboot-parent': 'parent'})
SCREENS.update(prefixed_stages('after', obtain_time(initial='observed',
    child='fixture-child', approver='fixture-parent', duration_seconds=RENEWAL_GRANT_SECONDS,
    allow_soft=ALLOW_SOFT, exit='automatic')))
SCREENS.update({**prefixed_stages('after-child', desktop_entry('child', source='gdm', entry='fresh')),
    'after-warning': 'ui:child-countdown-present',
    'after-leave-lock': 'system:child-return-greeter', 'after-greeter': 'ui:gdm-returned',
    **prefixed_stages('return', fresh_desktop('parent')),
    **prefixed_stages('return', parent_management()),
    'riley-policy-after': 'ui:overlay-language-policy',
    **custom_child_selection('jordan-final', 'existing'),
    'jordan-policy-after': 'ui:kiosk-language-policy',
    'final-logout': 'system:parent-logout', 'final-greeter': 'ui:gdm-returned'})
LOGINS.update({'after-child': 'child', 'return': 'parent'})
ACTIONS['after-warning'] = 'observe-after'
LOGIN_STAGES = {(prefix + '-' if prefix else '') + stage
                for prefix, role in LOGINS.items() for stage in fresh_desktop(role)}
PLAN = JourneyPlan(prefix='reminder-notifications', worker_mode='reminder_notifications',
    screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: 'step-1' for stage in SCREENS}, 'installed-greeter': 'start'},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES
                      or stage in overlay_entry('game-capsule', 'command')),
    challenges={(prefix or 'parent-login'): (role,
        (prefix + '-' if prefix else '') + ('child-recipient-qualified' if role == 'child' else 'recipient-qualified'),
        (prefix + '-' if prefix else '') + ('child-recipient-rechecked' if role == 'child' else 'recipient-rechecked'))
        for prefix, role in LOGINS.items()},
    child_bindings={**PROFILE_PLAN.child_bindings, 'jordan-zero': 'existing'},
    match_checks=PROFILE_PLAN.match_checks, access_checks=PROFILE_PLAN.access_checks,
    kiosk_request=('child', 'parent', RENEWAL_GRANT_SECONDS, ALLOW_SOFT),
    kiosk_requests={stage: ('child', 'parent', seconds, ALLOW_SOFT)
                    for prefix, seconds in (('first', DEFAULT_GRANT_SECONDS),
                                            ('persistence', SIGN_OUT_GRANT_SECONDS))
                    for stage, tag in SCREENS.items()
                    if stage.startswith(prefix + '-') and tag[3:] in (
                        'kiosk-request-select', 'kiosk-request-estimate',
                        'kiosk-bound-mate-open', 'kiosk-bound-mate-qualified',
                        'kiosk-bound-mate-rechecked', 'kiosk-bound-mate-submit-success')},
    reboot_transition=('reboot-requested', 'reboot-greeter'), stage_actions=ACTIONS)


class ReminderNotificationsJourney(DailySoftProfileJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan, actions={
            **fixture_actions(include_refusal=False, profile='game'),
            'prepare-defaults': self.prepare_defaults, 'prepare-custom': self.prepare_custom,
            'disable-fullscreen': self.disable_fullscreen,
            'save-final-preferences': self.save_final_preferences,
            'check-persistence': self.check_persistence,
            **{'observe-' + name: self.observer(name)
               for name in ('game', 'first', 'enabled', 'disabled', 'after')}})
        self.policies, self.deliveries = {}, set()
        self.custom = self.jordan_defaults = self.final_preferences = None
        self.retained_child_session = self.capsule_end_ns = None

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage == 'game-capsule-read':
            # Approved time counts soft-app time on its capsule, in the overlay.
            value = observed['ui']['saved_time']
            soft = value['soft_apps'] or {}
            require(value['child'] == 'fixture-child' and value['state'] == 'ready'
                    and soft.get('allowed') is True, 'reminder-notifications:capsule-soft-app-time')
            self.capsule_end_ns = value['observed_monotonic_ns'] + soft['seconds'] * 1_000_000_000
        elif stage == 'game-warning':
            # With no soft-blocked app open, the panel still counts soft-app time,
            # as it did with S open, and its tooltip names game time.
            sample = CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])
            low, high = elapsed_interval(self.witness.read_bounds, sample.read_bounds)
            change = self.witness.countdown.seconds - sample.countdown.seconds
            require(sample.boot_sha256 == self.witness.boot_sha256 and sample.countdown.seconds > 0
                    and low - SECONDS_MARGIN <= change <= high + SECONDS_MARGIN
                    and sample.countdown.tooltip.startswith(GAME_TOOLTIP),
                    'reminder-notifications:panel-soft-app-time')
            observed['comparison'] = {'soft_app_seconds': sample.countdown.seconds,
                                      'elapsed_interval_seconds': [round(low, 3), round(high, 3)]}
        elif stage == 'game-unlocked-countdown':
            # After the lock the panel counts total time again.
            sample = CountdownSample.from_ui(observed['ui'], boot_sha256=observed['boot_sha256'])
            total, bounds = self.total
            _, since_balance = elapsed_interval(bounds, sample.read_bounds)
            require(sample.countdown.seconds >= total - since_balance - SECONDS_MARGIN
                    and sample.countdown.tooltip.startswith(TOTAL_TOOLTIP),
                    'reminder-notifications:panel-total-after-lock')
            observed['comparison'] = {'total_seconds': sample.countdown.seconds,
                                      'total_seconds_at_parent': total}
        elif stage == 'disabled-riley-entry-guard':
            self.retained_child_session = observed['system']['session_sha256']
        elif stage == 'disabled-riley-desktop':
            require(observed['system']['session_sha256'] == self.retained_child_session,
                    'reminder-notifications:retained-child-session-changed')
        elif stage == 'sign-out-revoke-cleared':
            balances = observed['ui']['revoke_cancel']['balances']
            require(all(balances[key]['seconds'] == 0 for key in ('daily', 'one_time', 'total')),
                    'reminder-notifications:sign-out-grant-cleared')
        if '-policy-' in stage:
            value = observed['ui']['language_policy']
            saved = {key: deepcopy(value[key]) for key in ('settings', 'rows')}
            require(saved['settings']['limit_enabled'] is True
                    and saved['settings']['allowance'] == ['0 minutes']
                    and value['balances'] == {'daily': 0, 'one_time': 0, 'total': 0},
                    'reminder-notifications:independent-zero-policy')
            child = stage.split('-')[0]
            if stage.endswith('-before'):
                self.policies[child] = saved
            else:
                require(saved == self.policies[child], 'reminder-notifications:changed-policy')

    def reminder(self, guard, action, child='riley'):
        guard()
        value = self.ui.observe(f'binding-reminder-{child}-{action}').get('reminders')
        guard()
        return value

    def select(self, guard, child, seconds=RENEWAL_GRANT_SECONDS):
        guard()
        self.ui.kiosk_request = ('child' if child == 'riley' else 'other-child', 'parent', seconds, ALLOW_SOFT)
        self.ui.observe('kiosk-request-select')
        guard()

    @staticmethod
    def preferences(value):
        return {key: deepcopy(value[key]) for key in ('records', 'language', 'show_in_fullscreen')}

    def saved(self, guard, *, child='riley'):
        value = self.reminder(guard, 'open', child)
        self.reminder(guard, 'cancel', child)
        return self.preferences(value)

    @staticmethod
    def prepare_defaults(journey, guard):
        before = journey.saved(guard)
        require(before == {'records': DEFAULTS, 'language': 'en', 'show_in_fullscreen': True},
                'reminder-notifications:untouched-riley-defaults')
        journey.select(guard, 'jordan', 1200)
        journey.jordan_defaults = journey.saved(guard, child='jordan')
        require(journey.jordan_defaults == before, 'reminder-notifications:untouched-jordan-defaults')
        journey.select(guard, 'riley', DEFAULT_GRANT_SECONDS)
        journey.reminder(guard, 'open')
        journey.reminder(guard, 'language-de')
        journey.reminder(guard, 'save')
        require(journey.saved(guard) == {**before, 'language': 'de'},
                'reminder-notifications:saved-german-defaults')
        journey.ui.observe('kiosk-request-estimate')
        guard()
        return {'both_defaults': True, 'language': 'de'}

    @staticmethod
    def prepare_custom(journey, guard):
        journey.reminder(guard, 'open')
        journey.reminder(guard, 'delete-all')
        draft = journey.reminder(guard, 'create-final-warning')
        journey.reminder(guard, 'save')
        saved = journey.saved(guard)
        require(saved['records'] == draft['records'] and saved['language'] == 'de'
                and len(saved['records']) == 1, 'reminder-notifications:saved-custom-warning')
        journey.custom = deepcopy(saved['records'][0])
        require(journey.custom == {'id': journey.custom['id'], 'value': 15,
                    'unit': 'second', 'text': 'Save your game now'},
                'reminder-notifications:literal-custom-warning')
        for language in ('en', 'de'):
            journey.reminder(guard, 'open')
            journey.reminder(guard, 'language-' + language)
            journey.reminder(guard, 'save')
            require(journey.saved(guard) == {**saved, 'language': language},
                    'reminder-notifications:literal-across-language-switch')
        journey.select(guard, 'jordan', 1200)
        require(journey.saved(guard, child='jordan') == journey.jordan_defaults,
                'reminder-notifications:other-child-unchanged')
        journey.select(guard, 'riley')
        journey.ui.observe('kiosk-request-estimate')
        guard()
        return saved

    @staticmethod
    def disable_fullscreen(journey, guard):
        journey.reminder(guard, 'open')
        draft = journey.reminder(guard, 'fullscreen-false')
        journey.reminder(guard, 'save')
        saved = journey.saved(guard)
        require(saved == journey.preferences(draft) and saved['records'] == [journey.custom],
                'reminder-notifications:saved-fullscreen-disabled')
        journey.final_preferences = saved
        journey.ui.observe('kiosk-request-estimate')
        guard()
        return saved

    @staticmethod
    def save_final_preferences(journey, guard):
        require(journey.saved(guard) == journey.final_preferences,
                'reminder-notifications:custom-preserved')
        journey.select(guard, 'jordan', 1200)
        require(journey.saved(guard, child='jordan') == journey.jordan_defaults,
                'reminder-notifications:other-child-before-clear')
        journey.reminder(guard, 'open', 'jordan')
        journey.reminder(guard, 'delete-all', 'jordan')
        journey.reminder(guard, 'save', 'jordan')
        require(journey.saved(guard, child='jordan') == {**journey.jordan_defaults, 'records': []},
                'reminder-notifications:saved-empty')
        journey.select(guard, 'riley', SIGN_OUT_GRANT_SECONDS)
        journey.ui.observe('kiosk-request-estimate')
        guard()
        return journey.final_preferences

    @staticmethod
    def check_persistence(journey, guard):
        require(journey.reboot_observed and journey.saved(guard) == journey.final_preferences,
                'reminder-notifications:reboot-custom-persistence')
        journey.select(guard, 'jordan', 1200)
        require(journey.saved(guard, child='jordan') == {**journey.jordan_defaults, 'records': []},
                'reminder-notifications:reboot-empty-persistence')
        journey.select(guard, 'riley')
        journey.ui.observe('kiosk-request-estimate')
        guard()
        return {'custom_and_empty_retained': True}

    @staticmethod
    def observer(name):
        defaults = name in ('game', 'first')
        def observe(journey, guard):
            guard()
            journey.ui.natural_reminder_record = {
                'records': [DEFAULTS[1], DEFAULTS[0]] if defaults else [journey.custom],
                'language': 'en' if name == 'game' else 'de',
                'fullscreen': None if defaults else name == 'enabled',
                'close_previous_game': name == 'disabled'}
            result = journey.ui.observe('child-reminder-history-wait')['natural_reminder']
            guard()
            require(result['removed'] is True, 'reminder-notifications:lock-removal')
            initial = result['initial']
            for row, emission in zip(journey.ui.natural_reminder_record['records'], result['emissions'], strict=True):
                threshold = row['value'] * (60 if row['unit'] == 'minute' else 1)
                elapsed = [(emission['read_bounds'][0] - initial['read_bounds'][1]) / 1e9,
                           (emission['read_bounds'][1] - initial['read_bounds'][0]) / 1e9]
                require(initial['seconds'] - threshold - 2 <= elapsed[1]
                        and elapsed[0] < initial['seconds'] - threshold + 15
                        and emission['delivery_id'] not in journey.deliveries,
                        'reminder-notifications:natural-crossing-and-renewal')
                # Only the game-time story counts soft-app time; the rest count total time.
                require(emission['soft_app'] is (name == 'game'), 'reminder-notifications:time-until-lock')
                if name == 'game':
                    # The warning and the capsule project the same soft-app end.
                    end_ns = emission['read_bounds'][0] + emission['seconds'] * 1_000_000_000
                    require(journey.capsule_end_ns is not None
                            and abs(end_ns - journey.capsule_end_ns) <= SECONDS_MARGIN * 1_000_000_000,
                            'reminder-notifications:capsule-and-warning')
                journey.deliveries.add(emission['delivery_id'])
            if not defaults:
                require(result['visibility']['visible'] is (name == 'enabled')
                        and result['visibility']['game_usable_moves'] == 2,
                        'reminder-notifications:fullscreen-and-original-game')
            elapsed = [(result['lock_read_bounds'][0] - initial['read_bounds'][1]) / 1e9,
                       (result['lock_read_bounds'][1] - initial['read_bounds'][0]) / 1e9]
            require(initial['seconds'] - 2 <= elapsed[1] and elapsed[0] < initial['seconds'] + 15,
                    'reminder-notifications:original-natural-lock')
            return result
        return observe


def execute(recorder, context):
    from e2e_fixture_preparation import REMINDER_CALLER, REMINDER_SUBSETS
    context.fixture_subsets = REMINDER_SUBSETS
    context.fixture_caller = REMINDER_CALLER
    record_installed_journey(recorder, context, PLAN, timeout=9000,
                             journey_type=ReminderNotificationsJourney)


E2E_CASES = {'warnings-play-renewal-reboot': execute}
