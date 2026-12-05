"""E2E-038: the desktop locks when soft-app time ends, and what follows the lock.

FLOW18 leaves the child playing with soft-app time running and total time
beyond it. The child opens other work, and the desktop locks when soft-app
time ends. Each case then takes one declared path from the lock.
"""
from dataclasses import replace

from accessible_ui import NAMED_CHILD_OPERATIONS, countdown_seconds
from countdown import CountdownSample
from daily_soft_profile import (PLAN as PROFILE_PLAN, SCREENS as PROFILE_SCREENS, SECONDS_MARGIN,
                                DailySoftProfileJourney, elapsed_interval, login_challenges)
from installed_journey import record_installed_journey
from journey_blocks import (allowance_selection, desktop_entry, desktop_return, fresh_desktop,
                            lock_challenge, lock_wrong_attempt, native_activity_entry,
                            native_activity_resume, native_blocked_app, native_usable_app,
                            prefixed_stages, retained_app_activities, retained_app_visit,
                            retained_parent_entry, station_entry)
from journey_checks import require_zero_grant
from kiosk_approved_flow import obtain_time
from native_fixtures import fixture_actions
from natural_expiry_observation import await_natural_expiry
from private_artifacts import require


APPROVED_SECONDS = 1200
EXPIRY_OPTIONS = dict(maximum_seconds=600, early_seconds=SECONDS_MARGIN, late_seconds=SECONDS_MARGIN)
PEER = retained_app_activities((('peer', 'other-child', 'fresh'),))
LOCK = {**native_activity_entry('allowed', child='child'),
        'natural-expiry': 'ui:child-countdown-present'}
GREETER = {'locked-return-greeter': 'system:child-return-greeter', 'locked-greeter': 'ui:gdm-returned'}
PEER_RETURN = retained_app_visit('peer-return', account='other-child', source='desktop', source_account='child')
CLOSED = {'restored-soft-closed': 'ui:overlay-native-policy-soft-closed'}
BLOCKED = {**prefixed_stages('blocked-hard', native_blocked_app('H', child='child')),
           **prefixed_stages('blocked-soft', native_blocked_app('S', child='child'))}
ALLOWED_RETURN = native_activity_resume('allowed-return', child='child')
FINAL = {'final-child-countdown': 'ui:child-countdown-present'}


def approved_time(prefix):
    """Read Approved time at the station, then cancel back to sign-in."""
    return {**prefixed_stages(prefix, station_entry()),
            f'{prefix}-child': 'ui:kiosk-request-child',
            f'{prefix}-tab': 'ui:kiosk-saved-tab-approved',
            f'{prefix}-read': 'ui:kiosk-saved-read',
            f'{prefix}-cancel': 'ui:kiosk-request-cancel',
            f'{prefix}-returned': 'ui:gdm-station-returned'}


def station_approval(*, allow_soft):
    """The game is still open, a new approval, then the retained child entry."""
    return {**approved_time('open'),
            **prefixed_stages('station', obtain_time(initial='observed', child='fixture-child',
                approver='fixture-parent', duration_seconds=APPROVED_SECONDS,
                allow_soft=allow_soft, exit='automatic')),
            **({} if allow_soft else approved_time('closed')),
            **prefixed_stages('kept', desktop_entry('child', source='gdm', entry='retained'))}


PARENT_EDIT = {**GREETER,
               **prefixed_stages('edit-parent', desktop_entry('parent', source='gdm', entry='retained')),
               **prefixed_stages('edit', retained_parent_entry(source='same-user', desktop_observation=False))}
RESTORED_CHILD = prefixed_stages('restored-child', desktop_entry(
    'child', source='desktop', entry='retained', source_account='parent'))


