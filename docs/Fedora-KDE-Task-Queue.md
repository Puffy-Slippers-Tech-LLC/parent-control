# Fedora KDE 44 and 45 task queue

[Master plan](Fedora-KDE-Plan.md) · [Plasma design](SystemDesign/Plasma.md#fedora-kde-44-and-45)

| Done | ID | Task | Requires | Scope | Estimate |
| --- | --- | --- | --- | --- | --- |
| [x] | 001 | Check that children can return to their work on Fedora | Baseline | Native sign-in, retained input and session identity before product changes | Password return and typing passed on Fedora 44 and 45 |
| [x] | 002 | Share the rules for entering a Plasma desktop | 001 | Manager identity, fresh entry and retained-session evidence | Shared entry and return checks passed on the host, and all four packages built |
| [x] | 003 | Check the account before spending saved time | 002 | Effective PAM ordering, renewal and cancellation | 1,002 host checks passed and all four packages built |
| [x] | 004 | Share how the two packages set up Plasma | 002, 003 | One installer for the desktop hooks, ownership and activation | Host checks and all four builds passed. Verified both DEBs’ files and permissions. |
| [x] | 005 | Open only the request station from either Plasma sign-in screen | 003, 004 | Verified Wayland selection, reserved account and SDDM switch to the gate | Host checks and all four builds passed. Both DEBs are free of the old launcher. |
| [x] | 007 | Keep the screen lock protected through Fedora updates | 003, 004 | Native PAM ownership, replacement, retirement and retry | Host checks and all four builds passed. Verified both RPMs’ update and removal triggers. |
| [x] | 008 | Install Plasma support with the Fedora package | 005, 007 | Full RPM dependency pairs, SELinux policy and activation | Host checks and all four builds passed. Verified both RPMs and resolved the review findings. |
| [x] | 009 | Show the right sign-in advice and diagnostics | 002, 008 | Parent guidance, packaged family notices and safe reporting | 2,236 host checks passed. All four packages built and both RPM support maps were verified. |
| [x] | 020 | Fix the error when children return to Kubuntu sign-in after reinstalling | 005, 009 | Broker fault on the first lock and return to SDDM after reinstall | Kubuntu 26.04 passed the full removal and reinstall test without a broker fault. |
| [x] | 021 | Keep the request station accessible after a sign-in refusal | 020 | Station accessibility after SDDM refuses an Xfce choice and retries with Plasma | Kubuntu 26.04 passed the station retry and parent sign-in checks without restarting accessibility. |
| [x] | 006 | Check that Ubuntu and Kubuntu still sign in safely | 005, 009, 020, 021 | Shared DEB, adding SDDM later, sign-in recovery, station, unlock, notices, diagnostics and removal | Ubuntu and Kubuntu 26.04 passed the installed checks. Both test VMs were restored. |
| [x] | 022 | Make the request station ready on the first Fedora installation | 008 | Load the parental control interface before setting up the request station | Fedora 44 KDE installed Malcontent and set up the station in one transaction. Readiness passed before and after reboot. |
| [x] | 010 | Check installation on a clean Fedora KDE desktop | 001, 008, 009, 022 | Clean preparation, family selection, stock PAM, RPM verification and first use after reboot | System checks 1 and 5 and E2E case 2 passed on Fedora 44 and 45 KDE. |
| [x] | 023 | Keep Fedora test computers running after they wake from sleep | 010 | Sleep and wake of the test guests without an unexpected restart | Fedora 44 and 45 KDE guests kept the same boot 95 seconds after waking. Host checks passed. |
| [x] | 011 | Check that a locked desktop stays protected | 010, 023 | Native locker, bus policy, usage, expiry and outage recovery | System checks 325 and 326 passed on Fedora 44 and 45 KDE and on Kubuntu 26.04. Worker isolation and lock loss after a compositor restart stay open. |
| [x] | 024 | Match the child's screen size at the Fedora request station | 010 | Read the display modes that newer Plasma saves, including on both Fedora releases | The station reads all three saved mode forms. 12 host checks passed and all four packages built. |
| [x] | 012 | Check requests and approvals at the Fedora sign-in screen | 010, 024 | Shared station tile, typed entry, desktop choices, real approval and confinement | System check 267 and E2E case 286 passed on Fedora 44 and 45 KDE. The test VMs now include GNOME, Xfce and Sway. |
| [x] | 025 | Tell children on the Fedora sign-in screen when their time has run out | 012 | Keep the time-limit message after a refusal, on the account list and the typed-name form | The reason now stays until the next attempt or an account change. E2E case 282 passed on Fedora 44 and 45 KDE and all four packages built. A wrong password still shows **Login Failed**. |
| [x] | 013 | Check when children can sign in and unlock | 011, 012, 025 | Three entry routes, refused choices and retry, saved time, app effects and exported outcomes | E2E cases 282–285 and system checks 324 and 329 passed on Fedora 44 and 45 KDE and on Kubuntu 26.04. Ubuntu was not rerun. |
| [ ] | 014 | [Recover unfinished work after time runs out](Fedora-KDE-Tasks/014.md) | 013 | Natural expiry, approval, retained input, suspend and pause | 2–4 h |
| [ ] | 015 | [Check that limits work with and without the widget](Fedora-KDE-Tasks/015.md) | 013, 014 | Countdown, requests, missing applet, shell crash and recovery | 2–4 h |
| [ ] | 016 | [Check that Fedora settings survive updates and removal](Fedora-KDE-Tasks/016.md) | 010, 011, 012 | Real PAM updates, interrupted configuration, erase and purge | 2–4 h |
| [ ] | 017 | [Check Fedora computers with both desktops](Fedora-KDE-Tasks/017.md) | 010, 012, 013 | Manager switches, station menu and remembered choices on mixed installations | 1–3 h |
| [ ] | 018 | [Keep existing Fedora Workstation installations working](Fedora-KDE-Tasks/018.md) | 008, 009, 010 | GDM sign-in, station, notices, upgrade, removal and adding Plasma Login Manager later | 1–3 h |
| [ ] | 019 | [Record qualification for both Fedora KDE releases](Fedora-KDE-Tasks/019.md) | 006, 015, 016, 017, 018 | Accepted pairings, limits and requirement coverage with support flags unchanged | 30–60 min |
