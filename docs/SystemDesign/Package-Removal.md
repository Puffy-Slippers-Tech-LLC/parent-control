# Package removal lifecycle

[System design overview](../System-Design.md)

Read this for APT removal/purge, rollback, package-owned accounts and files,
PAM restoration, execution-policy baselines, and retry behavior.

Implementation: [prerm](../../packaging/lifecycle/prerm.in), [postrm](../../packaging/lifecycle/postrm.in), [postinst](../../packaging/lifecycle/postinst.in), [uninstall.py](../../broker/oh_no_parent_control/uninstall.py), [package_activation.py](../../packaging/package_activation.py).

Native package-manager removal invokes the installed lifecycle scripts.
The lifecycle targets clean installations: conflicting accounts, hooks, or
fallback rules require administrator resolution and are never adopted or
overwritten.

The package ships `oh-no-parent-control-purge` on both distributions. Run
`sudo oh-no-parent-control-purge` to remove the package and explicitly delete
its saved preferences and logs; `--yes` accepts native package-manager
confirmation for unattended execution without bypassing any guard. Ubuntu
uses APT purge. Fedora uses DNF5 remove with dependency autoremove disabled.
The packaged action creates a finite root-owned intent tied to its live process,
kernel start time and boot. RPM's embedded post-erase callback selects shared
`postrm purge` only when that exact process is its ancestor and active PAM has
been restored. Cleanup therefore runs within the native RPM transaction, before
a concurrent reinstall can create new product state. Stale, canceled, malformed
or unrelated intents preserve ordinary removal. The action then verifies exact
RPM absence and both saved directories absent before reporting success; it
performs no destructive cleanup after the transaction. No source checkout,
RPM force/skip-script flag or independent deletion implementation is involved.

The shared cleanup must finish owned integration, account and execution-policy
restoration before deleting state/logs. Refusals retain the records needed for
resolution. An interrupted or failed Fedora post-erase operation cannot restore
erased payload or the command. Reinstall the package from the RPM/repository,
resolve the conflict, reboot and repeat the packaged purge action. Reboot also
clears an incomplete volatile intent left by an uncatchable interruption.
After ordinary
Fedora removal, the same normal reinstall restores the purge command. Ordinary
RPM erase continues retaining preferences/logs.

## Payload and reversible enforcement cleanup

The executables, Python modules, compiled PAM module, GNOME extension, assets,
desktop entries, session descriptors, D-Bus activation files, systemd units,
and drop-ins are dpkg-owned payload. dpkg removes them; debhelper cleans Python
bytecode and reloads systemd.