def case_plan(worker_mode, before_lock, action, results, *, logins=None, kiosk_request=None,
              activity_checks=None, activity_entries=None, match_checks=None):
    """One E2E-038 case: FLOW18, other work, the lock, the declared path, then Jordan."""
    step_2 = {**before_lock, **LOCK, **action}
    step_3 = {**results, **FINAL, **PEER_RETURN}
    screens = {**PEER, **PROFILE_SCREENS, **step_2, **step_3}
    logins = {'peer': 'other-child', 'peer-return': 'other-child', **(logins or {})}
    login_stages = {f'{prefix}-{stage}' for prefix, account in logins.items()
                    for stage in fresh_desktop(account)}
    return replace(PROFILE_PLAN,
        worker_mode=worker_mode, screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup',
                **{stage: phase for phase, group in (
                    ('step-1', {**PEER, **PROFILE_SCREENS}), ('step-2', step_2), ('step-3', step_3))
                   for stage in group},
                'peer-entry-guard': 'start', 'peer-installed-greeter': 'start'},
        advance_after={'positive-child-witness': 'step-2', list(step_2)[-1]: 'step-3'},
        invocations=tuple(stage for stage in screens if stage in PROFILE_PLAN.invocations
                          or stage in login_stages or stage in fresh_desktop('parent')
                          or stage == 'natural-expiry'),
        challenges={**PROFILE_PLAN.challenges,
                    'parent-login': ('parent', 'recipient-qualified', 'recipient-rechecked'),
                    **login_challenges(logins)},
        child_bindings={stage: 'child' for stage, tag in screens.items()
                        if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
        kiosk_request=kiosk_request,
        stage_actions={**PROFILE_PLAN.stage_actions, 'natural-expiry': 'natural-expiry'},
        match_checks={**PROFILE_PLAN.match_checks, **(match_checks or {})},
        activity_checks={'allowed-return-opened': ('allowed-capture', 'same'),
                         'peer-return-activity-opened': ('peer-activity-capture', 'same'),
                         **(activity_checks or {})},
        activity_entries={'natural-expiry': 'allowed-capture',
                          'peer-return-entry-guard': 'peer-activity-capture',
                          **(activity_entries or {})},
        assertions_after={'peer-return-activity-submitted': 'visible-result'},
    )


# A wrong password leaves the game open. At the station Approved time says
# so, the prompt shows one soft-app number, and the same game is still open.
APPROVE_WITH_GAMES_PLAN = case_plan('daily_soft_approve_with_games', {},
    {**prefixed_stages('locked', {**lock_challenge(account='child'), **lock_wrong_attempt('child')}),
     **GREETER, **station_approval(allow_soft=True)},
    {**native_activity_resume('kept-soft', child='child', binding='policy-soft'), **ALLOWED_RETURN},
    logins={'kept': 'child'}, kiosk_request=('child', 'parent', APPROVED_SECONDS, True),
    activity_checks={'kept-soft-opened': ('soft-capture', 'same')},
    activity_entries={'kept-entry-guard': 'soft-capture'})

# An approval without soft apps after the end closes the game itself.
APPROVE_WITHOUT_GAMES_PLAN = case_plan('daily_soft_approve_without_games', {},
    {**GREETER, **station_approval(allow_soft=False)},
    {**CLOSED, **prefixed_stages('blocked-soft', native_blocked_app('S', child='child')), **ALLOWED_RETURN},
    logins={'kept': 'child'}, kiosk_request=('child', 'parent', APPROVED_SECONDS, False),
    activity_checks={'restored-soft-closed': ('soft-capture', 'closed')},
    activity_entries={'kept-entry-guard': 'soft-capture'})

# Unlocking without new soft-app time closes the game; other work stays open.
UNLOCK_PLAN = case_plan('daily_soft_unlock', {},
    prefixed_stages('unlock', desktop_entry('child', source='locked', entry='lock')),
    {**CLOSED, **BLOCKED, **ALLOWED_RETURN},
    activity_checks={'restored-soft-closed': ('soft-capture', 'closed')},
    activity_entries={'unlock-entry-guard': 'soft-capture'})

# With no soft-blocked app open the desktop locks all the same. After the
# unlock other work is open and launches are blocked; a fresh sign-in too.
FRESH_LOGIN_PLAN = case_plan('daily_soft_fresh_login',
    {'soft-close': 'ui:overlay-native-soft-close', 'soft-closed': 'ui:overlay-native-soft-closed'},
    prefixed_stages('unlock', desktop_entry('child', source='locked', entry='lock')),
    {**prefixed_stages('unlocked-blocked-soft', native_blocked_app('S', child='child')), **ALLOWED_RETURN,
     **desktop_return('expired-child', account='child', action='logout'),
     **prefixed_stages('fresh-child', desktop_entry('child', source='gdm', entry='fresh')),
     **BLOCKED, **prefixed_stages('new-allowed', native_usable_app('command', child='child', role='A'))},
    logins={'fresh-child': 'child'},
    activity_entries={'unlock-entry-guard': 'allowed-capture'})

# The parent's saves are accepted once soft-app time has ended, while the
# one-time grant still runs. The child's later return closes the game.
ALLOWANCE_PLAN = case_plan('daily_soft_allowance_edit', {},
    {**PARENT_EDIT, **allowance_selection('raised', (15,)), **RESTORED_CHILD},
    {**CLOSED, **BLOCKED, **ALLOWED_RETURN}, logins={'edit-parent': 'parent', 'restored-child': 'child'},
    activity_checks={'restored-soft-closed': ('soft-capture', 'closed')},
    activity_entries={'restored-child-source-desktop': 'soft-capture'})

