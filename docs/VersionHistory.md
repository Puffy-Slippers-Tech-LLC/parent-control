## v2.1
### New Features
- **Screen Time:** Playdate at a friend's place? No problem. Use the "REQUEST & USE NOW" split button in Kiosk Station to get a grant now and use it later. Your child can start and pause the timer in the "Approved time" tab in Kiosk station any time they want.
- **Ubuntu vNext Experimental Release:** Released to Ubuntu 26.10 for testing and early feedback. Not officially supported platform. Future rolling interim releases will follow this rythm.

### Bug Fixes
- **Screen Time:** Fixed children escaping their screen time limits by signing in to another desktop, the text console or SSH; they can now sign in only to GNOME.
- **Screen Time:** If a child's app dismisses the lock screen after screen time runs out, the desktop now locks again without closing the child's work.
- **App Limits:** Fixed some blocked Snap apps, such as Firefox, still opening in certain cases, for example after signing in with approved time that includes soft-blocked apps.
- **Child App:** Fixed an unnecessary error report on the child's desktop while Oh No! Parent Control is being updated.
- **Error Reports:** Fixed "Logs could not be prepared" in reports opened during an update; logs are now collected automatically once the update finishes.
- **Parent App:** Fixed the missing hourglass icon for “Today’s Remaining Time” on Fedora 44 and 45.
- **Kiosk:** Fixed the Ubuntu welcome wizard opening in Kiosk Station on Ubuntu 26.10.

### UI Improvements
- **Kiosk:** Neater look! Kiosk session now automatically synchronizes with the selected child's screen layout (resolution, scale etc.).
- **Kiosk:** Improved rendering on various screen resolutions and scales, especially low resolution or high scaling. Portal is now more crisp.
- **Kiosk:** Bundle locale-specific pixel fonts for Simplified Chinese, Traditional Chinese, Japanese, and Korean in kiosk and child requests, with GTK fallback for missing glyphs.
- **Child App:** Time reminders and the time request screen now always appear on the Primary Display, like other GNOME notifications.

### Robustness and Reliability Improvements
- **Kiosk:** Kiosk Station now opens faster from the sign-in screen.
- **Screen Time:** Children with screen time left can still sign in if blocking a game fails.
- **Child App:** Fixed bursts of repeated checks with the broker when pausing or using approved time.
- **Child App:** Retries saving recent screen time when the parental controls timer is briefly busy, so active use is not lost from the child's countdown.
- **Child App:** Retries slow clock checks so the countdown can load after sign-in on busy computers.
- **Child App:** Fixed a desktop crash during "Reboot now" on Ubuntu 26.10 that could interrupt the child's next sign-in with a crash report.
- **Child App:** The child's desktop no longer shows an error report if the computer goes to sleep while the countdown is checking the remaining game time.
- **Parent App:** Fixed routine "busy, try again" answers being recorded as errors in the diagnostic logs.
- **Parent App:** Saving app access or screen time, or revoking approved time, now waits for brief background work to finish instead of showing an error report.
- **Parent App:** Background refreshes interrupted by a broker restart show a brief notification and keep the window usable.
- **Parent App:** The Parent App and Kiosk Station notifications use less memory on computers without graphics acceleration.
- **Broker:** Fixed a false "unexpected time increase" incident in the diagnostic logs after the broker restarts.
- **Broker:** Approving time or pausing the timer now retries instead of failing if someone signs out at the same moment.
- **Diagnostics:** Fixed folders in the downloaded log ZIP that could not be opened after extracting.
- **Installation:** Updates no longer fail if the computer went to sleep right after someone left Kiosk Station.
- **Installation:** Installing an update while Kiosk Station is open no longer leaves the screen black with some login managers.

## v2.0 - 2026-11-22
### New Features
- **Fedora Support**: Fedora Workstation 44 and 45 are now officially supported!
- **Parent App**: Feedback and error reporting prompts for reply email but still does not require it
- **Child App**: Tamper-free child app - automatically restores the child extension when disabled, with retry backoff and standard error reporting for failures.
  
