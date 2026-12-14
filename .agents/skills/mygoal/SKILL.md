---
name: mygoal
description: Start a goal to keep solutions simple, lean and robust. Use when the user invokes $mygoal (Codex) or /mygoal (Claude Code), or requests this simplicity goal.
---

Use the goal creation tool to start a goal with this exact objective, equivalent
to invoking the built-in `/goal` with the following text:

> Simple, lean, robust, unified across distros and DEs; do not overengineer. Prefer solutions that simplify the resulting codebase as a whole, not merely minimize the patch. Keep refactoring within the task’s scope.

Do not set a token budget unless the user explicitly requests one. If an
unfinished goal already exists, preserve it and report that the new goal could
not be started.

If the session has no goal creation tool, as in Claude Code, adopt the text above
as the standing objective for the rest of the session and say so.
