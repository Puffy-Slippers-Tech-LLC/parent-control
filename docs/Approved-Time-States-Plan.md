# Approved time states: execution plan

Implements the [Approved time states](SystemDesign/Approved-Time-States.md)
design on the request station and in the child overlay, with tests for every
state and every transition at the lowest effective scope. Tasks 013 to 018 add
the [rules agreed later](#rules-agreed-after-task-012) for **Request & Use
Later** and **Rest of the day**.

Task queue: [Ordered task queue](Approved-Time-States-Task-Queue.md).
Next task: **019 — [Keep the request form the same size when a message appears](Approved-Time-States-Tasks/019.md)**.

## Decisions on the questions the design left open

| Question | Decision |
| --- | --- |
| Daily allowance used up, one-time grant saved (developer) | The grant starts only at the station, for a signed-out and a locked-out child alike. Sign-in and unlock are refused. |
| Amount saved without a lock (developer) | The number the card shows, from the design's time arithmetic at the existing five-second cutover. |
| Change or recovery in progress at entry (developer) | Sign-in and unlock wait for it and are refused if it does not finish. An unreadable saved grant also blocks entry. Repairing a corrupt record is separate work. |
| Sign-in services (developer) | Fingerprint and smart card behave like password sign-in. Automatic sign-in starts a saved grant too. |
| PAM order | The `auth` step checks readiness and time, because GDM ignores an `account` refusal at unlock. The existing no-argument product line in the `account` stack starts the grant. The stack lines and jump counts stay as they are. |
| Entry step against Use saved time | Both run under the broker's transaction lock and re-read the record. The second one finds a running grant and does nothing (entry) or reports a changed status (station). |

## Boundaries

- Add one root-only D-Bus method for session entry. `GetGrantStatus` also says
  whether GNOME is counting, which replaces `GetAllowanceStatus`, and which app
  choice a running deadline has. Neither method has been released. Other
  signatures stay as they are.
- The broker owns the arithmetic. The forms only count down between reads.
- Both request surfaces use the shared form. Differences come from the design.
- Keep to eight running VMs or fewer. Never run `tools/test-vm` while
  `tools/prepare-vm` runs.
- Virtual machine tests cover every state and transition, with the
  [time allowance](TestAutomation/E2E-Scenario-Recipes.md#time-allowance-in-the-approved-time-cases)
  for the variance of GNOME and Malcontent.

## Rules agreed after task 012

[Request & Use Later needs a stopped timer](SystemDesign/Approved-Time-States.md#request--use-later-needs-a-stopped-timer),
and [Rest of the day cannot be extended or saved](SystemDesign/Approved-Time-States.md#rest-of-the-day-cannot-be-extended-or-saved).
The design documents already describe both. Tasks 013 to 018 change the product
and its tests, and task 007 then finishes the documentation once.

| Question | Decision |
| --- | --- |
| Who enforces the stopped timer | The form explains from the card's own status and sends nothing. The broker refuses a deferred request while a timer runs, and from the overlay while daily allowance is left, which is the rule `PauseGrant` has. |
| Requests during Rest of the day | Only the form holds **Request & use now** back. The parent still approves, and the broker must be able to replace a deadline that came from outside the product. |
| App choice of a running Rest of the day | `GetGrantStatus` reports it as a twelfth value. A deadline without a recorded choice counts as approved without soft-blocked apps. |
| Child panel | It shows what GNOME enforces and no longer adds saved time, because a child in the desktop has no one-time grant saved. |
| Installed coverage | Cases 267–269, 271, 273 and 274 change. Running out with a one-time grant saved now needs a key press on the lock screen and stays host-tested. |
| Changed status reply | The installed engineering checks pin eleven values, so task 018 updates them and runs them again. |