### Bug Fixes
- **Child App**: Fixed an unnecessary error report blocking the time request after locking during parent approval.

### Robustness and Reliability Improvements
This release further improves system resilience by addressing several edge cases identified through automated end-to-end stress testing. While the simulated test scenarios are very unlikely to occur during everyday use, these improvements help ensure more reliable operation under unexpected conditions.

- **Kiosk:** Prevented an unusable kiosk session when selecting the Oh No! Parent Control session type at login. The system now safely returns to the user selection screen without requiring a reboot.
- **Broker:** Improved handling of child account deletion while the GNOME extension monitor is still monitoring the account, preventing unnecessary errors.
- **Broker:** Improved countdown reliability when the Malcontent timer service is slow to respond after waking from sleep or restarting.
- **Broker:** Improved handling of concurrent screen-lock and time-request events, ensuring that pending approvals are gracefully cancelled rather than displaying an error.
- **Parent App** — Pauses background refreshes during shutdown or restart to avoid spurious errors as system services stop.
- **Screen Time** — Retries extension recovery once if the previous desktop session closes while a child is signing back in or a parent is loading that child’s settings.
- **Screen Time** — Checks directly with the child’s desktop that the extension is running, so verification can succeed even if GNOME’s extension helper stops or restarts.
- **Screen Time** — Retries and verifies restoration of the child’s original GNOME extension settings if the session disconnects during recovery.

### Non Product Changes
- Increases VM tests to total of 249 installed system + E2E cases per distro family, Ubuntu24.04, Fedora44, Fedora45.

## v1.5 - 2026-10-31
### Kind Ask
- **Word of Mouth**: Please help spread the word out, so we can help more families! Tell them Fedora WS 44 is on the way, Fedora 45 will follow soon.

### New Features
- **Kiosk**: Improved Polkit auth dialog prompt layout to make it more explicit to read.

### Bug Fixes
- **Screen Time**: Fixed enabling screen-time control failing when GNOME has disabled user extensions globally. The extension recovery covers all entry points: parent app load, selected child changes in parent app, screen limit toggles on, kiosk grant approval, machine reboot, child logon
- **Diagnostics**: Added privacy-safe logging for disabled GNOME extensions, Shell crashes, possible extension errors, and screen-time recovery and rollback failures.
- **Screen Time**: Fixed extra-time approvals sometimes adding more time than requested.
- **Kiosk**: Fixed time requests failing before parent approval when system language discovery is unavailable.
- **Kiosk**: Fixed sign-in being rejected when brief maintenance activity temporarily delays entry.


