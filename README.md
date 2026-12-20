# Decky LLM

Ask an AI about the game you're playing, without leaving it.

A [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin for
handhelds running a gamescope session — Steam Deck on SteamOS, ROG Ally on
Bazzite. Tap a button: it screenshots the frame you're looking at, asks your
question about it, and the answer pops up as a notification while the game
keeps running.

Works with **Claude**, **OpenAI**, or your own **llama.cpp** / **Ollama**
server. Bring your own API key; nothing is sent anywhere except the provider
you pick.

## 1. Install

You need [Decky Loader](https://decky.xyz) already installed (Bazzite:
`ujust install-decky`).

### The easy way: the installer

Switch to **Desktop Mode**, open **Konsole**, and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/tetractius/Decky-LLM/main/install.sh | bash
```

It downloads the latest release, installs it into Decky, and then asks which
AI you want to use. Paste your API key there — much easier than typing it with
a gamepad later. It checks the key works, restarts Decky, and you're done:
go back to Game Mode.

- It asks for your password once, to write into Decky's folder. On a Steam
  Deck that has never had one, run `passwd` first.
- Run the same line again to **update**. Your settings and keys are kept.
- To **uninstall**: `... | bash -s -- --uninstall` (add `--purge` to also
  delete your settings and API keys).

### Without a terminal: from Decky itself

In Game Mode: `···` → plug icon → gear → turn on **Developer mode** →
**Developer** tab → **Install Plugin from URL**, and enter:

```
https://github.com/tetractius/Decky-LLM/releases/latest/download/decky-llm.zip
```

(Or download that ZIP and use **Install Plugin from ZIP**.) Then set up your
provider in the plugin's Settings, as below.

More detail, troubleshooting and manual install: [docs/INSTALL.md](docs/INSTALL.md).

## 2. Set up your AI provider

If the installer already asked you, skip this. Otherwise: `···` → plug icon
→ **Decky LLM** → **Settings** → **Provider**.

| Provider | What you need |
|---|---|
| **Claude** (Anthropic) | An API key from [console.anthropic.com](https://console.anthropic.com) |
| **OpenAI** | An API key from [platform.openai.com](https://platform.openai.com) |
| **llama.cpp** | `llama-server` running a vision model on your network, started with `--mmproj` and `--host 0.0.0.0`. No key needed |
| **Ollama** | An Ollama server on your network with a vision model pulled, started with `OLLAMA_HOST=0.0.0.0`. No key needed |

Then tap **Test provider** — it sends one tiny request per model and tells you
each one answered.

### Three model levels: Fast, Balanced, Best

Every provider has three model levels, and you choose which model sits on each:

| Level | Claude default | Meant for |
|---|---|---|
| **Fast** | Haiku 5.5 | Quick questions — cheap and quick |
| **Balanced** | Sonnet 5.5 | Harder questions |
| **Best** | Opus 5.5 | Tricky, open-ended questions you type yourself |

Quick questions use **Fast** unless you say otherwise. Typed questions use the
level picked in the **Model** dropdown next to **Ask** (Best by default). On
OpenAI or a self-hosted server, set the three levels to whatever models you
have — or the same model on all three.

## 3. Use it

`···` → plug icon → **Decky LLM**.

**Quick questions — one press, no typing.** The panel opens with buttons
like *What am I looking at?*, *What should I do next?*, *How do I beat this?*
and *Translate the text on screen.*, each showing the model that will answer.
Tap one: the menu closes, the plugin screenshots the game, and the answer pops
up as a notification. Tap the notification to read the whole answer.

**Your own question.** **Capture current frame**, type your question, pick a
**Model**, tap **Ask**. Follow-ups keep the conversation; **Capture again**
any time and the new frame goes with your next question. **Open full chat**
shows everything on one big screen. Start over with **New conversation**.

**Make the quick questions yours.** **Settings → Quick questions**: edit the
text, choose which level answers each one (**Answered by**: Fast, Balanced or
Best — so a "Plan my build" question can go to Opus while "What is this?"
stays on Haiku), add new ones (up to 8) or remove them, then **Save quick
questions**.

**What it costs.** Each answer shows its token count. On Claude, a quick
question on Haiku 5.5 costs a fraction of a cent; a typed question on
Opus 5.5 at the default low effort is around a cent or two.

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
