"""System obligation 144: lose the real agent, then approve one fresh request."""
from contextlib import ExitStack
import json

from desktop_session import run_attached
from kiosk_approval import KioskApprovalJourney
from kiosk_service_recovery import recovery_plan
from kubuntu_sddm_sign_in import sddm_actions
from private_artifacts import require
import system_runner as system


def engineering(transport, action):
    transport.lease.guard()
    return json.loads(transport.call(['env',
        'ONPC_EXPECTED_RUN=' + transport.lease.state['run'],
        'PYTHONDONTWRITEBYTECODE=1', '/usr/bin/python3', '-B',
        system.PAYLOAD + '/system_kiosk_agent.py', action], timeout=180))


class KioskAgentRecoveryJourney(KioskApprovalJourney):
    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        if stage in self.plan.balance_checks:
            require(observed['ui']['time_explanation']['one_time']['seconds'] == 0,
                    'kiosk-agent:unexpected-grant')

    def check_request(self, stage, observed):
        super().check_request(stage, observed)
        if stage == 'agent-prompt-open':
            observed['engineering_fault'] = engineering(self.transport, 'begin')
            require(observed['engineering_fault'] == {'actual_agent_stopped': True},
                    'kiosk-agent:fault-response')
        elif stage == 'kiosk-diagnostic-error':
            observed['engineering_no_grant'] = engineering(self.transport, 'no-grant')
            require(observed['engineering_no_grant'] == {
                'no_grant': True, 'other_accounts_unchanged': True}, 'kiosk-agent:grant-response')
            observed['engineering_recovery'] = engineering(self.transport, 'restore')
            require(observed['engineering_recovery'] == {'agent_restored': True},
                    'kiosk-agent:restore-response')


def run(directory, lease, transport, ledger, *, provider, expected_inputs, progress, context):
    plan = recovery_plan(provider, agent=True)
    try:
        with ExitStack() as connection:
            result = run_attached(directory, lease, transport, ledger, plan,
                expected_inputs=expected_inputs, progress=progress, context=context,
                actions=sddm_actions(plan, connection), journey_type=KioskAgentRecoveryJourney, timeout=2400)
        require(engineering(transport, 'complete') == {
            'fresh_approval': True, 'other_accounts_unchanged': True}, 'kiosk-agent:complete-response')
        return result
    finally:
        # The attached worker closes before fault recovery and VM cleanup.
        engineering(transport, 'restore')
