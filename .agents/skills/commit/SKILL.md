---
name: commit
description: Commit and push changes from the current session, then merge the pushed source commit into every branch configured in config/environment.json and push each destination. Use when the user requests this commit-and-propagate workflow.
---

Commit this session's changes, push them and merge the pushed commit into every
other configured branch. Invoking this skill requests the full workflow, subject
to existing execution permissions.

Each tool call resends the whole session context, so keep the normal route to
about three calls: combine commands, and read no other document unless a case
below requires it. Do not re-read changes this session made, journal, fetch
or verify by hand, or start an execution-plan launcher.

When a launcher's close-out prompt invokes this skill, that prompt defines the
scope and destinations: do only that. Any other request, including a developer's
message to a launcher task session, takes the normal route below.

## Normal route

1. Run `git status --short --branch` and `git diff HEAD --stat` together.
   Choose the files this session changed. A modified or staged file is not by
   itself evidence of ownership: read the diff of any file whose changes you do
   not recognize. Ask only when ownership cannot be determined safely.
2. From the checkout root, run this as its own command, with no `cd`, `&&`, pipe or
   redirection, quoting every literal path and the descriptive message:

   ```sh
   tools/propagate-commit -m 'SUBJECT' -m 'OPTIONAL BODY' -- 'PATH' 'PATH'
   ```

   It commits exactly those whole files, including new and deleted ones, and leaves
   other staged work staged. It then pushes HEAD, reconciles remote advances and
   finishes every configured branch, skipping completed ones. With no session
   changes to commit, omit the message and paths. It never stashes, force-pushes
   or leaves conflicts in a checkout. Allow it several minutes: it may wait for
   another launcher's Git lock.
3. Exit status 0 is the verification. Report the source commit and the branches
   it printed. This does not publish a product release.

## Other cases

- **Unrelated work in the same file:** leave it out and intact.
  Follow [isolated staging](../../../docs/Approval-Tools.md#isolated-staging-with-existing-grants)
  and, for a retained baseline fingerprint,
  [source hunk ownership](../../../docs/Approval-Tools.md#source-hunk-ownership-with-existing-grants),
  then review `git diff --cached`, commit with Git and run `tools/propagate-commit`
  without arguments.
- **The command reports a conflict or refused merge:** read
  [conflict resolution](references/conflict-resolution.md), finish only that branch,
  then run `tools/propagate-commit` again to complete and confirm the rest.
- **A network failure:** rerun the same command once. It skips the commit if already
  made; never create another source commit.
- **Permission, configuration or repeated push failure, or ambiguous ownership or
  intent:** stop, preserve all work, and report the exact blocker and finished
  branches. Do not bypass a denial, alter Git configuration, invent missing
  branches or rewrite published history.

These steps apply to every agent. Keep Git commands direct, without `git -C`,
environment prefixes, loops or interpreter wrappers: those miss the [tracked grants](../../../docs/Approval-Tools.md#git-development).
