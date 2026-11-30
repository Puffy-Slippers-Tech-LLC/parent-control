"""Case 270: pause from the child overlay, then use the saved time at the kiosk."""

from accessible_ui import NAMED_CHILD_OPERATIONS
from countdown import CountdownSample
from grant_only_profile import GrantOnlyProfileJourney
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import (desktop_entry, fresh_desktop, grant_only_time_profile, overlay_entry,
                            prefixed_stages, station_entry)
from private_artifacts import require
from real_interval import interval_action
from request_flow import approval_and_return
from saved_time_retained_unlock import SECONDS_MARGIN, TRANSFER_LEAD_SECONDS, elapsed_interval, elapsed_result


KIOSK_GRANT_SECONDS = 480
OVERLAY_SECONDS = 300
OVERLAY_REQUEST = ('child', 'parent', OVERLAY_SECONDS, False)
MAXIMUM_SECONDS = KIOSK_GRANT_SECONDS + OVERLAY_SECONDS
# Reveal the lock only after the paused grant's five-second transfer boundary.
SHIELD_WAIT_SECONDS = 10
REDEMPTION_MAXIMUM_SECONDS = 600

APPROVE = {
    **grant_only_time_profile(source='gdm', entry='fresh', window='new',
        initial_enabled=False, revoke_first=False, duration_seconds=KIOSK_GRANT_SECONDS,
        request_initial='default', balance_readback=False),
    **prefixed_stages('fresh', desktop_entry('child', source='gdm', entry='fresh')),
    **approval_and_return(prefix='new', entry='new', child='fixture-child', approver='fixture-parent',
                          duration_seconds=OVERLAY_SECONDS, allow_soft=False),
}
OVERLAY_ENTRY = overlay_entry('saved', 'command', form_operation='request-overlay-riley-ready')
PAUSE = {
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
    **prefixed_stages('station', station_entry()),
    'station-child': 'ui:kiosk-request-child',
    'station-tab': 'ui:kiosk-saved-tab-approved',
    'station-read': 'ui:kiosk-saved-read',
    'use-saved': 'ui:kiosk-saved-use',
    'use-returned': 'ui:gdm-station-returned',
}
UNLOCK = {
    **prefixed_stages('retained', desktop_entry('child', source='gdm', entry='retained')),
    'redeemed-countdown': 'ui:child-countdown-present',
    'redeemed-identity': 'system:child-entry-same',
}
GROUPS = (APPROVE, PAUSE, STATION, UNLOCK)
SCREENS = {stage: tag for screens in GROUPS for stage, tag in screens.items()}
LOGIN_STAGES = {*fresh_desktop('parent'), *prefixed_stages('fresh', fresh_desktop('child')),
                *prefixed_stages('retained', fresh_desktop('child'))}
PLAN = JourneyPlan(
    prefix='saved-time-overlay-pause', worker_mode='saved_time_overlay_pause', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: f'step-{index}' for index, screens in enumerate(GROUPS, 1) for stage in screens},
            'installed-greeter': 'start'},
    advance_after={'countdown': 'step-2', 'pause-confirmed': 'step-3', 'use-returned': 'step-4'},
    stage_actions={'pause-confirmed': 'shield-wait'},
    child_bindings={stage: 'child' for stage, tag in SCREENS.items()
                    if tag.removeprefix('ui:') in NAMED_CHILD_OPERATIONS},
    invocations=tuple(stage for stage in SCREENS if stage in LOGIN_STAGES or stage in OVERLAY_ENTRY),
    challenges={'parent-login': ('parent', 'recipient-qualified', 'recipient-rechecked'),
                'fresh': ('child', 'fresh-child-recipient-qualified', 'fresh-child-recipient-rechecked'),
                'retained': ('child', 'retained-child-recipient-qualified',
                             'retained-child-recipient-rechecked')},
    # The station selects the same child; both surfaces share one binding.
    overlay_request=OVERLAY_REQUEST, kiosk_request=OVERLAY_REQUEST,
    assertions_after={'countdown': 'overlay-approval-applies',
                      'cancel-unlocked': 'approved-time-action-result',
                      'shield-time-denied': 'lock-follows-pause',
                      'station-read': 'saved-balance-conserved',
                      'redeemed-identity': 'later-time-result'},
)
# The child's one desktop, identified while unlocked and compared at each later entry.
SESSION_STAGES = ('shield-entry-guard', 'shield-retained-locked', 'retained-entry-guard',
                  'redeemed-identity')


