"""Product-free keyboard return through Plasma Login Manager."""

from contextlib import ExitStack

from flatpak_fixtures import FlatpakFixtures
from installed_journey import InstalledJourney, JourneyPlan
from journey_blocks import plasma_leave, sddm_challenges, sddm_desktop, sddm_entries
from kubuntu_sddm_sign_in import sddm_actions
from parent_setup_qualification import ProductFreeGreeterQualification
from private_artifacts import require
from watch_activity import operation


SCREENS = {
    **sddm_desktop('child', 'fresh', 'fresh', provider='plasmalogin'),
    'open-work': 'ui:overlay-flatpak-allowed-command-launch',
    'work-opened': 'ui:overlay-flatpak-allowed-opened',
    'focus-draft': 'ui:fixture-draft-focus',
    'start-draft': 'ui:fixture-draft-ready',
    'unsaved': 'ui:fixture-draft-edited',
    **plasma_leave('child', 'switch'),
    **sddm_desktop('child', 'return', 'retained', provider='plasmalogin'),
    'resume': 'ui:fixture-draft-edited',
    'continued': 'ui:fixture-draft-continued',
}
PLAN = JourneyPlan(
    prefix='fedora-plasma-return', worker_mode='fedora_plasma_return',
    greeter_provider='plasmalogin', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(SCREENS, 'step-1')},
    challenges=sddm_challenges(sddm_entries(SCREENS)),
    invocations=tuple(stage for stage, tag in SCREENS.items()
                      if tag.startswith(('ui:plasmalogin-', 'ui:fixture-draft-'))),
    stage_actions={'setup-detached': 'keep-ssh-session', 'fresh-entry-guard': 'stock-fedora',
                   'fresh-desktop': 'native-verify', 'continued': 'end-ssh-session'},
)


def stock_fedora(journey, guard):
    guard()
    with operation('Checking the Fedora login manager, security policy and product absence'):
        service = journey.transport.call(['systemctl', 'show', 'display-manager.service', '-p', 'Id', '--value'])
        require(service.strip() == b'plasmalogin.service', 'plasma-return:display-manager')
        require(journey.transport.call(['getenforce']).strip() == b'Enforcing', 'plasma-return:selinux')
        packages = journey.transport.call(['rpm', '-qa', '--queryformat', '%{NAME}\\n'])
        require(b'plasma-workspace' in packages.splitlines()
                and b'oh-no-parent-control' not in packages.splitlines(), 'plasma-return:packages')
    return {'display_manager': 'plasmalogin.service', 'selinux': 'enforcing', 'product_absent': True}


def verify_fixture(journey, guard):
    guard()
    return FlatpakFixtures(journey.transport, journey.context.verified).verify(child=True)


class ReturnJourney(InstalledJourney):
    def check_activity(self, stage, observed):
        super().check_activity(stage, observed)
        # The return itself must match the session recorded when leaving.
        if stage in ('fresh-desktop', 'return-desktop'):
            session = observed['system']['session_sha256']
            if stage == 'fresh-desktop':
                self.session = session
            require(session == self.session, 'plasma-return:session-changed')
        if PLAN.screen_tags.get(stage, '').startswith('ui:fixture-draft-'):
            identity = observed['ui']['draft_id']
            if stage == 'focus-draft':
                self.draft = identity
            require(identity == self.draft, 'plasma-return:draft-changed')


class FedoraPlasmaReturn(ProductFreeGreeterQualification):
    def execute(self, lease, guestfs):
        with ExitStack() as self.connection:
            super().execute(lease, guestfs)

    def journey(self, context, progress):
        actions = sddm_actions(PLAN, self.connection)
        actions.update({'stock-fedora': stock_fedora, 'native-verify': verify_fixture})
        return ReturnJourney(context, progress, PLAN, actions=actions)
