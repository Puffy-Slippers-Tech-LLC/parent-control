# Soft-app time and settings saves during it: execution plan

This plan delivers two things as one piece of work:

- [Soft-app time](SystemDesign/Soft-App-Time.md). **Allow soft blocked apps**
  lasts for the approved minutes. When they end, launch blocks return, and the
  desktop locks if a soft-blocked app is still open.
- The installed cases that saved settings during a soft-app grant. The broker
  refuses such a save ([ONPC-CORE-APPS-011](Specification.md)), and the design
  narrows the refusal to the time while soft-app time runs.

The design document owns the design. This plan, its queue and its briefs hold
only the order of work and what each task changes, and they are
[removed](#when-the-plan-is-done) when the work is done. Task titles say "game
time" for soft-app time.

Task queue: [Ordered task queue](Soft-App-Settings-Refusal-Task-Queue.md).
Next task: **014 — [Check that the desktop locks when game time ends and unlocking closes the game](Soft-App-Settings-Refusal-Tasks/014.md)**.

## Baseline

- The committed refusal change: broker, Parent dialog, messages and
  translations, specification and design documents, unit and component tests.
  It also contains E2E-005's switch to a soft-off approval in
  `tests/e2e/grant_access_case.py` and its Perl twins
  (`onpc_allowance_case.pm`, the grant-access guard in `onpc_password.pm`).
  Host tests, the independent backend review and `tools/build_package.py`
  passed before that commit.
- The approved design in [Soft-app time](SystemDesign/Soft-App-Time.md). No
  product code implements it yet.

## What changes in the product

| | Now | With soft-app time |
| --- | --- | --- |
| How long soft apps stay allowed | The whole one-time grant, which includes the daily allowance left at approval, and after it until the child next enters the desktop | The approved minutes |
| When that access ends with time left | Nothing, until the child next enters the desktop | Launch blocks return at once. The desktop locks if a soft-blocked app is open. |
| Grant record | A yes/no soft-app choice | A soft-app end time, or saved soft-app seconds |
| Parent settings guard | While a running grant allows soft apps | While soft-app time runs |
| Child panel and reminders | Total time | Time until lock: soft-app time while a soft-blocked app runs |
| Approved time capsule | **Soft blocks off** or **on** | **Soft blocks off for 24m**, and a message when a game is still open |
| Parent prompt | That soft apps are allowed for the grant | The soft-app minutes asked for and the soft-app time that results |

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

## Decisions for the installed cases

One rule covers every installed case that approves soft-app time. A case whose
story is not the end of soft-app time approves enough of it for its soft-app
steps, or closes the app before it ends. A case whose story is the end expects
the lock. Task 013 records the rule in the
[time allowance](TestAutomation/E2E-Scenario-Recipes.md#time-allowance-in-the-approved-time-cases).

| Case | Treatment | Task |
| --- | --- | --- |
| E2E-012 cases 30 and 33 | First check of the new parent prompt, with soft apps allowed on top of soft-app time that is left, and with soft apps blocked. | 013 |
| FLOW18 and E2E-038 cases 164–170 | The installed check of the soft-app end: the lock, the unlock that closes the game, a new approval that keeps it, and settings saves afterwards. | 014 |
| Case 266 | The panel and the reminders count down to the lock. | 015 |
| Cases 267–276 | Pause timer saves soft-app time, and the capsule shows it. | 016 |
| E2E-005 cases 9–12 | Soft apps were incidental, so the grant is approved with soft apps off. Changed in the baseline. | 001 |
| FLOW13 daily-dominant profile (E2E-024 case 128, `check_e2e_time_profiles_dominant`) | Soft apps were incidental: E2E-024's game is Allowed. Approve with soft apps off. | 002 |
| E2E-006 cases 13 and 16 | The Soft→Hard save during soft-app time is refused. Then the parent revokes and saves Hard. Case 13 first checks the App Limits refusal. | 003 |
| E2E-050 cases 247 and 248 | Pausing would sign Jordan out, because daily time is still ticking during the break. The in-break allowance edit is refused instead. This case checks the screen-time refusal. | 004 |
| 289b `check_e2e_retained_game_denial` | Re-base it on turning control off, which still keeps the running game and denies a second copy. E2E-050 still uses that operation. | 005 |
| E2E-051 case 251 | Turn control off and on before saving the allowance. Control off withdraws Riley's grant and its soft-app time. | 006 |
| E2E-025 cases 133–135 | Save the daily allowance after the away grant has expired, not while it runs. | 007 |
| Every other executable case | Run it, and apply the rule above where soft-app time changed the outcome. | 017 |

## Boundaries

- Product code is written with `claude-opus-5-5` at `xhigh` effort. Tasks
  009–012 declare both. A later task that finds a product defect does not fix
  it in its own session: it hands the fix over as a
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
