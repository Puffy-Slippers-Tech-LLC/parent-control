# Fedora KDE Plasma Desktop 44 and 45

Task queue: [Ordered task queue](Fedora-KDE-Task-Queue.md).
Next task: **001 — [Check that children can return to their work on Fedora](Fedora-KDE-Tasks/001.md)**.

Add Plasma Login Manager and Plasma Wayland to the existing Fedora 44 and
45 RPMs on x86_64. Build on working Kubuntu 26.04 and Fedora Workstation.
Both Plasma integrations are unreleased. Replace superseded Kubuntu code
directly. Keep released GNOME upgrades working. Scope ends at local
qualification and support metadata.

[Plasma design](SystemDesign/Plasma.md) · [Fedora differences](SystemDesign/Plasma.md#fedora-kde-44-and-45) · [Installed requirements](SystemDesign/Plasma.md#fedora-kde-qualification)

First check native return and keyboard input. Keep the Fedora pairing
inactive until the sign-in, station, locker and removal paths are ready.
Check the shared changes on the DEB and the RPM. Keep clean KDE installation
separate from mixed-desktop testing. Only the final task changes support
flags.

## Execution

The [registered Fedora KDE families](../config/environment.json) currently
have one general VM each on `local`, outside the default host filter.
Use the named families in each installed brief with `--vmhost 'local'`
for direct installed commands too. Select the full pool for the plan.

```sh
tools/execute-plan 'docs/Fedora-KDE-Plan.md' --check
tools/execute-plan 'docs/Fedora-KDE-Plan.md' --vmhost 'local' \
  --vm 'fk44,fk45,ku26,u26,f44,f45'
```

## Checks and cleanup

- Follow [execution and review](Execution-Plans.md#execution-and-delegation)
  and the [build and test rules](../AGENTS.md#tests-and-acceptance).
  Use the configured independent reviewer for core backend changes.
  After the last build-affecting edit in each task, run
  `tools/build_package.py` in its default queue for the affected targets.
  Keep the [design owners](System-Design.md) current as each change lands.
- Use the [VM mandate](Mandates/VM-Mandate.MD) and
  [installed runner](../tests/integration/README.md). Keep SELinux enforcing.
  Report each declared target separately after the attempt and cleanup.
  Preserve expected and actual outcomes under [failure handling](../tests/README.md#handling-test-failures).
- Follow [E2E implementation](../tests/e2e/README.md#verify-edits),
  [test scope](Mandates/Test-Scope-Mandate.md) and the
  [UI mandate](Mandates/UI-Automation-Mandate.MD). A case name marked
  **planned** has no qualified Fedora KDE binding yet. Resolve it against
  the current [inventory](../tests/e2e/scenarios.json) first. Names beginning
  with `kubuntu-` identify the original Plasma journeys. Reuse their IDs
  and shared behavior with the Fedora provider. Run the exact registered
  IDs on each declared family. Register a new variant only for a distinct
  outcome.
  Keep private observations and faults in engineering checks.
- Leave lasting behavior, limitations and checks in their
  [owning documents](TestAutomation/README.md#document-ownership).
  The queue and briefs are temporary. Completed rows need only a short
  result. [Completion rules](Execution-Plans.md#accepted-evidence-lifetime-and-historical-recovery)
