"""Case 269: pause and reuse a running grant at the kiosk without losing seconds."""

from accessible_ui import KIOSK_BOUND_OPERATIONS, NAMED_CHILD_OPERATIONS
from countdown import CountdownSample
from grant_only_profile import GrantOnlyProfileJourney
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, desktop_return, fresh_desktop, grant_only_time_profile,
                            prefixed_stages, retained_parent_entry, station_entry)
from kiosk_approved_flow import approved_request
from private_artifacts import require
from real_interval import interval_action
from saved_time_retained_unlock import (MINIMUM_RUNNING_SECONDS, SECONDS_MARGIN, TRANSFER_LEAD_SECONDS,
                                       check_game_time, elapsed_interval, elapsed_result)


GRANT_SECONDS = 1200
INITIAL_REQUEST = ('child', 'parent', GRANT_SECONDS, False)
STABLE_WAIT_SECONDS = 15
REST_OF_DAY = ('child', 'parent', 0, False)
DEADLINE_SAVED_SECONDS = 300
SAVE_BEFORE_DEADLINE = ('child', 'parent', DEADLINE_SAVED_SECONDS, False)
REQUEST_DURING_DEADLINE = ('child', 'parent', 900, False)


def approved_time(prefix):
    """Fresh station entry, the bound child and its Approved time page."""
    return {**prefixed_stages(prefix, station_entry()),
            f'{prefix}-child': 'ui:kiosk-request-child',
            f'{prefix}-tab': 'ui:kiosk-saved-tab-approved',
            f'{prefix}-read': 'ui:kiosk-saved-read'}


def leave_child(prefix):
    """Switch User from the child's desktop and keep its locked session."""
    return {f'{prefix}-switch-ready': 'ui:fresh-child-desktop',
            f'{prefix}-switch': 'system:child-switch-user',
            f'{prefix}-greeter': 'ui:gdm-returned',
            f'{prefix}-retained-locked': 'system:child-retained-locked'}


