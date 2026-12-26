"""E2E-076: Plasma locks Riley's unattended desktop when a grant ends, the
station's approval returns Riley to the same unsaved work, and daily time is
charged only while Riley's desktop is in use.

Riley (`child`) is the limited child, Jamie (`parent`) the parent and Jordan
(`other-child`) an account without limits. Every leave locks the desktop and
shows the greeter's account list. Jamie signs out while Riley's time runs out,
so at most two desktops stay beside the station.
`onpc_plasma_expiry_station::run` performs the same stages at Kubuntu's SDDM
and Fedora KDE's Plasma Login Manager. Suspend and reboot holds belong to cases
124 and 120; the baseline turns Plasma's idle lock off.
"""

import time

from accessible_ui import DRAFT_KEYBOARD, KIOSK_BOUND_OPERATIONS
from greeter_entry_cases import fixture_case, history, plasma_plans
from journey_blocks import (native_activity_entry, native_activity_resume, parent_management, plasma_leave,
                            plasma_locker_unlock, prefixed_stages, sddm_desktop, sddm_entries, sddm_sign_in,
                            sddm_station_entry)
from kubuntu_sddm_sign_in import (PARENT_COMMANDS, StationApprovalJourney, cancelled_then_approved, limits,
                                  station_grant)
from private_artifacts import require
from real_interval import wait_until
from saved_time_kiosk_pause_reuse import SavedTimeKioskPauseReuseJourney


FIRST_SECONDS = 900
SECOND_SECONDS = 1200
FIRST_CHOICES = dict(child='fixture-child', approver='fixture-parent', duration_seconds=FIRST_SECONDS,
                     allow_soft=False)
SECOND_CHOICES = dict(FIRST_CHOICES, duration_seconds=SECOND_SECONDS)
# Each read's precision, plus the broker's idle-hint latency at unlock and lock.
CHARGE_MARGIN_SECONDS = 8


