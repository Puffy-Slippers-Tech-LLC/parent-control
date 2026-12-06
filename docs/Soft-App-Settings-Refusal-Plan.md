# Soft-app time and settings saves during it: execution plan

This plan delivers two things as one piece of work:

- [Soft-app time](SystemDesign/Soft-App-Time.md). **Allow soft blocked apps**
  lasts for the approved minutes. While they last, the panel and the reminders
  count them down. When they end, launch blocks return and the desktop locks.
- The installed cases that saved settings during a soft-app grant. The broker
  refuses such a save ([ONPC-CORE-APPS-011](Specification.md)), and the design
  narrows the refusal to the time while soft-app time runs.

The design document owns the design. This plan, its queue and its briefs hold
only the order of work and what each task changes, and they are
[removed](#when-the-plan-is-done) when the work is done. Task titles say "game
time" for soft-app time.

Task queue: [Ordered task queue](Soft-App-Settings-Refusal-Task-Queue.md).
Next task: **008 — [Finish the documentation](Soft-App-Settings-Refusal-Tasks/008.md)**.

## Baseline

- The committed refusal change: broker, Parent dialog, messages and
  translations, specification and design documents, unit and component tests.
  It also contains E2E-005's switch to a soft-off approval in
  `tests/e2e/grant_access_case.py` and its Perl twins
  (`onpc_allowance_case.pm`, the grant-access guard in `onpc_password.pm`).
  Host tests, the independent backend review and `tools/build_package.py`
  passed before that commit.
- The approved design in [Soft-app time](SystemDesign/Soft-App-Time.md). No
  product code implemented it when the plan began.

## Design change after task 013

Tasks 010 and 011 built the first design. The desktop locked at the soft-app
end only while a soft-blocked app was open, and the panel and the reminders
counted soft-app time only then. The countdown therefore jumped between
soft-app time and total time when the child opened or closed a game.

The design now counts the child as playing for as long as soft-app time is
left: the panel and the reminders always count it, and the desktop always
locks when it ends. The hints on Approved time say so. Tasks 018 and 019
change the product. Every installed task runs after them and expects the new
behaviour.

## Design change after task 020

An approval with soft apps blocked ended the soft-app time left, running or
saved, and closed matching apps. A child with 15 minutes saved with soft apps
allowed who asked for 5 more minutes without them got 20 minutes and no
soft-app time. The design now keeps the soft-app time left: an approval with
soft apps allowed moves the soft-app end later, and one with soft apps blocked
leaves it where it is
([Approvals](SystemDesign/Soft-App-Time.md#approvals)). The specification and
the design documents already say so; the status line of the design names
what is not implemented yet.

Tasks 022 and 023 change the product and come first. Task 024 updates the
shared prompt check and the two cases whose story depended on the old rule,
E2E-012 case 30 and E2E-049. Task 014 adds an E2E-038 case for an approval
without soft apps that closes a game left open after soft-app time ended.
Every other unfinished installed task runs after them. Task 021 requires task 024 for that reason only, so that a resumed run
also takes 022–024 first.

## What changes in the product

| | Now | With soft-app time |
| --- | --- | --- |
| How long soft apps stay allowed | The whole one-time grant, which includes the daily allowance left at approval, and after it until the child next enters the desktop | The approved minutes |
| When that access ends with time left | Nothing, until the child next enters the desktop | Launch blocks return at once and the desktop locks, with or without a soft-blocked app open. |
| Grant record | A yes/no soft-app choice | A soft-app end time, or saved soft-app seconds |
| Parent settings guard | While a running grant allows soft apps | While soft-app time runs |
| Child panel and reminders | Total time | Time until lock: soft-app time while any is left |
| Approved time capsule and hints | **Soft blocks off** or **on** | **Soft blocked apps allowed for 24m**, hints that say the screen will lock when game time ends, and a message when a game is still open |
| Parent prompt | That soft apps are allowed for the grant | The soft-app minutes asked for and the soft-app time that results; without soft apps, how long the soft-app time left keeps them allowed |
| Approval with soft apps blocked | Restores blocks and closes matching apps | Keeps the soft-app time left, running or saved; restores blocks and closes matching apps only when none is left |
| **Rest of the day** requested during **Rest of the day** | Sent when the soft-app choice differs | Sent only with soft apps allowed while soft-app time ends before midnight |

## Owners to update

Each product task updates the owners of what it changes, in the same task, so
that they agree with the design when the task closes:

- the [specification](Specification.md) for app access, expiry locking, the
  parent prompt, the child panel and reminders, and saved time;
- [Approved time states](SystemDesign/Approved-Time-States.md) for the capsule,
  the message for a game still open and Rest of the day at midnight;
- [System design](System-Design.md#state-ownership-and-shared-constraints),
  [Applications](SystemDesign/Applications.md#session-entry-reconciliation),
  [Screen time](SystemDesign/Screen-Time.md#countdown-and-expiry-enforcement),
  [State](SystemDesign/State.md#saved-time-grant-records),
  [Broker](SystemDesign/Broker.md#authorization-and-grant-transactions),
  [Front ends](SystemDesign/Frontends.md) and
  [Request and Use Later](Request-and-Use-Later-Design.md#app-policy-revocation-and-other-lifecycle-operations);
- the [Application UI API](TestAutomation/Application-UI-API.md) for a changed
  or new public ID.

For the [design change after task 020](#design-change-after-task-020) these
owners were updated before tasks 022 and 023. Those tasks check that the code
agrees with them and shorten the status line of the design.

## Decisions for the installed cases

One rule covers every installed case that approves soft-app time. The desktop
locks when soft-app time ends while total time is left, with or without a
soft-blocked app open. A case whose story is not that end approves with soft
apps off when it uses none. Otherwise it approves enough soft-app time for
every step on the child's desktop that follows the approval. Closing the app
does not avoid the lock. A case whose story is the end expects the lock. The
[time allowance](TestAutomation/E2E-Scenario-Recipes.md#time-allowance-in-the-approved-time-cases)
holds the rule. An approval with soft apps blocked keeps the soft-app time
left, so a case that approves without soft apps after an approval with them
expects the game to stay open and soft launches to work until that time ends.

| Case | Treatment | Task |
| --- | --- | --- |
| E2E-012 cases 30 and 33 | First check of the new parent prompt, with soft apps allowed on top of soft-app time that is left, and with soft apps blocked. | 013 |
| E2E-012 case 30, case 33 again, and the shared prompt check | The approval with soft apps blocked keeps the game open and soft launches allowed, and the prompt says how long. The first approval gives enough soft-app time for the steps that follow. | 024 |
| E2E-049 cases 231, 233, 236, 238, 243 and 246 | The third row, an exclusion after an inclusion, keeps the included S open and new S launches allowed. The inclusion gives enough soft-app time to last through it. Snap cases 239 and 242 stay pending. | 024 |
| FLOW18 and E2E-038 cases 164–170, and one new E2E-038 case | The installed check of the soft-app end: the lock with and without an app open, the unlock that closes the game, a new approval that keeps it, and settings saves afterwards. The new case approves without soft apps at the station after the lock, and the approval itself closes the game left open. | 014 |
| Case 266 | The panel and the reminders count down to the lock whenever soft-app time is left, and agree with the capsule. | 015 |
| Cases 267–276 | Pause timer saves soft-app time, the capsule shows it, and the hint says that the screen will lock. | 016 |
| E2E-005 cases 9–12 | Soft apps were incidental, so the grant is approved with soft apps off. Changed in the baseline. | 001 |
| FLOW13 daily-dominant profile (E2E-024 case 128, `check_e2e_time_profiles_dominant`) | Soft apps were incidental: E2E-024's game is Allowed. Approve with soft apps off. | 002 |
| E2E-006 cases 13 and 16 | The Soft→Hard save during soft-app time is refused. Then the parent revokes and saves Hard. Case 13 first checks the App Limits refusal. | 003 |
| E2E-050 cases 247 and 248 | Pausing would sign Jordan out, because daily time is still ticking during the break. The in-break allowance edit is refused instead. This case checks the screen-time refusal. | 004 |
| 289b `check_e2e_retained_game_denial` | Re-base it on turning control off, which still keeps the running game and denies a second copy. E2E-050 still uses that operation. | 005 |
| E2E-051 case 251 | Turn control off and on before saving the allowance. Control off withdraws Riley's grant and its soft-app time. | 006 |
| E2E-025 cases 133–135 | Save the daily allowance after the away grant has expired, not while it runs. | 007 |
| Installed cases affected by game time | Check the countdown and the existing cases repaired for the change. General regression testing runs independently of this plan. | 017 |

## Boundaries

- Product code is written with `claude-opus-5-5` at `xhigh` effort. Tasks
  009–012, 018 and 022 declare both. Tasks 019 and 023 change text, a form
  condition and their tests, with no complex logic, and use the launcher's
  default model. A later task that
  finds a product defect does not fix it in its own session: it hands the fix
  over as a
  [prerequisite task](Execution-Plans.md#execution-and-delegation) whose brief
  declares the same two lines.
- Every product change gets the `backend-reviewer` review and, after its last
  packaging-affecting edit, `tools/build_package.py`. A changed product string
  is changed in [every supported language](SystemDesign/Localization.md#translation-lifecycle-and-shared-ui).
  Text on the card, the panel and the reminders is for children: friendly,
  clear and concise.
- The design and the specification own the behavior. A product result that
  differs from them is a product defect. Do not change the expectation.
- Check outcomes before times. GNOME and Malcontent can differ by about a
  minute.
- Use one refusal-reading operation for the Parent dialog, based on the IDs in
  the [Application UI API](TestAutomation/Application-UI-API.md). Task 003
  qualifies it live and task 004 reuses it.
- Every task runs its VM tests on the VMs hosted on `myserver`: pass
  `--vmhost myserver` to every VM launcher and tool. Run independent,
  well-scoped work in parallel up to that host's capacity, which the shared
  scheduler admits by compute units, and never run `tools/test-vm` while
  `tools/prepare-vm` runs.

## When the plan is done

Task 008 moves everything that lasts into its owner. After it closes, delete
this file, the [task queue](Soft-App-Settings-Refusal-Task-Queue.md) and the
`docs/Soft-App-Settings-Refusal-Tasks` folder in one commit. No other document
links to them.
