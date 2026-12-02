# Approved time states: execution plan

Implements the [Approved time states](SystemDesign/Approved-Time-States.md)
design on the request station and in the child overlay, with tests for every
state and every transition at the lowest effective scope.

Task queue: [Ordered task queue](Approved-Time-States-Task-Queue.md).
Next task: **009 — [Check saved time while the child is away with daily allowance left](Approved-Time-States-Tasks/009.md)**.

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
  whether GNOME is counting, which replaces `GetAllowanceStatus`. Neither method
  has been released. Other signatures stay as they are.
- The broker owns the arithmetic. The forms only count down between reads.
- Both request surfaces use the shared form. Differences come from the design.
- Keep to eight running VMs or fewer. Never run `tools/test-vm` while
  `tools/prepare-vm` runs.
- Virtual machine tests cover every state and transition, with the
  [time allowance](TestAutomation/E2E-Scenario-Recipes.md#time-allowance-in-the-approved-time-cases)
  for the variance of GNOME and Malcontent.
