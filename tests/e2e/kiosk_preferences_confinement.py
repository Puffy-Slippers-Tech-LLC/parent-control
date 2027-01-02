"""Engineering qualification of exposed kiosk Preferences restrictions."""

import json

from installed_journey import JourneyPlan
from journey_blocks import (fresh_desktop, parent_management, plasma_leave, sddm_challenges,
                            sddm_desktop, sddm_entries, sddm_station_entry, station_entry)
from kubuntu_sddm_sign_in import PARENT_COMMANDS, invoked
from request_flow import prepared_request
from request_composition import KioskRequestJourney
import system_runner as system


def plan(provider):
    plasma = provider != 'gdm'
    if plasma:
        parent = sddm_desktop('parent', 'parent', 'fresh', provider=provider)
        management = {**parent_management(), 'parent-command': PARENT_COMMANDS[provider]}
        station = {**plasma_leave('parent', 'parent-leave'), **sddm_station_entry(provider=provider)}
    else:
        parent = fresh_desktop('parent')
        management = parent_management()
        station = {'switch-user': 'system:parent-switch-user', 'gdm-switched': 'ui:gdm-returned',
                   **station_entry()}
    screens = {
        **parent, **management,
        'allowance-configured': 'ui:time-explanation-setup-thirty-read',
        **station,
        **prepared_request(prefix='open', entry='open', initial='default',
                           child='fixture-child', approver='fixture-parent',
                           duration_seconds=75, allow_soft=True),
        'preferences-confined': 'ui:kiosk-preferences-confinement',
        'form-returned': 'ui:kiosk-valid-fraction-soft-read',
        'cancel': 'ui:kiosk-request-cancel',
        'returned': f'ui:{provider}-station-returned',
    }
    return JourneyPlan(
        prefix='kiosk-preferences-confinement',
        worker_mode=f'{provider}_kiosk_preferences_confinement' if plasma else 'kiosk_preferences_confinement',
        greeter_provider=provider, screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup',
                **dict.fromkeys(screens, 'step-1'), next(iter(screens)): 'start',
                'preferences-confined': 'step-2',
                **dict.fromkeys(('form-returned', 'cancel', 'returned'), 'step-3')},
        invocations=invoked(screens) if plasma else (),
        challenges=sddm_challenges(sddm_entries(screens)) if plasma else {},
        stage_actions={'parent-desktop': 'keep-ssh-session'} if plasma else {},
        advance_after={'open-estimate': 'step-2', 'preferences-confined': 'step-3'},
        balance_checks={'allowance-configured': 1800},
        request_checks={'form-returned': (
            'open-estimate', 'kiosk-preferences:changed-form', 'unchanged_form')},
    )


class KioskPreferencesConfinementJourney(KioskRequestJourney):
    def check_request(self, stage, observed):
        super().check_request(stage, observed)
        if stage == 'preferences-confined':
            # This engineering census supplements the public surface result;
            # it supplies no preference editing or reminder feature acceptance.
            self.context.lease.guard()
            result = self.transport.call(['env',
                'ONPC_EXPECTED_RUN=' + self.context.lease.state['run'],
                'PYTHONDONTWRITEBYTECODE=1', '/usr/bin/python3', '-B',
                system.PAYLOAD + '/system_kiosk_confinement.py', 'census'], timeout=45)
            observed['engineering_confinement'] = json.loads(result)
