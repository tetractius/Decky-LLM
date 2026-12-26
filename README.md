# Decky LLM

Ask an AI about the game you're playing, without leaving it.

A [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin for
handhelds running a gamescope session — **Steam Deck** on SteamOS and **ROG
Ally X** on Bazzite. Tap a button: it screenshots the frame you're looking at,
asks your question about it, and the answer pops up as a notification while
the game keeps running.

Works with **Claude**, **OpenAI**, your own **llama.cpp** / **Ollama** server,
or a small vision model running **on the handheld itself** — free, offline,
no account. Bring your own API key; nothing is sent anywhere except the
provider you pick.

![Decky LLM answering a question about Control Resonant on a ROG Ally X](docs/screenshots/02-full-chat-answer.jpg)

*A real answer on a ROG Ally X: the player asked "What am I looking at?" in
Control Resonant, and Claude Code (Opus) worked out the quest and the puzzle
from the screenshot and two guide sites. More in [the tour](#a-tour-in-screenshots).*

## 1. Install

You need [Decky Loader](https://decky.xyz) already installed. On Bazzite:
`ujust install-decky` in Desktop Mode.

### The easy way: the installer

Switch to **Desktop Mode**, open **Konsole**, and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/tetractius/Decky-LLM/main/install.sh | bash
```

It downloads the latest release, installs it into Decky, and then asks which
AI you want to use. Paste your API key there (Ctrl+Shift+V) — much easier than
typing it with a gamepad later. It checks the key works, restarts Decky, and
you're done: go back to Game Mode.

- It asks for your password once, to write into Decky's folder. On a Steam
  Deck that has never had one, run `passwd` first.
- Run the same line again to **update**. Your settings and keys are kept.
- To **uninstall**: `... | bash -s -- --uninstall` (add `--purge` to also
  delete your settings, API keys and downloaded models).

### Without a terminal: from Decky itself

In Game Mode: `···` → plug icon → gear → turn on **Developer mode** →
**Developer** tab → **Install Plugin from URL**, and enter:

```
https://github.com/tetractius/Decky-LLM/releases/latest/download/decky-llm.zip
```

(Or download that ZIP and use **Install Plugin from ZIP**.) Then set up your
provider in the plugin's Settings, as below.

More detail, troubleshooting and manual install: [docs/INSTALL.md](docs/INSTALL.md).

### On a ROG Ally X with Bazzite

Bazzite's Game Mode is the same gamescope session SteamOS uses, and Decky runs
there the same way, so everything above applies. A few things specific to it:

- **Check screenshots first.** The plugin tries several screenshot methods in
  turn, and which one works depends on the gamescope build. Open
  **Settings → Test capture** once: it says which method worked, or what
  failed. See [docs/CONFIGURATION.md § Capture](docs/CONFIGURATION.md#capture)
  if none does.
- **Image shrinking.** The Ally X screen is 1920×1080; the plugin shrinks
  screenshots to 1280 px to save cost and time, using ffmpeg or ImageMagick.
  **Test capture** shows whether it found one. If not:
  `rpm-ostree install ImageMagick`, then reboot.
- **A server at home.** If you run llama.cpp or Ollama on another machine,
  ZeroTier or Tailscale on the Ally lets you reach it away from home: use that
  machine's ZeroTier/Tailscale address as the server URL.
- **On-device models** have room here: the Ally X has 24 GB of memory shared
  with its Radeon 780M. See [Run a model on the handheld](#4-run-a-model-on-the-handheld-itself).

## 2. Set up your AI provider

Pick one:

| Provider | What you need |
|---|---|
| **Claude** (Anthropic) | An API key from [console.anthropic.com](https://console.anthropic.com) |
| **Claude Code** (your subscription) | Claude Code installed on the handheld and signed in with your Pro/Max plan. No API key or credit |
| **OpenAI** | An API key from [platform.openai.com](https://platform.openai.com) |
| **On this device** | Nothing — the plugin runs a small vision model on the handheld ([section 4](#4-run-a-model-on-the-handheld-itself)). Needs podman, which Bazzite and SteamOS 3.5+ include |
| **llama.cpp** | `llama-server` running a vision model on your network, started with `--mmproj` and `--host 0.0.0.0`. No key needed |
| **Ollama** | An Ollama server on your network with a vision model pulled, started with `OLLAMA_HOST=0.0.0.0`. No key needed |

### Three ways to enter keys and server addresses

**A. The installer** (easiest). It asks for the provider and takes the key or
server URL, checks it, and saves it. Run it again any time to change provider
— it reinstalls the latest version, keeps your other settings, and asks again.

**B. In the plugin, in Game Mode.** **Decky LLM → Settings → Provider**:

| Provider | What you fill in |
|---|---|
| Claude | API key; the model for Fast / Balanced / Best (dropdowns); effort; max tokens |
| OpenAI | API key; a model per level; base URL (only for a gateway) |
| On this device | Which model (a list chosen for handhelds); **Start** / **Stop** |
| llama.cpp | Server URL (e.g. `http://192.168.1.10:8080`); key only if it uses `--api-key`; model names optional |
| Ollama | Server URL; a model per level (**Pick from the server's models** turns them into dropdowns) |

Then **Save changes** and **Test provider** — it sends one tiny request per
model and lists who answered. Typing a key works with the on-screen keyboard
(Steam + X), but it's long; that's what A is for.

**C. Edit the settings file** in Desktop Mode:
`~/homebrew/settings/decky-llm/settings.json`. Put in only what you want to
change — everything else keeps its default:

```json
{
  "provider": "anthropic",
  "anthropic": { "api_key": "sk-ant-..." },
  "openai": { "api_key": "sk-..." },
  "llamacpp": { "base_url": "http://192.168.1.10:8080" },
  "ollama": {
    "base_url": "http://192.168.1.10:11434",
    "models": { "fast": "gemma3:4b", "balanced": "gemma3:12b", "best": "gemma3:27b" }
  }
}
```

Then restart Decky so the plugin reads it:
`sudo systemctl restart plugin_loader`. (The plugin keeps its settings in
memory and writes them back when you change something in its panel, so edit
the file, then restart, before touching Settings again.) Every setting is
described in [docs/CONFIGURATION.md](docs/CONFIGURATION.md). The file holds
your keys: it is private to your user (mode `0600`) — don't share it.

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
have — or the same model on all three. **On this device** runs one model for
all three.

### Setting up Claude Code (to use your Claude plan)

Only needed for the **Claude Code (your subscription)** provider. Two ways:

**From the plugin.** **Settings → Provider → Claude Code (your subscription)**
checks for Claude Code by itself. If it's missing, **Install Claude Code**
runs Anthropic's official installer for your user (no password needed, about
a minute). Then **Sign in (experimental)** opens Anthropic's sign-in page in
Steam's browser. If sign-in finishes there, the status turns green. If the
page shows a code to paste instead, use the terminal steps below: the plugin
deliberately never handles sign-in codes or your login.

**From a terminal** (over SSH, or Konsole in Desktop Mode) — always works:

```bash
curl -fsSL https://claude.ai/install.sh | bash   # installs ~/.local/bin/claude
claude auth login                                # prints a sign-in link
```

Open the printed link in any browser (your phone is fine), sign in with your
Claude account, copy the code the page shows, and paste it at the
`Paste code here if prompted >` prompt. You should see `Login successful`.
Then tap **Check Claude Code** in the plugin. Run `claude auth login` again
whenever the sign-in expires; `claude auth status --text` shows when.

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

**Answers know your game.** Each question goes out with the game Steam says
is running, your playtime in it, and your device and OS, and the model is told
to answer about *that game* — the objective on screen, where you are, what to
do next — rather than describe the picture. The panel shows the detected game.
Turn it off in **Settings → Conversation**.

**Answers can come from game guides (Claude).** Claude may search the web and
read walkthroughs and wikis when a question needs game-specific facts,
preferring IGN, Fandom, Fextralife and similar sites, and says which sites it
used. Give a game its own guide in **Settings → Game guides**, e.g.
`https://www.ign.com/wikis/control-resonant`, and Claude starts there. Each
quick question has a **Look up** switch (off for *Translate*). With the
Claude API each search costs about a cent; with Claude Code it uses your plan.
Details: [docs/CONFIGURATION.md § Game guides](docs/CONFIGURATION.md#game-guides).

**Or use your Claude plan instead of API credit.** The **Claude Code (your
subscription)** provider runs Claude Code on the handheld, signed in with
your own Pro/Max plan: install it and `claude auth login` once in Desktop
Mode. Answers take 20–40 seconds and come with web lookups. For your own
device only — see [docs/CONFIGURATION.md § Claude Code](docs/CONFIGURATION.md#claude-code-claudecode).

The full chat opens at the newest message.

**What it costs.** Each answer shows its token count. On Claude, a quick
question on Haiku 5.5 costs a fraction of a cent; a typed question on
Opus 5.5 at the default low effort is around a cent or two. On this device
it's free.

## A tour in screenshots

All taken on a ROG Ally X (Bazzite, Game Mode) while playing *Control
Resonant*, in the middle of the side quest "Unsupervised Science — Shut Down
the Experiments".

### The panel: one-press quick questions

![Quick questions in the side menu](docs/screenshots/01-quick-questions.jpg)

Press `···` and open **Decky LLM**. The game keeps running on the left; the
panel opens on **Quick questions**:

- Four one-press buttons — *What am I looking at?*, *What should I do next?*,
  *How do I beat this?* and a custom *Summarise this* — each showing the model
  that will answer (here **haiku**, the Fast level).
- **Game: CONTROL Resonant** — detected from Steam, and sent with every
  question so answers are about this game.
- Tapping a question closes the menu, screenshots the game, and the answer pops
  up as a notification; tap it for the full chat.
- **Capture current frame** below is for asking something of your own.

### The answer: game-specific, with sources

![Full chat with a detailed answer](docs/screenshots/02-full-chat-answer.jpg)

The full chat for that "What am I looking at?" (screenshot attached, labelled
with the game). Answered by **Claude Code · Opus** on the player's own Claude
plan, it:

- identified the place (one of the FBC's hidden Testing Facilities) and the
  side quest, and that there are six facilities to shut down;
- recognised the room's puzzle from the whiteboard and floor markings and gave
  the steps;
- pointed at on-screen details (the **LB** prompt, a pickup to the right) and a
  nearby Power Upgrade crate;
- said what it could *not* tell from the frame, and listed its sources —
  **powerpyx.com** and **allthings.how**, neither of which is on the default
  preferred list, which is why "Only use these sites" is off by default.

A follow-up box sits at the bottom; the chat opens at the newest message.

### Asking your own question

![Ask section and conversation](docs/screenshots/03-ask-and-conversation.jpg)

**Capture current frame**, type a question, pick the **Model** level
(here *Balanced*), and **Send follow-up** to continue the conversation. The
conversation box below follows the newest answer, sources included.

### Claude Code: your Claude plan instead of API credit

![Claude Code provider settings](docs/screenshots/04-claude-code-provider.jpg)

**Settings → Provider → Claude Code (your subscription)** checks Claude Code by
itself: here version 2.1.358, **Signed in** with a Claude Max account, and when
the sign-in ends (account details blurred in this screenshot). Each level maps
to a Claude Code model — **Fast: haiku**, **Balanced: sonnet**, **Best: opus**.
If Claude Code were missing or signed out, **Install Claude Code** and
**Sign in** buttons would appear here instead.

![Claude Code limits](docs/screenshots/05-claude-code-limits.jpg)

Below that: **Max steps per question** (8 — the reads and searches it may do
before answering), a **Timeout** (180 s), an optional **Path to claude**, and
**Test provider**, which asks every model level for a one-word reply.

### Capture

![Capture settings](docs/screenshots/06-capture-settings.jpg)

**Method: Auto** tries each screenshot method in turn (on this Ally X,
`gamescopectl`); **Longest edge 1280 px** and **JPEG** keep requests small and
cheap; **Test capture** reports what works on the device.

### Game guides

![Game guides settings](docs/screenshots/07-game-guides.jpg)

Shared by both Claude providers:

- **Look things up** — let Claude search the web and read walkthroughs and
  wikis. With the Claude API each search costs about a cent; with Claude Code
  it uses your plan.
- **Preferred sites** — ign.com, fandom.com, fextralife.com, …
- **Only use these sites** — off: prefer them, but read any relevant page.
- **Guide for Control Resonant** — the field is named after the running game;
  paste a walkthrough or wiki link and Claude reads it first.

### Your own quick questions

![Quick question editor](docs/screenshots/08-quick-question-editor.jpg)

**Settings → Quick questions**: edit each question's text, choose who answers
it (**Answered by**: Fast, Balanced or Best), switch **Look up** on or off per
question, remove it with ✕, or **Add a quick question** (up to 8). Here the
player added *Summarise this* as question 4. **Save quick questions** when done.

### Conversation

![Conversation settings](docs/screenshots/09-conversation-settings.jpg)

The **system prompt**, how many **turns to resend** with each question (12),
**Tell the AI the game and device** (on: sends the game, your playtime in it,
and your device and OS), **Resend screenshot every turn** (off — once is
enough), and the **request timeout**.

## 4. Run a model on the handheld itself

Choose **On this device** as the provider. The plugin runs
[llama.cpp](https://github.com/ggml-org/llama.cpp) in a container (rootless
podman) using the handheld's GPU through Vulkan. Nothing leaves the device,
and it works offline once set up.

**Pick a model** in **Settings → Provider → Model**. The list holds small
vision models that fit next to a running game:

| Model | Download | Good for |
|---|---|---|
| **Gemma 4 E4B** (recommended) | ~4.5 GB | Best all-rounder for a handheld; built for on-device use |
| Gemma 4 E2B | ~3 GB | Lightest and fastest, rougher answers. The pick for a Steam Deck (16 GB) |
| Gemma 3 4B | ~3.4 GB | llama.cpp's own reference vision model; very well tested |
| Qwen2.5-VL 3B | ~3.2 GB | Reading on-screen text, menus and translations |
| Qwen2.5-VL 7B | ~6 GB | Smartest of the list, but slower and heavier while gaming. Ally X only |

Sizes are approximate.

**Start it** with **Start** (or just ask a question — that starts it too).
The first start downloads llama.cpp and then the model; the panel shows
progress ("Downloading Gemma 4 E4B: 1.2 of ~4.5 GB"). After that it starts in
seconds. **Stop (frees memory)** when you're done playing.

**What to expect** (rough estimates from the hardware, not measurements):

- **Speed:** a few seconds per answer on an Ally X. Reading the screenshot is
  the slow part — lowering **Capture → Longest edge** to 896 speeds it up.
- **The game slows down while it answers**, because the game and the model
  share the GPU — expect an FPS dip for those seconds, and more battery
  drain. Between questions the model only holds memory (about 3–6 GB).
- **Quality:** good for "what is this?" and translating on-screen text;
  noticeably weaker than Claude on strategy questions.

**Or run it on another machine.** A home server or desktop can run much
bigger models without slowing the game, and no question leaves your network.
Run llama.cpp (or LM Studio) there and pick **llama.cpp** as the provider —
[docs/LOCAL_MODELS.md](docs/LOCAL_MODELS.md) walks through the setup and the
networking, and [local-test/](local-test/README.md) lets you try models from
your desktop before touching the handheld:

```bash
llama-server -hf ggml-org/gemma-3-12b-it-GGUF --host 0.0.0.0 --port 8080
```

`-hf` downloads the model and its vision projector together. (Ollama works the
same way: `OLLAMA_HOST=0.0.0.0 ollama serve`, then pull a vision model.)

**How it works, if you want to run it by hand:** the plugin's container is
the equivalent of

```bash
podman run -d --name decky-llm-local --device /dev/dri --group-add keep-groups \
  --security-opt label=disable -p 127.0.0.1:8181:8080 \
  -e LLAMA_CACHE=/models -v ~/homebrew/data/decky-llm/models:/models \
  ghcr.io/ggml-org/llama.cpp:server-vulkan \
  -hf ggml-org/gemma-4-E4B-it-GGUF --host 0.0.0.0 --port 8080 --n-gpu-layers 99
```

It listens on the handheld only (`127.0.0.1`), never on your network.
Downloaded models live in `~/homebrew/data/decky-llm/models` and are removed
when you uninstall the plugin.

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
| [docs/LOCAL_MODELS.md](docs/LOCAL_MODELS.md) | Running against your own machine with LM Studio or llama.cpp, and which model to pick |
| [local-test/README.md](local-test/README.md) | Trying models and prompts from your desktop, with no device involved |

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

This is a young plugin. A few things are worth knowing up front:

- **Not yet run on real hardware.** Everything is covered by tests off-device,
  but the first on-device run is still to come — see the checklist in
  [docs/TESTING.md](docs/TESTING.md#on-device-smoke-test).
- **The on-device models are new.** The model list, sizes and speed notes are
  estimates from the hardware specs and llama.cpp's docs, not measurements.

- **The gamescope capture paths have not been verified against every gamescope
  build.** The fallback chain, the pinnable strategy setting, and the **Test
  capture** diagnostic all exist because of this.
- **Replies are not streamed.** You get the whole answer at once, after a
  pause. Non-streaming keeps the backend to a single stdlib HTTP call; see
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#why-not-stream) for what adding
  streaming would take.

## Licence

BSD 3-Clause. See [LICENSE](LICENSE).
