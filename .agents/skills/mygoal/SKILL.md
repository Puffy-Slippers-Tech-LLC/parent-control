---
name: mygoal
description: Start a goal to keep solutions simple, lean and robust. Use when the user invokes $mygoal (Codex) or /mygoal (Claude Code), or requests this simplicity goal.
hooks:
  UserPromptSubmit:
    - hooks:
        - type: command
          command: >-
            printf '%s\n' 'Session goal (/mygoal): Simple, lean, robust, unified
            across distros and DEs; do not overengineer. Prefer solutions that
            simplify the resulting codebase as a whole, not merely minimize the
            patch. Keep refactoring within the task’s scope.'
---

Start a session goal with this exact objective:

> Simple, lean, robust, unified across distros and DEs; do not overengineer. Prefer solutions that simplify the resulting codebase as a whole, not merely minimize the patch. Keep refactoring within the task’s scope.

In Codex, start it with the goal creation tool, equivalent to invoking the
built-in `/goal` with the text above. Do not set a token budget unless the user
explicitly requests one. If an unfinished goal already exists, preserve it and
report that the new goal could not be started.

In Claude Code, invoking this skill sets the goal: its hook attaches the
objective to every later message until `/clear`, `/resume` or the end of the
session. Tell the user the goal is set; do not ask them to type `/goal`, which
clears itself at the first turn that meets a condition.
