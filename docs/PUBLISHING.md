# Publishing

Two audiences: people who install the ZIP from GitHub Releases, and people who
install from Decky's built-in plugin store. Do the release first — the store
submission points at it.

## Before you release

- [ ] `make test` passes
- [ ] `pnpm run typecheck` is clean
- [ ] `make package` produces `decky-llm.zip`
- [ ] The on-device smoke test in [TESTING.md](TESTING.md#on-device-smoke-test)
      passes on real hardware
- [ ] `version` in `package.json` is bumped
- [ ] `plugin.json` has the right `name`, `author`, and `publish` block
- [ ] `flags` in `plugin.json` does **not** contain `debug`
- [ ] `README.md` documents anything new
- [ ] No secrets anywhere in the repo (`git grep -iE 'sk-ant|sk-proj|api_key.*=.*[A-Za-z0-9]{20}'`)

## Versioning

Semantic versioning. `package.json`'s `version` is what Decky shows.

| Bump | When |
|---|---|
| patch | Bug fixes, docs, capture-strategy tweaks |
| minor | New settings, a new provider, new UI |
| major | A settings migration users must be told about, or a removed provider |

Keep a `CHANGELOG.md` once there is a second release.

## Cutting a GitHub release

```bash
# 1. Bump the version
$EDITOR package.json

# 2. Verify
make test
make package

# 3. Tag
git add -A
git commit -m "Release v0.1.0"
git tag -a v0.1.0 -m "v0.1.0"
git push origin main --tags
```

Then create the release on GitHub and attach `decky-llm.zip`. `gh` works too:

```bash
gh release create v0.1.0 decky-llm.zip \
  --title "v0.1.0" \
  --notes "First release. Screenshot your game and ask Claude, OpenAI, or Ollama about it."
```

### Automated

`.github/workflows/release.yml` does this on every `v*` tag: it runs the tests,
checks the tag matches `package.json`'s version, builds the ZIP and attaches it
to a new release. The installer (`install.sh`) and **Install Plugin from URL**
both fetch `releases/latest/download/decky-llm.zip`, so a release is live for
everyone the moment the workflow finishes. In practice:

```bash
$EDITOR package.json          # bump "version" to 0.2.0
git commit -am "Release v0.2.0"
git tag -a v0.2.0 -m "v0.2.0"
git push origin main --tags
```

For reference, the workflow is essentially:

```yaml
name: Release
on:
  push:
    tags: ["v*"]
permissions:
  contents: write
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: pnpm/action-setup@v4
        with: { version: 9 }
      - uses: actions/setup-node@v4
        with: { node-version: 20, cache: pnpm }
      - run: pnpm install --frozen-lockfile
      - run: make package
      - uses: softprops/action-gh-release@v2
        with:
          files: decky-llm.zip
```

## Submitting to the Decky plugin store

Store submissions go through the
[decky-plugin-database](https://github.com/SteamDeckHomebrew/decky-plugin-database)
repository as a pull request.

### 1. Meet the requirements

- The repository is public and has a licence file. This plugin is BSD-3-Clause;
  the store requires a licence permitting redistribution.
- `plugin.json` has a filled-in `publish` block:

  ```json
  {
    "publish": {
      "tags": ["ai", "llm", "chat", "screenshot", "utility"],
      "description": "One or two sentences, shown on the store card.",
      "image": "https://.../thumbnail.png"
    }
  }
  ```

- The `image` URL is publicly reachable and returns an image. A raw
  `githubusercontent.com` link to a file in `assets/` is the usual approach —
  **make sure that file actually exists before submitting**; a broken thumbnail
  is a common review rejection.
- The plugin builds from a clean checkout with `pnpm install && pnpm run build`.
  The store's CI builds from source; it does not use your ZIP.

### 2. Open the pull request

1. Fork `SteamDeckHomebrew/decky-plugin-database`.
2. Add your plugin as a git submodule under `plugins/`, following the layout of
   the entries already there.
3. Open a PR against `main`.
4. Fill in the PR template honestly, including which hardware you tested on.

### 3. Expect review feedback

Reviewers commonly ask about:

- **Network access.** This plugin sends screenshots to a third-party API. Say
  so plainly in the description — it is a legitimate design, but it must not be
  a surprise to someone installing it.
- **Credential handling.** Be ready to point at
  [ARCHITECTURE.md § API keys never reach the frontend](ARCHITECTURE.md#api-keys-never-reach-the-frontend)
  and the `0600` settings file.
- **Root.** This plugin does not use the `_root` flag and should not start.
  Running a plugin that shells out to screenshot tools as root is a bad idea and
  would rightly be challenged.
- **Subprocess use.** `capture.py` shells out to `xprop`, `grim`, and friends.
  Every argument list is a fixed literal — no user input reaches a shell, and
  `shell=True` is never used. Keep it that way.

### 4. Updating a published plugin

Tag a new release, then open a PR in the plugin database bumping the submodule
pointer to the new commit.

## Announcing

- The `#plugin-releases` channel in the
  [Steam Deck Homebrew Discord](https://deck.cloudns.org).
- `r/SteamDeck` and `r/ROGAlly` if it is a notable release.

When you post, mention that it requires your own API key and that screenshots
leave the device. Being upfront about that earns more goodwill than a demo GIF.
