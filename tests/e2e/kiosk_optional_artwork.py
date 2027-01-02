"""One missing scenery image, genuine approval and restored usable reentry."""
from confinement_usability import daily_station_setup
from installed_journey import JourneyPlan
from journey_blocks import (desktop_entry, plasma_leave, prefixed_stages, retained_parent_entry,
                            sddm_challenges, sddm_desktop, sddm_entries, sddm_station_entry)
from kiosk_approval import KioskApprovalJourney
from kiosk_approved_flow import approved_request
from kubuntu_sddm_sign_in import invoked
from request_flow import CHOICES, kiosk_choices, prepared_request, remembered_request


def plan(provider):
    plasma = provider != 'gdm'
    # Plasma starts the timer at approval. Allow time for Parent sign-in and
    # independent grant readback even if the guest pauses under load.
    choices = {**CHOICES, 'duration_seconds': 1200} if plasma else CHOICES
    returned = f'ui:{provider}-station-returned'
    reentry = remembered_request('open')
    if plasma:
        entry = sddm_desktop('parent', 'approved-parent', 'retained', provider=provider)
        leave = plasma_leave('parent', 'approved-leave')
        reentry = {**sddm_station_entry(provider=provider),
                   'open-request-tab': reentry['open-request-tab'],
                   'open-estimate': 'ui:kiosk-request-1200-soft-read'}
    else:
        entry = prefixed_stages('approved-parent', desktop_entry(
            'parent', source='gdm', entry='retained'))
        leave = {'approved-switch': 'system:parent-switch-user', 'approved-greeter': 'ui:gdm-returned'}
    screens = {
        **daily_station_setup(provider),
        **prepared_request(prefix='new', entry='open', initial='default', compact=not plasma, **choices),
        **approved_request(**choices, exit='automatic'), 'new-returned': returned,
        **entry,
        **prefixed_stages('approved-supplied', retained_parent_entry(
            source='same-user', desktop_observation=False)),
        'approved-balance': 'ui:time-explanation-refresh-read',
        **leave, **prefixed_stages('reentry', reentry),
        'reentry-exit': 'ui:kiosk-request-cancel', 'reentry-returned': returned,
    }
    return JourneyPlan(
        prefix='kiosk-optional-artwork',
        worker_mode=f'{provider}_kiosk_optional_artwork' if plasma else 'kiosk_optional_artwork',
        greeter_provider=provider, screen_tags=screens, kiosk_request=kiosk_choices(**choices),
        animated_backdrop=True,
        phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(screens, 'step-1'),
                next(iter(screens)): 'start'},
        invocations=invoked(screens) if plasma else tuple(
            stage for stage, operation in entry.items() if operation.startswith('ui:')),
        challenges=sddm_challenges(sddm_entries(screens)) if plasma else {
            'approved-parent': ('parent', 'approved-parent-recipient-qualified',
                                'approved-parent-recipient-rechecked')},
        stage_actions={'parent-desktop': 'keep-ssh-session'} if plasma else {},
        balance_checks={'time-explanation-read': 900},
        assertions_after={'new-estimate': 'missing-scenery-keeps-request-usable',
                          'approved-balance': 'genuine-approval-independent-time-access',
                          'reentry-open-estimate': 'normal-resources-usable-reentry'},
    )


class KioskOptionalArtworkJourney(KioskApprovalJourney):
    def check_settings(self, stage, observed):
        if stage == 'reentry-open-estimate':
            # REQUEST03/04 reads the complete usable form. The pre-approval
            # balance is no longer an operand for its post-approval estimate.
            # The independent grant comparison remains at approved-balance.
            observed.setdefault('comparison', {})['usable_reentry'] = True
            return
        super().check_settings(stage, observed)
