# Fedora KDE Plasma Desktop 44 and 45

Task queue: [Ordered task queue](Fedora-KDE-Task-Queue.md).
Next task: **012 — [Check requests and approvals at the Fedora sign-in screen](Fedora-KDE-Tasks/012.md)**.

Fedora 44 and 45 each have one x86_64 RPM for Workstation and
[KDE Plasma on Wayland with Plasma Login Manager](SystemDesign/Plasma.md#fedora-kde-44-and-45).
Product tasks 002–005 and 007–009 are complete.
**Installed Fedora KDE qualification is pending on both releases.**
Task 001 verified [password sign-in and keyboard input on return](SystemDesign/Plasma.md#fedora-kde-observations)
before product installation on guests that also had GNOME.

## Remaining qualification

Use packages built from the current checkout, including the fixes since
009. Check the shared changes against the [qualified Kubuntu baseline](SystemDesign/Plasma.md#kubuntu-qualification-result)
and preserve existing GNOME installations and upgrades.

| Tasks | What to verify |
| --- | --- |
| 006 | Check the shared DEB on Ubuntu and Kubuntu, including SDDM added after the product and Plasma sign-in after an X11 refusal. |
| 010 | Start with clean KDE, without GDM or GNOME Shell. Check [stock Fedora PAM](SystemDesign/Plasma.md#fedora-account-ordering), first install, RPM verification after the widget refresh, reboot and [Parent's experimental notice](SystemDesign/Plasma.md#parent-app-and-diagnostics). |
| 011–013 | Check the locker, approvals and the [one-click station tile](SystemDesign/Plasma.md#plasma-station-tile) shared with SDDM. Both Plasma greeters exclude the station from the desktop menu. A [refused desktop](SystemDesign/Plasma.md#admission-and-retained-sessions) leaves the password prompt open and the saved choice unchanged. |
| 014–016 | Recover the same work after expiry, check limits with and without the widget, then verify [native updates](SystemDesign/Plasma.md#native-pam-updates), removal and reinstall. |
| 017 | Switch managers on mixed desktops. GDM lists the [station session](SystemDesign/Kiosk-Confinement.md#graphical-session-selection) and preselects GNOME again after refusing a limited child's Wayland choice. |
| 018 | Check Workstation upgrades and [automatic setup when Plasma Login Manager is added later](SystemDesign/Plasma.md#shared-plasma-installation). GDM must stay selected until the administrator switches managers. |

Record the accepted targets and limits in 019
only after both releases meet the [installed requirements](SystemDesign/Plasma.md#fedora-kde-qualification).
Leave both Fedora KDE `official_support` flags off until the owner enables
them. Publishing is outside this plan.

## Execution

Use `--vmhost 'local'` for the plan and direct VM tests. Select the
full pool for the plan and the named families for each installed check.
Run independent tests in parallel up to the local host's
[configured capacity](../tests/integration/Environment.md#shared-vm-configuration).
The runner shares that capacity with other VM work on the host.

The [VM registry](../config/environment.json) includes a local VM for each
required family. Check [eligibility](Mandates/VM-Mandate.MD#target-selection)
at launch and verify the actual starting packages in 010.

```sh
tools/execute-plan 'docs/Fedora-KDE-Plan.md' --check
tools/execute-plan 'docs/Fedora-KDE-Plan.md' --vmhost 'local' \
  --vm 'fk44,fk45,ku26,u26,f44,f45'
```

### Optional manual testing

For an early check, use `make install` on a separate clean KDE guest and
reboot. For a build that has passed clean installation and reboot, wait
for 010. After 018, use the tested RPMs for a final pass.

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