def plan(family, provider):
    """Riley's grant running out, its recovery and daily charging at one Plasma greeter."""
    entry = dict(provider=provider)
    # Jordan's work waits behind a lock. Jamie gives Riley no daily time.
    setup = {
        **sddm_desktop('other-child', 'peer', 'fresh', **entry),
        **native_activity_entry('peer-work', child='other-child', desktop_observation=False),
        **plasma_leave('other-child', 'peer-leave'),
        **limits(sddm_sign_in('parent', **entry), 0, provider),
        **plasma_leave('parent', 'setup-leave'),
    }
    # A real 15-minute grant from the station; Jamie reads its end and signs out.
    grant = {
        **prefixed_stages('grant', station_grant(FIRST_CHOICES, provider)),
        **sddm_desktop('parent', 'deadline', 'retained', **entry),
        'deadline-balance': 'ui:revoke-balances',
        **plasma_leave('parent', 'deadline-leave', logout=True),
    }
    # Riley's panels go, the work opens and one more character stays unsaved.
    # Left alone, the same desktop locks itself at the grant's end; at its lock
    # screen Riley's password is refused.
    expiry = {
        **sddm_desktop('child', 'child', 'fresh', **entry),
        'panels-removed': 'system:child-plasma-panels-remove',
        **native_activity_entry('work', child='child', desktop_observation=False),
        'draft-focus': 'ui:native-draft-focus',
        'draft-ready': 'ui:native-draft-ready',
        'draft-unsaved': 'ui:native-draft-edited',
        'expiry-wait': 'system:child-entry-same',
        'expiry-lock': 'system:child-plasma-expiry-lock',
        **plasma_locker_unlock('expired', 'time-denied'),
        'expired-return': 'system:child-plasma-return-greeter',
    }
    # Jordan continues the same work and signs out. Jamie and the station read
    # zero; a cancelled approval adds nothing; 20 minutes are approved.
    recovery = {
        **sddm_desktop('other-child', 'peer-return', 'retained', **entry),
        **native_activity_resume('peer-resume', child='other-child'),
        **plasma_leave('other-child', 'peer-final', logout=True),
        **sddm_desktop('parent', 'zero-parent', 'fresh', **entry),
        **prefixed_stages('zero-parent', {**parent_management(), 'parent-command': PARENT_COMMANDS[provider]}),
        'zero-balance': 'ui:revoke-balances',
        **plasma_leave('parent', 'zero-leave'),
        **prefixed_stages('zero', sddm_station_entry(**entry)),
        'zero-child': 'ui:kiosk-request-child',
        'zero-tab': 'ui:kiosk-saved-tab-approved',
        'zero-read': 'ui:kiosk-saved-read',
        **cancelled_then_approved(SECOND_CHOICES, provider),
    }
    # Jamie reads the running grant and gives 30 daily minutes. Riley returns to
    # the same desktop, panels still gone. The unsaved draft still has its focus
    # and caret: the next character follows the last one. Riley deletes both,
    # so later steps can submit the same work again.
    returned = {
        **sddm_desktop('parent', 'running', 'retained', **entry),
        'running-balance': 'ui:revoke-balances',
        'daily-thirty': 'ui:time-explanation-enabled-thirty-read',
        'daily-balance': 'ui:revoke-balances',
        **plasma_leave('parent', 'running-leave'),
        **sddm_desktop('child', 'returned', 'retained', **entry),
        'returned-panels': 'system:child-plasma-panels-absent',
        'returned-draft': 'ui:native-draft-edited',
        'continued-draft': 'ui:native-draft-continued',
        'shortened-draft': 'ui:native-draft-edited',
        'restored-draft': 'ui:native-draft-ready',
        **native_activity_resume('returned-work', child='child'),
        **plasma_leave('child', 'returned-leave'),
    }
    # Jamie reads the charged daily time, waits with Riley locked and reads it
    # held. Riley returns before the timer ends and keeps the desktop through its
    # end. Jamie reads daily time charged once more and no grant.
    charge = {
        **sddm_desktop('parent', 'charged', 'retained', **entry),
        'charged-balance': 'ui:revoke-balances',
        'held-balance': 'ui:revoke-balances',
        **plasma_leave('parent', 'charged-leave'),
        **sddm_desktop('child', 'final', 'retained', **entry),
        'final-panels': 'system:child-plasma-panels-absent',
        **native_activity_resume('final-work', child='child'),
        'after-grant': 'system:child-entry-same',
        **native_activity_resume('after-work', child='child'),
        **plasma_leave('child', 'after-leave'),
        **sddm_desktop('parent', 'resumed', 'retained', **entry),
        'resumed-balance': 'ui:revoke-balances',
    }
    steps = (setup, grant, expiry, recovery, returned, charge)
    screens = {stage: tag for step in steps for stage, tag in step.items()}
    return history(family + '-plasma-expiry-station', family + '_plasma_expiry_station', steps,
        entries=sddm_entries(screens), minutes=0, greeter_provider=provider,
        kiosk_request=('child', 'parent', SECOND_SECONDS, False),
        kiosk_requests={stage: ('child', 'parent', FIRST_SECONDS, False) for stage, tag in grant.items()
                        if stage.startswith('grant-') and tag[3:] in KIOSK_BOUND_OPERATIONS},
        activity_checks={'peer-resume-opened': ('peer-work-capture', 'same'),
                         **{f'{name}-work-opened': ('work-capture', 'same')
                            for name in ('returned', 'final', 'after')}},
        stage_actions={'peer-desktop': 'keep-ssh-session', 'expiry-wait': 'real-interval',
                       'charged-balance': 'real-interval', 'final-work-submitted': 'real-interval'})


# Riley's desktop visits: the entry's last stage before its lock.
VISITS = {'returned': ('returned-work-submitted', 'returned-leave'),
          'final': ('after-work-submitted', 'after-leave')}
DAILY = {'child': 'fixture-child', 'limit_enabled': True}