# Both toggle saves clear the grant without closing existing Soft work.
# Prove that work first, then close it normally for an independent new launch.
TOGGLE_PLAN = case_plan('daily_soft_toggle', {},
    {**PARENT_EDIT, 'limit-off': 'ui:parent-toggle-disabled', 'saved-off': 'ui:parent-save-disabled',
     'limit-on': 'ui:parent-toggle-enabled', 'saved-on': 'ui:parent-save-enabled',
     'cleared-balance': 'ui:time-explanation-refresh-read', **RESTORED_CHILD},
    {**native_activity_resume('restored-soft', child='child', binding='policy-soft'),
     'restored-soft-close': 'ui:overlay-native-soft-close',
     'restored-soft-closed': 'ui:overlay-native-soft-closed', **BLOCKED, **ALLOWED_RETURN},
    logins={'edit-parent': 'parent', 'restored-child': 'child'},
    activity_checks={'restored-soft-opened': ('soft-capture', 'same')})

APP_SAVE_PLAN = case_plan('daily_soft_app_save', {},
    {**PARENT_EDIT, 'app-save-apps': 'ui:parent-apps-page', 'app-save-open': 'ui:match-soft-open',
     'app-save-read': 'ui:match-soft-read', 'app-save-save': 'ui:match-soft-save',
     'app-save-row': 'ui:match-soft-row', **RESTORED_CHILD},
    {**CLOSED, **BLOCKED, **ALLOWED_RETURN}, logins={'edit-parent': 'parent', 'restored-child': 'child'},
    activity_checks={'restored-soft-closed': ('soft-capture', 'closed')},
    match_checks={stage: 'apps-saved-s-match' for stage in ('app-save-open', 'app-save-read', 'app-save-row')})

# Revoke clears the running grant, keeps daily time and closes blocked apps.
REVOKE_PLAN = case_plan('daily_soft_revoke', {},
    {**PARENT_EDIT, 'revoke-before': 'ui:time-explanation-refresh-read', 'revoke-open': 'ui:revoke-open',
     'revoke-confirm': 'ui:revoke-confirm', 'revoke-cleared': 'ui:time-explanation-refresh-read',
     **RESTORED_CHILD},
    {**CLOSED, **BLOCKED, **ALLOWED_RETURN}, logins={'edit-parent': 'parent', 'restored-child': 'child'},
    activity_checks={'restored-soft-closed': ('soft-capture', 'closed')})


