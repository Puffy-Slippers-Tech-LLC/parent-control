# Snap enforcement

The broker uses the same per-child Snap policy for GNOME and Plasma. It
resolves the app behind each public Snap command, verifies kernel refusal
under the child's UID and closes eligible processes when the operation
requires it. [System case 323](../../tests/integration/README.md#firefox-at-desktop-entry)
checks Firefox launches, recovery and closure around a child's password sign-in.
[Broader acceptance](#conditions-for-shipping) is pending. See
[application access](../Specification.md#application-access) and
[known limitations](../Snap_Limitation.md).

## What changes on Kubuntu

On VM 51 the broker kept Firefox Hard Blocked throughout the one-time grant.
The execution rule pointed at a symlink to shared snapd. The actual browser
ran on SquashFS outside fapolicyd's watch list. [VM 51 observations](../Snap_Limitation.md#kubuntu-vm-51)

| Step | Required result |
| --- | --- |
| Parent blocks Firefox | Resolve the public command to the Firefox app. Protect its launcher script and browser binary for the child across installed revisions. |
| Parent approves soft apps | Firefox stays in the deny set throughout the update. A different Soft app becomes usable. Open apps stay open. |
| Child signs in through SDDM | Verify the current Snap policy before the active-grant return. Repair drift without changing the grant or closing apps. |
| Child tries to open Firefox | The kernel refuses the protected file even when Plasma shows the launcher. GeckoDriver, Thunderbird and another user's Firefox remain usable. |

## One resolver for all call sites

The [resolver](../../broker/oh_no_parent_control/snap_identity.py) checks
root-owned snapd command links and each read-only SquashFS revision's
`meta/snap.yaml`. It bounds metadata parsing, opens paths relative to pinned
directories and checks mount IDs. The [catalogue](../../broker/oh_no_parent_control/catalog.py)
stores the canonical public command under `/snap/bin` or
`/var/lib/snapd/snap/bin`. Desktop metadata can confirm the identity.
A child-controlled desktop override cannot transfer an existing block.
An uninstalled app keeps its saved choice. A reassigned command fails
verification. [Snap format](https://snapcraft.io/docs/reference/development/yaml-schemas/the-snap-format/)

An app-specific ELF command is eligible. Firefox has a reviewed two-file
layout, the `firefox.launcher` script and `usr/lib/firefox/firefox` browser.
Both must exist and have the expected file types. The resolver excludes
shared commands, command chains, interpreters and paths reused across
mounted revisions. It never executes scripts to infer payloads. Other
script launchers, ambiguous wrappers and layouts without verified payloads
remain unsupported.

## One enforcement path

The [broker adapter](../../broker/oh_no_parent_control/snap_policy.py)
sends a bounded binary request through a private file to a short-lived
systemd unit. The [loader](../../tools/snap_policy.c) holds BPF privileges
outside the broker, verifies the loop backing file, pins links and maps
under `/sys/fs/bpf/onpc_snap` and acknowledges the exact request inode.
An empty marker binds the UID to a digest of the account name under
`/var/lib/oh-no-parent-control/snap-policy`. Replacing a request under
lock invalidates the old inode. A complete account enumeration precedes
retirement of stale owners.

The [BPF LSM hooks](../../tools/snap_policy.bpf.c) check `file_open` and
`bprm_check_security`. They preserve earlier denials and select the child's
map by host UID. A mounted object is identified by device, loop disk
sequence and inode. A second key uses the instance and relative path to
cover known paths under new revision numbers. The loader first installs a
union retaining earlier denials, then replaces the child's map atomically.
A helper child drops supplementary groups and switches UID and GID. It
opens a positive control and checks each requested file against a kernel
observation bound to the probe PID, UID and object. A refusal from another
provider alone cannot satisfy this check.
[Linux LSM BPF](https://docs.kernel.org/bpf/prog_lsm.html) ·
[Kernel map replacement](https://docs.kernel.org/bpf/map_of_maps.html)

The [terminator](../../broker/oh_no_parent_control/app_termination.py)
requires a strict Snap, the matching enforcing AppArmor profile, all four
matching process UIDs and a pinned pidfd. It rechecks before signalling,
waits for exit and repeats the scan for launches in flight. A matching
image without a trusted label prevents a successful closure report.
Processes under other Snap labels stay out of native descendant expansion.
A process name, cgroup or executable alone cannot authorize a signal.
[Process identity contract](../Threat-Model.md#assets-and-authorities)

## Reuse the broker transaction

The [broker](../../broker/oh_no_parent_control/core.py) takes the transaction
lock before the account adapter's policy lock. It derives the full deny set
from [saved choices](../../broker/oh_no_parent_control/preferences.py).
Hard wins when choices share a file. A Soft exception requires a verified
grant, matching account, preferences and live filter. A boot-time deadline
expires the exception across suspend and broker restarts. The deadline
cannot exceed [soft-app time](Soft-App-Time.md#broker-design).

[Startup](Lifecycle.md#broker-readiness) restores strict denials first,
recovers grants, then rechecks eligibility for exceptions. Signals and
the periodic policy pass repeat reconciliation. [Desktop entry](Applications.md#session-entry-reconciliation)
also verifies restrictions before returning for an active or zero-duration
grant. A failure to verify a new block or approval prevents success.
Retained unresolved rules appear through `GetPolicyWarnings`. When a rule
cannot be resolved, the loader retains previous denials and withdraws Soft
exceptions. Independent filters and a completed expiry lock survive Snap
errors. Reversible [package removal](Package-Removal.md#payload-and-reversible-enforcement-cleanup)
retires verified objects and restores owned restrictions on rollback.

## Conditions for shipping

Installed checks must prove loading and selective denial with the target
kernel, bpffs, BTF, security policies and service sandbox. Moving a payload
to a different relative path or exposing a new revision through another
mount before registration still needs a safe handover. A periodic rescan
cannot establish race-free coverage. Hosts without a trustworthy per-app
label, including the investigated Fedora configuration, cannot yet qualify
closure. The broker does not infer it from SELinux's shared process type.

**Acceptance.** On Kubuntu 26.04, first open and close Allowed Firefox.
Replay the grant above through the kiosk. Check Plasma's menu, a browser link,
the public command and `snap run`. Prove both refusal and absence of a fresh
payload or usable window. Verify the positive controls in the table, lock at
soft expiry, unlock with daily time, and restoration of both blocks. Restore
Allowed, open Firefox and save Hard. Only the child's copy should close.

System case 323 covers the password sign-in, launch routes, refusal and closure
on Kubuntu and Ubuntu GNOME. The Kiosk Station screens, window contents, soft
expiry and unlock with daily time remain.

On Fedora with SELinux enforcing,
use the [Snap fixtures](../TestAutomation/E2E-Building-Blocks.md#snap-fixture-preparation)
to prove fresh denial and captured-app closure separately. Include screen-time
control off, direct payloads, alias collisions, classic and multi-app packages,
concurrent launches, failed writes, refresh during launch, reboot and removal.
Keep [deferred cases](../Snap_Limitation.md#e2e-scope-decision) pending until
these checks qualify the supported scope.
