# Oh No! Parent Control functional specification

This specification defines the behavior required for release acceptance on a clean, supported Ubuntu 26.04 Desktop computer. Visual styling, animation, spacing, and other presentation details are outside its scope. A release is accepted only when every applicable statement below is true.
The audience does not need to understand the technical internals: an end user must be able to follow the actions and check the results.

This document describes the installed application's current functionality.
The [system design](System-Design.md) explains implementation and technical
limits. Developer previews and test tools are outside the product specification.
A documented requirement or a runnable test is not evidence that acceptance has
passed; the [scenario catalogue](../tests/e2e/scenarios.json) records automation
readiness separately.

The product manages accounts on this computer. Once installed, its settings,
time requests, parent authentication and enforcement work locally without an
Internet connection. Online Help, website links and feedback delivery need a
working connection. Appearance preferences are included only for their controls,
saved choices and effect on access; their visual rendering remains outside scope.

Terms used below:

- **Child**: a local standard account managed by the product.
- **Parent**: a local administrator who configures or approves access.
- **Parent App**: the administrator's Screen Limits and App Limits window.
- **Child App**: the child's desktop countdown and its request form.
- **Request station**: the dedicated “Oh No! Parent Control” account on the sign-in screen.
- **Daily allowance**: the configured amount of screen time for the current local day.
- **One-time grant** means the child's approved time. A running grant expires even while the child is locked, signed out, suspended or powered off.
- **Saved time** means a paused fixed-duration grant held for later use. Parent includes it in today's remaining time. The child can use it for sign-in or unlock once the timer starts.
- **Hard blocked app**: an app whose block cannot be lifted by a time request.
- **Soft blocked app**: an app that may be included in an approved time request.

For acceptance, use ordinary account creation, sign-in, app launches and package
commands, and inspect the displayed results. Choose short allowances and grants
when observing natural expiry. Observe another user's actual app activity when
checking isolation. Internal fault handling and storage protections also need
the separate technical checks described in the system design.

## 1. Core end-to-end release acceptance

### Installation and startup

- [ONPC-CORE-INSTALL-001] On a clean supported Ubuntu or Fedora computer, a parent can install the package with administrator authentication, read the completion and reboot notice, and restart normally. After reboot the sign-in screen is usable, the request-station account is available, and the Parent App opens for an administrator. Installation preserves existing personal accounts and unrelated settings.
- [ONPC-CORE-INSTALL-002] Installation, reinstallation, upgrades and runtime behavior do not reject a system based on distribution identity, version or edition. A user may choose DEB or RPM on a system using that package format; package dependencies and native integration safety checks still apply. The acceptance baselines remain Ubuntu 26.04 Desktop and Fedora Workstation 44 with GNOME Shell 50. Installation on other platforms does not establish compatibility or live qualification.
- [ONPC-CORE-INSTALL-003] Installation creates the dedicated request-station account. Selecting it from the sign-in screen opens the request-only session without requiring a child or parent password first. Parent authentication is still required to approve access. An unrelated existing account with the reserved request-station identity is preserved and blocks installation.
- [ONPC-CORE-INSTALL-004] A newly managed child starts with screen-time control off, a saved daily allowance of zero, and no app blocks. The parent chooses which restrictions to enable. The product does not create personal child or parent accounts.

### Accounts and access

- [ONPC-CORE-ACCOUNTS-001] The Parent App is available to local administrators. A personal standard account cannot open a management window or change policy by launching the executable another way. The dedicated request station offers no Parent App launch action and cannot save parent policy.
- [ONPC-CORE-ACCOUNTS-002] The Parent App and request station list current local, interactive, standard accounts. Administrator, system, remote and request-station accounts are excluded. The Parent App refreshes its list while open, so an account created after installation can appear without reopening the app. Reopen a request form to obtain its current account lists.
- [ONPC-CORE-ACCOUNTS-003] An approving parent must be a current, unlocked, local, interactive administrator. Ineligible accounts are not offered and cannot approve by another route.
- [ONPC-CORE-ACCOUNTS-004] Each child's settings and grants are independent. Changing one child's settings or granting access affects only that child.

### Screen-time setup and enforcement

- [ONPC-CORE-TIME-001] A parent can turn screen-time control on or off for each child and choose a daily allowance. Enable control before editing the allowance; when control is off, its saved value remains visible but cannot be edited. The Parent App offers 0, 15, 30 and 45 minutes, then half-hour steps from 1 hour through 23½ hours. Custom value accepts whole minutes from 0 through 1439. Empty, nonnumeric, negative, fractional and larger custom values are rejected without replacing the last saved allowance.
- [ONPC-CORE-TIME-002] Zero daily minutes means grant-only mode: with screen-time control on, access requires an unexpired one-time grant.
- [ONPC-CORE-TIME-003] Turning screen-time control on activates the child countdown, including in an existing desktop where activation is available, applies the selected daily allowance, clears the existing grant, and reapplies saved app blocks. An activation failure is reported as a failed change.
- [ONPC-CORE-TIME-004] Changing the allowance while control is already on applies the new daily limit. A running fixed timer moves by the change in remaining daily time measured when the edit is made, with zero as the shortest duration. This preserves the fixed contribution at that sample. A deadline keeps its original end time and a saved grant keeps its balance. Saved app blocks are reapplied, ending any temporary permission to launch soft blocked apps. Reapplying screen-time settings does not itself close running apps.
- [ONPC-CORE-TIME-005] Turning screen-time control off removes the daily restriction and child countdown and clears the grant. The chosen allowance and app rules remain saved. App blocking continues independently of screen-time control.
- [ONPC-CORE-TIME-006] With screen-time control on, the Parent App shows today's remaining time and refreshes it while open. It adds remaining daily allowance to the one-time grant contribution. The grant contributes its saved balance or the part of a running timer beyond remaining daily time. A running contribution and the remaining total count down between status reads. Daily time is used first, including after it renews at midnight. A failed status read is retried, then shown as unavailable.
- [ONPC-CORE-TIME-007] A child with usable time can sign in or unlock using the account's normal credentials. The unlocked desktop displays remaining time in its panel, counting in seconds during the final minute. Hovering over the control explains the remaining time and how to request more time or open its options. At login and after unlocking, the Child App also checks whether an expired grant's app blocks need restoring.
- [ONPC-CORE-TIME-008] When usable time reaches zero, the child's active desktop locks. Unlocking without new time is denied or followed by renewed locking. A fresh login without time is denied. Confirmed exhaustion is explained as a time-limit restriction rather than a wrong password.
- [ONPC-CORE-TIME-009] Natural exhaustion of all usable time locks the managed child's desktop without logging the child out or closing that desktop's apps. Expiry of a one-time grant alone does not lock out a child who still has daily time. Another user's foreground session continues.
- [ONPC-CORE-TIME-010] An unexpired grant permits unlocking a retained child desktop or starting a fresh login. Returning from lock, sign-out, reboot or suspend does not restart the grant's original duration.
- [ONPC-CORE-TIME-011] Daily allowance follows recorded use during the computer's local day. “Rest of the day” grants expire at the next local midnight, including on daylight saving time transition days. A fixed-duration grant may continue past midnight.
- [ONPC-CORE-TIME-012] While screen-time control is on and the child's GNOME desktop is usable, disabling the child extension individually or disabling user extensions globally triggers automatic restoration of the child extension. Global recovery preserves other extensions' individual choices. Turning control off in the Parent App stops this recovery. Recovery is asynchronous and keeps retrying repeated disablement with capped backoff, while confirmed extension errors and crash protection stop unsafe activation loops. A detected child-extension failure opens the standard Child App error report when the desktop is available; opening it sends nothing.

