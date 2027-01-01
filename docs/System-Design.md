# System design

Oh No! Parent Control has three unprivileged front ends around one privileged
system D-Bus broker. The broker owns runtime product policy and cross-account
writes. Operating-system services provide enforcement behind that boundary.

The [specification](Specification.md) identifies the installed acceptance
baselines. The GNOME baselines use Shell 50, the version declared by the
packaged child extension.
DEB and RPM installation, reinstallation and upgrades have no distribution,
version or edition gate. The Ubuntu DEB also carries the Kubuntu 26.04
integration, [qualified](SystemDesign/Plasma.md#kubuntu-qualification-result)
with SDDM and Plasma Wayland but not yet marked officially supported. The sole runtime distribution restriction
is [limited-child Plasma entry](SystemDesign/Plasma.md#login-manager-and-desktop-pairing).
Fresh sign-in, greeter return and direct unlock require the manager's own
installed hook and a trusted OS ID. SDDM requires Ubuntu or Kubuntu. Plasma
Login Manager requires Fedora.
A derivative's `ID_LIKE`, package format and installed hooks cannot establish
OS identity. Enforcement continues on running desktops.
Package dependencies and native integration checks still apply.
Each [Fedora 44 and 45 RPM](Fedora-Packaging.md) includes GDM with GNOME
and Plasma Login Manager with Plasma Wayland. The Plasma pairing is
[qualified](SystemDesign/Plasma.md#fedora-kde-qualification-result) on both
releases but not yet marked officially supported.
Both package formats share the payload map, lifecycle templates and activation
classifier.
The specification owns customer actions and results. This design describes the
current implementation and identifies proposals separately.

## How to read this design

This overview answers questions about component responsibilities, trust, and
state ownership. For a scoped question, read the relevant section of one module
below. Each module lists implementation files and conditional links to related
design; follow those links when the task crosses the named boundary. Stop when
you have the context needed for the task.

For example, a request-form layout change needs Front ends. Grant arithmetic
needs the Screen time calculation section; also read Broker transactions if
changing approval or commit behavior. A preference schema change needs
[State](SystemDesign/State.md) and [Data migration](SystemDesign/Data-Migration.md).

## Find the relevant design

| Area | Owning module | Direct sections for scoped questions |
| --- | --- | --- |
| Identity, D-Bus, authorization | [Broker](SystemDesign/Broker.md) | [Accounts](SystemDesign/Broker.md#accounts-and-roles), [method permissions](SystemDesign/Broker.md#broker-interface-and-roles), [approval/revocation](SystemDesign/Broker.md#authorization-and-grant-transactions) |
| Preferences and configuration | [State](SystemDesign/State.md) | [Schemas, defaults, and authorities](SystemDesign/State.md#persistent-and-derived-state) |
| Localization and personal language | [Localization](SystemDesign/Localization.md) | [Infrastructure](SystemDesign/Localization.md#localization-infrastructure), [settings backend](SystemDesign/Localization.md#language-user-settings-backend), [settings GUI](SystemDesign/Localization.md#language-user-settings-gui), [translation lifecycle](SystemDesign/Localization.md#translation-lifecycle-and-shared-ui) |
| Saved-data compatibility and upgrades | [Data migration](SystemDesign/Data-Migration.md) | [Package ordering and retries](SystemDesign/Data-Migration.md#package-lifecycle), [adding migrations](SystemDesign/Data-Migration.md#adding-a-preference-migration), [safety](SystemDesign/Data-Migration.md#safety-contract) |
| Time limits and child sessions | [Screen time](SystemDesign/Screen-Time.md) | [Enablement](SystemDesign/Screen-Time.md#screen-time-model), [calculations and usage](SystemDesign/Screen-Time.md#grant-arithmetic-and-usage-identities), [saved-time transfers](SystemDesign/Screen-Time.md#saved-time-transfers), [countdown/lock/PAM](SystemDesign/Screen-Time.md#countdown-and-expiry-enforcement), [session gate](SystemDesign/Screen-Time.md#session-gate) |
| Plasma desktop support | [Plasma](SystemDesign/Plasma.md) | [Pairing](SystemDesign/Plasma.md#login-manager-and-desktop-pairing), [admission and return](SystemDesign/Plasma.md#admission-and-retained-sessions), [station and panel](SystemDesign/Plasma.md#request-station-and-child-panel), [Kubuntu 26.04](SystemDesign/Plasma.md#kubuntu-2604-lts), [Fedora KDE 44 and 45](SystemDesign/Plasma.md#fedora-kde-44-and-45), [installed qualification](SystemDesign/Plasma.md#installed-qualification) |
| Proposed weekly bedtime backend | [Bedtime](SystemDesign/Bedtime.md) | Broker bedtime check over existing Malcontent daily/grant APIs, PAM and child guard; not implemented |
| Application enforcement | [Application policy](SystemDesign/Applications.md) | [Catalog](SystemDesign/Applications.md#application-policy-and-enforcement), [process matching](SystemDesign/Applications.md#running-application-identity), [execution rules](SystemDesign/Applications.md#live-filter-and-execution-rules), [session reconciliation](SystemDesign/Applications.md#session-entry-reconciliation) |
| Parent, child overlay, kiosk UI | [Front ends](SystemDesign/Frontends.md) | [Shared form and flows](SystemDesign/Frontends.md#main-flows), [remembered selectors](SystemDesign/Frontends.md#request-selector-state) |
| Approved time card on the station and overlay | [Approved time states](SystemDesign/Approved-Time-States.md) | [State machine](SystemDesign/Approved-Time-States.md#the-state-machine), [rules](SystemDesign/Approved-Time-States.md#rules), [every state](SystemDesign/Approved-Time-States.md#every-state), [every transition](SystemDesign/Approved-Time-States.md#every-transition) |
| How long **Allow soft blocked apps** lasts and what ends it | [Soft-app time](SystemDesign/Soft-App-Time.md) | [Amounts](SystemDesign/Soft-App-Time.md#approvals), [end and lock](SystemDesign/Soft-App-Time.md#when-soft-app-time-ends), [pause and resume](SystemDesign/Soft-App-Time.md#pause-and-resume), [panel, reminders and card](SystemDesign/Soft-App-Time.md#what-the-child-and-parent-see), [broker design](SystemDesign/Soft-App-Time.md#broker-design) |
| Restricted request-station account and escape defenses | [Kiosk confinement](SystemDesign/Kiosk-Confinement.md) | [Trust boundary](SystemDesign/Kiosk-Confinement.md#security-boundary-and-assumptions), [selected session/PAM baseline](SystemDesign/Kiosk-Confinement.md#c02-activated-session-baseline), [verification limits](SystemDesign/Kiosk-Confinement.md#verification-scope-and-evidence-limits) |
| Application UI operations and inventory | [Application UI API](TestAutomation/Application-UI-API.md) | Stable IDs, canonical values, runtime inventory and desktop adapters |
| Startup, installation, upgrades | [Lifecycle](SystemDesign/Lifecycle.md) | [Readiness and activation](SystemDesign/Lifecycle.md#startup-sign-in-and-update-lifecycle), [installed layout](SystemDesign/Lifecycle.md#installed-layout) |
| Uninstall and purge | [Package removal](SystemDesign/Package-Removal.md) | [Rollback](SystemDesign/Package-Removal.md#payload-and-reversible-enforcement-cleanup), [account ownership](SystemDesign/Package-Removal.md#pam-and-kiosk-ownership), [purge/retry](SystemDesign/Package-Removal.md#remove-purge-and-retry) |
| Diagnostics and feedback | [Logging and feedback](SystemDesign/Logging-and-Feedback.md) | [Logs](SystemDesign/Logging-and-Feedback.md#logging), [editor/attachments](SystemDesign/Logging-and-Feedback.md#feedback-and-diagnostic-export), [HTTP retries](SystemDesign/Logging-and-Feedback.md#multipart-and-retry-contract) |

## Components and trust

| Component | Responsibility |
| --- | --- |
| Parent GTK app (`parent/`) | Child discovery; Screen Limits and App Limits; automatic saves, matching/filtering, time status and grant revocation; Help, About and feedback |
| Child GNOME Shell extension (`child/`) | Countdown, expiry lock, session-preparation requests, request-overlay and error-report launch, and a per-user countdown-animation context-menu preference; no separate settings window |
| Child Plasma widget (`child/plasma/`) | Optional countdown, reminders and shared request form. The broker records use and locks the desktop independently of the panel. |
| Shared GTK request form (`kiosk/`) | Fullscreen child overlay and dedicated request-only kiosk session with immediate and deferred approval, pause, and use of saved time |
| Shared UI (`common/oh_no_parent_control_ui/`) | About, legal/help links, accessible control descriptions, duration formatting, rich feedback editor, attachments, diagnostic validation and HTTPS submission |
| Root broker (`broker/`) | Caller validation, account/catalog discovery, preference storage, time calculations, approval/revocation, app termination, OS adapters and bounded diagnostics |
| OS integrations | AccountsService live filters/limits/grants, Malcontent usage and PAM checks, fapolicyd native execution rules, GNOME locking/extension activation, Polkit authentication and the restricted kiosk session |
| [Session gate](SystemDesign/Screen-Time.md#session-gate) (`tools/session_gate.c`, `tools/session_gate_sync.py`, `broker/oh_no_parent_control/desktops.py`) | Children with limits must use the sign-in screen. PAM and the shared session overrides admit GNOME Wayland through GDM and eligible Plasma Wayland through SDDM or Plasma Login Manager. |

Front ends call the broker over system D-Bus. It derives caller identity from
bus credentials and revalidates roles, targets, and request inputs before
privileged writes. Front ends access private preferences only through the
broker. Parent startup tests the shared `ListManagedUsers` permission, which
allows administrators and the configured kiosk UID; policy management methods
apply their separate administrator check. The restricted kiosk session provides
no Parent launch route. The Parent App reads the remaining daily balance, grant
contribution and their sum through `GetGrantStatus`, which also says whether
GNOME is counting the child's use, how much soft-app time is left and whether a
game is still open behind the child's lock. Older brokers provide the
legacy daily and usable balances through `GetTimeStatus`. The
broker reads the AccountsService grant and runs a fixed usage helper as the selected child for status, or
as the authenticated approver during a fixed-duration approval. It adds the
stretch of use that Malcontent has not recorded yet from logind's idle state.
The child extension supplies native and public timer endpoints; the broker
selects the timing source, combines it with the live grant and returns a
monotonic deadline for the panel to display locally. The panel and the
reminders show the [time until lock](SystemDesign/Screen-Time.md#time-until-lock):
soft-app time while any is left on the running grant, otherwise usable time,
without saved time. At sign-in and unlock the root PAM helper calls
`EnterDesktop`, which starts a saved grant when daily allowance is left and
then closes blocked apps whose soft-app time has ended.

The GTK feedback worker sends an explicitly submitted report directly over
HTTPS. The broker only supplies validated diagnostics; it does not upload
feedback. The separately deployed portal owns delivery and retention. Its
generic multipart contract and the client's retry rules are described in
[Logging and feedback](SystemDesign/Logging-and-Feedback.md#multipart-and-retry-contract).

A trusted Polkit agent authenticates the selected administrator. Product front
ends never handle the administrator password.
Normal management, approval and enforcement use local services. Only explicitly
opened online links and submitted feedback require Internet access; the broker's
service sandbox permits Unix sockets and local netlink sockets (needed by the
offline session bus for SELinux AVC monitoring), not Internet sockets.

## State ownership and shared constraints

Root-owned per-user preferences hold personal settings and durable parent choices
for children; missing records use defaults. AccountsService holds the live app
blocklist, limit type, daily limit and one-time grant. Malcontent owns measured
usage. The broker derives
UID-scoped fapolicyd execution rules from live filters and saved patterns, and
controls per-account activation of the packaged GNOME extension. Runtime grants,
usage, and generated rules are never imported into preferences. The broker's
separate grant store holds saved time and unfinished transfers. AccountsService
still supplies the running time used for desktop access.
[Saved-time grant records](SystemDesign/State.md#saved-time-grant-records) describes
the state boundary.

Request duration/custom value and soft-app choice are shared per child. Actual
child/approver selector defaults are user-local, non-authoritative UI state;
the kiosk and each child overlay may remember different approvers. Separate
saved mute fields remain in the schema, while sound/lightning and their control
are disabled in the current request UI. The child panel's right-click countdown
animation preference is a separate per-user GSettings value, defaults to false,
and has no policy authority. Feedback drafts, attachment bytes and retry
submissions live only in frontend memory. Removal/purge do not reset ordinary
users' selector files or countdown-animation setting.

The broker stores language in the personal section of the same per-user record
and infrastructure as policy and request choices. The extension and overlay
share the child's selection; parent uses its own account's selection and kiosk
follows the selected child's preference.
Empty means follow the frontend session language, except kiosk uses the selected
child's AccountsService desktop language. Each GTK frontend prompts when this field is empty and saves
it through the caller-scoped D-Bus API, or the kiosk-only child-language API;
its Preferences menu reopens the chooser. Kiosk refreshes on child selection.
Cancel leaves an unset preference empty and setup reappears on the next launch
or kiosk selection of that child.
Parent and request screens have separate dialog UIs, sharing catalogue and locale
resolution. The shared catalogue supplies native language names.
[Localization](SystemDesign/Localization.md) defines per-user GNU gettext
contexts, language application across GTK and Shell, shared-dialog inheritance,
formatting, accessibility and packaged message catalogues. Language changes
preserve policy and in-progress user work; logs and protocol values remain
stable. See [State](SystemDesign/State.md) for the storage and API contract.

- Screen-time control and saved app policy are independent. Temporary approval
  can relax soft blocks for its
  [soft-app time](SystemDesign/Soft-App-Time.md#soft-app-time) while
  preserving hard blocks.
- Exhausting total usable time locks the child session. The broker
  [checks a reopened GNOME desktop](SystemDesign/Screen-Time.md#gnome-lock-loss-at-zero-time)
  and requests another lock if the limited child has no verified time.
  An expired grant alone does not require locking while daily time remains.
  The end of soft-app time
  locks it, with or without a soft-blocked app open. Expiry does not itself terminate
  applications; app-policy transactions, the soft-app end and session
  reconciliation own that behavior.
- Running-app enforcement targets only the selected child's verified processes.
- Reversible writes are read back and rolled back on failure. Termination is
  irreversible: once apps may have closed, failures retain stricter policy;
  approval/revocation restore prior time values. These are not unconditional
  all-or-nothing transactions.
- Structured diagnostics accept only catalogue-approved events and fields at
  production, storage, export and transmission boundaries. Arbitrary text and
  unknown fields are rejected, not automatically made safe by redaction.
  Call-site provenance review still prevents personal data entering otherwise
  permitted fields.

The successful mutation paths have different effects; retaining a time grant
does not imply retaining its soft-app exception:

| Operation | One-time grant | Live app policy | Running apps owned by the selected child |
| --- | --- | --- | --- |
| Turn screen-time control on or off | Cleared on the toggle transition | Complete saved hard and soft blocks | No termination |
| Edit the allowance while control stays on (refused while soft-app time runs) | Shift a running fixed timer by the sampled change in daily balance. Keep saved time or a deadline. | Complete saved blocks | No termination |
| Save app policy (refused while soft-app time runs) | Unchanged | Complete newly saved blocks | Terminate newly blocked targets/patterns and soft-to-hard transitions |
| Approve with soft apps excluded, soft-app time left | Replace using the request calculation. Soft-app time left keeps its end, or starts with a saved grant the approval starts | Hard blocks only | No termination |
| Approve with soft apps excluded, no soft-app time left | Replace using the request calculation | Complete saved blocks | Terminate all matching blocked apps before writing the grant |
| Approve with soft apps included | Replace using the request calculation, with soft-app time per the [approvals table](SystemDesign/Soft-App-Time.md#approvals) | Hard blocks only | No termination, including already-open hard-blocked apps |
| Approve for later (needs a stopped timer) or pause | Saved balance grows, keeping its soft-app seconds and adding approved soft-app minutes. A successful pause, or a deferred approval that clears a fixed grant adding nothing, shortens the running fixed grant and saves the unused soft-app seconds | A paused grant follows the session-entry restoration rule | No immediate termination |
| Use saved time, or enter the desktop with saved time | Consume the saved balance and add its seconds to current usable time. Saved soft-app time starts with it | Hard blocks only while saved soft-app time starts, otherwise complete saved blocks, against the current parent policy | Same termination rules as immediate approval |
| Revoke | Cleared, including an already empty grant | Complete saved blocks | Terminate all matching blocked apps; daily time is unchanged |
| Grant expires naturally | Expired record remains | No immediate product filter write | No termination; lock only when total usable time is exhausted |
| [Soft-app end](SystemDesign/Applications.md#soft-app-end) time passes | Unchanged | Complete saved blocks | No termination; lock the child's desktops, or close matching apps if the lock cannot be confirmed |
| Enter the desktop or prepare session after the soft-app end time, or with an expired or pause-ended grant | Existing record remains | Complete saved blocks | Terminate all matching blocked apps |
| Enter the desktop or prepare session with an active grant that has soft-app time left or never had any, or a zero-duration record | Unchanged | Unchanged | No termination |

The broker's revocation method does not require an active grant. The Parent
button is available while idle when its last displayed total is positive, grant
recovery is pending, or soft-blocked apps are still running as the selected
child, including in a locked desktop with zero time.
Failure/rollback behavior is specified
in [Broker transactions](SystemDesign/Broker.md#authorization-and-grant-transactions).

## Runtime flows and verification limits

The Parent App serializes its automatic saves. Allowance editing is enabled only
while screen-time control is on. Its remaining-time explanation always shows
both daily and grant balances, including zero values. Child discovery refreshes
while Parent stays open; app catalogues load once per child and are reused when
switching children. Reopen Parent to display newly installed/removed launchers.
Changing Parent's language also invalidates the cached catalogues. Saving policy
still resolves current targets at the broker.
Saved custom wildcard rules restore in the UI; an explicit precise override
for an app with a suggested wildcard currently redisplays that default on
preference reload, including failed-save recovery, and can be overwritten by a
later app-policy save. See the
[frontend limitation](SystemDesign/Frontends.md#parent-controls-and-shared-information).

The broker's shared transaction lock covers screen-time controls,
app-policy saves, approvals, revocations, session entry and preparation, and
saved-time writes including recovery. Request-choice persistence keeps its own
write path. Parent policy and screen-time saves, revocations, approvals, pauses,
saved-time use, session entry and explicit extension recovery wait within a
finite bound before revalidating the target and saved control, including when
background monitoring or policy refresh holds the lock. They run off the
service's main loop.
Approval revalidates its preference snapshot
around authentication and
usage queries. Once a request and its cleanup finish, another request may begin
immediately with fresh parent authentication; successful requests add no waiting
period. The installed request forms disable requests for a child whose
control is off; the broker enforces that condition for `RequestOwnAccess`, but
its kiosk-only `RequestAccess` can initialize live time limits without changing
the saved toggle or enabling the child extension. For a saved enabled child,
kiosk approval reasserts extension activation and recovers GNOME's global
extension switch after verifying the grant. UI availability and D-Bus
authorization are therefore separate contracts.

Request-form readiness also differs from duration validity: an invalid custom
value leaves Request enabled when the form is otherwise ready. The form shows
validation feedback and refuses that submission before saving or authenticating.

Fixed requests follow the [transfer rules](SystemDesign/Screen-Time.md#saved-time-transfers).
Rest-of-day instead replaces the grant with the interval to local midnight.
Grant issuance is timestamped before commit/termination finishes; it is not
paused until the child next uses the desktop. On startup and unlock, the child
can request [app reconciliation](SystemDesign/Applications.md#session-entry-reconciliation)
asynchronously. The broker retries failed entry enforcement independently
while the desktop is open. Usable time still governs admission.

Normal broker startup reconciles live AccountsService filters, restores Plasma
protections, reasserts enabled GNOME extensions, and attempts existing graphical-session runtime-cap cleanup before
registering its D-Bus object. It does not replay every saved preference into
AccountsService. Separately, Ubuntu display-manager startup requires fapolicyd's
boot canary and exact child-module trust readiness. The broker launcher also
checks exact trust and honors the boot-scoped product reboot requests. While
a product reboot is pending, role-checked logging, export and read-only kiosk
account/language discovery are available in
[diagnostics-only mode](SystemDesign/Logging-and-Feedback.md#investigation-coverage);
policy methods and the startup-readiness witness refuse with `RebootRequired`.
GDM does not have a broker-readiness dependency.

An isolated executable or wildcard-directory rendering failure omits only the
affected rule/group, retaining other app limits and saved patterns for retries.
Parent shows the affected apps and opens the normal error report without
closing management. This deliberate fallback can leave those apps or updated
versions unrestricted; it does not ignore storage or backend activation failures.
See [rule isolation](SystemDesign/Applications.md#live-filter-and-execution-rules).

Each broker filter write synchronously reconciles native rules, compiling and
requesting a rules-only reload unless its successful-notification cache permits
reuse. Successful commands and account read-back do not acknowledge the daemon's
exact active policy generation. The probe
support modules and deferred generation-witness design in
[Application policy](SystemDesign/Applications.md#generation-witness-design-gate)
are not wired into the production policy adapter's commit path. Keep those
limits distinct from observed installed allow/deny behavior and from the
initial boot canary.

## Diagnostics and customer acceptance

The broker is the sole structured event-file writer under
`/var/log/oh-no-parent-control/<component>/YYYY-MM-DD.events`. Rotations and
incident context are bounded. The export contains validated readable `.log`
files and `system-info.json`, not raw legacy text logs or journals. Parent,
child and kiosk roles may export the same four-component report. Frontends add
reviewed system information; download and Send share the prepared snapshot.
The kiosk hides file choosers and external links while retaining in-app error
reporting. Opening feedback never uploads anything.

The [scenario catalogue](../tests/e2e/scenarios.json) declares installation,
account discovery, policy editing, time exhaustion, both approval surfaces,
launch routes, retained sessions, lifecycle persistence, updates/removal, About
and feedback. Injected-fault and internal-state obligations remain in the
separate system-test queue, outside the UI scenario inventory. Follow the
[E2E building blocks](TestAutomation/E2E-Building-Blocks.md)
for public UI actions and observations; source review, scenario declarations,
and local unit/component checks do not establish completed customer acceptance.
The [customer recipes](TestAutomation/E2E-Scenario-Recipes.md) bind each scenario
to public actions, finite inputs and observable results, including child panel
preferences, daily-only revocation, account changes and natural day boundaries.
They also cover approval after a decision delay, temporary app access by launch
route, and bounded repeated work/game routines with independent child state.
Those histories observe each intermediate result through the public interfaces;
switching away and returning is an action that can itself restore app blocks.
The [inventory reconciliation](TestAutomation/E2E-Building-Blocks.md#inventory-reconciliation)
retains displaced engineering assertions and deferred interactive mute separately.
Scenario declarations and documentation do not qualify an unimplemented route
or establish installed acceptance.

## Package removal lifecycle

See [Package removal](SystemDesign/Package-Removal.md) for cleanup, ownership,
rollback, purge, and reboot notices.

## Maintaining the design

Update details in their owning module; update this master when boundaries,
shared constraints, or reading routes change. Keep modules understandable with
this overview and link to specific sections for additional context. Implementation
entry points belong in modules; the [Makefile](../Makefile) owns the complete
build and installation map.

Use the current production entry points, validators and package activation
classifier to resolve descriptive mismatches. Keep future designs explicitly
deferred and retain existing test obligations; aligning documentation alone
does not change executable expectations or establish a passing release.

Follow [Package update](Publishing.md#package-update-activation) for changed system integration and
[Data migration](SystemDesign/Data-Migration.md) before incompatible saved-data changes.
Consult [E2E building blocks](TestAutomation/E2E-Building-Blocks.md) for validation workflows and the
[threat model](Threat-Model.md) for security targets and remaining verification;
those targets are distinct from the current implementation described here.