FIRST_PAUSE = {
    **grant_only_time_profile(source='gdm', entry='fresh', window='new',
        initial_enabled=False, revoke_first=False, duration_seconds=GRANT_SECONDS,
        request_initial='observed', balance_readback=False, allow_soft=False),
    **prefixed_stages('fresh', desktop_entry('child', source='gdm', entry='fresh')),
    **leave_child('first'),
    **approved_time('running'),
    'running-reread': 'ui:kiosk-saved-read',
    'pause-first': 'ui:kiosk-saved-pause',
    'paused-reread': 'ui:kiosk-saved-read',
    'paused-cancel': 'ui:kiosk-request-cancel',
    'paused-returned': 'ui:gdm-station-returned',
    'paused-retained-locked': 'system:child-retained-locked',
    **prefixed_stages('reuse', station_entry()),
    'other-before': 'ui:kiosk-saved-disabled',
    'reuse-child': 'ui:kiosk-request-child',
    'reuse-tab': 'ui:kiosk-saved-tab-approved',
    'reuse-read': 'ui:kiosk-saved-read',
}
TRANSFERS = {
    'use-first': 'ui:kiosk-saved-use',
    'use-first-returned': 'ui:gdm-station-returned',
    **prefixed_stages('retained', desktop_entry('child', source='gdm', entry='retained')),
    'first-countdown': 'ui:child-countdown-present',
    'first-identity': 'system:child-entry-same',
    **leave_child('again'),
    **approved_time('second'),
    'pause-second': 'ui:kiosk-saved-pause',
    'use-second': 'ui:kiosk-saved-use',
    'use-second-returned': 'ui:gdm-station-returned',
    **approved_time('third'),
    'pause-third': 'ui:kiosk-saved-pause',
}
REVOKE = {
    'third-cancel': 'ui:kiosk-request-cancel',
    'third-returned': 'ui:gdm-station-returned',
    **prefixed_stages('revoke-parent', desktop_entry('parent', source='gdm', entry='retained')),
    **prefixed_stages('revoke-entry', retained_parent_entry(source='same-user', desktop_observation=False)),
    'revoke-before': 'ui:revoke-balances',
    'revoke-open': 'ui:revoke-open',
    'revoke-confirm': 'ui:revoke-confirm',
    **desktop_return('revoke-leave', account='parent'),
    **prefixed_stages('revoked', station_entry()),
    'other-after': 'ui:kiosk-saved-disabled',
    'revoked-child': 'ui:kiosk-request-child',
    'revoked-tab': 'ui:kiosk-saved-tab-approved',
    'revoked-read': 'ui:kiosk-saved-read',
}
DEADLINE = {
    # Nothing is left after the revocation, so the card offers Request more time.
    'save-request-tab': 'ui:kiosk-saved-request-more',
    'save-new-choices': 'ui:kiosk-request-select',
    'save-new-estimate': 'ui:kiosk-request-estimate',
    **{f'save-approval-{stage}': f'ui:kiosk-saved-mate-{operation}' for stage, operation in (
        ('open', 'open'), ('qualified', 'qualified'), ('rechecked', 'rechecked'),
        ('success', 'submit-success'))},
    'deadline-saved-read': 'ui:kiosk-saved-read',
    'cancel-request-tab': 'ui:kiosk-saved-tab-request',
    'cancel-new-choices': 'ui:kiosk-request-select',
    'cancel-new-estimate': 'ui:kiosk-request-estimate',
    'cancel-cannot-save': 'ui:kiosk-saved-cannot-save',
    'cancel-prompt': 'ui:kiosk-mate-bound-cancel',
    'cancel-approved-tab': 'ui:kiosk-saved-tab-approved',
    'deadline-cancelled-read': 'ui:kiosk-saved-read',
    'final-request-tab': 'ui:kiosk-saved-tab-request',
    **prefixed_stages('final', {
        'new-choices': 'ui:kiosk-request-select', 'new-estimate': 'ui:kiosk-request-estimate',
        **approved_request(child='fixture-child', approver='fixture-parent', duration_seconds=0,
                           allow_soft=False, exit='automatic', explicit=True)}),
    **approved_time('deadline'),
    'deadline-explanation': 'ui:kiosk-saved-deadline-explanation',
    'deadline-request-tab': 'ui:kiosk-saved-tab-request',
    'deadline-new-choices': 'ui:kiosk-request-select',
    'deadline-new-read': 'ui:kiosk-request-read',
    'deadline-explanation-later': 'ui:kiosk-saved-deadline-later',
    'deadline-explanation-now': 'ui:kiosk-saved-deadline-now',
    'deadline-approved-tab': 'ui:kiosk-saved-tab-approved',
    'deadline-final-read': 'ui:kiosk-saved-read',
    'deadline-cancel': 'ui:kiosk-request-cancel',
    'deadline-returned': 'ui:gdm-station-returned',
    'deadline-retained-locked': 'system:child-retained-locked',
}
GROUPS = (FIRST_PAUSE, TRANSFERS, REVOKE, DEADLINE)
SCREENS = {stage: tag for screens in GROUPS for stage, tag in screens.items()}
LOGIN_STAGES = {*fresh_desktop('parent'), *prefixed_stages('fresh', fresh_desktop('child')),
                *prefixed_stages('retained', fresh_desktop('child')),
                *prefixed_stages('revoke-parent', fresh_desktop('parent'))}
