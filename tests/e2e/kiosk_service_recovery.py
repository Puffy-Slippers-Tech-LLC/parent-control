"""One owned broker outage, safe exit and fresh genuine request after recovery."""
from installed_journey import JourneyPlan
from journey_blocks import (desktop_entry, fresh_desktop, parent_management, plasma_leave,
                            prefixed_stages, retained_parent_entry, sddm_challenges, sddm_desktop,
                            sddm_entries, sddm_station_entry, station_entry)
from kiosk_approval import KioskApprovalJourney
from kiosk_approved_flow import approved_request
from kiosk_feedback_confinement import BrokerOutage
from kubuntu_sddm_sign_in import PARENT_COMMANDS, invoked
from private_artifacts import require
from request_flow import CHOICES, daily_station_entry, kiosk_choices, prepared_request


FRACTION_REQUEST = {
    'new-duration': 'ui:kiosk-valid-custom-open',
    **{'new-text-' + action: 'ui:text-kiosk-fraction-' + action
       for action in ('focus', 'selected', 'read')},
    'new-apps': 'ui:kiosk-valid-fraction-soft-select',
    'new-estimate': 'ui:kiosk-valid-fraction-soft-read',
}


def recovery_plan(provider='gdm', *, agent=False):
    plasma = provider != 'gdm'
    returned = f'ui:{provider}-station-returned'
    management = parent_management()
    retained = retained_parent_entry(source='same-user', desktop_observation=False)
    entries = {
        name: sddm_desktop('parent', name, 'retained', provider=provider) if plasma else
        prefixed_stages(name, desktop_entry('parent', source='gdm', entry='retained'))
        for name in ('outage-parent', 'approved-parent')
    }
    daily = daily_station_entry()
    setup = {stage: daily[stage] for stage in (
        'limit-enabled', 'save-enabled', 'allowance-15-select', 'allowance-15-read', 'time-explanation-read')}
    if not plasma or not agent:
        # Close Parent before stopping the broker so only the station can report the outage.
        setup['setup-parent-closed'] = 'ui:parent-search-closed'
    if plasma:
        initial = sddm_desktop('parent', 'parent', 'fresh', provider=provider)
        management['parent-command'] = PARENT_COMMANDS[provider]
        station = sddm_station_entry(provider=provider)
        setup.update(plasma_leave('parent', 'setup-parent'))
        setup.update(prefixed_stages('setup', station))
        leave = plasma_leave('parent', 'outage-leave')
    else:
        initial = fresh_desktop('parent')
        setup.update({'switch-user': daily['switch-user'], 'gdm-switched': daily['gdm-switched'],
                      **station_entry()})
        station = station_entry('cancel-')
        leave = {'outage-switch': 'system:parent-switch-user', 'outage-greeter': 'ui:gdm-returned'}

    # The Plasma station starts the grant immediately. Give Parent time to
    # return and read it, even when the guest pauses under load.
    approval = {**CHOICES, 'duration_seconds': 1200} if plasma else CHOICES
    retry = (prepared_request(prefix='new', entry='open', initial='observed', **approval)
             if plasma else FRACTION_REQUEST)
    screens = {
        **initial, **management, **setup,
        'request-form': 'ui:kiosk-request-form',
        'child-selected': 'ui:kiosk-child-select',
        'approver-selected': 'ui:kiosk-approver-select',
        'selections-read': 'ui:kiosk-enabled-form',
        **(prefixed_stages('fault', FRACTION_REQUEST) if agent else {}),
        **({'agent-prompt-open': 'ui:kiosk-mate-open'} if agent else {}),
        'kiosk-diagnostic-error': 'ui:kiosk-agent-refused' if agent else 'ui:kiosk-diagnostic-error',
        'kiosk-diagnostic-exit': 'ui:kiosk-request-cancel' if agent else 'ui:kiosk-diagnostic-exit',
        'outage-returned': returned,
        **entries['outage-parent'],
        **prefixed_stages('outage-supplied', retained if plasma and agent else management),
        'outage-balance': 'ui:time-explanation-reach-read',
        **leave, **station,
        'new-request-tab': 'ui:kiosk-saved-tab-request',
        **retry,
        **approved_request(**approval, exit='automatic', explicit=plasma),
        'new-returned': returned,
        **entries['approved-parent'],
        **prefixed_stages('approved-supplied', retained),
        # Reload the retained Parent window before comparing the new grant.
        'approved-balance': 'ui:time-explanation-refresh-read',
    }
    entry_stages = {stage for entry in entries.values() for stage in entry}
    mode = 'kiosk_agent_recovery' if agent else 'kiosk_service_recovery'
    assertions = {
        'kiosk-diagnostic-error': 'unavailable-request-grants-nothing',
        'outage-returned': 'safe-exit-and-owned-service-restoration',
        'outage-balance': 'restored-parent-confirms-no-grant',
        'approved-balance': 'fresh-approval-issues-exact-single-grant',
    }
    if agent:
        assertions.update({
            'agent-prompt-open': 'real-agent-stopped-before-any-password',
            'kiosk-diagnostic-error': 'agent-loss-denies-without-grant-and-station-remains-usable',
            'outage-returned': 'safe-station-exit-after-agent-restoration',
        })
    return JourneyPlan(
        prefix='kiosk-service-recovery', worker_mode=f'{provider}_{mode}' if plasma else mode,
        greeter_provider=provider, screen_tags=screens, kiosk_request=kiosk_choices(**approval),
        phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(screens, 'step-1'),
                next(iter(screens)): 'start'},
        invocations=invoked(screens) if plasma else tuple(
            stage for stage in screens if stage in entry_stages and screens[stage].startswith('ui:')),
        challenges=sddm_challenges(sddm_entries(screens)) if plasma else {
            name: ('parent', name + '-recipient-qualified', name + '-recipient-rechecked') for name in entries},
        stage_actions={'parent-desktop': 'keep-ssh-session'} if plasma else {},
        balance_checks={'time-explanation-read': 900, 'outage-balance': 900},
        assertions_after=assertions,
    )


class KioskServiceRecoveryJourney(BrokerOutage, KioskApprovalJourney):
    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan=plan, actions=actions)
        self.fault_pending = False

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage in self.plan.balance_checks:
            require(observed['ui']['time_explanation']['one_time']['seconds'] == 0,
                    'kiosk-service-recovery:unexpected-grant')

    def check_request(self, stage, observed):
        super().check_request(stage, observed)
        if stage == 'selections-read':
            # Rest of day avoids a periodic estimate request racing the single
            # intended submission. The public operation reads its midnight estimate.
            observed['outage_choices'] = self.ui.observe('kiosk-valid-rest-select')
            observed['engineering_fault'] = self.begin_fault()
            require(observed['engineering_fault'] == {
                'broker_unavailable': True, 'runtime_mask_owned': True},
                'kiosk-service-recovery:fault-response')
        elif stage == 'kiosk-diagnostic-error':
            observed['engineering_no_grant'] = self.engineering('no-grant')
            require(observed['engineering_no_grant'] == {
                'broker_unavailable': True, 'no_grant': True},
                'kiosk-service-recovery:grant-response')
        elif stage == 'outage-returned':
            observed['engineering_recovery'] = self.restore_fault()