### Application access

- [ONPC-CORE-APPS-001] App Limits lists supported launchable apps available to the selected child, including system apps and apps installed for that child. It does not substitute the parent's personal app list. Hidden launchers and unsupported launchers with no supported app target may be absent. Each child's successfully loaded list is cached for the Parent window's lifetime and reused when switching children. To refresh the list after installing or removing an app, reopen Parent; the list does not refresh continuously.
- [ONPC-CORE-APPS-002] Every listed app has one access rule. The legend explains the rules and the difference between precise and pattern matching. App names use desktop-entry translations for the signed-in parent's saved language when available, falling back to the OS name. The selected child's language does not select these names. Changing Parent's language invalidates all cached app lists and reloads the selected child's list.
- [ONPC-CORE-APPS-003] **Always Allowed** removes that entry's app block. Launchers sharing an executable or app identity share enforcement: allowing one entry does not override another entry's block on the same target. Always Allowed does not exempt the child from screen-time limits or unrelated operating-system restrictions.
- [ONPC-CORE-APPS-004] **Hard Blocked** prevents supported launches until a parent changes the rule. Approving more time cannot remove that block.
- [ONPC-CORE-APPS-005] **Soft Blocked** prevents supported launches normally. A request that explicitly includes soft blocked apps can temporarily permit them.
- [ONPC-CORE-APPS-006] Selecting an access rule saves it automatically. Changing an app from allowed to blocked, or from soft to hard blocked, closes matching apps already running as the selected child in that child's desktop. Saving an unchanged block does not close every previously blocked app. Other users' apps remain open. These rules apply with screen-time control on or off.
- [ONPC-CORE-APPS-007] Blocking prevents use of a supported app, not just discovery of its launcher. A supported native executable is blocked through its app-grid entry, desktop launcher, file manager and command. Supported Snap and Flatpak launches follow their app identities. Current Snap exception: saved choices and launcher filtering do not guarantee blocked execution or running-app closure. The [Snap limitation](Snap_Limitation.md) records confirmed Fedora failures and Ubuntu/classic verification limits. Snap enforcement remediation is explicitly outside active E2E acceptance; Allowed Snap use remains in scope, and native/Flatpak requirements are unchanged.
- [ONPC-CORE-APPS-008] Precise matching covers the app's resolved executable or supported app identity. Native blocks also prevent the child from reading the blocked program file, including when AppImageLauncher would read it to launch an in-memory runtime. For executable paths containing spaces or commas, identical executable copies can share the native block. A same-directory filename pattern can cover versioned AppImage files. Existing nonmatching executables remain usable when the pattern can be applied; a newly added nonmatching program may need the periodic refresh before becoming usable or readable. Ordinary documents and images in a pattern directory remain readable. A pattern that cannot safely preserve existing nonmatches is rejected with a save error.
- [ONPC-CORE-APPS-009] Blocking covers the supported targets selected in App Limits. It is not universal control of copied or renamed programs, scripts using shared interpreters, unsupported shared launchers, websites or remote devices. There are no per-app time quotas, website filters or remote-management features.
- [ONPC-CORE-APPS-010] Saving an app rule resolves an installed app's current target again, so an update between display and save does not leave the rule on its old executable. A disappeared app's saved rule is retained. When exactly one replacement launcher matches exactly one disappeared app's saved wildcard, Parent shows that saved pattern and access choice on the replacement row; the next save moves the choice to its current launcher ID and consolidates equivalent duplicates. Different choices for a current ID, precise overrides and ambiguous matches are not reassigned. Custom wildcard choices remain remembered when access changes to Always Allowed. Saving the detected default or choosing Reset to Default removes the custom override. Current limitation: when an app has a suggested version pattern, reopening Parent, reselecting the child or restoring controls after a failed save displays that pattern even after a precise override was saved. A subsequent app-policy save can apply the displayed pattern; reselect the intended precise rule before saving.
- [ONPC-CORE-APPS-011] Approving soft apps removes only soft blocks from the launch policy. Natural grant expiry does not immediately restore soft-app launch blocks or close open apps. If daily time still permits desktop use, approved soft apps remain launchable until a restoring action occurs. When the child next enters or unlocks the desktop with that grant still expired, the app restores hard and soft blocks and closes matching apps. A current replacement grant preserves the policy and running apps established by its approval. Revocation, an app-policy save, or reapplying screen-time settings also restores the complete saved launch policy; running-app effects follow the operation's own rules.
- [ONPC-CORE-APPS-012] A parent can search apps by name, description or launcher identifier and combine that search with Match Rule and Access Rule filters. Each filter accepts multiple choices or no choices; choosing none shows no apps without changing policy. The match editor offers Save, Cancel and Reset to Default. A precise rule must identify that app's target; a filename alone is accepted when its app directory is unambiguous. Patterns use filename wildcards in that same directory, with a version-independent default suggested for recognized versioned AppImages. Cancel discards the draft; Reset immediately saves the detected default. Empty or unrelated precise rules keep the editor open with an explanation. A rejected pattern save closes the editor, reports failure and reloads the last confirmed choices, subject to the precise-rule limitation above.

### Requesting and approving access

- [ONPC-CORE-REQUEST-001] A child can select the remaining-time panel control to open the fullscreen request form over their desktop. The child identity is fixed to the signed-in child. Opening it repeatedly does not create multiple request overlays.
- [ONPC-CORE-REQUEST-002] The dedicated request station uses the same form and lets the requester select a child. It provides no general desktop, terminal, file browser or parent-management window.
  It uses the selected child's saved product language, defaulting to that child's desktop language when unset. The initial language chooser, request form and upgrade reboot notice use that default from their first presentation. Its standard authentication agent uses the selected language for system-owned buttons and text where system translations are installed; changing language preserves the normal authentication behavior.
- [ONPC-CORE-REQUEST-003] Both forms explain when screen-time control is off for the selected child and disable submission. This is the installed forms' availability rule.
- [ONPC-CORE-REQUEST-004] The default duration choices are 5, 15 and 30 minutes; 1, 2 and 4 hours; Rest of the day; and Custom value. Custom value has inline Minutes and Hours radio buttons, defaulting to Minutes. The value and unit persist together per child across both request surfaces. Custom durations equivalent to 0.1 through 1440 minutes are accepted and rounded to whole seconds. Use a decimal point for fractional values. Empty, nonnumeric and out-of-range values show validation feedback. With accounts and enabled settings loaded, Request remains available; selecting it with invalid input keeps the form open and starts no authentication. A fresh child preference selects 30 minutes with soft apps excluded and 0.1 minutes in the custom field. Existing saved custom values retain their duration and default to minutes.
  Both forms load the child's saved fixed-duration presets, initially using the
  shipped times above. Their Preferences dialog provides a Preset Times tab for
  adding, editing and deleting them. Presets automatically sort from smallest to
  largest. Deleting every
  editable preset is allowed; Rest of the day and Custom value remain hardcoded
  and cannot be customized. Editors accept minutes or hours, rounding entered
  values to one decimal place; untouched presets retain their exact whole seconds.
  Invalid and duplicate durations cannot be saved. Out-of-range feedback in both
  preset editors and custom requests shows the
  allowed range in the selected minutes or hours unit, using decimal values.
  Editor Save updates the draft; main Save persists it and Cancel discards
  uncommitted changes. Removing the
  selected or remembered preset preserves its duration as an equivalent Custom value.
