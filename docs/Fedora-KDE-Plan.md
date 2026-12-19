# Fedora KDE Plasma Desktop 44 and 45

Task queue: [Ordered task queue](Fedora-KDE-Task-Queue.md).
Next task: **005 — [Open only the request station from either Plasma sign-in screen](Fedora-KDE-Tasks/005.md)**.

Add Plasma Login Manager and Plasma Wayland to the existing Fedora 44 and
45 RPMs on x86_64. Share Plasma behavior with Kubuntu and each RPM with
Fedora Workstation. Replace superseded, unreleased Kubuntu code in place.
Keep released GNOME upgrades working.

[Plasma design](SystemDesign/Plasma.md) · [Fedora differences](SystemDesign/Plasma.md#fedora-kde-44-and-45) · [Installed requirements](SystemDesign/Plasma.md#fedora-kde-qualification)

[Kubuntu 26.04 LTS is qualified](SystemDesign/Plasma.md#kubuntu-qualification-result).
Task 001 verified [password sign-in and keyboard input on return](SystemDesign/Plasma.md#fedora-kde-observations)
on both Fedora releases before installing the product. Both guests also
had GNOME installed.

1. Complete **product tasks 002–005 and 007–009** with their affected
   checks and builds. Keep Fedora Plasma entry for limited children
   closed until 008 installs the sign-in, station, locker and removal
   paths together. Finish Parent guidance, diagnostics and packaged
   platform checks in 009.
2. Check the changed DEB in **006**. Adapt the shared
   tests and qualify both RPMs in 010–018. Keep clean KDE installation
   separate from mixed desktops and Workstation upgrades.
3. Record the accepted targets and limits in **019**.
   As on Kubuntu, leave both Fedora KDE `official_support` flags off until
   the owner enables them. Publishing is outside this plan.

## Execution

Run VM tests on `myserver`. Select the full pool for the plan and the
named families for each installed check. Use `--vmhost 'myserver'` for
direct commands too, including where a brief still shows `local`.
Run independent tests in parallel up to the server's
[configured capacity](../tests/integration/Environment.md#shared-vm-configuration).
The runner shares that capacity with other work on the server.

Before testing Fedora KDE, check that both `fk44` and `fk45` have eligible
VMs on `myserver` in the [VM registry](../config/environment.json).
Keep every required family in the selection.

```sh
tools/execute-plan 'docs/Fedora-KDE-Plan.md' --check
tools/execute-plan 'docs/Fedora-KDE-Plan.md' --vmhost 'myserver' \
  --vm 'fk44,fk45,ku26,u26,f44,f45'
```

### Optional manual testing

For a first pass **after 009, before 006**, add `--tasks 7` to the launch
above when starting at 002. Both RPMs will include the planned product
changes. Run the command again without the limit to continue. For a build
that has also passed clean installation and reboot, wait until 010 passes.

Use `make install` on a separate clean KDE guest. Try a child's password at zero time,
approve time at the station, then leave an unsaved draft open through
expiry. After another approval, return and type in the same draft.
Check the greeter's final denial message and the lock screen separately.
After 018, use the tested RPMs for a final pass.

## Checks and cleanup

- Follow [execution and review](Execution-Plans.md#execution-and-delegation)
  and the [build and test rules](../AGENTS.md#tests-and-acceptance).
  Use the selected provider's `frontier` preset for every product code
  task, including implementation, packaging and fixes. If a `workhorse`
  task needs a product change, insert a `Model: frontier` prerequisite
  before resuming it. Core backend changes require [independent
  review](../AGENTS.md#product-boundaries).
  After the last build-affecting edit in each task, run
  `tools/build_package.py` in its default queue for the affected targets.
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
