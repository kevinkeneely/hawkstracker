# Post-launch follow-ups (stub — content migration pending)

**Status Dec 7, 2026:** This file is a placeholder. The canonical follow-ups doc lives at `post-launch-followups.md` in the hawkstracker claude.ai Project (~62KB, 40 items through Dec 6, 2026). A migration to move the full content into this repo was planned Dec 7 but deferred to a fresh session to avoid risk of transcription corruption during the move.

## Why we're moving it

Editing the doc as a Project doc has repeatedly caused issues — most notably Dec 6, when a partial rewrite with a `__TODO_REST_OF_DOC__` placeholder destroyed most of the file and required full-content restoration. Moving to the repo lets Claude use the `Edit` tool for byte-exact surgical replacements (matching `old_string` → `new_string`) instead of re-sending the whole doc through `project_write` every time one line changes.

## Next-session migration steps

In a fresh session with clean context:

1. Read `post-launch-followups.md` from the Project (the **top-level** one, NOT `claude/post-launch-followups.md` which is a stale Dec 2 snapshot that only goes through #37).
2. Write the full content to `/mnt/user-data/outputs/post-launch-followups.md`.
3. `device_commit_files` → `~/Projects/hawkstracker/docs/post-launch-followups.md` (overwrites this stub).
4. Verify byte count on Mac matches the Project doc's content length.
5. Replace both Project doc copies with one-line pointers to `docs/post-launch-followups.md` in the hawkstracker repo.
6. Commit + push.

## Until the migration happens

The Project doc at `post-launch-followups.md` remains canonical. Add new #XX items there, not here. The stale `claude/post-launch-followups.md` duplicate can be ignored (or deleted during migration).

## Related context

- `claude/handoff-dec4-r2-migration.md` — most recent major-ship handoff (R2 migration closing #36)
- Working-style decision Dec 6-7: Kevin chose Option B (move to git repo) after post-launch-followups doc edits "always run into issues and it is starting to take longer and longer to do"
