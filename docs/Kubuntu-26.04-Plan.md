# Kubuntu 26.04 LTS support

Task queue: [Ordered task queue](Kubuntu-26.04-Task-Queue.md).
Next task: **028 — [Verify diagnostics export and sign-in results on Kubuntu](Kubuntu-26.04-Tasks/028.md)**.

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

Kubuntu is the only new support target. Plasma on Fedora is out of scope for
this plan. Task 023 changes the shared broker, so it is checked on every
supported platform, including Fedora GNOME.
Keep manager hooks, the Plasma integration and package setup at the boundaries
described for [later Plasma targets](SystemDesign/Plasma.md#later-plasma-targets).

## Execution

Task 028 starts with the existing FEED08 export API. Its remaining work is the
guarded Plasma qualification and sign-in result matching in the exported ZIP.
Use the API's fixed test destination for every automated diagnostic export.

```sh
tools/execute-plan 'docs/Kubuntu-26.04-Plan.md' --check
tools/execute-plan --branch test --agent codex --tasks 1 \
  'docs/Kubuntu-26.04-Plan.md'
tools/execute-plan 'docs/Kubuntu-26.04-Plan.md' --vmhost 'myserver' \
  --vm 'kubuntu26.04-x86_64,ubuntu26.04-x86_64,ubuntu26.10-x86_64,fedora44-x86_64,fedora45-x86_64'
```

Use the affected checks and cleanup in each brief. Core backend changes
require independent review through the configured `backend-reviewer` profile.
For edits that affect the build or payload, run the queued DEB build after the
final affected edit in that task. Task 023 builds every configured target.
[Execution and review](Execution-Plans.md#execution-and-delegation) · [Build mandate](../AGENTS.md#tests-and-acceptance)

```sh
tools/build_package.py --format deb --build-target ubuntu26.04
```

For installed work, use eligible VMs hosted on `myserver` from the families
declared in each brief. Pass `--vmhost 'myserver'` to direct installed
test commands too. Follow the maintained preparation, acceptance and
failure-handling routes.
[VM baseline and ownership](Mandates/VM-Mandate.MD#vm-host-setup-and-baseline) · [E2E implementation](../tests/e2e/README.md#verify-edits) · [Test failures](../tests/README.md#handling-test-failures)

Kubuntu support can be recorded after the packaged admission, expiry and
recovery, station, panel and lifecycle checks pass, and screen and app limits
are shown to work with the countdown widget removed, uninstalled or crashed.
The scope ends with local qualification and support metadata.
