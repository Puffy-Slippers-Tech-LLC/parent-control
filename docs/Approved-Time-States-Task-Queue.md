# Approved time states: task queue

[Execution plan](Approved-Time-States-Plan.md)

| Done | ID | Task | Requires | Scope | Estimate |
| --- | --- | --- | --- | --- | --- |
| [x] | 001 | Write down what the card and Pause timer must do | Baseline | Specification, design decisions, coverage and the case 271 recipe | 30 min |
| [x] | 002 | [Work out the time left the way GNOME counts it](Approved-Time-States-Tasks/002.md) | 001 | Broker time arithmetic and status reads | 60–90 min |
| [x] | 003 | [Pause the timer without losing any time](Approved-Time-States-Tasks/003.md) | 002 | Broker Pause timer modules, Use saved time and Use Later | 90–120 min |
| [x] | 004 | [Start saved time when the child gets into the desktop](Approved-Time-States-Tasks/004.md) | 003 | Broker entry method, PAM helper and module | 60–90 min |
| [x] | 005 | [Show the right status and button in every state](Approved-Time-States-Tasks/005.md) | 003 | Shared form, dialogs, languages | 60–90 min |
| [x] | 006 | [Check saved time when the daily allowance is used up](Approved-Time-States-Tasks/006.md) | 004, 005 | Cases 267–270, time allowance | 120 min |
| [x] | 008 | [Check saved time while the daily allowance is running](Approved-Time-States-Tasks/008.md) | 006 | Case 271 | 120 min |
| [x] | 009 | [Check saved time while the child is away with daily allowance left](Approved-Time-States-Tasks/009.md) | 008 | New case 272 | Passed on Ubuntu and Fedora |
| [x] | 010 | [Check what happens when the daily allowance runs out](Approved-Time-States-Tasks/010.md) | 009 | New case 273 | Passed on Ubuntu and Fedora |
| [x] | 011 | [Check saved time across midnight](Approved-Time-States-Tasks/011.md) | 010 | New case 274 | Passed on Ubuntu and Fedora |
| [x] | 012 | [Check the parts the customer cannot trigger](Approved-Time-States-Tasks/012.md) | 006 | Installed engineering checks | Passed on Ubuntu and Fedora |
| [x] | 013 | [Save approved time only while the timer is stopped](Approved-Time-States-Tasks/013.md) | 012 | Broker deferred approval, status reply, child panel | Host checks passed |
| [x] | 014 | [Explain when a request or a pause cannot help](Approved-Time-States-Tasks/014.md) | 013 | Shared form, dialogs, languages, UI API | Host checks passed |
| [x] | 015 | [Check the explanations at the station](Approved-Time-States-Tasks/015.md) | 014 | Cases 267–269 | Passed on Ubuntu and Fedora |
| [x] | 016 | [Check the explanations in the desktop](Approved-Time-States-Tasks/016.md) | 015 | Case 271 | Passed on Ubuntu and Fedora |
| [x] | 017 | [Check saving time after the daily allowance has run out](Approved-Time-States-Tasks/017.md) | 016 | Cases 273 and 274 | Passed on Ubuntu and Fedora |
| [x] | 018 | [Run the engineering checks with the new status reply](Approved-Time-States-Tasks/018.md) | 013 | Installed engineering checks | Passed on Ubuntu and Fedora |
| [x] | 007 | [Finish the documentation](Approved-Time-States-Tasks/007.md) | 008, 009, 010, 011, 012, 013, 014, 015, 016, 017, 018 | Design docs, coverage | Documentation and coverage checked |
| [x] | 019 | [Keep the request form the same size when a message appears](Approved-Time-States-Tasks/019.md) | 014 | Shared form layout, UI API | Host checks passed |