## v1.4 - 2026-10-26
### New Features
- **Language Dialog**: You can search for a language by its English name as well as its localized name.
- **Remaing Time Reminders**: Added default critical reminders in child session. Reminders can show in full-screen apps and can be customized, or completely removed, in child preferences.
- **Parent App**: Revoke dialog shows list of running soft blocked apps that will be terminated.
- **Parent App**: Face lifting:) Smoother app loading experience; Neat app list loading overlay with percentage progress.
- **What's New**: Added metadata-driven What's new infra for parent and child app. Parent version offers everything (no mercy to to parents, Grr!); child version only offers carefully crafted content relevant and appropriate to them (we're responsible parents, aren't we all?)
- **Request Time Form**: You can customize the preset times in preferences!
- **Request Time Form**: You can select between minutes and hours as custom value unit (feature asked by my son. Upon a glad nodding, he asked, daddy, it'd be cool to add seconds and days, before being yelled at "out, before I kick you cute little butt, again!")


### Bug Fixes
- **Installation**: Fixed package-trigger errors after a denied kiosk login on Ubuntu and Fedora, and when a child's screen time is exhausted.
- **Kiosk**: Fixed unintended desktop access by restricting the kiosk account to the request app and its required services.
- **Kiosk**: Fixed startup failures when unrelated installed applications have writable data directories.
- **Kiosk**: Fixed a Fedora startup crash caused by missing GPU rendering permission.
- **Child App**: Fixed countdown freezes during continuous use and premature screen locking after inactivity.
- **Child App**: Fixed the desktop staying locked after successful authentication when more screen time has been granted.
- **Screen Time**: Fixed unnecessary error reports after unlocking and improved recovery from temporary timer-service failures.
- **Broker**: Fixed startup failures caused by temporary trust-database lock contention and preserved bounded dependency diagnostics after service recovery without collecting personal data.
- **Broker**: Added automatic recovery when the fapolicyd service exits with an error.
- **Parent App**: Parent app app grid column headers on some RTL languages overlap
- **Parent App**: Fixed the disabled Revoke button at zero remaining time when soft-blocked apps are still running, allowing parents to close those apps after the child’s session locks.
- **Child App**: In Kiosk session, hitting enter in after typing custom value does not trigger auth dialog

### Non Product Changes
- Increased e2e coverage to 46. Fedora is covered, no double counting.

### Fedora Workstation 44 Readiness
- **Manaul Testing:** Old daddy magically dug out an even older Surface Laptop, and miraculously installed Fedora 44 on it. At the end of the day, VMs don't replace the touch and feel on a real computer (remember the v1.1 bug fix?). 5 bug fixes later, it's working!
- **Test Automation:** One big step closer - Fedora automation just got a promotion to 1st class citizen, its coverage is on par with Ubuntu. Fedora release is on the horizon!!!


## v1.3 - 2026-10-03
### New Features
- Localization: Supports 62 languages, including RTL (you voted, we listened! Don't get spoiled though :) Do me a favor, spread the word out, help more families!)

### Bug Fixes
- Parent and kiosk: Added a reboot-required modal with a red Reboot now button for pending product updates; unrelated system reboot requests do not trigger it.

### Fedora Workstation 44 Readiness
- Across the board: Fixed a few blocking issues across fdpolicy import, SELinux, Broker. Basic testing proves the product is working end to end (yeah!). Next step: more manual testing and crazy automation coverage. Don't get excited too early. 10% effort on product, 90% on testing, matches my 30yr experience.

### Non Product Changes
- Increased e2e coverage to 33

## v1.2 - 2026-09-29
### Bug Fixes
- Software Updater: Fixed the description to match app name
- Packaging: Removed some non-product files (internal tools, docs) from package.
- Screen time bug: Screen-time changes failed when fapolicyd 1.3.6 couldn’t represent certain filenames; the fix skips unnecessary exceptions for already-blocked files and validates rules before changing  settings, with clearer errors for unsupported cases.
- Broker: Lunar client still auto launches and can launch in-memory AppImage of Minecraft even when it's soft blocked
- Broker: Harden execution probes with isolated D-Bus clients, retained late replies, recoverable cleanup, and stricter execution identity checks.
- Child App: Fixed Child App timer recovery after waking from suspend and added privacy-safe diagnostics for countdown refresh failures (thanks for the crash report on 9/27/2026, dear user!)


### New Features
- Logging: Added bunch of logging to help troubleshoot - no PII logged, as promised
- Logging: Changed time from local to UTC
- Feedback dialog: Log collection is now asynchronous, Send feedback button is disabled until logs are collected. Added system-info to logs. No PII logged, as promised
- Parent App: Made "How it's calculated" clearer to understand
- Child App: Added "oh-no-parent-control-child" command as an alias for "oh-no-parent-control --child-overlay". Easier for future expansion to other distros and desktop environments

### Non Product Changes
- Automated 24 E2E cases (serious efforts on serious high quality testing, as advertised)

## v1.1 — 2026-09-11
### Bug Fixes
- **Parent App:** Fixed an issue where Daily Allowance would not expand on small screens.
- **Broker**: Fixed execution policies failing to reload when unchanged rule files masked stale active rules.

## v1.0 — 2026-09-10
### New Features
- Initial release.