PLAN = JourneyPlan(
    prefix='saved-time-kiosk-pause-reuse', worker_mode='saved_time_kiosk_pause_reuse',
    screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: f'step-{index}' for index, screens in enumerate(GROUPS, 1) for stage in screens},
            'installed-greeter': 'start'},
    advance_after={'reuse-read': 'step-2', 'pause-third': 'step-3', 'revoked-read': 'step-4'},
    stage_actions={'running-read': 'real-interval', 'pause-first': 'saved-wait'},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES),
    challenges={'parent-login': ('parent', 'recipient-qualified', 'recipient-rechecked'),
                'fresh': ('child', 'fresh-child-recipient-qualified', 'fresh-child-recipient-rechecked'),
                'retained': ('child', 'retained-child-recipient-qualified',
                             'retained-child-recipient-rechecked'),
                'revoke-parent': ('parent', 'revoke-parent-recipient-qualified',
                                  'revoke-parent-recipient-rechecked')},
    kiosk_request=REST_OF_DAY,
    kiosk_requests={
        **{stage: INITIAL_REQUEST for stage, tag in FIRST_PAUSE.items()
           if stage.startswith('profile-request-') and tag.removeprefix('ui:') in KIOSK_BOUND_OPERATIONS},
        **{stage: SAVE_BEFORE_DEADLINE for stage in DEADLINE if stage.startswith('save-')},
        **dict.fromkeys(('deadline-new-choices', 'deadline-new-read', 'deadline-explanation-later',
                         'deadline-explanation-now'), REQUEST_DURING_DEADLINE),
    },
    # Rest of the day must end well after the journey, not at a nearby midnight.
    ordinary_daytime=True,
    assertions_after={'reuse-read': 'pause-saves-stable-balance',
                      'pause-third': 'transfers-conserve-granted-seconds',
                      'other-after': 'other-child-unchanged',
                      'revoked-read': 'revoked-saved-time-unavailable',
                      'deadline-cancelled-read': 'deadline-cancel-preserves-saved-time',
                      'deadline-retained-locked': 'deadline-explanation-preserves-grant'},
)
RUNNING_READS = ('running-read', 'running-reread', 'second-read', 'third-read')
PAUSES = ('pause-first', 'pause-second', 'pause-third')
SAVED_READS = ('paused-reread', 'reuse-read')
SESSION_STAGES = ('first-retained-locked', 'paused-retained-locked', 'retained-entry-guard',
                  'first-identity', 'again-retained-locked', 'deadline-retained-locked')


