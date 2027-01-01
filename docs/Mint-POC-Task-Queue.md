# Mint Cinnamon feasibility queue

[Master plan](Mint-POC-Plan.md) · [What counts as an answer](Mint-POC-Plan.md#what-counts-as-an-answer)

| Done | ID | Task | Requires | Scope | Estimate |
| --- | --- | --- | --- | --- | --- |
| [ ] | 001 | [Confirm the Mint test machines are ready](Mint-POC-Tasks/001.md) | Baseline | Prove a clean, repeatable Mint 27 maintenance run | 1–3 h |
| [ ] | 002 | [Find the smallest set of packages Mint needs](Mint-POC-Tasks/002.md) | 001 | Resolve the DEB on Mint and exercise its native dependencies | 2–4 h |
| [ ] | 003 | [Follow a child from sign-in back to the same work](Mint-POC-Tasks/003.md) | 001 | Stock sign-in, lock, return, authentication and safe observation | 2–4 h |
| [ ] | 004 | [Start the right desktop without asking the child to choose](Mint-POC-Tasks/004.md) | 002, 003 | Automatic Cinnamon Wayland selection, enforcement and recovery in LightDM | 4–8 h |
| [ ] | 005 | [Check that the lock protects open work](Mint-POC-Tasks/005.md) | 003 | Native lock confirmation, direct authentication and recovery | 4–8 h |
| [ ] | 006 | [Check who can return through the sign-in screen](Mint-POC-Tasks/006.md) | 004, 005 | Retained session identity, cancellation and changes during entry | 3–6 h |
| [ ] | 007 | [Measure how much time a child actually uses](Mint-POC-Tasks/007.md) | 002, 005, 006 | Accounting, expiry, sleep, switching and interruption | 3–6 h |
| [ ] | 008 | [Open the request station safely from the sign-in screen](Mint-POC-Tasks/008.md) | 002, 004, 006 | Confined station, parent authentication, display and exit | 4–8 h |
| [ ] | 009 | [Check which apps Mint can block and close](Mint-POC-Tasks/009.md) | 002, 003 | Native and Flatpak identity, policy and other-user isolation | 3–5 h |
| [ ] | 010 | [Try reminders and requests on the child’s desktop](Mint-POC-Tasks/010.md) | 003, 008 | Cinnamon panel, notifications, shared GTK form and accessibility | 2–5 h |
| [ ] | 011 | [Check that updates and removal leave sign-in working](Mint-POC-Tasks/011.md) | 004, 005, 008, 009, 010 | Reversible integration, native package changes and recovery | 3–5 h |
| [ ] | 012 | [Follow a child through expiry, approval and return](Mint-POC-Tasks/012.md) | 006, 007, 008, 009, 010, 011 | Prove the proposed handoffs together on clean Mint boots | 4–8 h |
| [ ] | 013 | [Resolve the remaining risks before planning support](Mint-POC-Tasks/013.md) | 012 | Challenge the decisions and map every required outcome to implementation | 2–4 h |
| [ ] | 014 | [Write the Mint implementation plan](Mint-POC-Tasks/014.md) | 013 | Create and validate the complete unstarted Mint 27+ execution plan | 3–6 h |

## Working decisions

Use a short paragraph or small table per question, keyed by task ID. Keep
the current decision, control and contrasting observation, critical ordering
or measured bound, source and interface, and implementation consequence.
Distinguish a live finding from a proposed policy and a future acceptance
check. Include any decision from the developer that changes the scope.
Keep raw diagnostics in the maintained tools. Task 014 carries the decisions
into the new plan so it stands alone.

No live results yet.