The native probe gate/witness and Python adapters are also dpkg-owned payload.
The prefix timeout drop-in under `onpc-execution-probe-.service.d/` is likewise
dpkg-owned; no maintainer-script deletion or runtime-generation cleanup is added.
The broker's mode-0700 probe runtime directory uses
`RuntimeDirectoryPreserve=yes`: broker stop, remove and purge do not recursively
delete separately owned pending generations. A retained generation owner removes
only its settled attempt; unowned residue remains until reboot. No removal path
adopts or signals a probe by pathname. See the
[probe packaging and runtime contract](Applications.md#pre-exec-admission-for-a-causal-witness)
for local regression scope and pending real-systemd/restart qualification.

Debian package removal temporarily masks and stops the broker before changing
enforcement, preventing D-Bus clients from restarting it during removal. While the
packaged code and dependencies are still available, the removal helper finds
the extant accounts named by securely owned preference records and disables the
product extension, clears and verifies `ActiveExtension` before disabling time
limits, clears `DailyLimit`, `LimitType`, and
`AppFilter`, verifies each result, and transactionally removes and reloads the
generated fapolicyd policy. It attempts every managed account before reporting
failure, and package removal stops if any final state cannot be verified.
Both the early concrete-denial file and the late wildcard-policy file participate
in removal and rollback. Final package cleanup removes both before deciding
whether administrator rules remain or the pre-install policy must be restored.
If installation enabled file trust for Ubuntu's `debdb`-only default, cleanup
also restores the recorded original daemon configuration and restarts a surviving
active daemon. A locally modified configuration is preserved and blocks this
automatic restoration; the ownership record remains available for retry.
A mode-`0600` transient snapshot records the exact derived values before the
first write. Version 2 records the product's membership in both GNOME
extension lists and its live Shell activation, or the absence of the GNOME
integration. A child managed on Plasma may have limits without ever enabling
the extension. Rollback preserves unrelated entries and account-wide switches.
Version 3 adds a per-account flag when a [Snap policy](Snap-Enforcement.md)
is owned. The stopped broker's removal helper retires validated Snap requests,
links and maps. Aborting removal restores strict denials before restoring
the grant. The broker verifies any remaining soft-app time at startup.
An interrupted removal with a version 1 snapshot keeps its original boolean
activation decision.
If `prerm` is aborted, `postinst abort-remove` restores and
verifies that snapshot before releasing the removal mask. Rollback enables and
verifies time limits before restoring a grant, so every intermediate state also
satisfies Malcontent's requirement that an active grant has an enabled limit.
The snapshot is removed after either a successful rollback or successful
package removal.

The broker's [saved-time store](State.md#saved-time-grant-records) stays intact
through reversible removal and `abort-remove`. After owned post-erase cleanup,
the package atomically retires the grant directory before discarding the
enforcement snapshot. If interrupted at that point, the next removal, rollback,
or package configuration finishes deleting the retired directory and snapshot
before it can restore enforcement or activate the broker. A completed removal
therefore clears saved time and pending transfers. Purge also deletes the store
along with the rest of the product state. The
[installed engineering histories](../../tests/integration/README.md#saved-time-engineering-checks)
verify the saved balance across rollback, completed removal, reinstall and purge.

Version-4 personal-only preference records contain no policy ownership. The
removal helper excludes those records, so saving a language for an administrator,
kiosk or otherwise unmanaged child does not cause enforcement cleanup for that
account. Migrated records and explicit policy saves retain their policy fields
and remain cleanup targets even when control is disabled. Both record variants
are retained on ordinary remove and deleted on purge.

## PAM and kiosk ownership

Installation uses `pam-auth-update` to enable the product profiles and disable
Malcontent's replacement profile, recording the original Malcontent choice
through debconf's public protocol. Removal restores only that original choice
and never forces replacement of local PAM edits. Product references must be
checked and absent before deleting the PAM module; an unsuccessful check blocks
removal. This follows the [`pam-auth-update` removal guidance](https://manpages.debian.org/testing/libpam-runtime/pam-auth-update.8.en.html).

The selected [lifecycle owner](Lifecycle.md#prepared-owned-lifecycle-migration)
holds the existing exclusive admission, routing and preparation locks while
preparing removal. Native PAM holds the shared admission lease until `pam_end`,
including bounded routing helpers and root-executor teardown. Active admissions
or kiosk executors refuse removal; no process is signalled. The kiosk's original
native expiry is journaled before quarantine. The shared distro PAM owner removes
and verifies product references before payload erasure.

Where Plasma Login Manager is configured, the [Plasma installer](../../packaging/plasma.py)
owns a link from `/usr/libexec/oh-no-parent-control-nologin` to
`/usr/sbin/nologin`. It checks the ownership record and target before
cleanup. Under quarantine it restores the native shell on the reserved
account before retiring the link. A changed link blocks cleanup and stays
in place for repair. A retry can finish an interrupted removal.

For retained v1.4 state, removal additionally validates the recorded PAM bytes,
credentials/audit identities, current/pending MAC labels and the old lease/boot
boundary. Vendor-module-only kiosk denials precede old-policy unload and survive
payload erasure. The embedded `postrm` finalizer restores only recorded originals
after verified kiosk account/home deletion. It retains the numeric UID marker
until finalization succeeds, and needs no erased helper or policy. Ordinary PAM
workers retaining an erased module do not veto post-erase cleanup; held leases,
kiosk identities and legacy executors still do.

Abort-remove restores enforcement and shared PAM and requires real rebuilt
PAM/native readiness before releasing a migrated baseline's expiry. A failure
with retained legacy state stays quarantined for configuration retry rather than
opening an old runtime against replaced executable code. Foreign changes retain
their recovery records and refuse cleanup. Existing private executable
generations and runtime locks are left for reboot; no recursive sweep or
arbitrary installed-file deletion is introduced.

After dpkg removes the payload, `postrm` removes generated D-Bus and machine
configuration, the product's generated security integrations, transient package
markers, and the dedicated kiosk account only when a root-owned marker proves
that this package created the unchanged account identity. Installation rejects
an existing reserved kiosk account without that ownership record before changing
its credentials or metadata. Existing owned accounts are validated for home
ownership and administrative privileges before reconfiguration or credential
changes; home setup runs as the kiosk user. Removal requires kiosk sign-out and
an inactive kiosk user service. Cleanup never signals kiosk user processes or
infers process ownership from usernames, environment variables, or host-wide
process scans. The recorded UID, home path and owner, symlinks, and mounts are
validated before deleting the account, its home, and mail. The
public AccountsService `UncacheUser` method clears the package-owned kiosk's
cached icon and session metadata before deleting the account. The
verified package-created home is removed without following symlinks or crossing
mounted filesystems, including files left behind by account deletion. The
ownership marker is retained until cleanup succeeds, allowing safe retries.
An interrupted configuration can also retain the UID-bound account-expiry
transaction described in [Lifecycle](Lifecycle.md#startup-sign-in-and-update-lifecycle).
Removal validates that private record before deleting the account and retires
it only after the owned identity and home cleanup have succeeded. A changed or
unowned record is preserved and refuses cleanup.

## Execution-policy baseline

Before unpacking the first installation, `preinst` saves the original fapolicyd
compiled policy, its backup, and the service's active/enabled state. Removal
rebuilds policy from any remaining administrator rule files. If none remain,
it restores the original compiled policy and undoes the package's service
activation. This explicitly handles fagenrules leaving compiled rules unchanged
when its source directory is empty. A surviving active daemon is synchronously
restarted with the restored policy and configuration. Removal verifies a new,
active systemd invocation before accepting cleanup or retiring the baseline;
a failed or policy-skipped restart retains the records needed for retry.
When administrator rules survive, a restart obligation is recorded in the
baseline before attempting it, so retry still activates them if failure left
the daemon stopped. An already stopped administrator service is left stopped
when no earlier cleanup attempt recorded that obligation.
Symlink substitutions are rejected.
The baseline is retained across upgrades and until successful removal.
An upgrade with a missing baseline fails rather than treating the installed
product's enforcement as pre-existing administrator policy. Systemd reloads
the removed display-manager dependency before stopping fapolicyd, so dependency
stop propagation cannot end the desktop session.

**Acknowledgement limitation:** the earlier adapter reload verifies command
completion, not the daemon's active generation. Final baseline restoration
uses the verified restart above to avoid a reload queued behind trust refresh.
There is no exact generation receipt for adapter rollback; see
[application-policy verification](Applications.md#generation-witness-design-gate).
Any future witness must survive account-policy deletion long enough to verify
removal, then retire before the administrator-rule emptiness check. Ownership,
retry/cleanup and final baseline verification must preserve the existing branch.

## Remove, purge, and retry

After removing its D-Bus activation files, the package releases only its own
temporary mask and clears only its obsolete failed broker unit. Ordinary remove
retains canonical preferences and redacted logs for reinstall. Purge deletes
the product's `/var/lib/oh-no-parent-control` and
`/var/log/oh-no-parent-control` directories. System journals, Ubuntu crash reports,
other packages' state, and reboot markers are not product-owned purge targets.
Purge rejects substituted directory roots and mounted subtrees. Dependencies,
their accounts, usage history, and shared desktop caches remain under their
owning packages' control; removal never performs APT autoremove.
Ubuntu's root-owned, `syslog`-group `/var/log` mode `0775` is supported without
allowing writable product log directories or other writable ancestors. Shared
APT/RPM cleanup pins directory identities, checks kernel mount identities
(including same-filesystem bind mounts), then moves the verified log tree into
a private directory before deleting contents through pinned descriptors.
A replacement or interrupted move retains its holding directory under
`/var/log/.oh-no-parent-control-purge-*`; later purge refuses until an
administrator resolves that retained state. It never adopts or recursively
deletes a holding directory by name. Log refusal retains saved preferences;
ordinary remove does not run this saved-log deletion path.
Activation, migration, ownership, and uninstall records are removed only after
successful cleanup. Failed cleanup keeps the records needed for retry; aborted
first unpack removes only its attempt's bookkeeping.
Successful removal also clears the volatile child-trust reboot guard. The
backend activation receipt is removed with its owned rollback directory.

Retention means the Parent App can reload the saved choices. It does not mean
reinstall replays all removal-cleared AccountsService values: broker startup
reconciles live filters and extension enablement, not every saved restriction.
One-time grants are not retained by removal. Reapply screen-time/app settings
through the Parent App when restoring those restrictions.
The managed child's account-wide `disable-extension-version-validation`
preference remains enabled after successful activation and package removal.

Purge does not remove selector defaults or the countdown-animation GSettings
preference from ordinary users' home directories. Extension removal clears the
product's enabled/disabled extension-list entries, not that personal setting.
The package-created kiosk home is cleaned under the ownership rules above.

## Reboot notice

Successful removal records Ubuntu's reboot requirement so existing
display-manager/PAM transactions are renewed at the next boot. The packaged
APT `DPkg::Post-Invoke` hook prints
`*** REBOOT REQUIRED: reboot to finish removing Oh No! Parent Control. ***`
after dpkg's triggers as the last printed output, in bold red on a capable
terminal and plain text in redirected output.
The hook is self-contained because the executable payload
has already been removed. Its APT conffile survives ordinary removal and
reminds on later package transactions while this package's reboot request
is outstanding; purge removes the conffile. Direct dpkg removal records the
Ubuntu reboot requirement without the APT terminal notice.
Removal never forces sign-out, restarts the desktop, or reboots automatically. It adds
only this package's reboot request, preserving other entries without duplicates;
a later purge does not clear or recreate the request after reboot. The reboot
notifier is optional in `postrm`, when dependencies may already be absent; see
[Debian maintainer-script dependency rules](https://www.debian.org/doc/debian-policy/ch-maintainerscripts.html).

Fedora's final RPM erase records the product-owned runtime reboot request for
ordinary removal and explicit purge. Ordinary removal prints the reminder as
the final nonempty product `%postun` line; DNF's own output may follow it under
the [Fedora output contract](../Fedora-Packaging.md#fedora-lifecycle).
The packaged purge command repeats the
same reminder after DNF finishes and the purge postconditions pass, so native
transaction progress does not bury it. A later standalone saved-data cleanup
does not recreate the request after reboot.

## Generated integration ownership

[Session-gate](Screen-Time.md#session-gate) overrides go first. Once the
read-only removal checks pass, and before any other cleanup, removal stops and
disables the gate's units and deletes every
`/usr/local/share/wayland-sessions/*.desktop` file that carries the
`X-Oh-No-Parent-Control-Gate=true` marker. This includes RPM's final erase and
explicit purge. An override left behind without its gate would break that
desktop for everyone. Unmarked files are never touched. Before deleting
an override that SDDM remembers, the sync [points the saved choice back](Plasma.md#login-manager-and-desktop-pairing)
to the original entry. If the write fails, it leaves the override in place
so a retry can still identify it. Abort-remove enables the units and runs
the sync again.

The [shared Plasma installer](../../packaging/plasma.py) checks the recorded
contents and modes of native locker PAM wrappers, backups and
[environment scripts](Plasma.md#shared-plasma-installation), together with
the [Ubuntu adapter's](../../packaging/ubuntu_plasma.py) SDDM configuration
for the X11 greeter and station tile or the [Fedora adapter's](../../packaging/fedora_pam.py)
Plasma Login Manager services and station shell link.
Its private records cover both sides of an interrupted
replacement. Reinstallation restores missing scripts from the packaged
templates. Changed owned files block cleanup. Removal
stops the package's locker socket and workers, retires its live bus rules and
runtime locker settings, and removes owned integrations. The station stays
quarantined during removal. The distribution's Wayland session script,
`env.sh` and any `/etc/xdg/kscreenlockerrc` remain untouched. Ubuntu manages
the common PAM stacks through `pam-auth-update`. Fedora checks the recorded
authselect selection before withdrawing desktop integration, then restores the
original selection and features. Its [native PAM adapter](Plasma.md#native-pam-updates)
checks the planned restoration against the installed RPM headers and checks
both PAM directories for remaining references before profile removal.
Fedora withdraws live policy before retiring the [SELinux file context](Plasma.md#selinux-and-the-system-bus).
Retry and abort-remove use the same ownership checks. RPM preflight
refusal preserves the active desktop. If desktop removal began, abort
restores policy and PAM before activating the desktop and verifying readiness.
The display manager selection and administrator settings remain in
place. On a Plasma-only installation without GNOME Shell or its settings
schema, removal and rollback omit GNOME extension operations.

The historical generated GDM hook is retired only when it matches the package's
ownership copy. A changed owned hook or substituted symlink blocks retirement;
an administrator hook without a package ownership record is preserved, including
through later purge. The selected payload ships no GDM hook template and creates
no replacement hook.
The fallback execution rule uses the same ownership check. Its template lives
under `/usr/share/oh-no-parent-control`, so reinstall recreates that generated
file without relying on dpkg to restore deleted conffiles. Manually deleting a
Debian conffile during ordinary removal preserves its missing state on reinstall;
ownership records and runtime copies avoid resetting administrator conffiles.
The supplemental child-module trust file follows the same ownership contract.
Removal deletes only `/etc/fapolicyd/trust.d/oh-no-parent-control.trust`, then
requests a trust-database refresh if fapolicyd is active. Other trust files and
the distribution's package filter survive. A failed refresh fails cleanup and
is retried on the next removal attempt.
See [Debian configuration-file policy](https://www.debian.org/doc/debian-policy/ch-files.html#configuration-files).
The Polkit rule and actions live under `/usr/share/polkit-1` and are removed by
dpkg; polkitd monitors these directories. Administrator rules under `/etc` survive.

## Related design

- For install/update activation and reboot classification, read [Lifecycle](Lifecycle.md) and [Package update](../Publishing.md#package-update-activation).
- For canonical preferences retained by ordinary removal, read [State](State.md).
