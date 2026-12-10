# Local schema-3 patch: how to go back to the official release

This checkout (`~/Code/rm-mcp`, branch `local/schema-v3`) is upstream `v2.1.2`
plus local features: tags, native notebook sends, pen choice and text position.
It was first a patch on `v2.0.0` to read accounts whose sync root reports
`schemaVersion: 3` (issue https://github.com/wavyrai/rm-mcp/issues/23). That fix
is upstream since 2.0.1 (PR #24), so on 2026-12-10 the branch was rebased onto
`v2.1.2` and the local fix and its write refusal were dropped. The pre-rebase
branch is kept locally as `backup/pre-rebase-v2.0.0`.

Remotes: `origin` is upstream (wavyrai/rm-mcp); `fork` is
https://github.com/Lera-Ciaran/rm-mcp, where this branch is pushed.

Both Claude clients currently run this copy, **with writes enabled**
(since 2026-11-26):

```
/opt/homebrew/bin/uvx --from /Users/ciaran/Code/rm-mcp rm-mcp
```

## Writes are experimental on this account

The write path still produces schema-4 index files with sha256 hashes, and this
account was schema 3 throughout. Upstream allows
this (it writes schema-4 indexes and only reads schema-3 ones), and
`REMARKABLE_READ_ONLY=1` was taken out of both configs. (Before the rebase,
local commit `9f74854` removed a refusal that only the local fix had added.)

Tested 2026-11-26: creating the folder `/rm-mcp-test` was accepted (root
`6e5638f7…` → `8082adde…`). The root index and the new folder's index are now
schema 4 (`sha256(body)`); the existing documents keep schema-3 indexes and the
account still reports `schemaVersion: 3` (the same mixed shape as the account
in PR #22). The tablet showed the folder and synced without errors.

Tested 2026-12-01: `remarkable_send(format="notebook")` (commit `816f33a`, now `5546704` after the rebase) put
"Notebook test" in `/rm-mcp-test` (root `77a604f3…` → `7aa15bd5…`, backup
`backup/20261201T143431Z`). On the tablet it opened, its template could be
changed, the typed text and styles showed correctly, and the blank page took
handwriting.

Tested 2026-12-01: `remarkable_organize` and `remarkable_undo` in
`/rm-mcp-test` (backup `backup/20261201T155021Z`, made with
`backup/snapshot.py`). Two batches: create `/rm-mcp-test/Moved` and rename
"Notebook test" to "Notebook renamed" (root `b552aaed…` → `9621d43f…`), then
move it into `Moved` (→ `b6d41dce…`). The tablet showed the renamed notebook in
the new folder and synced fine. Undoing the move and then the rename put it
back as "Notebook test" (→ `9621d43f…` → `153a4381…`); the `Moved` folder stays
because undo never deletes, and reusing a token is refused. A batch may change
each item only once, and organize refuses to run without the local index (its
undo log).

Tested 2026-12-09: `remarkable_send(format="notebook", pen="fineliner",
pen_size=1)` (commit `8b31e79`) sent "Pen test" to `/rm-mcp-test`; on the
tablet it opened with the thin fineliner selected.

Both configs set `REMARKABLE_NOTEBOOK_PEN=ballpoint` and
`REMARKABLE_NOTEBOOK_PEN_SIZE=2` (2026-12-09), so new notebooks open with the
medium ballpoint. Remove those two `env` entries (desktop config backup:
`claude_desktop_config.json.bak-rm-mcp-pen`) to go back to the tablet's default.

Safety net:

- `backup/<timestamp>/` holds every blob of the library and the root hash and
  generation from before writes were turned on (`manifest.json`). It is kept
  out of git.
- `remarkable_undo` reverses the last change made through rm-mcp.
- If the library or tablet sync breaks, move the root back to the snapshot
  (this also undoes anything changed afterwards, on the tablet too):

  ```bash
  cd ~/Code/rm-mcp && uv run python -I backup/rollback_root.py backup/20261126T143449Z
  ```

  That is a dry run; add `--yes` to do it, then sync the tablet.

To go back to read-only:

- Claude Code: `claude mcp remove remarkable -s user`, then
  `claude mcp add remarkable -s user -e REMARKABLE_READ_ONLY=1 -- /opt/homebrew/bin/uvx --from /Users/ciaran/Code/rm-mcp rm-mcp`
- Claude desktop: add `"env": {"REMARKABLE_READ_ONLY": "1"}` to the
  `remarkable` entry.

Restart the clients after any of these.

## 1. Check whether a release fixes it

- Issue status and comments: https://github.com/wavyrai/rm-mcp/issues/23
- Release notes: https://github.com/wavyrai/rm-mcp/releases and
  https://github.com/wavyrai/rm-mcp/blob/main/CHANGELOG.md
- Latest version on PyPI:

  ```bash
  curl -s https://pypi.org/pypi/rm-mcp/json | jq -r .info.version
  ```

- Test the release directly, without touching any config. This calls the same
  code path that failed (loading the root index):

  ```bash
  uvx --refresh rm-mcp@latest doctor
  ```

  `doctor` passed even before the fix (it only checks sign-in), so also look
  for the "failed its hash check" error going away when the release lists
  documents. One way, from this checkout:

  ```bash
  cd ~/Code/rm-mcp && git fetch --tags && git log --oneline v2.0.0..origin/main -- rm_mcp/clients/cloud.py
  ```

  and look for a commit mentioning schemaVersion / schema 3 / issue #23.

## 2. Switch Claude Code back

```bash
claude mcp remove remarkable -s user
```

```bash
claude mcp add remarkable -s user -- uvx rm-mcp@latest
```

Add `-e REMARKABLE_READ_ONLY=1` to the second command if you want to stay
read-only. Restart any running Claude Code sessions.

## 3. Switch Claude desktop back

Edit `~/Library/Application Support/Claude/claude_desktop_config.json` so the
`remarkable` entry is:

```json
"remarkable": {
  "command": "/opt/homebrew/bin/uvx",
  "args": ["rm-mcp@latest"]
}
```

(The pre-patch file was saved next to it as
`claude_desktop_config.json.bak-rm-mcp`; only restore that copy wholesale if
you have made no other changes since.) Quit and reopen Claude desktop.

Make sure only one reMarkable server is enabled: if you install the `.mcpb`
extension again, remove the `remarkable` entry from the config file (or the
other way round).

## Notes

- `uvx --from <dir>` caches the built package. `[tool.uv] cache-keys` in
  `pyproject.toml` (local only) makes it rebuild when any `rm_mcp/*.py` file
  changes; restart the client after editing code.
- Run the tests with `uv sync --all-extras && uv run pytest -q`.
- Read-only repro of the hash mismatch: compare `sha256(body)` of
  `root.docSchema` with the schema-3 hash (see `schema3_index_hash` in
  `rm_mcp/clients/cloud.py`).

## Notebook text position (verified 2026-12-10)

New notebooks start typed text at y=40 instead of the tablet's own y=234,
removing the empty band at the top of the first page. Tried on the tablet:
80 was still too low, 0 too close to the edge, 40 right ("Margin test 3" in
/rm-mcp-test). To go back, set `_TEXT_Y` in `rm_mcp/notebook.py` to 234.0.
