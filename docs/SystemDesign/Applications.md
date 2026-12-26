# Application policy and enforcement

[System design overview](../System-Design.md)

The broker translates desktop choices into live AccountsService filters,
UID-scoped native execution rules and [Snap policy](Snap-Enforcement.md).
The main entry points are
[catalog.py](../../broker/oh_no_parent_control/catalog.py),
[execution_policy.py](../../broker/oh_no_parent_control/execution_policy.py),
[app_termination.py](../../broker/oh_no_parent_control/app_termination.py),
[core.py](../../broker/oh_no_parent_control/core.py) and
[adapters.py](../../broker/oh_no_parent_control/adapters.py).

## Application policy and enforcement

### Current Snap limitation

[Snap limitations and options](../Snap_Limitation.md) document earlier failures to
block launches on Fedora and Kubuntu, a failure to close a running app on
Fedora, and verification limits for Ubuntu GNOME and classic Snaps. The
[Snap backend](Snap-Enforcement.md) separates public commands from native
execution rules. It requires verifiable app-specific files, kernel refusal
and a trustworthy process label. [System case 323](../../tests/integration/README.md#firefox-at-desktop-entry)
checks installed Firefox launches and closure in a child's desktop.
[Broader acceptance](Snap-Enforcement.md#conditions-for-shipping) remains pending.
Saving a choice or hiding a launcher alone cannot prove enforcement.

Parents select policy by desktop ID; enforcement uses native executable paths,
public Snap commands or full Flatpak refs. Blocking is the union of targets:
an allowed entry cannot override another entry's block on a shared identity.
Hard blocks always apply; a temporary approval may omit soft targets.

Discovery reads the child's XDG directories before system directories. The first
desktop ID wins even when hidden or unlistable. Names and descriptions use the
calling parent's saved language and fall back to the untranslated OS entry.
Language changes do not alter launch targets.

Relative native commands resolve against an explicit absolute desktop `Path`,
then the child's `.local/bin` and `bin`; bare names finally use
`/usr/local/bin`, `/usr/bin`, `/bin`. Discovery never inherits the broker's
administrator PATH or evaluates shell profiles. Native targets are canonicalized
before generic-wrapper exclusion. The fixed AppImageLauncher wrapper resolves
only an existing absolute first-argument `.AppImage` payload that is not itself
a generic launcher. `TryExec` and unsupported layouts do not make a shared
wrapper an application identity.

Each save resolves current desktop IDs again and preserves missing applications'
saved rules. A disappeared ID's wildcard transfers to a new launcher only when
the exact-directory basename glob yields a unique association in both directions.
Conflicting current choices, precise overrides and ambiguous matches stay under
their original IDs. Equivalent duplicate choices may consolidate. Parent shows
an inherited choice and replaces the old ID on the next save; the broker repeats
the association at commit to handle intervening updates. This keeps the existing
preference format.

Parent caches each child's catalogue for the window's lifetime. Reopen Parent
to refresh added or removed launchers; switching children reuses cached lists.
Changing Parent's language also invalidates the cache. See the
[frontend catalogue lifecycle](Frontends.md#parent-controls-and-shared-information).

## Running application identity

After installing and verifying a more restrictive policy, the broker terminates
only matching processes owned by the selected child across their retained
sessions. The save delta comprises newly blocked targets/patterns and soft-to-hard
transitions. Restoring an already-saved soft block after an exception does not
itself add that app to the termination delta.

Native discovery matches direct executables and exact systemd-escaped desktop
application IDs in GNOME/unprefixed scopes and services under the child's
`app.slice`. It captures descendants before signalling, including Steam games
and AppImage payloads that move scopes. Parent start times reject reused PID
links. Every target is independently UID-verified and pinned with a pidfd; no
whole session, user slice or unrelated account is terminated. Snap security-label
and Flatpak instance matching remain separate supported identities.

Mounted AppImages can match through `APPIMAGE`/`APPDIR` only when the source
matches a blocked target/pattern, the kernel executable belongs to that exact
FUSE mount and its metadata identifies the child as owner. Environment values
alone never select an unrelated executable. Runtime identities are derived,
not preferences; diagnostics record counts rather than paths or environment.

## Live filter and execution rules

Broker-written AccountsService `AppFilter` values are blocklists. Complete policy
contains hard and soft targets; approvals that leave soft-app time omit only conditional
targets and their associated wildcard guards. Malcontent/GNOME enforce supported
launcher and Flatpak identities. Snap command paths stay in the filter for
launcher integration. The broker sends their verified files to the separate
kernel policy. An external allowlist supplies no native
targets/patterns until it becomes a blocklist again.

For native bypass routes, fapolicyd mirrors live targets into UID-scoped execute
and open denials. Ordinary targets use exact canonical paths. Existing executables
whose paths contain whitespace or commas use SHA-256 identity; this also denies
identical bytes at other paths for that UID. A precise UI choice therefore need
not produce a path-only kernel clause. Open denials prevent interpreters or
AppImageLauncher from reading a blocked payload and executing a different object;
the selected child cannot read/copy those files. Other accounts remain unaffected.

Concrete denials appear in `01-oh-no-parent-control-deny.rules`, before
distribution trusted-file allows. Wildcard guards and exceptions remain in
`89-oh-no-parent-control.rules`, after distribution language/library restrictions.
Both files change, compile, notify and roll back together under one policy lock;
removal clears both. On an existing enforced administrator/distribution policy,
the early file contains no allowances. A trusted future wildcard match can still
bypass the late guard on that computer.

Fedora may instead use an owned original-permissive mode when the package
transaction proves fapolicyd was absent or an inactive, unmodified stock dependency.
A committed root-owned provenance receipt and matching original-permissive fallback
permit complete early wildcard groups before that fallback and trusted-file
allows. Invalid receipt ownership/schema/fallback identity refuses construction;
missing, uncommitted or preserved-policy receipts keep the ordinary deny-only
early layer. Administrator restrictions must precede those early exceptions and
fallback or replace the mode through guarded lifecycle handling. This is package
state, not a preference, and uses supported fapolicyd 1.3.6/2.0 rules.

### Wildcards and failure isolation

Patterns are absolute paths with `*` or `?` only in the basename, in the
native target's canonical directory. The editor expands a bare name only against
an unambiguous directory. Validation rejects directory whitespace and unsupported
rule characters. Recognized versioned AppImages suggest a stable application
prefix wildcard; saving that default is not a custom override. Existing saved
patterns are not silently rewritten.

A wildcard group places safe-file exceptions before its directory execute guard.
It also guards opens of ELF executables, shared libraries and bad-ELF objects,
covering new AppImages before a rescan while leaving ordinary documents readable.
Existing nonmatching regular files, including non-executable ELF files, receive
exact open exceptions. Existing immediate subdirectories receive prefix allowances;
new nonmatches require reconciliation.

Concrete blocks precede all exceptions; nested guards precede enclosing-directory
exceptions. Explicitly blocked executables need no allowance, even if their names
do not match the wildcard. No hash allowance is emitted, because identical bytes
at a matching filename must remain blocked.

A directory and its exceptions are indivisible. Inspection or representation
failure omits that entire UID/directory group; an unreadable/changing executable
requiring a hash omits only its concrete denial. An unrepresentable non-executable
nonmatch needs no exception only when a bounded no-follow read establishes
non-ELF content. Otherwise the wildcard group is omitted. Other groups/accounts
retain their rules. This deliberate partial-enforcement fallback can leave apps
or future versions unrestricted; it never installs a partial group or changes
the saved wildcard into a precise path.

Preferences and live filters remain intact and every rescan retries the original
rules. Local omissions do not prevent broker startup. Invalid account identity,
preference corruption, storage and compile/reload failures still fail with rollback.

The adapter publishes omitted-rule identities in memory only after successful
notification, including valid cache reuse. Role/target-checked `GetPolicyWarnings`
returns affected desktop IDs, or an empty ID for an unmatched live rule. Parent
shows a persistent notice, refreshes it after saves/polling and opens the ordinary
error report once per changed warning set. Automatic reports contain omission
counts, never app identities or paths.

Screen-time changes preflight aggregate rules with the proposed complete saved
blocklist. Fatal rendering failure leaves limits, grants, extension activation and
preferences untouched; isolated omissions retain their warning behavior.
Commit reconciles again because preflight cannot exclude later external changes.

### Notification recovery and acknowledgement limit

Every broker filter write synchronously reconciles aggregate rules. AccountsService
notifications and a 30-second rescan also refresh supported external changes and
safe nonmatches. The same pass applies the [soft-app end](#soft-app-end).
Startup reconciles before registering D-Bus.

Replacement is atomic. Compilation uses `fagenrules`; notification uses
`fapolicyd-cli --reload-rules`, avoiding the trust refresh of `fagenrules --load`.
A successful-notification cache permits reuse only when disk bytes match this
adapter's recorded success. Reconciliation/removal invalidates it before changes.
Failed forward notification restores and reloads old content; failed rollback
leaves the record unknown. Restoring files alone never establishes success, and
a new adapter starts unknown.

Command completion and AccountsService readback do **not** acknowledge active
daemon policy. Asynchronous rejection/restart or external edits can invalidate
the cache's assumptions. The boot canary proves initial enforcement only.
A ruleset digest emitted before parsing, rule listings and performance statistics
cannot certify an active generation.

[Session-entry reconciliation](#session-entry-reconciliation) checks that the
restored blocks are effective before closing apps. A short-lived system
service starts outside the broker's private mounts, drops to the selected
child's UID and groups, and checks files from a fresh non-dumpable process.
Systemd opens the probe input from a mode-0600 file in the broker's private
runtime directory. The broker removes the file after the launch command returns.
This gives the policy daemon the child's identity from the first read. The probe
must open a fixed unaffected file and receive the kernel's `EPERM` refusal for
each present concrete native target and each present ELF match for a native
wildcard. It opens the resolved file for a concrete symlink and scans only
regular entries for wildcards. Missing payloads and wildcard directories can
remain absent. A readable non-ELF wildcard match leaves entry unconfirmed when
the child's effective permissions allow execution. The open check cannot
verify the separate execute guard for those files. Ordinary non-executable
documents may still open. An omitted rule for a present payload that needs it,
unexpected object or filesystem error, inaccessible control or service failure
also leaves entry unconfirmed. Refusals from FUSE mounts cannot confirm
enforcement. The packaged execution-probe unit drop-in bounds queue time.
The transient service also has finite start, runtime and stop limits.
The broker retries for up to ten seconds and rejects results returned after
that deadline. If confirmation fails, the broker still attempts to close the
matching apps under the child's current policy and reports the app failure.
The broker checks usable screen time again before returning its sign-in or
unlock decision. [Entry requirement](../Specification.md#application-access)

Flatpak uses its integrated filter. The [Snap helper](Snap-Enforcement.md#one-enforcement-path)
verifies denial separately under the child's UID.
Native evidence is limited to opening current payloads in the service's mount
namespace. It cannot establish the active policy generation, identify the
responsible rule or verify future matches, unsupported storage or alternate
execution routes.

### Generation witness design gate

No production save, approval, reconciliation or removal uses a policy-generation
witness. Stronger acknowledgement remains unresolved: fresh rule-attributed
positive execution and a deny control must bind to compiled inputs and a daemon
invocation, reject stale/foreign decisions, partial parsing and permissive/stopped
enforcement, and cover rollback/removal. A marker or nonce denial alone is
insufficient: queue overflow can deny without rule evaluation, and logging can
precede permissive-mode response handling. A product marker also cannot certify
arbitrary administrator rules.

<a id="rule-decision-correlation-boundary"></a>
<a id="bounded-probe-transport-and-open-limits"></a>
<a id="settlement-after-permanent-sender-loss"></a>

### Pre-exec admission for a causal witness

Dormant support in `execution_probe.py`, `probe_channel.py`,
`probe_generation.py` and fixed native gate/witness payloads explores this boundary.
It is not connected to policy commits and never returns a policy receipt;
`executed` remains false even for positive native lifecycle diagnostics.
Kubuntu 26.04's initramfs mounts `/run` with `noexec`, so the witness cannot
start there and installed check 267 fails at that step.

The adapter uses an owned single-use Unix D-Bus sender and a separate shared
read-only observer on the same bus. Only the sender creates/releases a fixed
transient probe unit against the captured unique systemd owner. A retained
asynchronous create reply distinguishes pending, replied, collision and uncertain
outcomes. Bounded local waits never imply remote cancellation or replay.
Pending ownership survives interruptions; collisions never authorize inspection
or mutation of another unit. The observer is never closed or used for mutation.

A private mode-0700 generation holds an exclusive mode-0500 witness copy with
pinned descriptors, inode/content identity and no writable descriptors. Before
admission, the lifecycle binds kernel peer credentials, exact unit/command,
root identity, original job reply, stable invocation, manager owner and effective
four-second job timeout. It consumes admission before its sole send. A selected
gate then pathname-execs that exact witness on the single connected endpoint.
No shell, arbitrary command, FD-exec bypass or broad policy allowance is exposed.

The fixed 40-byte versioned frame protocol rejects extra/truncated data, wrong
stage/invocation, ancillary descriptors and timeouts. Gate I/O shares a two-second
monotonic deadline; witness output has its own two-second deadline. Native frames
and matching terminal observations are diagnostics, not rule-decision attribution.

Recovery never admits again or promotes a failed attempt. Unit reference release
requires retained terminal evidence and create reply; generation collection waits
for unit settlement, client closure and channel cleanup. Permanent sender loss
settles only with the original successful reply/terminal evidence, unchanged
manager, absent sender and confirmed unit absence. Earlier loss, stuck processes,
uncompleted callbacks and manager replacement may remain unresolved.

The broker runtime directory is preserved on stop/restart and cleared at reboot.
Owners delete only recorded identities through retained descriptors; replacement,
hard links, unknown identity or incomplete settlement retain recovery coordinates.
Private ownership is not kernel sealing against hostile root. A restarted broker
cannot adopt or replay lost admission state. Selected native lifecycle, sandbox
and storage checks do not establish broker event-loop/restart recovery, live
replacement/PID-reuse resistance or full policy attribution.

## Session-entry reconciliation

The caller must complete authentication and account validation and hold
input until the broker's entry decision. The broker starts any saved
grant and reconciles enforcement. On [GDM](Screen-Time.md#gdm-entry-binding),
`EnterDesktop` can close matching apps before GDM makes its final desktop
choice. On [Plasma](Plasma.md#admission-and-retained-sessions),
`EnterDesktopForService` and `EnterLockedDesktop` recheck the destination
before applying app policy and again after reading the live timer. The
same check runs after the system looks up the account, prepares Snap
rules or finds running apps, before it sends the change or closes apps.
If entry stops before the broker sends a Snap update, an existing
permission for a valid grant stays in place. If the broker sends the
update but cannot confirm the grant, it restores the full blocklist.
Failed or cancelled authentication closes nothing.
A saved grant without soft-app time closes the apps as it starts, after
the same refusal wait.
If restoring or confirming a block or closing an app fails, the broker
reports the failure once and records the affected timer in the child's
[grant record](State.md#saved-time-grant-records). Its existing 30-second
pass retries while the desktop is open, including after a broker restart.
It also checks a newly unlocked desktop when GDM continues despite a failed
[entry check](Screen-Time.md#gdm-entry-binding). The child panel can ask for
the same check early through `PrepareOwnSession`, which identifies the child
from bus credentials. Neither desktop requires a working panel for recovery.

Under the same transaction lock as approval and revocation, a retry reads
the account, current app rules, grant record and live `ActiveExtension`
again. It checks the desktop before acting. Sign-out, a replacement timer,
pause or revocation supersedes the pending work. The current rules and
remaining soft-app time determine which apps it may affect. Success ends
the retry. This check never starts saved time, changes time, locks the
desktop or signs anyone out. Reconciliation decides by
[soft-app time](Soft-App-Time.md#broker-design):

| Grant state | Effect |
| --- | --- |
| Current with its soft-app end time passed, nonzero and expired, or matches the shortened tuple from a pause | Restore/verify complete saved hard and soft filters and native rules, wait for [refusal evidence](#notification-recovery-and-acknowledgement-limit), then terminate matching child-owned apps across retained sessions. |
| Current with soft-app time left or none ever, including a replacement approval | Verify and repair Snap policy against the grant. Preserve the timer, live filter and running apps. |
| Zero duration | Check owned Snap restrictions without changing the timer or closing apps. |

The request form's remembered soft-app choice is not authority. An expired
nonzero record is not cleared, and a passed soft-app end time stays on the
record while its grant runs, so later calls may repeat reconciliation.
The shortened tuple from a pause is treated as expired at session entry even
if its final seconds are still active in AccountsService. Session entry waits
within a finite deadline if the same child's pause is still resolving. The app
policy change is part of session entry. See the
[saved-time transfer window](Screen-Time.md#saved-time-transfers).

## Soft-app end

The broker's 30-second pass applies each
[soft-app end time](Soft-App-Time.md#when-soft-app-time-ends) when it passes,
also one that passed while the broker was stopped. Under the transaction lock it
re-reads the grant record and `ActiveExtension`; a new approval, pause,
revocation or control change since the wake-up wins. It then restores and
verifies the complete saved hard and soft filters and locks the child's
unlocked local desktops through logind, with no running-app check first.
Session selection excludes desktops that logind already reports as closing.
Confirmation requires the same session identity and a reported lock.
Open soft-blocked apps stay open behind the lock. If the lock cannot be confirmed, it
terminates the matching apps at once; with none open, nothing else changes. A
failed end is reported and tried again on the next pass. Session entry
after the end takes over enforcement, so even a failed app check leaves
only app work to retry. A late pass must not lock the desktop again.
Natural grant expiry
rewrites no policy: soft-app time never outlasts its grant, and GNOME enforces
total time.

## Policy boundaries

Deferred approval and pause leave the live app filter in place. A deferred
approval adds its soft-app minutes to the saved soft-app seconds, or keeps them
when it blocks soft apps. A manual pause saves the unused soft-app seconds
([pause and resume](Soft-App-Time.md#pause-and-resume)). Redemption starts that
soft-app time against the parent's current saved rules with the same verified
filter and termination rules as immediate approval. A newly hard blocked app
stays blocked.

App saves are refused while soft-app time runs. Otherwise they install complete
saved policy, also when an ended soft-app time left soft blocks omitted, and
serialize with approval, revocation and session preparation. Preferences precede
filter reconciliation so rendering sees new patterns. Before termination,
failure restores old preferences/filter; after termination begins, stricter
requested policy remains and failure is reported.

Native enforcement covers rendered paths, hashes and directories; it does not
cover every copied/renamed binary, interpreter, shared wrapper or alternate route.
The [threat model](../Threat-Model.md) retains separate security targets.

## Related design

- [Broker transactions](Broker.md#authorization-and-grant-transactions): approval, revocation and irreversible failures.
- [State](State.md): saved targets and patterns.
- [Screen time](Screen-Time.md#countdown-and-expiry-enforcement): exhaustion and locking.
- [Lifecycle](Lifecycle.md#startup-sign-in-and-update-lifecycle): boot readiness.
