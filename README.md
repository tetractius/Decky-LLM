# Decky LLM

A [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin that
screenshots the frame you are looking at, lets you ask questions about it, and
gets out of the way so you can keep playing.

Built for handhelds running a gamescope session — Steam Deck on SteamOS, ROG
Ally X on Bazzite — and works in Desktop Mode too.

Bring your own API key. Nothing is sent anywhere except the provider you pick.

## What it does

1. Open the Quick Access Menu (the `···` button) and pick **Decky LLM**.
2. Tap a **quick question** — *What am I looking at?*, *What should I do next?*,
   *How do I beat this?*, *Translate the text on screen.* The menu closes, the
   plugin screenshots the game, and the answer pops up as a notification. Tap
   it to read the whole thing. No typing.
3. Or do it by hand: **Capture current frame**, type any question, and the
   screenshot goes along with it.
4. Keep asking follow-ups; the conversation stays in context. Capture again at
   any point and the new frame goes with your next question.
5. Close the menu. The game never left the foreground.

The quick questions are yours to change in **Settings → Quick questions**.

## Providers

| Provider | What you need | Default model |
|---|---|---|
| **Claude** (Anthropic) | An API key from [console.anthropic.com](https://console.anthropic.com) | `claude-opus-5-5` |
| **OpenAI** | An API key from [platform.openai.com](https://platform.openai.com) | `gpt-4o` |
| **Ollama** | A reachable Ollama server with a vision model pulled | `llama3.2-vision` |

Any OpenAI-compatible gateway works too — point the OpenAI **Base URL** at it.

API keys are stored in Decky's per-plugin settings directory, in a file with
mode `0600`. The frontend is never given a key: it only ever receives a masked
form like `****k4Fa`, and the backend ignores a masked value sent back to it.

## Install

Grab `decky-llm.zip` from the
[releases page](https://github.com/tetractius/Decky-LLM/releases) and install it
through Decky's **Developer → Install Plugin from ZIP**.

Full instructions, including how to enable developer mode and how to install
over SSH: **[docs/INSTALL.md](docs/INSTALL.md)**.

## Build from source

```bash
pnpm install
pnpm run build
make package
```

Full instructions, including prerequisites and cross-compiling notes:
**[docs/BUILDING.md](docs/BUILDING.md)**.

## Documentation

| Document | What is in it |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | Installing on a Steam Deck or ROG Ally, and uninstalling cleanly |
| [docs/BUILDING.md](docs/BUILDING.md) | Toolchain, build, package, deploy-to-device loop |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | Every setting, what it does, and what to change when capture fails |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the pieces fit together and why they are shaped this way |
| [docs/TESTING.md](docs/TESTING.md) | Running the tests, what is covered, and the on-device smoke test |
| [docs/PUBLISHING.md](docs/PUBLISHING.md) | Cutting a release and submitting to the Decky plugin store |

## How screenshots are taken

There is no single screenshot API that works across a gamescope session and a
desktop session, so the plugin tries several in order and uses the first that
works:

1. `gamescopectl screenshot`
2. The `GAMESCOPECTRL_REQUEST_SCREENSHOT` X11 root property on gamescope's
   embedded X server
3. `grim` (Wayland)
4. `spectacle` (KDE Desktop Mode)
5. `import` (ImageMagick, X11)

Both gamescope paths depend on the gamescope build you happen to be running —
the control binary and the property name have moved between releases. If **Test
capture** in Settings reports that everything failed, read
[docs/CONFIGURATION.md § Capture](docs/CONFIGURATION.md#capture) and pin a
specific method.

Installing ImageMagick or ffmpeg is optional but recommended: without one, the
screenshot is sent at full resolution and no preview thumbnail is shown.

## Status and caveats

This is a young plugin. Two things are worth knowing up front:

- **The gamescope capture paths have not been verified against every gamescope
  build.** The fallback chain, the pinnable strategy setting, and the **Test
  capture** diagnostic all exist because of this.
- **Replies are not streamed.** You get the whole answer at once, after a
  pause. Non-streaming keeps the backend to a single stdlib HTTP call; see
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#why-not-stream) for what adding
  streaming would take.

## Licence

BSD 3-Clause. See [LICENSE](LICENSE).
