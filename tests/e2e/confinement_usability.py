"""Short public entry/rejection/Cancel/approval/reentry confinement gate."""
from approval_flow import rejected_request
from installed_journey import JourneyPlan
from journey_blocks import (desktop_entry, fresh_desktop, parent_management, plasma_leave,
                            prefixed_stages, retained_parent_entry, sddm_challenges, sddm_desktop,
                            sddm_entries, sddm_station_entry, station_entry)
from kiosk_approval import KioskApprovalJourney
from kiosk_approved_flow import approved_request
from kubuntu_sddm_sign_in import PARENT_COMMANDS, invoked
from private_artifacts import require
from request_flow import (CHOICES, continued_request, daily_station_entry, kiosk_choices,
                          prepared_request)
from ui_observations import SettingsObservation


def daily_station_setup(provider):
    """Set the daily allowance in Parent and enter through the active greeter."""
    setup = daily_station_entry()
    if provider == 'gdm':
        return {**fresh_desktop('parent'), **parent_management(), **setup}
    allowance = {stage: setup[stage] for stage in (
        'limit-enabled', 'save-enabled', 'allowance-15-select', 'allowance-15-read', 'time-explanation-read')}
    return {
        **sddm_desktop('parent', 'parent', 'fresh', provider=provider),
        **parent_management(), 'parent-command': PARENT_COMMANDS[provider],
        **allowance, **plasma_leave('parent', 'setup-parent'),
        **prefixed_stages('setup', sddm_station_entry(provider=provider)),
    }


def plan(provider):
    plasma = provider != 'gdm'
    returned = f'ui:{provider}-station-returned'
    # Plasma starts the fixed timer at approval. Leave room for the independent
    # Parent read, another station visit and revocation on a slow guest.
    approval = {**CHOICES, 'duration_seconds': 1200} if plasma else CHOICES
    station = sddm_station_entry(provider=provider) if plasma else station_entry('cancel-')
    parent_returns = ('rejection-parent', 'cancel-parent', 'approved-parent', 'restore-parent')
    entries = {
        prefix: sddm_desktop('parent', prefix, 'retained', provider=provider) if plasma else
        prefixed_stages(prefix, desktop_entry('parent', source='gdm', entry='retained'))
        for prefix in parent_returns
    }
    retained = retained_parent_entry(source='same-user', desktop_observation=False)
    screens = daily_station_setup(provider)

    def leave_parent(prefix):
        if plasma:
            return plasma_leave('parent', prefix + '-leave')
        return {prefix + '-switch': 'system:parent-switch-user', prefix + '-greeter': 'ui:gdm-returned'}

    remembered = {**station, 'open-request-tab': 'ui:kiosk-saved-tab-request',
                  'open-estimate': 'ui:kiosk-valid-fraction-soft-read'}
    for outcome in ('rejection', 'cancel'):
        request = (prepared_request(prefix='open', entry='open', initial='default', compact=True, **CHOICES)
                   if outcome == 'rejection' else remembered)
        screens.update(prefixed_stages(outcome, {
            **request, **rejected_request(outcome=outcome, **CHOICES),
            'exit': 'ui:kiosk-request-cancel', 'returned': returned}))
        screens.update({
            **entries[outcome + '-parent'],
            **prefixed_stages(outcome + '-supplied', retained),
            outcome + '-balance': 'ui:time-explanation-reach-read',
            **leave_parent(outcome),
        })
    approval_request = (continued_request(surface='kiosk', initial_seconds=75, duration_seconds=1200)
                        if plasma else {'new-estimate': 'ui:kiosk-valid-fraction-soft-read'})
    screens.update({
        **station,
        'new-request-tab': 'ui:kiosk-saved-tab-request',
        **approval_request,
        **approved_request(**approval, exit='automatic'),
        'new-returned': returned,
        **entries['approved-parent'],
        **prefixed_stages('approved-supplied', retained),
        # Reload through the public selector; retained Parent may still show G=0.
        'approved-balance': 'ui:time-explanation-refresh-read',
        **leave_parent('approved'),
        **prefixed_stages('reentry', remembered),
        'reentry-open-estimate': approval_request['new-estimate'],
        'reentry-exit': 'ui:kiosk-request-cancel', 'reentry-returned': returned,
        **entries['restore-parent'],
        **prefixed_stages('restore-supplied', retained),
        'revoke-open': 'ui:revoke-open', 'revoke-warning': 'ui:revoke-warning',
        'revoke-confirm': 'ui:revoke-confirm', 'revoked-balance': 'ui:revoke-cleared-balances',
        'restore-allowance': 'ui:time-explanation-zero-read',
        'restore-disabled': 'ui:parent-toggle-disabled', 'restore-saved': 'ui:parent-save-disabled',
        'restore-settings': 'ui:parent-toggle-disabled-settings',
        'restore-balance': 'ui:time-explanation-reach-read',
    })
    entry_stages = {stage for fragment in entries.values() for stage in fragment}
    return JourneyPlan(
        prefix='confinement-usability',
        worker_mode=f'{provider}_confinement_usability' if plasma else 'confinement_usability',
        greeter_provider=provider, screen_tags=screens,
        kiosk_request=kiosk_choices(**CHOICES),
        phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(screens, 'step-1'),
                next(iter(screens)): 'start'},
        invocations=invoked(screens) if plasma else tuple(
            stage for stage in screens if stage in entry_stages and screens[stage].startswith('ui:')),
        challenges=sddm_challenges(sddm_entries(screens)) if plasma else {
            prefix: ('parent', prefix + '-recipient-qualified', prefix + '-recipient-rechecked')
            for prefix in parent_returns},
        stage_actions={'parent-desktop': 'keep-ssh-session'} if plasma else {},
        settings_checks={
            'parent-selected': SettingsObservation('fixture-child', False, ('0 minutes',)),
            'restore-settings': SettingsObservation('fixture-child', False, ('0 minutes',))},
        balance_checks={'time-explanation-read': 900, 'rejection-balance': 900,
                        'cancel-balance': 900, 'restore-allowance': 0, 'restore-balance': 0},
        request_checks={outcome + '-flow-preserved': (outcome + '-flow-before',
            'confinement-usability:changed-negative-choices', 'preserved_choices')
            for outcome in ('rejection', 'cancel')},
        assertions_after={
            'rejection-balance': 'wrong-password-grants-nothing',
            'cancel-balance': 'independent-cancel-grants-nothing',
            'approved-balance': 'genuine-approval-independent-grant',
            'reentry-open-estimate': 'fresh-passwordless-usable-request',
            'restore-balance': 'public-settings-and-grant-restored'},
    )


PLAN = plan('gdm')


class ConfinementUsabilityJourney(KioskApprovalJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        super().__init__(context, progress, plan, actions=actions)

    def check_settings(self, stage, observed):
        if stage == 'reentry-open-estimate':
            # REQUEST03/04 already checks the complete usable form.
            # Parent refreshes time status every 30 seconds; its displayed
            # active grant is not a timestamped fresh operand for a second
            # estimate calculation. The required approval comparison
            # remains at approved-balance, before this fresh entry.
            observed.setdefault('comparison', {})['usable_reentry'] = True
            return
        super().check_settings(stage, observed)
        if stage in self.plan.balance_checks:
            require(observed['ui']['time_explanation']['one_time']['seconds'] == 0,
                    'confinement-usability:unexpected-grant')
