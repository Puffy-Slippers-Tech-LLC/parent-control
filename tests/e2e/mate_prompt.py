"""AUTH01 proof/refusal qualification, without password submission."""
from dataclasses import replace

from journey_blocks import (plasma_invocations, prefixed_stages, sddm_challenges, sddm_entries,
                            sddm_station_entry, station_entry)
from request_flow import (CHOICES, PLAN as FLOW_PLAN, RequestFlowJourney, daily_station_setup,
                          kiosk_choices, prepared_request)


def plan(provider):
    plasma = provider != 'gdm'
    screens = {}
    for stage, operation in daily_station_setup(provider).items():
        screens[stage] = operation
        if stage == 'parent-selected':
            screens.update({'wrong-entry': 'ui:parent-kiosk-refused',
                            'valid-wrong-entry': 'ui:parent-kiosk-valid-refused',
                            'mate-wrong-entry': 'ui:parent-mate-refused'})

    for stage, operation in prepared_request(prefix='open', entry='open', initial='default', **CHOICES).items():
        screens[stage] = operation
        if stage == 'open-selections':
            screens['invalid-custom-open'] = 'ui:kiosk-valid-custom-open'
            for prefix, actions in (('text-kiosk-invalid-letters', ('focus', 'selected', 'read')),
                                    ('kiosk-invalid-letters', ('ready', 'submit', 'read'))):
                for action in actions:
                    name = f'{prefix}-{action}'
                    screens[name] = 'ui:' + name

    returned = f'ui:{provider}-station-returned'
    screens.update({
        'open-mate': 'ui:kiosk-mate-cancel',
        'open-cancel': 'ui:kiosk-request-cancel', 'open-returned': returned,
        **(prefixed_stages('cancel', sddm_station_entry(provider=provider)) if plasma else station_entry('cancel-')),
        'new-request-tab': 'ui:kiosk-saved-tab-request',
        **prepared_request(prefix='new', entry='open', initial='selected', **CHOICES),
        'new-mate': 'ui:kiosk-mate-refusals-cancel',
        'new-cancel': 'ui:kiosk-request-cancel', 'new-returned': returned,
    })
    stages = list(screens)
    advance = stages.index('time-explanation-read') + 1
    return replace(FLOW_PLAN, prefix='mate-prompt',
                   worker_mode='plasmalogin_mate_prompt' if plasma else 'mate_prompt',
                   greeter_provider=provider, screen_tags=screens,
                   kiosk_request=kiosk_choices(**CHOICES), ordinary_daytime=True,
                   phases={'ready': 'setup', 'setup-detached': 'setup', stages[0]: 'start',
                           **dict.fromkeys(stages[1:advance], 'step-1'),
                           **dict.fromkeys(stages[advance:], 'step-2')},
                   invocations=plasma_invocations(screens) if plasma else (),
                   challenges=sddm_challenges(sddm_entries(screens)) if plasma else {})


PLAN = plan('gdm')


class MatePromptJourney(RequestFlowJourney):
    def __init__(self, context, progress):
        history = plan('plasmalogin') if context.verified.environment == 'fedora-kde' else PLAN
        super().__init__(context, progress, plan=history)
