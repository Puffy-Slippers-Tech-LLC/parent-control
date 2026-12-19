---
name: commit-pull
description: Run the commit skill to commit, push and propagate this session's changes to every configured branch, then pull every configured checkout with tools/gitpull. Use when the user invokes $commit-pull (Codex) or /commit-pull (Claude Code), or requests this commit-and-pull workflow.
---

Invoking this skill requests both steps, subject to existing execution permissions.

1. Read the [commit skill](../commit/SKILL.md) and follow it completely, including
   its conflict resolution and stop rules. Continue only after
   `tools/propagate-commit` exits with status 0.
2. Run `tools/gitpull` from the checkout root as its own command, in the same way as
   `tools/propagate-commit`. It pulls every configured checkout and starts its own
   agent for a blocked or conflicted merge. Let it finish: each recovery can take
   20 minutes.

Exit status 0 is the verification. Report the source commit, its branches and the
checkouts pulled. If the pull fails, rerun it once only for a network failure.
Otherwise stop, preserve all work and report the blocker and the checkouts not
pulled; do not repeat step 1 or resolve it by hand.
