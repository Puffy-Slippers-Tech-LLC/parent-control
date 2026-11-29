# Single approved-time grant task queue

| Done | ID | Task | Requires | Scope | Estimate |
| --- | --- | --- | --- | --- | --- |
| [x] | 001 | Use one grant on both request screens | Baseline | Product changes, affected host checks, independent backend review and package build | Host checks, Astra xHigh review and package builds passed |
| [x] | 002 | [Check that one grant survives upgrades and recovery](Single-Grant-Tasks/002.md) | 001 | Installed upgrade, removal, lock and native-conflict engineering checks on myserver | Passed on all three targets, including both upgrades and live Ignore |
| [x] | 003 | Verify that children can request, pause and use their time | 002 | Updated customer journeys 267–271 and live acceptance on myserver | All five journeys passed on Ubuntu 26.04, Fedora 44 and Fedora 45 |
