# Single approved-time grant execution plan

Task queue: [Ordered task queue](Single-Grant-Task-Queue.md).
Next task: **003 — [Verify that children can request, pause and use their time](Single-Grant-Tasks/003.md)**.

Implement the [single-grant design](Save-For-Later-Design.md), then verify
installed enforcement, upgrades and customer journeys. Keep the broker, form
and host checks together so the first task delivers one consistent behavior.
Reuse the existing grant paths, test cases and shared operations. Keep
refactoring within the design's scope.

**All VM work must use `myserver`-hosted VMs.** This includes preparation,
installed tests, qualification, diagnosis and cleanup. Each installed brief
names one registered Ubuntu 26.04, Fedora 44 and Fedora 45 target. Use
`--vmhost 'myserver'` for VM-capable launchers that accept it, and preserve
the [VM ownership and observation rules](Mandates/VM-Mandate.MD). If a
target cannot run, keep its acceptance pending. A substitute must be an
eligible `myserver` VM in the same family. Update the affected unfinished
brief and plan selection through the maintained workflow.

Follow the [ordinary plan workflow](Execution-Plans.md#plan-format).
Use the [existing coverage map](TestAutomation/README.md#saved-time-coverage)
to keep host, installed engineering and customer assertions with their
owners. Each task owns its affected checks and cleanup. A product fix
found during installed work also owns its affected host checks, package
build and any required backend review before installed acceptance.

Validate this plan with the read-only check below. Once execution is
authorized, launch it with the explicit server pool.

```sh
tools/execute-plan 'docs/Single-Grant-Execution-Plan.md' --check
tools/execute-plan 'docs/Single-Grant-Execution-Plan.md' --vmhost 'myserver' --vm 'onpc-Ubuntu26.04-101,onpc-Fedora44-201,onpc-Fedora45-301'
```

The launcher owns task close-out, including commit and push, under the
[Git close-out contract](Execution-Plans.md#git-close-out-and-recovery).
