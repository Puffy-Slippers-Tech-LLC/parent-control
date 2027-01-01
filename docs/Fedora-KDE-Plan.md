# Fedora KDE Plasma Desktop 44 and 45

Task queue: [Ordered task queue](Fedora-KDE-Task-Queue.md).
Next task: none.

Fedora 44 and 45 each have one x86_64 RPM for Workstation and
[KDE Plasma on Wayland with Plasma Login Manager](SystemDesign/Plasma.md#fedora-kde-44-and-45).
Task 019 recorded both releases as [qualified with limits](SystemDesign/Plasma.md#fedora-kde-qualification-result).
Tasks 029 and 030 covered the two [lock checks](SystemDesign/Plasma.md#plasma-68-lock-screen)
left open by 011, and both passed on both releases. 029 found the lock
screen open to the child's own processes, so 031 first added a
[product protection](SystemDesign/Plasma.md#plasma-68-lock-screen) that
029 then verified. 030 found that a window manager restart could leave a
desktop without time unlocked for about six seconds. The broker now
repeats its lock request, and the desktop locks again within seconds.
In task 032, Ubuntu briefly reported GNOME unlocked after requests
from the child's own apps. The broker now [locks the desktop again](SystemDesign/Screen-Time.md#gnome-lock-loss-at-zero-time)
at zero time. The check passed on Ubuntu 26.04 and Fedora Workstation 44 and 45.
Both `official_support` flags stay off until the owner
enables them. Publishing is outside this plan.
Task 001 verified [password sign-in and keyboard input on return](SystemDesign/Plasma.md#fedora-kde-observations)
before product installation on guests that also had GNOME.

## Qualification

Use packages built from the current checkout. Check shared changes against
the [qualified Kubuntu baseline](SystemDesign/Plasma.md#kubuntu-qualification-result)
and preserve existing GNOME installations and upgrades.

| Tasks | What to verify |
| --- | --- |
| 006 | Check the shared DEB on Ubuntu and Kubuntu, including SDDM added after the product and Plasma sign-in after an X11 refusal. |
| 010 | Start with clean KDE, without GDM or GNOME Shell. Check [stock Fedora PAM](SystemDesign/Plasma.md#fedora-account-ordering), first install, RPM verification after the widget refresh, reboot and [Parent's experimental notice](SystemDesign/Plasma.md#parent-app-and-diagnostics). |
| 011–013 | Check the locker, approvals and the [one-click station tile](SystemDesign/Plasma.md#plasma-station-tile) shared with SDDM. Both Plasma greeters exclude the station from the desktop menu. A [refused desktop](SystemDesign/Plasma.md#admission-and-retained-sessions) leaves the password prompt open and the saved choice unchanged. |
| 014–016 | Recover the same work after expiry, check limits with and without the widget, then verify [native updates](SystemDesign/Plasma.md#native-pam-updates), removal and reinstall. |
| 017 | Switch managers on mixed desktops. GDM lists the [station session](SystemDesign/Kiosk-Confinement.md#graphical-session-selection) and preselects GNOME again after refusing a limited child's Wayland choice. |
| 018 | Check Workstation upgrades and [automatic setup when Plasma Login Manager is added later](SystemDesign/Plasma.md#shared-plasma-installation). GDM must stay selected until the administrator switches managers. |
| 031 | Keep a child without time out of the desktop when the lock screen opens without the broker's approval, including on Kubuntu. |
| 029 | Record whether the lock screen's authentication worker is isolated from other processes running as the child under stock Fedora policy. Verify that 031's protection holds where it is not. |
| 030 | Verify that the desktop locks again at zero time after KWin restarts while logind still reports it locked. |
| 032 | Record whether a process running as the child can get past the GNOME lock at zero time on Ubuntu and Fedora Workstation. Protect the desktop if it can. |

For 029 and 030, make the new observation mandatory in the installed
case on each Fedora KDE release. Report each target's actual result.
If either release fails or the observation is missing, keep the row
unchecked and record what would unblock it under the
[handoff rules](Execution-Plans.md#execution-and-delegation).
After each task meets the [installed requirements](SystemDesign/Plasma.md#fedora-kde-qualification)
on both releases, update the current lock limits in
[Plasma](SystemDesign/Plasma.md#fedora-kde-qualification-result),
[system design](System-Design.md) and [Fedora packaging](Fedora-Packaging.md).
Preserve the dated observations and unrelated limits.

## Execution

Use only [eligible VMs](Mandates/VM-Mandate.MD#target-selection) on
`myserver`. Pass `--vmhost 'myserver'` and the task's named families to
each VM test command. Run independent tests in parallel up to the host's
[configured capacity](../tests/integration/Environment.md#shared-vm-configuration).
Check the [VM registry](../config/environment.json) at launch for both families.

```sh
tools/execute-plan 'docs/Fedora-KDE-Plan.md' --check
tools/execute-plan 'docs/Fedora-KDE-Plan.md' --vmhost 'myserver'
```

### Optional manual testing

For a manual check, use `make install` on a separate clean KDE guest on
`myserver` and reboot.

Leave Plasma selected. Check that the station appears only in the account
list and one click opens the form without a password. Cancel, then try a
limited child's password at zero time. Check the greeter's final time-limit
message. Approve time at the station, sign in and leave an unsaved draft
open through expiry. Try unlocking and check the lock screen's explanation.
After another approval, return and type in the same draft.

## Checks and cleanup

- Follow [execution and review](Execution-Plans.md#execution-and-delegation)
  and the [build and test rules](../AGENTS.md#tests-and-acceptance).
  Use the selected provider's `frontier` preset for every product code
  task, including implementation, packaging and fixes. If a `workhorse`
  task needs a product change, insert a `Model: frontier` prerequisite
  before resuming it. Core backend changes require [independent
  review](../AGENTS.md#product-boundaries).
  After the last build-affecting edit in each task, run
  `tools/build_package.py` for the affected targets.
  Keep the [design owners](System-Design.md) current as each change lands.
- Use the [VM mandate](Mandates/VM-Mandate.MD) and
  [installed runner](../tests/integration/README.md). Keep SELinux enforcing.
  Report each declared target separately after the attempt and cleanup.
  Preserve expected and actual outcomes under [failure handling](../tests/README.md#handling-test-failures).
- Follow [E2E implementation](../tests/e2e/README.md#verify-edits),
  [test scope](Mandates/Test-Scope-Mandate.md) and the
  [UI mandate](Mandates/UI-Automation-Mandate.MD). Treat each installed
  Fedora KDE binding as planned until its task qualifies it.
  Reuse the [E2E IDs](../tests/e2e/scenarios.json)
  and [system IDs](../tests/integration/system_case_ids.py), including
  names starting with `kubuntu-`. Extend the shared operations at their
  first use. Register a new variant only for a distinct outcome. Run the
  exact registered IDs on each declared family.
  Keep private observations and fault injection in their engineering fixtures.
  Use FEED08's [fixed test destination](TestAutomation/E2E-Building-Blocks.md#customer-artifact-read-boundary)
  for automated diagnostic exports. Keep [product fault observation](../tests/support/README.md#product-failure-observation-in-vm-cases)
  active in installed cases.
- Leave lasting behavior, limitations and checks in their
  [owning documents](TestAutomation/README.md#document-ownership).
  The queue and briefs are temporary. Completed rows need only a short
  result. [Completion rules](Execution-Plans.md#accepted-evidence-lifetime-and-historical-recovery)
