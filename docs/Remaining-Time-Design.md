# Remaining-time execution plan

Task queue: [Ordered task queue](Remaining-Time-Task-Queue.md).
Next task: **001 — [Show both time balances and preserve fixed time when the allowance changes](Remaining-Time-Tasks/001.md)**.

Parent shows today's daily balance plus the one-time grant contribution,
including saved time. Changing an enabled allowance preserves the sampled
fixed-time contribution. The product owner approved the customer rules on
2026-11-28. Task 001 implements both phases, with the display and status reply
first. Task 002 updates and runs the installed journeys.

## VM placement and parallelism

Run all VM testing and its VM prerequisites on `myserver`. Use the eligible
Ubuntu 26.04, Fedora 44 and Fedora 45 pools through the maintained scheduler.
Use `--vmhost myserver` on new VM launches, including nested tests and
qualification. Attach or resume against the same owned selection. If a
required family lacks an eligible server VM, leave the work pending there.
[VM target selection](Mandates/VM-Mandate.MD#target-selection)

```sh
tools/execute-plan 'docs/Remaining-Time-Design.md' --vmhost myserver --vm 'u26,f44,f45'
```

Submit independent cases together so the runner can fill each family queue and
reuse package inputs. The registry currently grants `myserver` 40.5 compute
units, enough for up to nine general VM attempts when the host is otherwise
idle. Heavy attempts cost nine units each. Actual concurrency follows the
registered costs, active reservations, disk admission and available work.
Keep each multi-step journey on its own attempt. Use the maintained parallel
runner for independent host checks within their affected scope.
[VM registry](../config/environment.json) ·
[Execution plan workflow](Execution-Plans.md#execution-and-delegation) ·
[Test scheduling](../tests/README.md#all-established-regressions)
