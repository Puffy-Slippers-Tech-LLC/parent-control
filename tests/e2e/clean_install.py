"""Case 2: one product-free installation, reboot, defaults and station exit."""

from contextlib import ExitStack
from dataclasses import replace

from installed_journey import JourneyPlan
from journey_blocks import (package_installation, parent_management, plasma_leave, prefixed_stages,
                            reboot_desktop, sddm_challenges, sddm_desktop, sddm_entries, sddm_station_entry,
                            station_entry)
from journey_checks import allowed_app_rows, installed_accounts
from package_install import check_install_result
from package_journey import record_package_journey
from ui_observations import SettingsObservation


INSTALL = package_installation()
PARENT = parent_management()
DEFAULTS = {
    'parent-command': PARENT.pop('parent-command'),
    'parent-window': PARENT.pop('parent-window'),
    # The notice follows this family's entry in the installed support map.
    'parent-platform': 'ui:parent-platform-notice',
    **PARENT,
    'apps-page': 'ui:parent-apps-page',
    'app-rows': 'ui:parent-app-rows',
}
MANAGE = {
    **DEFAULTS,
    'switch-user': 'system:parent-switch-user',
    'gdm-switched': 'ui:gdm-returned',
    **station_entry('cancel-'),
    'cancel-request-form': 'ui:kiosk-request-form',
    'cancel-action': 'ui:kiosk-request-cancel',
    'cancel-returned': 'ui:gdm-station-returned',
}
REBOOT = reboot_desktop()
PLAN = JourneyPlan(
    prefix='clean-install', worker_mode='clean_install',
    screen_tags={**INSTALL, 'reboot-requested': 'system:parent-command-context',
                 **REBOOT, **MANAGE},
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: 'step-1' for stage in INSTALL}, 'installed-greeter': 'start',
            'reboot-requested': 'step-2', **{stage: 'step-2' for stage in REBOOT},
            **{stage: 'step-3' for stage in MANAGE}},
    advance_after={'installed-greeter': 'step-1', 'package-result': 'step-2',
                   'reboot-desktop': 'step-3'},
    stage_actions={'package-submitted': 'install-package'},
    assertions_after={'package-result': 'installation-notice',
                      'cancel-returned': 'visible-result'},
    settings_checks={'parent-selected': SettingsObservation('fixture-child', False, ('0 minutes',))},
    invocations=tuple(REBOOT),
    challenges={'after-reboot': ('parent', 'reboot-recipient-qualified',
                                'reboot-recipient-rechecked')},
    reboot_transition=('reboot-requested', 'reboot-installed-greeter'),
)


CHECKS = {'package-result': check_install_result,
          'reboot-installed-greeter': installed_accounts,
          'app-rows': allowed_app_rows}

PLASMA_PROVIDER = 'plasmalogin'
PLASMA_INSTALL = {
    **sddm_desktop('parent', 'install', 'fresh', provider=PLASMA_PROVIDER),
    **{stage: INSTALL[stage] for stage in ('command-context', 'package-submitted', 'package-result')},
}
PLASMA_REBOOT = sddm_desktop('parent', 'reboot', 'fresh', provider=PLASMA_PROVIDER)
# Read the owned greeter before the system's fresh-entry checks on either boot.
del PLASMA_INSTALL['install-entry-guard']
del PLASMA_REBOOT['reboot-entry-guard']
PLASMA_MANAGE = {
    **DEFAULTS,
    'parent-command': 'ui:plasmalogin-parent-command-launch',
    **plasma_leave('parent', 'switch', provider=PLASMA_PROVIDER),
    **prefixed_stages('cancel', sddm_station_entry(provider=PLASMA_PROVIDER)),
    'cancel-request-form': MANAGE['cancel-request-form'],
    'cancel-action': MANAGE['cancel-action'],
    'cancel-returned': 'ui:plasmalogin-station-returned',
}
PLASMA_SCREENS = {**PLASMA_INSTALL, 'reboot-requested': PLAN.screen_tags['reboot-requested'],
                  **PLASMA_REBOOT, **PLASMA_MANAGE}
PLASMA_PLAN = replace(
    PLAN, worker_mode='clean_install_plasma', greeter_provider=PLASMA_PROVIDER, screen_tags=PLASMA_SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **dict.fromkeys(PLASMA_INSTALL, 'step-1'), 'install-greeter': 'start',
            'reboot-requested': 'step-2', **dict.fromkeys(PLASMA_REBOOT, 'step-2'),
            **dict.fromkeys(PLASMA_MANAGE, 'step-3')},
    advance_after={'install-greeter': 'step-1', 'package-result': 'step-2', 'reboot-desktop': 'step-3'},
    stage_actions={**PLAN.stage_actions, 'setup-detached': 'keep-ssh-session',
                   'package-result': 'end-ssh-session', 'reboot-greeter': 'keep-ssh-session',
                   'cancel-returned': 'end-ssh-session'},
    invocations=tuple(stage for stage, tag in PLASMA_SCREENS.items()
                      if tag.startswith('ui:plasmalogin-')
                      and (stage in PLASMA_INSTALL or stage in PLASMA_REBOOT
                           or stage in ('cancel-station-greeter', 'cancel-station-open'))),
    challenges=sddm_challenges(sddm_entries(PLASMA_SCREENS)),
    reboot_transition=('reboot-requested', 'reboot-greeter'),
)


def plasma_install_entry(journey, observed):
    observed['entry'] = journey.observe_system_stage('parent-entry-fresh', {})
    observed['accounts'] = journey.ui.observe('plasmalogin-product-free-account')


def plasma_reboot_entry(journey, observed):
    observed['entry'] = journey.observe_system_stage('parent-entry-fresh', {})
    observed['accounts'] = journey.ui.observe('plasmalogin-installed-accounts')


def execute(recorder, context):
    if context.verified.environment != 'fedora-kde':
        record_package_journey(recorder, context, PLAN, checks=CHECKS)
        return

    from kubuntu_sddm_sign_in import sddm_actions

    checks = {'package-result': check_install_result, 'app-rows': allowed_app_rows,
              'install-greeter': plasma_install_entry, 'reboot-greeter': plasma_reboot_entry}
    with ExitStack() as connection:
        record_package_journey(recorder, context, PLASMA_PLAN, checks=checks,
                               actions=sddm_actions(PLASMA_PLAN, connection))


E2E_CASES = {'clean': execute}
