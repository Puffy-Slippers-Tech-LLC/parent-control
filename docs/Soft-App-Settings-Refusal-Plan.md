# Settings saves during a soft-app grant: execution plan

The broker now refuses an App Limits or screen-time save while a running
one-time grant allows soft blocked apps ([ONPC-CORE-APPS-011](Specification.md)).
The Parent app explains how to continue: pause the child's timer or revoke a
fixed grant, revoke a grant that runs until a set time. Turning parent control
off or on stays allowed and withdraws the grant. [ONPC-CORE-TIME-004](Specification.md)
points to the refusal. The broker contract is in
[Broker](SystemDesign/Broker.md).

This plan brings the installed cases that saved settings during such a grant
in line with that rule. Each case keeps its story and adopts what a parent now
sees.

Task queue: [Ordered task queue](Soft-App-Settings-Refusal-Task-Queue.md).
Next task: **001 — [Check the grant-access case with soft apps off](Soft-App-Settings-Refusal-Tasks/001.md)**.

## Baseline

The committed refusal change: broker, Parent dialog, messages and translations,
specification and design documents, unit and component tests. It also contains
E2E-005's switch to a soft-off approval in `tests/e2e/grant_access_case.py` and
its Perl twins (`onpc_allowance_case.pm`, the grant-access guard in
`onpc_password.pm`). Host tests, the independent backend review and
`tools/build_package.py` passed before the commit.

## Decisions

| Case | Treatment |
| --- | --- |
| E2E-005 cases 9–12 | Soft apps were incidental, so the grant is approved with soft apps off. Changed in the baseline; task 001 runs it. |
| FLOW13 daily-dominant profile (E2E-024 case 128, `check_e2e_time_profiles_dominant`) | Soft apps were incidental: E2E-024's game is Allowed. Approve with soft apps off. |
| E2E-006 case 13 | The Soft→Hard save during the soft grant is refused. Then the parent revokes and saves Hard. This case first checks the App Limits refusal. |
| E2E-050 cases 247 and 248 | Pausing would sign Jordan out, because daily time is still ticking during the break. The in-break allowance edit is refused instead. This case checks the screen-time refusal. |
| 289b `check_e2e_retained_game_denial` | Re-base it on turning control off, which still keeps the running game and denies a second copy. E2E-050 still uses that operation. |
| E2E-051 case 251 | Turn control off and on before saving the allowance. Control off withdraws Riley's soft grant. |
| E2E-025 cases 133–135 | Save the daily allowance after the away grant has expired, not while it runs. |

E2E-006 case 16 is unaffected: it turns limits off before its save. E2E-038,
E2E-048 and the other reviewed cases and system checks do not save settings
during a running soft-app grant.

## Boundaries

- The specification owns the behavior. A product result that differs from it
  is a product defect: fix shared product code and get the `backend-reviewer`
  review. Do not change the expectation.
- Use one refusal-reading operation for the Parent dialog, based on the IDs in the
  [Application UI API](TestAutomation/Application-UI-API.md). Task 003
  qualifies it live and task 004 reuses it.
- Keep to eight running VMs or fewer, and never run `tools/test-vm` while
  `tools/prepare-vm` runs.
- `docs/Soft-App-Grant-Design-Proposal.md` is an undecided proposal for a
  separate soft-app window, and it is not part of this plan. If it is adopted
  first, revisit tasks 003 and 004: their soft-app grants would then lock at
  the end of the window.
