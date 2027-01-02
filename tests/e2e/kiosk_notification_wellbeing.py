"""Finite installed engineering check; no natural-reminder customer credit."""
from dataclasses import replace
import json

from installed_journey import InstalledJourney
from journey_blocks import (plasma_leave, sddm_challenges, sddm_desktop, sddm_entries,
                            sddm_station_entry)
from kiosk_eligible_choices import CHOICE_CHECKS, PARENT_SETUP
from kiosk_eligible_choices import PLAN as CHOICES_PLAN
from private_artifacts import require
import system_runner as system

EXTRA = ('kiosk-reminder-preview', 'kiosk-reminder-preview-cancel')


def plan(provider):
    extra = {stage: 'ui:' + stage for stage in EXTRA}
    if provider == 'gdm':
        return replace(CHOICES_PLAN, worker_mode='kiosk_notification_wellbeing',
            screen_tags={**CHOICES_PLAN.screen_tags, **extra},
            phases={**CHOICES_PLAN.phases, **dict.fromkeys(extra, 'step-2')})

    from kubuntu_sddm_sign_in import PARENT_COMMANDS, invoked

    setup = {**sddm_desktop('parent', 'parent', 'fresh', provider=provider),
             **PARENT_SETUP, 'parent-command': PARENT_COMMANDS[provider]}
    station = {**plasma_leave('parent', 'parent-leave'), **sddm_station_entry(provider=provider),
               **CHOICE_CHECKS, **extra}
    screens = {**setup, **station}
    return replace(CHOICES_PLAN, worker_mode=f'{provider}_kiosk_notification_wellbeing',
        greeter_provider=provider, screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(setup, 'step-1'),
                'parent-entry-guard': 'start', **dict.fromkeys(station, 'step-2')},
        invocations=invoked(screens), challenges=sddm_challenges(sddm_entries(screens)),
        stage_actions={'parent-desktop': 'keep-ssh-session'})


class KioskNotificationWellbeingJourney(InstalledJourney):
    def check_request(self, stage, observed):
        super().check_request(stage, observed)
        if stage == 'selections-read':
            self.context.lease.guard()
            result = json.loads(self.transport.call(['env',
                'ONPC_EXPECTED_RUN=' + self.context.lease.state['run'],
                'PYTHONDONTWRITEBYTECODE=1', '/usr/bin/python3', '-B',
                system.PAYLOAD + '/system_wellbeing_qualification.py', 'ordinary'], timeout=330))
            require(type(result) is dict and set(result) == {'original', 'backup_recorded',
                'suppressed', 'restored', 'ordinary_settings_environment_retained', 'owned_manager_stopped'}
                and result['original'] in ('default', 'true', 'false') and all(value is True
                for key, value in result.items() if key != 'original'), 'wellbeing-installed:response')
            observed['engineering_ordinary_wellbeing'] = result
