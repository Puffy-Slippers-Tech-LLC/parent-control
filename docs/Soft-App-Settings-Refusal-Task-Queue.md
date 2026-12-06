# Soft-app time and settings saves during it: task queue

[Execution plan](Soft-App-Settings-Refusal-Plan.md)

| Done | ID | Task | Requires | Scope | Estimate |
| --- | --- | --- | --- | --- | --- |
| [x] | 009 | Count game time separately from the rest of the approved time | Baseline | Broker grant record, approvals, pause and resume, settings guard, grant status | Done: host checks, review and build passed |
| [x] | 010 | Lock the desktop when game time ends with a game still open | 009 | Broker soft-app end pass, lock or close, desktop entry | Done: host checks, two reviews and build passed |
| [x] | 011 | Count the panel and the reminders down to the lock | 010 | Own-session query, child panel and reminders, their text | Done: host checks, two reviews and build passed |
| [x] | 012 | Show game time on the Approved time card and in the parent's prompt | 010 | Capsule, message for a game still open, parent prompt, their text | Done: host checks, two reviews and build passed |
| [x] | 013 | Update the installed checks for the new approval prompt and the game time rule | 011, 012 | Shared prompt check, time allowance rule, E2E-012 cases 30 and 33 | Cases 30 and 33 passed on Ubuntu and Fedora |
| [x] | 018 | Always count down game time and lock the desktop when it ends | 013 | Broker soft-app end and own-session query, child panel and reminders | Done: host checks, three reviews and build passed |
| [x] | 019 | Tell the child on the card that the screen locks when game time ends | 018 | Approved time hints and their text in every language | Done: host checks, review and build passed |
| [x] | 020 | Let the checks read game time and its messages on Approved time | 019 | Approved time read of the soft-blocks capsule and hints, saved-time qualification | Done: host checks passed; saved-time check passed on Ubuntu and Fedora |
| [x] | 022 | Keep game time when more time is approved without games | 018 | Broker approvals, Use Later and transfers, their host tests | Done: host checks, review and build passed |
| [x] | 023 | Tell the parent when game time stays, and stop requests that change nothing | 022 | Parent prompt and its text in every language, Rest of the day request on both forms | Done: host checks, two reviews and build passed |
| [x] | 024 | Update the checks for game time that an approval without games keeps | 023 | Shared prompt check, E2E-012 cases 30 and 33, E2E-049 cases 231, 233, 236, 238, 243 and 246 | Done: the eight cases passed on Ubuntu and Fedora |
| [x] | 021 | Let the checks try a wrong password on the child's lock screen | 013, 024 | DESK08 wrong attempt, child unlock qualification | Done: host checks passed; child unlock check passed on Ubuntu and Fedora |
| [x] | 014 | Check that the desktop locks when game time ends and unlocking closes the game | 013, 019, 020, 021 | FLOW18, E2E-038 cases 164–170 | Done: FLOW18 and E2E-038 cases 164–170 and 277 passed on Ubuntu and Fedora |
| [x] | 015 | Check that the panel and the reminders warn before game time ends | 013, 019 | Case 266 | Done: case 266 passed on Ubuntu and Fedora |
| [x] | 016 | Check that paused game time waits and comes back | 013, 019 | Cases 267–276 | Cases 267–276 passed on Ubuntu and Fedora |
| [x] | 001 | Check the grant-access case with soft apps off | 013, 019 | E2E-005 cases 9–12 | Cases 9–12 passed on Ubuntu 26.04, Fedora 44 and Fedora 45 |
| [x] | 002 | Leave soft apps off where the daily-time profile never uses them | 013, 019 | FLOW13, E2E-024 case 128, dominant-profile qualification | Case 128 and the dominant-profile check passed on Ubuntu 26.04, Fedora 44 and Fedora 45 |
| [x] | 003 | Show why an app rule change waits during a game grant | 013, 019 | Refusal operation, E2E-006 cases 13 and 16 | Cases 13 and 16 passed on Ubuntu 26.04, Fedora 44 and Fedora 45 |
| [x] | 025 | Lock the screen when game time ends after a fresh sign-in | 014 | Diagnose and fix lock confirmation when game time ends with daily time left | Cases 165 and 248 passed on Fedora 44 |
| [x] | 004 | Show why an allowance change waits during a game break | 003, 025 | E2E-050 cases 247 and 248 | Cases 247 and 248 passed on Ubuntu 26.04, Fedora 44 and Fedora 45 |
| [x] | 005 | Check that turning control off keeps the game but blocks a second copy | 013, 019 | Retained game denial qualification | Windowed and fullscreen passed on Ubuntu 26.04 |
| [x] | 006 | Clear Riley's grant before changing the allowance in the family routine | 013, 019 | E2E-051 case 251 | Case 251 passed on Ubuntu 26.04, Fedora 44 and Fedora 45 |
| [x] | 007 | Change the daily allowance after the away grant has run out | 013, 019 | E2E-025 cases 133–135 | Cases 133–135 passed on Ubuntu 26.04, Fedora 44 and Fedora 45 |
| [x] | 017 | Check the installed cases affected by game time | 001, 002, 003, 004, 005, 006, 007, 014, 015, 016, 024 | 14 installed cases covering countdown, approvals and affected app behavior | All 14 passed on Ubuntu 26.04, Fedora 44 and Fedora 45 |
| [ ] | 008 | [Finish the documentation](Soft-App-Settings-Refusal-Tasks/008.md) | 017 | Requirement links, coverage, design status, plan removal check | 45 min |