- [ONPC-CORE-REQUEST-005] The requester selects an eligible parent and whether to allow soft blocked apps. The system authentication prompt identifies the child, duration and whether the request is for immediate use or for later. It explains that the soft-app choice applies to the whole resulting grant and identifies any deadline or saved balance being replaced. It requests authentication from that selected parent.
- [ONPC-CORE-REQUEST-006] The parent enters credentials only in the system authentication prompt. Product request forms do not receive, store or display the password.
- [ONPC-CORE-REQUEST-007] One successful authentication approves the complete request. It gives the requester no reusable administrator authorization.
- [ONPC-CORE-REQUEST-008] An immediate fixed approval starts the saved minutes plus the new minutes beyond today's remaining daily time, or adds the new minutes to a running fixed timer while preserving its usable remainder. For example, with 10 daily minutes and 20 minutes left on a running fixed timer, a 5-minute immediate approval gives about 25 usable minutes. Fixed approvals replace a running deadline using only the newly approved fixed minutes. **Rest of the day** replaces the entire current grant with access until the next local midnight, even when the interval is shorter than the time being replaced. Cancellation, denial or a verified failure before replacement preserves the prior grant. An approval that would exceed the accumulated fixed-credit limit fails without replacing the current grant.
- [ONPC-CORE-REQUEST-009] Immediate approval applies both the time grant and the chosen app policy before showing success. The form's estimate is advisory. Approval recalculates using current balances. The granted interval is measured from the approval-time calculation and continues during completion and the confirmation screen.
- [ONPC-CORE-REQUEST-010] Approval without “Allow soft blocked apps” restores hard and soft blocks and closes matching apps running as the selected child before making the new grant available.
- [ONPC-CORE-REQUEST-011] Approval with “Allow soft blocked apps” does not close open apps. Even an already-open hard blocked app remains open, although hard-block rules continue to prevent new supported launches.
- [ONPC-CORE-REQUEST-012] Requests affect only the selected child. Other users' apps remain open.
- [ONPC-CORE-REQUEST-013] Rejected authentication shows “Request denied” with the choices available for retry. Cancelling authentication returns silently to the same form. Locking, switching away from or ending the requesting session while authentication is pending cancels that request, as does closing the requesting app's connection; a later authentication result cannot revive it. Returning to the form requires a new request and authentication.
- [ONPC-CORE-REQUEST-014] Cancel or Escape closes the child overlay or returns the request station to sign-in when no authentication is in progress. Escape dismisses an open account list first. During authentication, use the system prompt's cancellation action before leaving the form.
- [ONPC-CORE-REQUEST-015] Immediate approval shows a confirmation with an immediate exit action and a three-second countdown, then closes the overlay or returns the request station to sign-in automatically. The granted time is already running during this countdown.
- [ONPC-CORE-REQUEST-016] Duration, custom value and soft-app choice are saved per child and shared across the two forms. The request station remembers its last selected child and parent; each child's overlay remembers its own selected parent. A remembered parent on one surface need not match the other surface. Missing or ineligible remembered selections fall back to a currently eligible account.
- [ONPC-CORE-REQUEST-017] Both request forms show one fixed-duration estimate in the footer. It adds today's remaining daily time, the remaining approved fixed time, whether saved or running, and the requested minutes. The same estimate stays in the footer with the flyout open or closed. The flyout contains only **Request & Use Later**. **Rest of the day** shows the local midnight deadline and is available for immediate use only. Loading, invalid-input, denial and waiting-for-approval messages take priority. An unavailable estimate does not prevent an otherwise valid request.
- [ONPC-CORE-REQUEST-018] The current request forms have sound and lightning disabled and expose no mute control. Previously saved child and kiosk mute choices remain separate, but cannot enable sound in this release.

### Saving, pausing and using approved time

