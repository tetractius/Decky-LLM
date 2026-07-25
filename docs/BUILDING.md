# Building

## Prerequisites

| Tool | Version | Why |
|---|---|---|
| Node.js | 18 or newer (20 recommended) | Runs the bundler |
| pnpm | 9 | The Decky toolchain assumes pnpm, not npm |
| Python | 3.10 or newer | Only for running the backend tests |
| zip | any | `make package` |

Install pnpm if you do not have it:

```bash
corepack enable
corepack prepare pnpm@9 --activate
```

You do **not** need a Steam Deck to build. You do not need Rust, Docker, or the
Decky CLI either — this plugin has no compiled binary backend, only Python.

## First build

```bash
git clone https://github.com/tetractius/Decky-LLM.git
cd Decky-LLM
pnpm install
pnpm run build
```

That writes the frontend bundle to `dist/index.js`. The Python backend is not
compiled — it ships as source.

**You must re-run `pnpm run build` after every change under `src/`.** Decky
loads `dist/index.js`, not your TypeScript.

While iterating, use the watcher instead:

```bash
pnpm run watch
```

## Type-checking

The bundler does not fail on type errors. Check types explicitly:

```bash
pnpm run typecheck
```

## Packaging an installable plugin

```bash
make package
```

This produces `decky-llm.zip` with the layout Decky Loader expects:

```
decky-llm/
├── dist/
│   └── index.js        # required — the bundled frontend
├── py_modules/
│   └── decky_llm/      # backend package, added to sys.path by Decky
├── main.py             # required — the Plugin class Decky instantiates
├── plugin.json         # required — plugin metadata
├── package.json        # required — name, version, author
├── README.md
└── LICENSE
```

`node_modules/`, `src/`, and `tests/` are deliberately excluded — they are not
needed at runtime and would multiply the download size.

## Deploying to a device over SSH

With SSH enabled on the handheld (see [INSTALL.md](INSTALL.md#enabling-ssh)):

```bash
DECK_HOST=deck@steamdeck.local make deploy
```

That builds, packages, and copies the ZIP to `/tmp/` on the device. Install it
from Decky's **Developer → Install Plugin from ZIP**, pointing at the copied
file.

For a tighter loop, unpack straight into the plugins directory and restart the
loader:

```bash
DECK_HOST=deck@steamdeck.local
make package
scp decky-llm.zip $DECK_HOST:/tmp/
ssh $DECK_HOST '
  sudo rm -rf ~/homebrew/plugins/decky-llm &&
  sudo unzip -q /tmp/decky-llm.zip -d ~/homebrew/plugins/ &&
  sudo systemctl restart plugin_loader
'
```

The restart is what makes Decky pick up backend changes; the frontend also
reloads with it.

## Build troubleshooting

**`Cannot find module '@decky/rollup'`**
`pnpm install` did not finish. Re-run it and check for a lockfile conflict.

**Rollup fails with a platform binary error on Linux**
`package.json` pins `@rollup/rollup-linux-x64-musl` because that is what the
Decky CI image needs. On a glibc distro, pnpm will also fetch the gnu variant —
if it does not, add it explicitly:

```bash
pnpm add -D @rollup/rollup-linux-x64-gnu
```

**The plugin loads but the panel is blank**
Almost always a frontend exception. Open the CEF debugger (see
[TESTING.md § On-device smoke test](TESTING.md#on-device-smoke-test)) and read
the console.

**Changes are not showing up**
You edited `src/` but did not rebuild, or you copied the ZIP but did not restart
`plugin_loader`.