class DailySoftExpiryJourney(DailySoftProfileJourney):
    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions if actions is not None else {
            **fixture_actions(include_refusal=False, profile='activity'),
            'natural-expiry': self.natural_expiry})
        self.expiry_sample = None
        self.approved = None
        self.peer_session = None
        self.revoke_balance = None

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        ui = observed.get('ui', {})
        if stage == 'peer-desktop-identity':
            self.peer_session = observed['system']['session_sha256']
        if stage == 'peer-return-entry-guard':
            require(self.peer_session is not None and
                    observed['system']['session_sha256'] == self.peer_session,
                    'daily-soft-expiry:peer-session-replaced')
        if stage == 'natural-expiry':
            # The panel counts soft-app time down to the lock, with time left for this step.
            sample = CountdownSample.from_ui(ui, boot_sha256=observed['boot_sha256'])
            low, high = elapsed_interval(self.witness.read_bounds, sample.read_bounds)
            change = self.witness.countdown.seconds - sample.countdown.seconds
            require(sample.boot_sha256 == self.witness.boot_sha256 and sample.countdown.seconds > 0
                    and low - SECONDS_MARGIN <= change <= high + SECONDS_MARGIN,
                    'daily-soft-expiry:soft-app-countdown')
            self.expiry_sample = sample
        if stage in ('open-read', 'closed-read'):
            # Before the approval the game is still open; an approval without
            # soft apps closes it, and soft blocked apps are not allowed.
            value = ui['saved_time']
            game_open = (value['hint'] or {}).get('wording') == 'game-open'
            require(value['child'] == 'fixture-child' and value['state'] == 'ready'
                    and value['soft_apps'] == {'seconds': 0, 'allowed': False}
                    and game_open == (stage == 'open-read'), 'daily-soft-expiry:approved-time')
            observed['comparison'] = {'game_open': game_open, 'soft_apps_allowed': False}
        if stage == 'station-approval-open':
            # One soft-app number with soft apps, none left without them.
            allowed = self.plan.kiosk_request[3]
            shown = ui['approval']['soft_app_seconds']
            require(shown == (APPROVED_SECONDS if allowed else 0), 'daily-soft-expiry:prompt-soft-app-time')
            observed['comparison'] = {'prompt_soft_app_seconds': shown}
        if stage == 'station-approval-success':
            self.approved = tuple(self.ui.read_bounds)
        if stage == 'edit-parent-retained':
            # The same Parent window; the balance read may have changed its page.
            window = self.windows.get('profile-window')
            require(window is not None and {
                key: value for key, value in ui['retained_parent'].items() if key != 'page'} == {
                key: value for key, value in window.items() if key != 'page'},
                'daily-soft-expiry:retained-parent-before-edit')
        if stage == 'cleared-balance':
            balance = ui['time_explanation']
            require_zero_grant(balance)
            require(balance['daily']['seconds'] > 0, 'daily-soft-expiry:toggle-daily-access')
            observed['comparison'] = {'grant_cleared': True, 'daily_access_positive': True}
        if stage == 'revoke-before':
            # Soft-app time has ended while the one-time grant still runs.
            balance = ui['time_explanation']
            require(balance['one_time']['seconds'] > 0 and balance['daily']['seconds'] > 0,
                    'daily-soft-expiry:grant-runs-after-soft-app-time')
            self.revoke_balance = balance
            observed['comparison'] = {'grant_running': True, 'daily_access_positive': True}
        if stage == 'revoke-cleared':
            balance = ui['time_explanation']
            require_zero_grant(balance)
            before = self.revoke_balance
            require(before is not None and balance['observed_monotonic_ns'] > before['observed_monotonic_ns']
                    and abs(balance['daily']['seconds'] - before['daily']['seconds'])
                        <= balance['daily']['precision_seconds'] + before['daily']['precision_seconds'],
                    'daily-soft-expiry:revoke-preserves-daily')
            observed['comparison'] = {'zero_grant': True, 'daily_access_positive': True, 'revoked': True}
        if stage == 'final-child-countdown':
            sample = CountdownSample.from_ui(ui, boot_sha256=observed['boot_sha256'])
            seconds = sample.countdown.seconds
            require(seconds > 0, 'daily-soft-expiry:positive-time-after-lock')
            if self.plan.kiosk_request is not None:
                require(self.approved is not None, 'daily-soft-expiry:missing-approval')
                low, high = elapsed_interval(self.approved, sample.read_bounds)
                if self.plan.kiosk_request[3]:
                    # Soft-app time is about the new minutes.
                    require(APPROVED_SECONDS - high - SECONDS_MARGIN <= seconds
                            <= APPROVED_SECONDS - low + SECONDS_MARGIN, 'daily-soft-expiry:new-soft-app-time')
                else:
                    # Total time, which includes the new minutes: without them
                    # it would be at least this much lower.
                    total, bounds = self.total
                    _, since_balance = elapsed_interval(bounds, sample.read_bounds)
                    require(countdown_seconds(sample.countdown.text)[0]
                            >= total - since_balance + APPROVED_SECONDS - SECONDS_MARGIN,
                            'daily-soft-expiry:total-includes-approval')
            observed['comparison'] = {'countdown_seconds': seconds}

    @staticmethod
    def natural_expiry(journey, guard):
        require(journey.expiry_sample is not None, 'daily-soft-expiry:missing-countdown')
        return await_natural_expiry(journey, guard, journey.expiry_sample,
                                    journey.activity_observations['allowed-capture'], **EXPIRY_OPTIONS)


PLANS = {'approve-with-games': APPROVE_WITH_GAMES_PLAN, 'unlock': UNLOCK_PLAN,
         'fresh-login': FRESH_LOGIN_PLAN, 'allowance-edit': ALLOWANCE_PLAN, 'toggle': TOGGLE_PLAN,
         'app-save': APP_SAVE_PLAN, 'revoke': REVOKE_PLAN, 'approve-without-games': APPROVE_WITHOUT_GAMES_PLAN}


def case(binding):
    def execute(recorder, context):
        from e2e_fixture_preparation import ACTIVITY_SUBSETS
        context.fixture_subsets = ACTIVITY_SUBSETS
        context.fixture_caller = 'E2E-038/' + binding
        record_installed_journey(recorder, context, PLANS[binding], timeout=3000,
                                 journey_type=DailySoftExpiryJourney)
    return execute


E2E_CASES = {binding: case(binding) for binding in PLANS}