class SavedTimeKioskPauseReuseJourney(GrantOnlyProfileJourney):
    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, grant_seconds=GRANT_SECONDS, actions={
            'real-interval': interval_action(2),
            'saved-wait': interval_action(STABLE_WAIT_SECONDS),
        } if actions is None else actions)
        self.retained_session = None
        self.running = None
        self.saved = None
        self.redemption = None
        self.other = None
        self.deadline = None
        self.transfers = []

    @staticmethod
    def check_balance(value, timer, seconds=None):
        """With zero daily time, Approved time shows the timer's own balance."""
        remaining = value['remaining_seconds']
        require(value['child'] == 'fixture-child' and value['timer_state'] == timer
                and (remaining == seconds if seconds is not None else remaining > 0)
                and value['state'] == ('empty' if timer == 'none' else 'ready')
                and value['actions']['use_saved'] is (timer == 'saved')
                and value['actions']['pause'] is (timer in ('fixed', 'deadline')),
                'saved-time:pause-reuse-balance')
        if timer in ('fixed', 'saved'):
            check_game_time(value, control='pause' if timer == 'fixed' else 'saved', wording='ordinary')
        else:
            check_game_time(value, control=None, wording=None)

    def redeemed(self, seconds, bounds):
        """Compare a later reading of a redeemed grant with its elapsed interval."""
        low, high = elapsed_interval(self.redemption, bounds, maximum_seconds=GRANT_SECONDS)
        deduction = self.saved - seconds
        require(0 < seconds and low - SECONDS_MARGIN <= deduction <= high + SECONDS_MARGIN,
                'saved-time:redeemed-interval')
        return {'deducted_seconds': deduction, 'elapsed_interval_seconds': elapsed_result(low, high)}

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        system = observed.get('system', {})
        if stage == 'first-retained-locked':
            self.retained_session = system['session_sha256']
        if stage in SESSION_STAGES:
            require(system['session_sha256'] == self.retained_session, 'saved-time:retained-session-replaced')

        ui = observed.get('ui', {})
        value = ui.get('saved_time')
        if stage in RUNNING_READS:
            self.check_balance(value, 'fixed')
            seconds = value['remaining_seconds']
            require(MINIMUM_RUNNING_SECONDS <= seconds <= GRANT_SECONDS, 'saved-time:running-grant')
            if stage == 'running-reread':
                before, bounds = self.running
                low, high = elapsed_interval(bounds, self.ui.read_bounds)
                decrease = before - seconds
                require(0 < decrease and low - SECONDS_MARGIN <= decrease <= high + SECONDS_MARGIN,
                        'saved-time:running-decrease')
                observed['comparison'] = {'decrease_seconds': decrease,
                                          'elapsed_interval_seconds': elapsed_result(low, high)}
            elif stage != 'running-read':
                observed['comparison'] = self.redeemed(seconds, self.ui.read_bounds)
            self.running = (seconds, self.ui.read_bounds)
        elif stage in PAUSES:
            # No parent prompt is accepted while waiting; the page shows saved time only.
            after = value['time']
            saved = after['remaining_seconds']
            self.check_balance(after, 'saved')
            before, bounds = self.running
            low, high = elapsed_interval(bounds, self.ui.read_bounds)
            low += TRANSFER_LEAD_SECONDS
            high += TRANSFER_LEAD_SECONDS
            require(value['paused'] is True and 0 < saved
                    and before - high - SECONDS_MARGIN <= saved <= before - low + SECONDS_MARGIN,
                    'saved-time:pause-conservation')
            self.saved = saved
            self.transfers.append({'stage': stage, 'running_seconds': before, 'saved_seconds': saved})
            observed['comparison'] = {'saved_seconds': saved, 'running_before_seconds': before,
                                      'elapsed_interval_seconds': elapsed_result(low, high),
                                      **({'transfers': list(self.transfers)} if stage == 'pause-third' else {})}
        elif stage in SAVED_READS:
            self.check_balance(value, 'saved', self.saved)
        elif stage in ('use-first', 'use-second'):
            require(value['used'] is True and value['remaining_seconds'] == self.saved,
                    'saved-time:wrong-redemption-balance')
            self.redemption = self.ui.read_bounds
        elif stage == 'first-countdown':
            current = CountdownSample.from_ui(ui, boot_sha256=observed['boot_sha256'])
            observed['comparison'] = self.redeemed(current.countdown.seconds, current.read_bounds)
        elif stage in ('other-before', 'other-after'):
            other = ui['saved_time']
            if stage == 'other-before':
                self.other = other
            else:
                require(other == self.other, 'saved-time:other-child-changed')
        elif stage == 'revoke-before':
            # Only saved time remains: no running grant and no daily time.
            balances = ui['revoke_cancel']['balances']
            require(balances['daily']['seconds'] == 0
                    and all(abs(balances[key]['seconds'] - self.saved) < balances[key]['precision_seconds']
                            for key in ('one_time', 'total')),
                    'saved-time:revoke-saved-balance')
        elif stage == 'revoked-read':
            self.check_balance(value, 'none', 0)
        elif stage in ('deadline-saved-read', 'deadline-cancelled-read'):
            self.check_balance(value, 'saved', DEADLINE_SAVED_SECONDS)
        elif stage == 'cancel-cannot-save':
            require(value['explanation'] == 'cannot-save', 'saved-time:cannot-save-rest-of-day')
        elif stage == 'cancel-prompt':
            require(ui['mate']['cancelled'] and ui['mate']['duration_seconds'] == 0,
                    'saved-time:rest-of-day-cancel')
        elif stage == 'final-new-estimate':
            choice = ui['valid_choice']['request']
            require(choice['child'] == 'fixture-child' and choice['approver'] == 'fixture-parent'
                    and choice['duration_seconds'] == 0 and choice['allow_soft'] is False,
                    'saved-time:rest-of-day-request')
        elif stage == 'deadline-read':
            self.check_balance(value, 'deadline')
            self.deadline = value['deadline']
        elif stage == 'deadline-explanation':
            for sample in (value['before'], value['after']):
                self.check_balance(sample, 'deadline')
                require(sample['deadline'] == self.deadline, 'saved-time:pause-changed-deadline')
        elif stage in ('deadline-explanation-later', 'deadline-explanation-now'):
            require(value['explanation'] == 'midnight', 'saved-time:request-during-deadline')
        elif stage == 'deadline-final-read':
            self.check_balance(value, 'deadline')
            require(value['deadline'] == self.deadline, 'saved-time:request-changed-deadline')
            observed['comparison'] = {'before': self.deadline, 'after': value['deadline']}


def execute(recorder, context):
    record_installed_journey(recorder, context, PLAN, timeout=2700,
                             journey_type=SavedTimeKioskPauseReuseJourney)


E2E_CASES = {'saved-time-kiosk-pause-reuse': execute}
