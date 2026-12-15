# Kubuntu 26.04 LTS task queue

[Master plan](Kubuntu-26.04-Plan.md) · [Plasma design](SystemDesign/Plasma.md)

| Done | ID | Task | Requires | Scope | Estimate |
| --- | --- | --- | --- | --- | --- |
| [x] | 001 | Share the rules for which desktops children can enter | Baseline | One pairing table used by PAM, the session gate and the broker | Done: shared table; unit checks, review and DEB build passed |
| [x] | 002 | Count Plasma screen time and lock at zero | 001 | Privileged usage recording, deadline handling and recovery | Done: broker counting and expiry lock; unit and component checks, review and DEB build passed |
| [x] | 003 | Honor screen limits when app blocking fails | 001 | Shared sign-in and unlock decision, app blocking and retry | Verified time decides entry after app errors. Host checks, review and DEB build passed. |
| [x] | 017 | Identify the desktop Kubuntu will return to | 001 | Establish the selected retained session's identity from before SDDM starts authentication | Host checks, backend review and DEB build passed. |
| [x] | 018 | Keep screen limits in place when a parent replaces a timer | 002, 003 | Shared approval, native time settings and recovery when saved minutes coexist with another timer | Host checks, backend review and DEB build passed. |
| [x] | 004 | Check access at the Kubuntu sign-in screen | 001, 003, 017, 018 | SDDM admission for fresh sign-in and return to a retained desktop | Host checks, backend review and DEB build passed. |
| [x] | 005 | Protect and unlock the retained Plasma desktop | 002, 003 | KScreenLocker admission and managed-child system-bus restrictions | Host checks, backend review and DEB build passed. |
| [x] | 006 | Open the request station from the Kubuntu sign-in screen | 004 | Passwordless station routing, confinement and the child's saved display layout | Host checks, backend review and DEB build passed. |
| [x] | 007 | Show the countdown and open requests from the Plasma panel | 002, 005 | Live widget activation, reminders and the shared request window | Host checks, backend review and DEB build passed. |
| [x] | 008 | Replace automatic child sign-in in the tests | 001, 003 | Command-driven setup and guarded password sign-in for affected GNOME tests | Installed Ubuntu checks passed, including upgrade and reboot. |
| [x] | 009 | Install Kubuntu support with the shared Ubuntu package | 004, 005, 006, 007, 008 | DEB lifecycle, limited-child automatic sign-in refusal and localized Parent guidance | Host checks, backend review and shared DEB inspection passed. |
| [x] | 020 | Keep the Kubuntu sign-in screen working after installation | 009 | Packaged sign-in screen starts after reboot on a clean Kubuntu VM | Clean install and reboot passed. SDDM opened a fresh local sign-in screen. |
| [x] | 021 | Keep child protections working as the Kubuntu desktop starts | 009, 020 | Packaged Plasma locker readiness and child protection during fresh sign-in | Installed child sign-in passed with zero product faults. Clean baseline restored. |
| [x] | 010 | Prepare a clean Kubuntu system for installed checks | 009, 020, 021 | Fixture retirement, clean DEB installation and a qualified shared SDDM sign-in route | Clean install and reboot passed. Both accounts signed in to Plasma on Wayland. Clean baseline restored. |
| [x] | 023 | Keep app blocks working after a child signs in | 010 | Shared broker retry without the child's front end, checked on every supported platform | Sign-in and unlock passed on all five targets. Host checks, backend review, builds and cleanup passed. |
| [x] | 019 | Align the remaining test plans with agreed behavior | 010, 023 | Reconcile briefs 011–015 and 022 with current requirements, all product changes since the plan began and available upgrade paths | Reconciled six briefs and timing checks. Upgrades do not apply to the first Kubuntu release. |
| [x] | 024 | Lock the child’s screen on time if the service stops | 010, 019 | Preserve the verified Plasma deadline and retained work across a broker outage | Installed broker-stop check passed. Original work recovered, peer usable, and baseline restored. |
| [x] | 025 | Retry a missed screen lock on time | 024 | Bounded native lock confirmation retries at the original Plasma deadline | Installed retry passed within 15 seconds. Original work recovered. Host checks, review and DEB build passed. |
| [x] | 011 | Check that child limits survive interruptions | 010, 019, 024, 025 | Installed checks of privileged usage, lock recovery and system-bus policy | Policy and expiry recovery passed, including lock retry and sign-out accounting. Baseline restored. |
| [x] | 029 | Keep the service from reporting errors when the computer restarts | 010, 019 | Broker shutdown-time policy sync and grant observation without false product faults; E2E 268 on Ubuntu | Done: service now stops before polkit and logind. Unit checks, review, DEB build and E2E 268 passed. |
| [x] | 026 | Let tests use the sign-in screens the way a child would | 010, 019 | Guarded SDDM desktop choice, refused and retained entry, automatic sign-in and SDDM on Ubuntu | Kubuntu and Ubuntu sign-in checks passed. GDM automatic sign-in is checked for refusal only, as agreed. Baselines restored. |
| [x] | 030 | Let tests get extra time approved at the Kubuntu request station | 010, 019, 026 | Guarded SDDM station entry, real MATE approval and return to SDDM | Station approval passed on Kubuntu: a positive grant was read in Parent and the station returned to SDDM. Baseline restored. |
| [ ] | 027 | [Let tests unlock the Kubuntu lock screen and use apps the way a child would](Kubuntu-26.04-Tasks/027.md) | 010, 019, 030 | Guarded Plasma locker challenge, native apps and unsaved work, and panel removal | 2–4 h |
| [ ] | 028 | [Let tests save and read a diagnostics file on Kubuntu](Kubuntu-26.04-Tasks/028.md) | 010, 019 | Plasma file chooser for Parent's diagnostics export and sign-in results in the export reader | 1–3 h |
| [ ] | 012 | [Check where children can sign in and unlock](Kubuntu-26.04-Tasks/012.md) | 010, 019, 029, 026, 027, 028 | SDDM and GDM admission, authenticated return and effective app blocks | 2–4 h |
| [ ] | 013 | [Check that children can return to their work after time runs out](Kubuntu-26.04-Tasks/013.md) | 010, 019, 012 | Unattended expiry, graphical station approval, retained input and balance across session changes | 2–4 h |
| [ ] | 014 | [Check the countdown, reminders and request window](Kubuntu-26.04-Tasks/014.md) | 010, 019 | Live toggles, native reminders and one focused shared overlay | 1–3 h |
| [ ] | 015 | [Check that system settings survive removal and reinstall](Kubuntu-26.04-Tasks/015.md) | 010, 019 | Installed DEB lifecycle and ownership on Kubuntu | 2–4 h |
| [ ] | 022 | [Check that limits work without the countdown widget](Kubuntu-26.04-Tasks/022.md) | 010, 019, 012, 013, 014 | Screen limits, app limits, requests and saved time with the widget uninstalled or crashed | 2–4 h |
| [ ] | 016 | [Record Kubuntu as supported](Kubuntu-26.04-Tasks/016.md) | 011, 012, 013, 014, 015, 022 | Support metadata, design status and final traceability | 30–60 min |
