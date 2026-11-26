# Local schema-3 patch: how to go back to the official release

This checkout (`~/Code/rm-mcp`, branch `local/schema-v3`, based on tag `v2.0.0`)
patches rm-mcp so it can read reMarkable accounts whose sync root reports
`schemaVersion: 3`. Upstream issue: https://github.com/wavyrai/rm-mcp/issues/23

Both Claude clients currently run this copy, read-only:

```
/opt/homebrew/bin/uvx --from /Users/ciaran/Code/rm-mcp rm-mcp
env REMARKABLE_READ_ONLY=1
```

Keep `REMARKABLE_READ_ONLY=1` while on the patch. The write path still produces
schema-4 index files; the patch also refuses root updates on a schema-3
account, but read-only mode is the main guard.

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

- `uvx --from <dir>` caches the built package. After editing code here, force
  a rebuild with `uv cache clean rm-mcp` (or add `--refresh` once) and restart
  the client.
- Run the tests with `uv sync --all-extras && uv run pytest -q`.
- Read-only repro of the hash mismatch: compare `sha256(body)` of
  `root.docSchema` with the schema-3 hash (see `schema3_index_hash` in
  `rm_mcp/clients/cloud.py`).