class SavedTimeOverlayPauseJourney(GrantOnlyProfileJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan, grant_seconds=KIOSK_GRANT_SECONDS, actions={
            'shield-wait': interval_action(SHIELD_WAIT_SECONDS),
        } if actions is None else actions)
        self.session = None
        self.running = None
        self.expected_saved = None
        self.saved = None
        self.redemption = None

    @staticmethod
    def check_running(value):
        """A running overlay grant at zero daily time, with nothing saved."""
        require(value['child'] == 'fixture-child' and value['state'] == 'ready'
                and value['timer_state'] == 'fixed'
                and 0 < value['remaining_seconds'] <= MAXIMUM_SECONDS
                and value['actions']['pause'] and not value['actions']['use_saved'],
                'saved-time:overlay-running-grant')
        return value['remaining_seconds']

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
                    and OVERLAY_SECONDS < estimate['seconds'] <= MAXIMUM_SECONDS,
                    'saved-time:overlay-approval-estimate')
        elif stage == 'countdown':
            current = CountdownSample.from_ui(ui, boot_sha256=observed['boot_sha256'])
            require(OVERLAY_SECONDS < current.countdown.seconds <= MAXIMUM_SECONDS,
                    'saved-time:overlay-approval-countdown')
        elif stage == 'running-read':
            self.running = (self.check_running(value), self.ui.read_bounds)
        elif stage in ('pause-cancelled', 'pause-reopen'):
            if stage == 'pause-cancelled':
                # Cancel returns the full running-timer observation.
                require(value['cancelled'] is True, 'saved-time:overlay-cancel')
                seconds = self.check_running(value['time'])
            else:
                # Opening the guarded confirmation returns its sampled balance.
                require(value['confirmation'] == 'pause-and-lock', 'saved-time:overlay-pause-reopen')
                seconds = value['remaining_seconds']
            before, bounds = self.running
            low, high = elapsed_interval(bounds, self.ui.read_bounds, maximum_seconds=MAXIMUM_SECONDS)
            decrease = before - seconds
            require(0 < seconds <= MAXIMUM_SECONDS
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
            observed['comparison'] = {'running_before_seconds': before,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}
        elif stage == 'station-read':
            saved = value['remaining_seconds']
            low, high = self.expected_saved
            require(value['child'] == 'fixture-child' and value['state'] == 'ready'
                    and value['timer_state'] == 'saved' and 0 < saved and low <= saved <= high
                    and value['actions']['use_saved'] and not value['actions']['pause'],
                    'saved-time:overlay-pause-conservation')
            self.saved = saved
            observed['comparison'] = {'saved_seconds': saved, 'expected_saved_seconds': [low, high]}
        elif stage == 'use-saved':
            require(value['used'] is True and value['remaining_seconds'] == self.saved,
                    'saved-time:wrong-redemption-balance')
            self.redemption = self.ui.read_bounds
        elif stage == 'redeemed-countdown':
            current = CountdownSample.from_ui(ui, boot_sha256=observed['boot_sha256'])
            low, high = elapsed_interval(self.redemption, current.read_bounds,
                                         maximum_seconds=REDEMPTION_MAXIMUM_SECONDS)
            seconds = current.countdown.seconds
            deduction = self.saved - seconds
            require(0 < seconds and 0 < deduction
                    and low - SECONDS_MARGIN <= deduction <= high + SECONDS_MARGIN,
                    'saved-time:redemption-countdown')
            observed['comparison'] = {'deducted_seconds': deduction,
                                      'elapsed_interval_seconds': elapsed_result(low, high)}


def execute(recorder, context):
    record_installed_journey(recorder, context, PLAN, timeout=2700,
                             journey_type=SavedTimeOverlayPauseJourney)


E2E_CASES = {'saved-time-overlay-pause': execute}
