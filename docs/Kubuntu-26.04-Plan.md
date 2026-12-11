# Kubuntu 26.04 LTS support

Task queue: [Ordered task queue](Kubuntu-26.04-Task-Queue.md).
Next task: **001 — [Share the rules for which desktops children can enter](Kubuntu-26.04-Tasks/001.md)**.

Ship screen-time controls on Kubuntu 26.04 LTS x86_64 with SDDM and Plasma
Wayland. Use the same Ubuntu 26.04 DEB for Kubuntu and Ubuntu GNOME, with the
shared broker, GTK request form and GNOME Kiosk request station. Validate the
shared sign-in change and the mixed-desktop gate on Ubuntu 26.04 GNOME.
[Plasma design](SystemDesign/Plasma.md) · [Installed qualification](SystemDesign/Plasma.md#installed-qualification)

Start with the product changes. Build the shared pairing rules, privileged
enforcement, native sign-in, request station and panel before switching on the
SDDM route in the DEB. Replace the existing tests' automatic child sign-in
setup immediately before the product starts refusing that route for limited
children on both login managers. Qualify the resulting package on a clean
Kubuntu baseline without the development sign-in fixture.

Kubuntu is the only new support target. Fedora is out of scope for this plan.
Keep manager hooks, the Plasma integration and package setup at the boundaries
described for [later Plasma targets](SystemDesign/Plasma.md#later-plasma-targets).

## Execution

```sh
tools/execute-plan 'docs/Kubuntu-26.04-Plan.md' --check
tools/execute-plan 'docs/Kubuntu-26.04-Plan.md' --vmhost 'myserver' \
  --vm 'kubuntu26.04-x86_64,ubuntu26.04-x86_64'
```

Use the affected checks and cleanup in each brief. Product tasks 001–007,
009 and 016 use `gpt-6.2-sol` with `xhigh` effort. Core backend changes
require independent review through the configured `backend-reviewer` profile.
For edits that affect the build or payload, run the queued DEB build after the
final affected edit in that task.
[Execution and review](Execution-Plans.md#execution-and-delegation) · [Build mandate](../AGENTS.md#tests-and-acceptance)

```sh
tools/build_package.py --format deb --build-target ubuntu26.04
```

For installed work, use eligible VMs hosted on `myserver` from the declared
Kubuntu and Ubuntu families. Pass `--vmhost 'myserver'` to direct installed
test commands too. Follow the maintained preparation, acceptance and
failure-handling routes.
[VM baseline and ownership](Mandates/VM-Mandate.MD#vm-host-setup-and-baseline) · [E2E implementation](../tests/e2e/README.md#verify-edits) · [Test failures](../tests/README.md#handling-test-failures)

Kubuntu support can be recorded after the packaged admission, expiry and
recovery, station, panel and lifecycle checks pass. The scope ends with local
qualification and support metadata.
