# Can Oh No! Parent Control support Linux Mint 27 Cinnamon?

Task queue: [Ordered task queue](Mint-POC-Task-Queue.md).
Next task: **001 — [Confirm the Mint test machines are ready](Mint-POC-Tasks/001.md)**.

Find out whether a child can use their time, leave work open at expiry,
request more time from the sign-in screen and return safely to that work.
Use real Mint guests to settle the integration decisions. Finish by writing
a separate, executable **`docs/Mint-Plan.md`**, its queue and all its briefs.
Stop there. This investigation grants no product or release acceptance.

## Scope

Start with [Mint 27 Cinnamon](https://www.linuxmint.com/rel_adrien_cinnamon_whatsnew.php)
on x86_64, the shipped LightDM greeter and Cinnamon's built-in locker.
Investigate the default X11 experience and Cinnamon Wayland. The candidate
policy admits limited children only to Cinnamon Wayland, leaves other users'
choices alone and keeps the station in a dedicated Wayland session. Resolve
what happens to a child already using X11 when limits turn on. Preserve
the [sign-in rules](Specification.md#screen-time-setup-and-enforcement),
[station requirements](Specification.md#request-station) and
[threat model](Threat-Model.md#scope-and-attacker). Obtain a decision for
any required behavior change. “27+” starts with the measured 27 baseline
and a way to qualify later releases. It confers no coverage on future versions,
LMDE, MATE or Xfce.

Test the simplest candidate first. Keep the Ubuntu 26.04 DEB, broker,
Malcontent, shared GTK form and GNOME Kiosk. Evaluate reuse of
[broker accounting and expiry](SystemDesign/Plasma.md#usage-expiry-and-recovery)
with an optional Cinnamon applet. Check those assumptions against the
installed packages, version-matched source and [current design](System-Design.md).
Investigate an alternative where a control fails. Do not port GNOME or
KDE internals by assumption.

## Documentation-only commits

**Only execution of the future `docs/Mint-Plan.md` may change product code
for Mint.** This restriction applies to every POC task, prerequisite,
repair and delegated assignment. Before each close-out inspect the owned
diff and report only these Markdown paths for the launcher's commit.

- `docs/Mint-POC-Plan.md`, `docs/Mint-POC-Task-Queue.md` and briefs in
  `docs/Mint-POC-Tasks/`.
- In task 014 only, `docs/Mint-Plan.md`, `docs/Mint-Task-Queue.md` and
  briefs in `docs/Mint-Tasks/`.

Keep unrelated changes untouched. If a required capability needs a
repository code change, identify the separate prerequisite or put the
settled implementation work in the future plan. Never check in a probe.

Use disposable guest experiments with real OS services,
stock tools, harmless sample apps and minimal, reversible probes. A probe
may exercise one native integration point or supply a fixed policy answer.
Keep production code, packages, persistent test infrastructure, coverage,
registry, support flags and customer contracts unchanged. No new test suite,
shipping hooks, fork, publishing or host installation. Do not implement a
parallel broker or use a mock result to settle an OS question. If an existing
product install is useful, use only `make install` inside an owned guest and
isolate the dependencies it introduces from the stock observations.

## VM prerequisite

Use only [registered](../config/environment.json) **`m27`** guests
(canonical family `mint27-x86_64`). VM creation is separate work. The
family was declared with an empty pool at drafting. Re-read the executing
checkout at launch. A row, ISO or Ubuntu fixture path alone proves no Mint
provisioning, package mapping or baseline compatibility. Task 001 checks the
actual route. If no eligible prepared Mint guest exists, leave 001 open
with the exact prerequisite. Never substitute Ubuntu, another family or
the development host. Do not recreate machines or capture a manual baseline
under this plan.

```sh
tools/execute-plan 'docs/Mint-POC-Plan.md' --check
tools/execute-plan 'docs/Mint-POC-Plan.md'
```

The same execution command resumes. Use the [launcher](Execution-Plans.md#common-launcher-interface)
for optional host filtering and task budgets. It reserves no VM. Use
`--vm 'm27'` for family-aware queues and an eligible member's exact name or
ID for each `tools/test-vm` command. Respect the selected hosts, branch,
leases and compute limits. Parallelize independent observations across
available members. Keep each continuous history on one owned guest.

## Live investigation

Tasks 001–012 require live observations on the declared family. Apply the
[VM mandate](Mandates/VM-Mandate.MD), [maintenance commands](Approval-Tools.md#the-configured-test-vms)
and [baseline-only route](../tests/integration/Environment.md#baseline-only-maintenance).
For a fresh disposable run use `tools/test-vm --vm NAME start`, guarded
`exec -- COMMAND` and supported actions on that same instance, then
`tools/test-vm --vm NAME stop`. Confirm restoration and power-off. Keep
Watch active. Preserve existing owners and stop only this task's work.
Reconcile interruptions through the owner before continuing. Keep reusable
prerequisites in preparation and deliberate native changes in the attempt.

Use the [UI route and provider rules](Mandates/UI-Automation-Mandate.MD#route-selection),
[credential protections](../tests/e2e/README.md#credential-staging-and-password-capture-boundary)
and [input guards](Mandates/UI-Automation-Mandate.MD#input-and-independent-results).
Use fixture identities. Bind the foreground account, owner, seat, session,
challenge and focus afresh before sensitive input. Refuse ambiguity or
uncertain replay. Keep passwords out of commands and notes. Verify results
independently of command success, screen appearance and writable hints.
Use [timing rules](Mandates/VM-Mandate.MD#timing-and-slow-vm-resilience)
and [owned storage](Mandates/Test-Storage-Mandate.md). No private desktop
patches, disabling security policy or unguarded input to make a probe pass.

## What counts as an answer

- For each live question compare a working control with the contrasting
  case on the same build. Separate stock behavior, temporary changes,
  source inference and remaining product verification. Record the relevant
  version, action, observed result, failure behavior and chosen interface in
  the [working decisions](Mint-POC-Task-Queue.md#working-decisions). Include
  concise reproduction details sufficient to compose task 012 from scratch.
  Use role labels, no personal data, secrets or proof bundles.
- A disproved hypothesis is a useful result. Select and exercise a viable
  fallback before relying on it. A missing observation, inconsistent result,
  unverified safety boundary or unresolved product decision stays open.
  Use [failure handling](../tests/README.md#handling-test-failures) and the
  [bounded prerequisite route](Execution-Plans.md#execution-and-delegation)
  for new in-scope research. If no safe route exists, report the precise
  blocker, alternatives tried and return condition. Never move a fundamental
  feasibility question into implementation as a routine coding task.
- Complete each task's scoped checks and owned cleanup, record actual results
  for its declared target, update its row and advance the sole pointer.
  Check changed Markdown with `tools/read-only links`. Follow
  [task completion](Execution-Plans.md#accepted-evidence-lifetime-and-historical-recovery).
  Later tasks consume the decisions, without reopening completed tasks or
  collecting old reports. The last two tasks review the choices and produce
  the implementation plan. Neither starts implementation.