- [ONPC-CORE-SAVED-001] Both request forms have **Request time** and **Approved time** tabs. Approved time shows today's remaining total above **Daily allowance left** + **One-time grant left**. Both amounts always appear, including **0m**. Daily allowance left includes current use that GNOME has not recorded yet. One status capsule shows **Timer running** while daily allowance or a one-time grant is ticking and **Timer paused** when there is time left and nothing is ticking. A green hourglass that keeps turning clockwise accompanies **Timer running**, and a still, soft red, crossed-out hourglass accompanies **Timer paused**. Daily allowance is ticking while GNOME counts the child's use and daily allowance is left, whatever is on the screen. The total and its breakdown advance each second: daily allowance counts down first, then the one-time grant. While daily allowance is ticking, the only action is **Pause timer**. Otherwise a saved grant offers **Use saved time**, a running fixed grant that still adds time offers **Pause timer**, daily allowance alone offers **USE ALLOWANCE**, and no time left offers **Request more time**. A running fixed grant that adds nothing beyond daily allowance shows **0m**, and the status and action follow daily allowance. A deadline displays its end time under the capsule and offers **Pause timer**. An unreadable timer shows **Time status unavailable** and **Try again**. [Every state](SystemDesign/Approved-Time-States.md#every-state) lists them all. Both forms open on Approved time when the initially selected child's total remaining time is positive. Otherwise they open on Request time.
- [ONPC-CORE-SAVED-002] **Request & Use Later** needs the selected parent's approval and creates one saved grant containing the remaining approved fixed time plus the new minutes. While daily allowance is ticking, approval leaves the child's desktop unlocked: a running grant moves into the saved grant and play continues on daily allowance. With daily allowance used up, ending a running grant locks the child out until the saved grant is started. In the overlay the child then confirms the lock before the parent prompt, and success locks the desktop and closes the overlay. Other successful deferred approvals show the updated total on Approved time and leave the form open. The latest soft-app choice is stored for the whole saved grant and applies when it is started. If the running timer survives a failed transfer, it remains the only grant and the new minutes are uncredited.
- [ONPC-CORE-SAVED-003] **Pause timer** always ends with nothing ticking and any fixed grant saved. It saves the one-time grant part that Approved time shows, up to the amount of credit that remains, with daily allowance spent first. While daily allowance is ticking, either form warns that **Pause timer** signs the child out and loses unsaved work. Cancelling keeps the desktop open. The station verifies the selected child's credentials if there is more than one eligible child account. After confirmation and any authentication, the broker first saves a running fixed grant and leaves a saved grant untouched. It then gives GNOME up to five seconds to record usage and force-terminates the child's original local desktop sessions even if recording could not be verified. Verified usage permits earlier termination. The overlay's sign-out returns to the login screen. The station stays in front on Approved time and refreshes the allowance after the result. With daily allowance used up, **Pause timer** on a running fixed grant in the overlay asks the child to confirm the lock, then locks the desktop, saves the grant and closes the overlay. Cancelling leaves the timer running. At the station, pausing a fixed grant that runs while the child is away saves it and refreshes Approved time, with or without daily allowance left. For a deadline grant, **Pause timer** explains when playtime ends and leaves both the deadline and the session's lock state unchanged.
- [ONPC-CORE-SAVED-004] With screen-time control enabled, **Use saved time** is offered while daily allowance is not ticking. It starts the whole saved grant once, beyond today's remaining daily time, and applies the saved soft-app choice to the parent's current app rules. Hard blocks remain in force. The overlay closes and refreshes the countdown. The station returns to normal sign-in with the timer already running. With daily allowance left, entering the desktop starts a saved grant in the same way: a new sign-in, an unlock, or coming back through the login screen, by password, automatic sign-in, fingerprint or smart card. A wrong password or a key press on the lock screen starts nothing. A deferred approval that arrives while the child is in the desktop stays saved until the child next enters the desktop or starts it at the station. For allowance-only, **USE ALLOWANCE** returns the station to normal sign-in after a three-second countdown. The child's ordinary credentials are still required to unlock or sign in.
- [ONPC-CORE-SAVED-005] Anyone at the open request station can pause or start already-approved time for the selected eligible child without parent or child authentication, except that **Pause timer** follows [ONPC-CORE-SAVED-003] when it signs the child out. The overlay acts only for its signed-in child. The station refuses a timer action that would lock an active unlocked child desktop. Adding new approved minutes or choosing their app permissions requires the selected parent's approval.
- [ONPC-CORE-SAVED-006] Saved time stays available through kiosk exit, sign-out, service restart and reboot without counting down. With daily time exhausted, a child with saved time cannot sign in or unlock until the grant starts with **Use saved time** at the request station. While a grant change or its recovery is in progress, sign-in and unlock wait for it. If it does not finish in time, or the saved grant cannot be read, entry is refused and the saved grant is left as it was. An interrupted transfer or lost reply calls for a refreshed status before another grant action. Recovery makes the grant available once and keeps the original deadline for a start that already took effect.

The [Request and Use Later design](Request-and-Use-Later-Design.md) gives the full action table.
Installed engineering checks and customer journeys are owned by the
[saved-time engineering checks](../tests/integration/README.md#saved-time-engineering-checks)
and the [E2E scenario recipes](TestAutomation/E2E-Scenario-Recipes.md#save-and-use-a-running-grant-at-the-kiosk).

### Kiosk request lifetime

These outcomes preserve genuine approval and cancellation on the shared request
path. The [Broker lifetime boundary](SystemDesign/Broker.md#request-lifetime-and-effect-admission)
owns the current mechanism and its qualification limits. A “visit” below means
the user's time at the request station, not a private session protocol.

- [ONPC-CORE-KIOSKVISIT-001] Leaving, locking or switching away from a request-station visit cancels its
  request until the broker has finished authentication and all checks and is
  ready to make the first policy change. This includes time spent checking usage
  after the parent has entered a correct password. If cancellation wins, that
  request grants nothing, changes no access policy and closes no apps. Returning
  requires a new request and genuine parent authentication.
- [ONPC-CORE-KIOSKVISIT-002] Once the broker accepts that checked request for policy changes, the original
  request may finish even if the visit ends. Success grants only the originally
  selected child's requested access; failures retain the existing rollback rules.
  A correct password alone, a vanished prompt or a confirmation screen does not
  establish that this boundary was crossed. Events at the boundary follow the
  broker's observed order, as defined in the linked decision.
- [ONPC-CORE-KIOSKVISIT-003] A later visit receives neither the old prompt nor its success screen or
  approval authority. It may see time actually granted to the child. A fresh
  request needs fresh authentication after the original operation and cleanup
  finish. A successful request adds no waiting period before the next request.
- [ONPC-CORE-KIOSKVISIT-004] Another sign-in attempt preserves an already open request-station session.
  It never takes over a pending request or closes someone else's session.
  Contention must leave a safe retry/exit path; it grants no approval authority.
- [ONPC-CORE-KIOSKVISIT-005] Time spent choosing a language, reading a dialog,
  deciding a request or entering a parent password does not count against a
  machine-startup deadline and does not cause forced logout. Machine-work and
  cleanup limits do not impose an authentication idle timeout.

### Revocation, persistence, and failures

- [ONPC-CORE-RECOVERY-001] A parent can select Revoke when settings operations are idle and the last displayed total is positive, grant recovery is in progress, or soft-blocked apps are still running as the selected child. This includes a locked child desktop with zero usable time. The action is available when daily time or saved time is the only balance. A confirmation warns that blocked apps will close and lists currently running soft blocked apps as bullet rows with icons beneath “These running soft blocked apps will be closed:”. Names and icons reuse the App Limits catalogue, including its parent-language selection. The list section is omitted when no listed soft blocked apps are running. The confirmation explains when saved time will be cleared. Cancelling changes nothing. Confirming restores hard and soft blocks, closes matching apps in the selected child's desktop, and withdraws the grant so recovery cannot bring it back. Unused daily time and other users' apps are unchanged. Without usable time the child is restricted.
- [ONPC-CORE-RECOVERY-002] Parent settings and saved request choices survive app closure, sign-out, service restart and reboot. A running grant keeps its original expiry across those events. Feedback drafts have the shorter lifetime specified below.
- [ONPC-CORE-RECOVERY-003] Restarting the settings service reasserts the child component for enabled children and rebuilds execution rules from current app filters. Updated child/request components may require renewed sessions or reboot as directed by the package. Service restart alone does not restart every already-running frontend.
- [ONPC-CORE-RECOVERY-004] Invalid, unauthorized, denied or cancelled requests grant no time and relax no app policy. Remembered request choices may already reflect the last selection. A failed change is never presented as a success.
- [ONPC-CORE-RECOVERY-005] A failure before any apps are closed restores the previous settings and access state where rollback succeeds. Failure to verify restoration is reported as an error; the product does not claim recovery succeeded.
- [ONPC-CORE-RECOVERY-006] Closed apps cannot be reopened by rollback. If closing required apps fails or a later step fails after apps may have closed, already-closed apps stay closed. An app-policy save retains the requested saved block policy. Immediate approval and starting saved time restore the prior grant when rollback verifies the prior native state and retain the stricter app policy. Revocation retains the stricter app policy when restoring native time. A saved balance already withdrawn by revocation stays cleared. The action reports failure, and other users remain unaffected.
- [ONPC-CORE-RECOVERY-007] A form refuses duplicate submissions while approval is pending. App-policy saves, approvals, revocations and session-entry reconciliation reject competing transactions. Once an operation and its cleanup finish, another child-overlay or request-station request may begin immediately, including for a different child at the station. Every request requires fresh parent authentication; a previous success supplies no approval authority.
- [ONPC-CORE-RECOVERY-008] Request failures show an actionable public error without system paths or backend error text. Authentication-agent failure ends that attempt without permanently disabling later requests. A retry can be made after the form/session is usable again.

### Product information

- [ONPC-CORE-ABOUT-001] A parent can open About, read the product name, installed version, copyright and GPL license information, open the installed license text, and return to the same selected child.
- [ONPC-CORE-ABOUT-002] About is also available from both request forms. It identifies the website, privacy notice, support address and legal notices. Parent and child-overlay links can open the browser, mail client or installed legal files. The dedicated request station displays this information without external launch links.
- [ONPC-CORE-ABOUT-003] Help in the Parent App and child overlay opens the product help website. The dedicated request station has no external Help action. Required information and actions remain reachable using normal focus, scrolling and window navigation. The installed commands `oh-no-parent-control-parent --help` and `oh-no-parent-control --help` show their usage without opening a product window; both also have installed command manuals.

- [ONPC-CORE-WHATSNEW-001] Parent release notes use the matching version's Markdown
  body in VersionHistory.md. Kiosk and child overlay use whats-new-child.toml,
  whose records require Product Version and Markdown Content, with optional See
  More link. Child notes may omit releases; only child notes in the latest
  upgrade range are shown. Each source permits one record per version; the source
  determines the audience, without a ShowIn field.
- [ONPC-CORE-WHATSNEW-002] After upgrading from a lower product version, unseen
  notes newer than the immediately previous installed version through the current
  version display together once per user on their matching component, with
  version headings when combining releases. Every upgrade replaces this range,
  even if the previous notes were unread. Fresh installations do
  not automatically display upgrade notes. Kiosk and child overlay share the
  selected child's acknowledgement. Future versions have new eligibility.
- [ONPC-CORE-WHATSNEW-003] The latest upgrade's notes can be reopened from a menu item
  before About. Parent uses “What's New” for the menu item and
  “What's New in v[version]” for the dialog title.
  Content honors Markdown formatting; See More is present only when supplied and
  opens its link. Parent-only records never appear on kiosk or child overlay.
  Both child dialogs explain below the title that only updates for the child
  are shown, with updates for parents omitted.
- [ONPC-CORE-WHATSNEW-004] Successfully displaying/closing a note records its
  acknowledgement and removes saved acknowledgements whose metadata records have
  been deleted. Other retained records remain independent. The current delivery
  implements the [backend contract](SystemDesign/State.md#whats-new-backend).
  All frontends implement the menu, dialog and translated Markdown rendering.
  Automatic dialogs wait for first-time language setup to close: Save uses the
  saved language; Cancel uses the frontend default (the selected child's desktop
  language in kiosk). Parent and child overlay expose supplied link actions;
  kiosk retains its restriction on external launches.

### Feedback and error reports

- [ONPC-CORE-FEEDBACK-001] The Parent App offers Send Feedback. Product errors in the Parent App, Child App and request station can open an editable error report in the same dialog. Error reports use the title “Report an Error,” a pink warning icon, the heading “Sorry about the inconvenience,” and the subtitle “Something went wrong. Help us fix it by sending a report.” Their empty editor prompts “What were you doing when this happened?” followed by “Any additional details can help us reproduce and fix the issue...” Opening feedback or a report sends nothing; the user must select Send Feedback or, for an error report, Send Error Report.
- [ONPC-CORE-FEEDBACK-002] The feedback editor accepts plain text and formatting: headings, bold, italic, underline, strikethrough, numbered and bulleted lists, quotes, code blocks and links, with a remove-formatting action. The reply email is optional. In Parent feedback and error reports, its border is highlighted, and sending a valid draft with a blank reply email asks “Send Feedback Anonymously?” with Send Anonymously and Add Email Address actions. Add Email Address is the default and returns to the email field without sending. Child App and kiosk reports do not ask this question. Empty feedback, malformed email, unsupported hidden characters, excessive text and excessive formatting receive an explanation without sending. The message limit is 5,000 UTF-16 units, so some emoji count as two.
- [ONPC-CORE-FEEDBACK-003] Ordinary feedback preserves its text, formatting, reply address and selected files when closed and reopened in the same Parent App process. If the embedded editor restarts, it restores the last text and formatting received by the app. Exiting the app discards the draft. Repeated errors do not overwrite an active error-report draft; closing that error report ends its draft.
- [ONPC-CORE-FEEDBACK-004] Opening feedback with diagnostics included displays collection progress. Editing and Close remain available; Send and file-attachment actions wait for collection. Collection failure offers Retry collection or explicit Send without logs; the latter submits the current valid draft without the diagnostic attachment. Reopening an ordinary draft refreshes diagnostics unless collection or sending is already in progress.
- [ONPC-CORE-FEEDBACK-005] Diagnostics are optional and initially included. The user can remove and add them again. Parent and child-overlay feedback can save the prepared ZIP to a chosen location for inspection. The download and current submission use the same prepared snapshot. Cancelling the save chooser keeps the draft and prepared logs; a failed save reports the problem and permits another location.
- [ONPC-CORE-FEEDBACK-006] Parent and child-overlay feedback can add and remove explicitly chosen files, showing their names and sizes. At most five files are accepted, each at most 5 MiB; all files plus diagnostics must total at most 8 MiB. Diagnostics alone are limited to 2 MiB. Filenames must be nonempty, at most 180 characters and free of hidden control characters. Cancelling a file chooser preserves the draft. If any file in a selection cannot be accepted, that selection adds no files and existing attachments remain. The app keeps the bytes read when files were added: later changes to the original files do not change the attachment unless it is removed and added again. Submission includes filenames and contents, not their original folder paths.
- [ONPC-CORE-FEEDBACK-007] Request-station feedback offers no Add files, editor attachment shortcut, diagnostic download or external privacy link. Its in-app privacy disclosure, optional diagnostics and explicit Send remain available without opening a general desktop.
- [ONPC-CORE-FEEDBACK-008] The Privacy action explains what feedback sends and that customer-written text, a reply email and selected files may contain personal information. It states that submissions are emailed to support and that mailbox/service-provider retention has no guaranteed fixed deletion period.
- [ONPC-CORE-FEEDBACK-009] Send freezes the selected content and attachments and prevents edits or duplicate sends until completion. Recoverable network/service failures show retry progress for up to 15 minutes while the app remains open. Automatic retries reuse the same submission identity and content. Closing ordinary feedback allows these retries to continue; exiting the app ends them.
- [ONPC-CORE-FEEDBACK-010] Confirmed acceptance by the feedback service clears the submitted draft, reply email and file attachments. If feedback is visible, it closes and shows a thank-you dialog until manually dismissed, with a follow-up note when a reply address was supplied. Background completion does not reopen a closed dialog. The confirmation reports service acceptance, not proof of email delivery to a recipient.
- [ONPC-CORE-FEEDBACK-011] Failed or oversized submissions preserve the draft for correction. An expired or stopped submission explains that an earlier attempt may have succeeded and that submitting again may duplicate it. There is no saved outbox that resumes after app exit.
- [ONPC-CORE-FEEDBACK-012] A request error offers “Report this error,” initially on. Closing the result reviews the report before leaving; turning the option off leaves directly. Successful requests and cancelled authentication do not offer this error-report step. Reports begin with a fixed public explanation and error categories that the user can edit.
- [ONPC-CORE-FEEDBACK-013] Closing an error report during submission offers “Stop sending and close,” ending pending retries before leaving. It cannot recall a request already accepted by the service. After successful sending, the user dismisses the thank-you dialog before the original error flow exits. If reporting cannot open, a simple error-report-unavailable message still allows exit.

### Diagnostics and privacy

- [ONPC-CORE-DIAGNOSTICS-001] The optional diagnostic archive contains a system-information summary and readable Parent, Child, Kiosk and Broker log folders. It includes each component's latest three available recorded dates, which may be nonconsecutive, and shows empty folders where no events exist. Older compatible reports without dates remain explicitly undated.
- [ONPC-CORE-DIAGNOSTICS-002] Automatic diagnostics contain validated technical events, timing and time-balance observations, service availability, software versions, timezone, session type, aggregate account counts and each local interactive parent and child user's saved language preference under generic report-local labels such as `[Parent 1]` and `[Child 1]`. Unset and unavailable preferences are explicit. They exclude account names, account identifiers, email addresses, home paths, application inventories, personal file contents, raw system journals, passwords and raw exception messages. These exclusions do not apply to text and files the user deliberately supplies.
- [ONPC-CORE-DIAGNOSTICS-003] Diagnostic history is bounded. Collection reports unavailable or partial information, discarded records and limits rather than inventing missing data. The report is troubleshooting information, not a complete account-activity or security audit.
- [ONPC-CORE-DIAGNOSTICS-004] All three product roles may obtain the same bounded diagnostics from all four components. Child and request-station access does not expose arbitrary system files or private child preference files. Nothing is automatically uploaded.

### Updates, removal and reinstallation

- [ONPC-CORE-LIFECYCLE-001] A supported package upgrade preserves saved parent and request choices and an eligible child's valid saved time. The package applies the activation appropriate to changed components, including new app processes, service restart, renewed child/request sessions, or a reboot notice. A parent can then reopen the relevant surfaces and verify the retained choices and saved balance.
  Whenever the product's own installation or upgrade has a pending reboot request, opening Parent, Child App or the dedicated kiosk session shows the shared modal explaining that the computer needs a restart for proper operation. Close dismisses the notice without rebooting; the red **Reboot now** button requests a normal system-authorized reboot. Diagnostics remain available, while policy stays unavailable until reboot. Unrelated operating-system or other applications' reboot requests and no-reboot states neither trigger this notice nor block the product.
- [ONPC-CORE-LIFECYCLE-002] Saved-data conversion runs before the upgraded settings service starts. A conversion failure leaves the package configuration incomplete and the service unavailable, with the existing records retained for correction and retry. Newer, unreadable records are not silently replaced with defaults.
- [ONPC-CORE-LIFECYCLE-003] A parent can remove the package through normal package management after leaving the request-station session. Removal disables product time limits and app filters for recorded managed accounts, removes product execution rules and child activation, and removes the package-owned request-station account. It preserves personal accounts and unrelated administrator configuration. A conflict or cleanup failure is reported and prevents unverified cleanup from being treated as complete.
- [ONPC-CORE-LIFECYCLE-004] Ordinary removal retains saved child preferences and product logs for reinstallation. Completed removal clears the grant. Reinstallation can display the retained choices, and a parent can reapply screen-time settings and app rules in the Parent App.
- [ONPC-CORE-LIFECYCLE-005] Purge also deletes product-owned saved state and logs. The package ships an explicit purge action usable without a source checkout on both distributions; Ubuntu also supports native APT purge. It leaves dependency packages, their usage records, system journals and ordinary users' files under their existing owners. Reinstalling after purge starts with fresh parent-policy and shared request defaults; personal request-selector choices and the child's countdown-animation preference may remain.
- [ONPC-CORE-LIFECYCLE-006] Removal records a reboot requirement and normal APT removal prints the removal reboot notice. It does not force logout or reboot. Repeated cleanup preserves unrelated reboot requests and stops when package ownership cannot be verified.

## 2. Component specifications

These statements describe each component through the behavior it contributes.
Technical interfaces, storage formats and verification limits are in the
[system design](System-Design.md).

### Parent App

- [ONPC-COMP-PARENT-001] Opens directly into the main window's layout, with blank panel interiors and visible borders and separators. Each panel reveals its complete content together once loaded; no separate loading window appears. Gives local administrators management controls and refuses to reveal those controls for personal standard accounts. Launching Parent again presents its existing active window. An explicit management-access refusal replaces the blank layout with “Administrator access required” and explains that an administrator must sign in; Close exits without opening management controls or an authentication challenge. Other startup failures may show a reporting-only error window. The request-station account has no supported route to this window and cannot perform its management operations.
- [ONPC-COMP-PARENT-002] Selects one eligible child at a time and loads that child's settings and apps. New accounts appear during refresh without disturbing an existing valid selection. If the selection disappears, another available child is selected; with none, the app explains that no interactive standard account was found. An info icon button beside “Child account” opens a bubble explaining “Only non-admin accounts can be managed.” The button remains available with no eligible accounts; clicking it again, clicking outside or pressing Escape dismisses the bubble.
- [ONPC-COMP-PARENT-003] Screen Limits provides enablement, presets/custom allowance, current time and confirmed revocation. Expanding **How it's calculated** displays **Daily allowance left** + **One-time grant left** = **Total time left**, including when either amount is zero. With no active one-time grant, **Timer running** appears under **Daily allowance left** and the amount counts down each second while GNOME counts daily usage, including in a retained locked session. Under **One-time grant left**, the status shows **Timer paused** for saved time, **Timer running** for a running fixed timer, or the deadline. With screen-time control off, a zero displayed total does not restrict access.
- [ONPC-COMP-PARENT-004] App Limits provides the child-specific app list, searchable descriptions, match/access filters, policy legend, access choices and match-rule editing. Its loading overlay remains until the app list is ready to display; dismissing it reveals the loaded list without a perceptible delay. The loading message stays centered in the visible page while rows load; the message and overlay background disappear together. The legend starts as an icon button to the right of search with a “Show legend” tooltip; activating it opens a floating panel that closes through its close button or a click outside the panel.
- [ONPC-COMP-PARENT-005] Saves automatic changes in interaction order, with loading and conflicting operations guarded. Valid custom allowance edits save after a short pause, Enter or leaving the field. Match-rule drafts require Save or Reset to Default. A failed save reports the failure and rebuilds controls from the last confirmed choices, subject to the precise-rule limitation above. An irreversible app-closing failure follows the stricter-policy rule above, so reopening reloads the actual saved policy.
- [ONPC-COMP-PARENT-007] The focused allowance selector supports keyboard choices. `c` buffers Custom; numeric input requires `m` or `h` (for example `15m` or `2.5h`) and buffers an exact offered preset. A matching option is displayed and appears selected in the expanded popup without changing the allowance or turning the selector into a textbox. Typing leaves the popup open. Incomplete or invalid typing keeps the committed option displayed. Up/Down buffer adjacent choices. Enter confirms the buffered choice and closes the dropdown; confirming Custom focuses its minutes entry. Escape closes the dropdown and discards the buffer without changing the allowance. Leaving the selector also discards unconfirmed input. Shortcuts stay within the selector and do not intercept the custom entry.
  Buffered presets scroll into view in the expanded list, including choices reached by typing or Up/Down. Custom stays visible in the fixed footer.
  Each exact match resets the accumulated typing while retaining the pending choice, so typing `15h` followed by `0m` highlights 15 hours and then 0 minutes without confirming either. Enter confirms only the latest pending choice; Escape retains the original allowance.
- [ONPC-COMP-PARENT-006] Manages policy and revokes grants. Additional time is approved through a child or request-station request. Help, About, ordinary feedback and error reporting remain separate from policy changes.

### Request station

- [ONPC-COMP-KIOSK-001] The installed dedicated session provides the request form and system authentication agent and returns to sign-in on exit. It offers no general desktop. The station account cannot be used for a different graphical session, terminal login or SSH login.
  Selecting the station session for an ordinary account returns to sign-in before the request station opens. The ordinary account can then sign in with its desktop session.
- [ONPC-COMP-KIOSK-002] Lists eligible children and parents, loads the chosen child's request preferences, and shows the estimated post-approval time described above.
- [ONPC-COMP-KIOSK-003] Submission waits for account lists and the selected child's settings. The form explains missing children, missing eligible parents and disabled screen-time control.
- [ONPC-COMP-KIOSK-004] Prevents duplicate submission or changes to the pending request while waiting for authentication.
- [ONPC-COMP-KIOSK-005] Submits the displayed child, parent, duration and soft-app choice; approval, denial, cancellation, errors and exit follow the shared rules.
- [ONPC-COMP-KIOSK-006] Remains restricted during requests, About and error reporting. It cannot manage daily allowances, app rules, accounts or system settings.
- [ONPC-COMP-KIOSK-007] Selecting a child shows the station screen with that child's saved desktop screen resolution and scale when the saved layout fits the connected monitors. The station keeps the last applied layout across sign-out and reboot. When the screen already matches, selection does not refresh or flicker it. Without a fitting saved layout the current screen remains.

### Child app

- [ONPC-COMP-CHILD-001] The installed child component is activated for children whose screen-time control is on. When no desktop is running, that choice is retained for the next login; a live activation failure is reported instead of being accepted.
- [ONPC-COMP-CHILD-002] The remaining-time panel control appears only on the unlocked child desktop while usable time is positive. It is absent from sign-in and lock screens.
- [ONPC-COMP-CHILD-008] Each child has persistent remaining-time reminders, defaulting to 10 minutes, 5 minutes, 1 minute and 15 seconds before screen lockout with empty custom text. Each reminder supports a positive whole minute or second value and literal custom text. Empty or whitespace-only text uses the shared translated “x minutes left” or “x seconds left” message in the child's language, with singular units for one. Below one minute, the default adds “, save your games!” when the current session allows soft blocked apps. Custom text remains literal. The default-enabled fullscreen banner preference selects Critical urgency; disabling it selects High urgency, which does not interrupt fullscreen apps. System notifications include the product logo where supported. Saved lists, including deletion of all reminders, survive reboots and upgrades without preset replacement. Backend storage and system notifications are implemented. The shared child/kiosk Preferences dialog offers Language and Reminders tabs, sorted reminders, literal custom text and fixed trigger descriptions. Add/Edit uses a separate modal with a Preview button beside the text field that sends a real system banner using the current literal text or translated default duration, always with Critical urgency so it interrupts the fullscreen editor without saving the draft, shared armored Cancel/Save actions, a 50-character limit for new text and minute/second timing controls. Duplicate trigger seconds show a footer warning and disable editor Save; editing excludes the current reminder itself. Main Save persists the draft and Cancel discards uncommitted changes. An account-wide toggle below the reminder list controls the selected child's fullscreen preference and saves with the reminders. Its standard-font caption reads “Show reminders in full screen apps (games, videos, etc.)” without a subtitle. The UI only persists the choice; the notification backend owns urgency.

  While a real reminder banner remains visible, default text refreshes with the
  current remaining time. Minute reminders round up to whole minutes and switch
  to seconds below one minute; second reminders count down in seconds. Custom
  text remains literal, and editor previews retain the selected draft duration.
  Pressing Preview changes the button to an up arrow and translated “See screen
  top” for three seconds before restoring Preview; pressing again restarts the
  three-second interval.
  Preview reuses the countdown banner renderer on the child desktop, showing the
  logo and reminder body without an application/source header. In kiosk it
  appears at the top center. Closing the editor dismisses its preview, and a
  subsequent real countdown reminder replaces it without waiting for dismissal.
  All reminder banners use a light lavender face, dark sans-serif heading,
  slim cyan/violet frame with rounded, stepped-accent corners, the product logo,
  a thin cyan countdown bar and icon-only Preferences/Dismiss actions. Content,
  translated tooltips and accessible action names remain unchanged by styling.
  One complete section goes dark each second. At delivery, remaining time
  of at least one minute gives the banner a five-second auto-close countdown;
  below one minute it uses the same bar with one section per remaining second
  at delivery (five seconds has five sections; 59 seconds has 59). The total
  section count stays fixed while remaining sections go dark. Real child banners
  follow verified remaining time, including custom-text reminders. Below one
  minute the banner stays open until dismissed, replaced or the session locks.
  Previews use the editor's selected duration. Preferences
  opens the shared preferences dialog on its Reminders tab in the child overlay
  or kiosk; Dismiss closes the banner. Any new reminder or preview dismisses the
  previous banner.

  On GNOME 50, a nonempty saved reminder list temporarily suppresses Wellbeing
  banners while Shell's parental-control deadline is more than 55 and at most
  65 seconds away, regardless of reminder thresholds, text or fullscreen choice.
  The original banner preference is restored afterward, on cancellation or
  shutdown, and through recovery after a crash. Changes to that banner preference
  during suppression are intentionally replaced by its original value.
  Notifications remain in the list and enforcement stays active. Other
  noncritical Wellbeing banners in the window are also suppressed; an already
  queued banner or a warning racing startup can still appear. Empty reminder
  lists do not suppress native warnings.

- [ONPC-COMP-CHILD-003] Shows the current usable-time countdown. While a grant is paused, the panel and its tooltip show the same broker total as Approved time, including saved time. A temporary read failure retains the last verified estimate. The usable-time countdown continues to govern warnings and desktop locking.
- [ONPC-COMP-CHILD-004] Opens one shared request overlay for the signed-in child, with eligible parent selection, remembered choices, time estimates, Help and About.
- [ONPC-COMP-CHILD-005] Refreshes after grant changes and closing the overlay, and requests expired-grant reconciliation at startup and after unlock. Failure is reportable and can be retried; the panel itself does not edit policy or close other apps.
- [ONPC-COMP-CHILD-006] Requests the normal desktop lock at zero time and repeats enforcement when needed. It does not log the child out or end another user's session.
- [ONPC-COMP-CHILD-007] Right-clicking the panel control opens “One minute count down animation,” initially off. Changing it is remembered for that child across login and reboot, independently of request-form sound preferences. This choice changes no allowance, grant, app rule or lock enforcement. There is no separate child settings window or product control embedded in the system lock screen. Child errors can open the shared Child App report.

### Broker

- [ONPC-COMP-BROKER-001] The background service supplies current account choices, child settings, app lists, time calculations, approvals, revocation and diagnostics to the product interfaces.
- [ONPC-COMP-BROKER-002] Uses the caller's actual system account for authorization, regardless of which executable made the request.
- [ONPC-COMP-BROKER-003] Rechecks selected children, approvers and saved choices during approval. A child request can target only the calling child.
- [ONPC-COMP-BROKER-004] Only administrators manage screen-time settings, app rules or revocation. The request station may request for an eligible selected child; an enabled child may request for itself. All time requests still require selected-parent approval.
- [ONPC-COMP-BROKER-005] Validates and stores private per-child settings and returns only role-authorized information. It does not let frontends directly edit those files.
- [ONPC-COMP-BROKER-006] Calculates remaining daily time from recorded use and combines it with grants according to the rules above. Invalid or unavailable inputs cause a reported failure, not invented free time.
- [ONPC-COMP-BROKER-007] Authenticates the selected parent for the displayed request and rejects stale approval when the requesting connection, account eligibility or relevant saved state changes.
- [ONPC-COMP-BROKER-008] Verifies reversible account changes and attempts rollback on failure. Closed processes cannot be restored; the stricter-policy and prior-time rules above apply. A failed rollback is a distinct error. Technical reload acknowledgements are limited as documented in the design.
- [ONPC-COMP-BROKER-009] Applies app policy only to the selected child. Expired nonzero grants trigger strict-policy reconciliation at session entry; an active replacement grant or absence of a recorded grant leaves the current policy and running apps unchanged.
- [ONPC-COMP-BROKER-010] Reconciles current app filters and enabled child activation before serving product operations. Separately, the operating system waits for initial execution-enforcement readiness before starting the graphical sign-in screen. Settings-service startup failure is reported to clients; it is not an additional sign-in-screen startup dependency.

## 3. End-to-end validation routes

These routes connect the requirements into ordinary customer journeys. Run each
applicable branch with the supported installed app; this table records no test
results. The [scenario recipes](TestAutomation/E2E-Scenario-Recipes.md) define
independent cases, complete finite matrices, reusable block sequences and the
separate owners of technical obligations. Use known child and parent accounts and an unrelated user's app where
isolation is being checked. Record displayed balances before changes and allow
for time spent navigating. Sign-out and reboot end windows; only retained
desktops can demonstrate an already-open app surviving a transition.

| Journey | Actions and observable results | Related scenario families |
| --- | --- | --- |
| Install and discover accounts | Install the package, read its notice and reboot. Sign in as a parent, open the Parent App and select a child. Check fresh defaults and both pages. Create another standard account through the shared system-account command helper; it appears while Parent remains open. A standard account cannot open management. | E2E-002–004; installation and account requirements |
| Validate and change allowances | Read the saved allowance while control is off, enable control, and exercise presets and custom values. Accept 0, 15 and 1439; reject 1440, negative, fractional, empty and nonnumeric values. Reopen Parent to confirm the last accepted value. With an active grant, change an enabled allowance and verify the grant keeps its deadline. Disable and re-enable control to check that the old grant does not return. | E2E-005; time, automatic-save and recovery requirements |
| Edit and enforce apps | Give the child enough time to use the desktop. In Parent, search/filter an app, inspect the legend and exercise match Save, Cancel and Reset. Open that app as the child and another user. Set the child's rule to blocked: the child's matching app closes and supported relaunches are denied; the other user's app continues. Repeat for soft/hard states and with screen-time control off. | E2E-006, 019–021; application requirements |
| Update the app list | Leave an app's match editor open, update or remove that app through shared package/file commands, then save the rule. Reopen Parent and select the child to refresh the catalogue. Check the updated app's enforcement, or reinstall a removed app, reopen Parent again and inspect its retained rule. | E2E-020; catalogue and saved-match requirements |
| Daily exhaustion | Choose a short daily allowance with positive displayed time and no grant. Sign in as the child, use an allowed app and observe the countdown reaching zero naturally. The desktop locks; the correct password alone does not restore access. Where testing fresh login, use a legitimate grant to return and sign out, then revoke it before retrying with exhausted daily time. | E2E-008, 010–011; time and isolation requirements |
| Grant-only access from sign-in | Set daily allowance to zero and enable control. Observe the child's access denial. Enter the request station, choose that child, a parent, a short duration and the soft-app option. Review the matching system prompt and approve. The station returns to sign-in; the child can enter, use permitted apps and later reach expiry. | E2E-009, 016–017, 023; request, time and app requirements |
| More time from the desktop | While the child has time, open the panel request form twice and observe one fixed-child form. Try an invalid custom value, then a valid duration. Cancel authentication and retry; also check a denied attempt. On approval, compare the new balance with the larger prior balance plus the request. Exercise both soft-app choices and check their different effects on already-open apps. | E2E-012–015, 024–025; request and replacement-grant requirements |
| Revoke access | With an active grant and running child apps, return to Parent. Cancel one revocation and verify continued access. Confirm the next: blocked apps close and the grant disappears. Unused daily time still works; without it the child is restricted. Also check that Revoke remains available with positive daily time and no grant and leaves daily time intact. Visit the unrelated user's retained app to verify continuity. | E2E-007, 021, 036 and expired-grant E2E-038; pending qualification |
| Use the child panel options | While the child has time, read the panel and its hover explanation, open the right-click options and change the countdown-animation preference. Close the menu and use the normal request action. Give two children different choices and confirm both after sign-out/return and reboot within the existing lifecycle journeys. Enable animation during one existing exhaustion journey and require normal locking. Acceptance checks availability, persistence and unchanged time limits/app access, not animation appearance. | E2E-011; E2E-022 cases 118/120 for persistence and E2E-008 case 22 for locking; pending qualification |
| Remember choices and resume | Set distinct duration/custom/soft-app choices for two children. Move between each overlay and the request station and read values before editing. Check each surface's own remembered parent selection and the absence of a mute control. Repeat through app closure, sign-out, reboot and suspend as applicable; grants retain their original deadline. Legacy interactive-mute cases remain deferred. | E2E-018, 022; persistence and current request-media requirements |
| About and feedback drafts | Open About and legal/help links where available, then return to the same parent selection or request form. In Parent feedback, edit/format synthetic text, try validation boundaries, inspect privacy, add/remove files and diagnostics, save a diagnostic ZIP and review it. Close/reopen to check the draft; exit/relaunch to check its reset. A naturally occurring error exercises the report-review/exit flow on its own surface. | E2E-030–031, 042, 045–047; added surface coverage remains pending |
| Feedback submission and retry | Only when sending is intended, explicitly submit a reviewed report to the actual service. Observe acceptance and manual dismissal of the thank-you dialog. For a real temporary network failure, restore connectivity within the retry window and observe automatic progress without pressing Send again. Service confirmation and recipient delivery are separate observations. | E2E-032–033; submission and retry requirements |
| Upgrade, remove and reinstall | Save distinct settings and request choices, install the update, complete the indicated activation and reread them. Leave the request station, remove the package, reboot as directed and verify ordinary child login/app use. Reinstall to inspect retained choices and reapply desired restrictions. Purge, then reinstall to observe fresh parent-policy and shared request defaults; personal selectors and countdown-animation choices may remain. | E2E-026–027; lifecycle requirements |
| Exercise input and account changes | Validate every daily preset and custom boundary, then save by pause, Enter and focus leave. Use shared system-account commands to add/remove spare children or change an approver's eligibility. Observe Parent refresh and request-selector fallback before editing values. | E2E-035, 040–041 |
| Continue after a grant expires | Keep positive daily time when a soft-app grant expires. Check continued use, then separately exercise no restoring action, unlock, fresh login, allowance edit, toggle, unchanged app save and revocation. | E2E-038; seven distinct action outcomes |
| Leave approval pending and request again | Use a shared system command for lock, switch-user or logout while the system approval prompt is open; use the app control when testing app closure. Return and require a new request with fresh parent authentication. | E2E-039; unavailable public routes remain gated |
| Work offline and cross a day boundary | Remove Internet access through the shared distro-independent VM helper, preserving test control, and use local settings/approval/enforcement. In separately scheduled natural calendar windows, verify renewed daily allowance, local-midnight rest-of-day expiry and fixed elapsed grants across midnight or daylight-saving transitions. | E2E-043–044; no clock manipulation |
| Take time deciding an approval | Read current balances and the request estimate, leave the real parent prompt open for 45 seconds, then approve. Compare the result with elapsed active/away time and make another request immediately with fresh parent authentication. | E2E-048; four positive-time profiles on both forms |
| Change temporary app permission across launch routes | Include, exclude, include and exclude soft apps through one request surface, alternating approving parents. After each approval inspect retained work and fresh app launches; saved app rules stay unchanged. | E2E-049; eight supported routes × both forms |
| Repeat changing household routines | Keep desktop-retaining and sign-out journeys with two complete cycles each: daily homework, approved games, allowance edits, limit toggles, natural expiry, replacement and revocation, using both forms/parents and windowed/fullscreen play with opposite expiry/recovery app choices. Separately alternate two parents managing two children over two recomposed rounds, reversing child order; each child gets daily/grant-only time and opposite temporary-app choices. Check every intermediate result and untouched peer before edits; finally revoke only one child while the other continues on daily time. | E2E-050–051; independent bounded continuous journeys |

Technical checks separately cover identity races, malformed storage, partial
termination, failed rollback, service readiness and injected transport failures.
System-test tasks 169–179 retain the obligations formerly numbered as E2E
coverage IDs 140–150. They stay outside the UI inventory; a customer route does
not replace or claim completion of them.