class PlasmaExpiryStationJourney(StationApprovalJourney):
    """Times and balances are guest-monotonic, waits controller-monotonic.

    `marks` holds when each stage's check ran, before its reply and so before
    the next input: an unlock or lock happens between two marks.
    """

    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions)
        self.marks = {}
        self.readings = {}
        self.session = None
        self.draft = None
        self.deadline = None
        self.timer_end = None
        self.wait_target = None

    def reading(self, stage, observed, allowance):
        """One fresh Parent calculation: its balances, guest and controller brackets."""
        value = observed['ui']['revoke_cancel']
        require(value['settings'] == {**DAILY, 'allowance': [f'{allowance} minutes']},
                'plasma-expiry-station:saved-allowance')
        balances = value['balances']
        daily, grant, total = (balances[key]['seconds'] for key in ('daily', 'one_time', 'total'))
        precision = max(balances[key]['precision_seconds'] for key in ('daily', 'one_time', 'total'))
        require(abs(total - daily - grant) <= precision, 'plasma-expiry-station:balance-sum')
        current = dict(daily=daily, grant=grant, total=total, precision=precision,
                       guest=(balances['read_started_ns'], balances['observed_monotonic_ns']),
                       controller=tuple(self.ui.read_bounds))
        self.readings[stage] = current
        # The next request's estimate is checked against this fresh reading.
        self.balance = balances
        observed.setdefault('comparison', {}).update(daily=daily, grant=grant, total=total)
        return current

    def end(self, current, seconds):
        """Guest and controller brackets of an end `seconds` after a reading's calculation."""
        slack = current['precision']
        return tuple((bounds[0] + int((seconds - slack) * 1e9), bounds[1] + int((seconds + slack) * 1e9))
                     for bounds in (current['guest'], current['controller']))

    def issued(self, current, prefix, seconds):
        """The grant read after its approval: positive and reduced by the time since issuance."""
        # Issuance follows the rechecked prompt's reply and precedes the success check.
        low = (current['controller'][0] - self.marks[prefix + 'approval-success']) / 1e9
        high = (current['controller'][1] - self.marks[prefix + 'approval-rechecked']) / 1e9
        require(current['daily'] == 0 and 0 < low
                and seconds - high - current['precision'] <= current['grant'] <= seconds - low + current['precision'],
                'plasma-expiry-station:issued-grant')

    def interval(self, earlier, later):
        """Guest seconds between two readings' calculations."""
        return ((self.readings[later]['guest'][0] - self.readings[earlier]['guest'][1]) / 1e9,
                (self.readings[later]['guest'][1] - self.readings[earlier]['guest'][0]) / 1e9)

    def charged(self, earlier, later, visit):
        """Daily time between two readings fell by Riley's one desktop visit in between."""
        last, leave = VISITS[visit]
        used = ((self.marks[last] - self.marks[f'{visit}-desktop']) / 1e9,
                (self.marks[f'{leave}-lock'] - self.marks[f'{visit}-recipient-rechecked']) / 1e9)
        before, after = self.readings[earlier], self.readings[later]
        margin = before['precision'] + after['precision'] + CHARGE_MARGIN_SECONDS
        change = before['daily'] - after['daily']
        require(0 < used[0] and used[0] - margin <= change <= used[1] + margin,
                'plasma-expiry-station:daily-charge')
        return {'daily_charged_seconds': change, 'visit_seconds': list(used)}

    def same_session(self, observed):
        identity = observed['system']['session_sha256']
        require(self.session is not None and identity == self.session, 'plasma-expiry-station:session-replaced')
        observed.setdefault('comparison', {})['same_riley_desktop'] = True

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        self.marks[stage] = now = time.monotonic_ns()
        if self.plan.screen_tags.get(stage, '')[3:] in DRAFT_KEYBOARD:
            # Every key reaches the same entry of the same running app.
            identity = observed['ui']['draft_id']
            if stage == 'draft-focus':
                self.draft = identity
            require(identity == self.draft, 'plasma-expiry-station:draft-replaced')
        elif stage in ('grant-new-estimate', 'new-estimate'):
            seconds = FIRST_SECONDS if stage == 'grant-new-estimate' else SECOND_SECONDS
            # With no daily time and no grant the estimate is the request alone.
            value = observed['ui']['valid_choice']
            require({key: value['request'][key] for key in FIRST_CHOICES}
                    == {**FIRST_CHOICES, 'duration_seconds': seconds}
                    and value['estimate']['kind'] == 'fixed' and value['estimate']['seconds'] == seconds,
                    'plasma-expiry-station:request')
        elif stage == 'deadline-balance':
            current = self.reading(stage, observed, 0)
            self.issued(current, 'grant-', FIRST_SECONDS)
            # Riley still needs to sign in and open work before the observer arms.
            require(current['grant'] >= 480, 'plasma-expiry-station:grant-headroom')
            self.deadline = self.end(current, current['grant'])
        elif stage == 'expiry-wait':
            # Work input is verified and the wait starts well before the deadline.
            require(self.deadline is not None and now <= self.deadline[1][0] - 120_000_000_000,
                    'plasma-expiry-station:late-wait')
            self.session = observed['system']['session_sha256']
            self.wait_target = self.deadline[1][1] / 1e9 - 90
        elif stage == 'expiry-lock':
            self.same_session(observed)
            guest = self.deadline[0]
            armed, (unlocked, locked) = observed['system']['armed_ns'], observed['system']['lock_read_bounds']
            require(armed is not None and armed <= guest[0] - 30_000_000_000, 'plasma-expiry-station:observer-late')
            require(unlocked >= guest[0] - 3_000_000_000, 'plasma-expiry-station:early-lock')
            require(locked <= guest[1] + 15_000_000_000, 'plasma-expiry-station:late-lock')
            observed.setdefault('comparison', {}).update(observer_armed_seconds=(guest[0] - armed) / 1e9,
                                          lock_after_deadline_seconds=[(unlocked - guest[1]) / 1e9,
                                                                       (locked - guest[0]) / 1e9])
        elif stage == 'zero-balance':
            current = self.reading(stage, observed, 0)
            require(now > self.deadline[1][1] and current['total'] == 0, 'plasma-expiry-station:zero')
        elif stage == 'zero-read':
            SavedTimeKioskPauseReuseJourney.check_balance(observed['ui']['saved_time'], 'none', 0)
        elif stage == 'running-balance':
            self.issued(self.reading(stage, observed, 0), '', SECOND_SECONDS)
        elif stage == 'daily-balance':
            # The new allowance keeps the running grant's fixed part.
            current = self.reading(stage, observed, 30)
            low, high = self.interval('running-balance', stage)
            slack = 2 * current['precision'] + 2
            before = self.readings['running-balance']['grant']
            require(current['daily'] >= 600 and before - high - slack <= current['grant'] <= before - low + slack,
                    'plasma-expiry-station:allowance-change')
            self.timer_end = self.end(current, current['total'])
        elif stage in ('returned-entry-guard', 'final-entry-guard'):
            self.same_session(observed)
        elif stage == 'after-grant':
            # The same desktop stays unlocked after the timer ended with daily time left.
            self.same_session(observed)
            require(now > self.timer_end[1][1], 'plasma-expiry-station:timer-running')
        elif stage == 'charged-balance':
            current = self.reading(stage, observed, 30)
            observed['comparison'].update(self.charged('daily-balance', stage, 'returned'))
            # The timer runs on while Riley is away or using daily time.
            low, high = self.interval('daily-balance', stage)
            before = self.readings['daily-balance']['total']
            slack = 2 * current['precision']
            require(current['grant'] > 0 and before - high - slack <= current['total'] <= before - low + slack,
                    'plasma-expiry-station:running-timer')
            self.timer_end = self.end(current, current['total'])
            # Leave Riley time to return to the desktop before the timer ends.
            self.wait_target = self.timer_end[1][0] / 1e9 - 330
            require(self.wait_target - now / 1e9 >= 60, 'plasma-expiry-station:hold-headroom')
        elif stage == 'held-balance':
            current = self.reading(stage, observed, 30)
            before = self.readings['charged-balance']
            require(self.interval('charged-balance', stage)[0] >= 60
                    and abs(current['daily'] - before['daily']) <= 2 * current['precision'] + 1,
                    'plasma-expiry-station:daily-held')
            # Parent shows only the timer's excess over daily time.
            guest = self.timer_end[0]
            low = max(0, (guest[0] - current['guest'][1]) / 1e9 - current['daily'])
            high = max(0, (guest[1] - current['guest'][0]) / 1e9 - current['daily'])
            require(low - 2 * current['precision'] <= current['grant'] <= high + 2 * current['precision'],
                    'plasma-expiry-station:held-grant')
        elif stage == 'final-work-submitted':
            # Riley types into the work before the timer ends, then keeps the desktop past it.
            require(now <= self.timer_end[1][0] - 10_000_000_000, 'plasma-expiry-station:late-return')
            self.wait_target = self.timer_end[1][1] / 1e9 + 30
        elif stage == 'resumed-balance':
            current = self.reading(stage, observed, 30)
            observed['comparison'].update(self.charged('held-balance', stage, 'final'))
            require(current['grant'] == 0 and current['daily'] > 0, 'plasma-expiry-station:grant-ended')

    @staticmethod
    def wait(journey, guard):
        """Wait to the target the preceding check set."""
        target, journey.wait_target = journey.wait_target, None
        require(target is not None, 'plasma-expiry-station:missing-wait')
        wait_until(journey, guard, target)
        return {'waited_until_controller_monotonic': target}


E2E_CASES = {'plasma-expiry-station-retained-work': fixture_case(
    'E2E-076/plasma-expiry-station-retained-work', plasma_plans(plan), PlasmaExpiryStationJourney, 9000,
    {'real-interval': PlasmaExpiryStationJourney.wait})}
