# Configuration

Everything here is editable from the plugin's **Settings** panel. The same
values live in `~/homebrew/settings/decky-llm/settings.json`, which you can edit
directly if you prefer — restart the loader afterwards
(`sudo systemctl restart plugin_loader`).

> The settings file contains your API keys in plaintext. It is written with
> mode `0600` inside a `0700` directory. Do not commit it, and do not paste it
> into a bug report.

## Model levels

Every provider maps three **levels** to models: `fast`, `balanced`, `best`.
Quick questions each name a level; typed questions use `chat_tier`. Switching
provider keeps the levels, so a quick question set to `fast` means Haiku on
Claude and your small local model on Ollama.

| Setting | Default | Notes |
|---|---|---|
| `chat_tier` | `best` | Level for typed questions and follow-ups. Also the **Model** dropdown next to **Ask**. |
| `<provider>.models` | per provider, below | `{"fast": "...", "balanced": "...", "best": "..."}`. The same model on all three is fine. |

A conversation can mix levels: a quick question answered by Haiku, then a
typed follow-up answered by Opus. Only the text of earlier answers is resent,
so this works across models and even across providers.

**Test provider** in Settings sends one tiny request to every distinct model on
the three levels, so a typo in any of them shows up there rather than on your
first quick question.

## Game guides

Both Claude providers can look things up in walkthroughs and wikis. One
`guides` section drives both:

| Setting | Default | Notes |
|---|---|---|
| `guides.enabled` | `on` | Let Claude search the web and read pages. |
| `guides.sites` | IGN, Fandom, Fextralife, GameFAQs, Game8, PowerPyx | Preferred sites; plain hostnames, subdomains included. |
| `guides.only_these_sites` | `off` | Off: prefer the sites but read any relevant page — on the test device the best walkthrough came from a site not on the list. On: never leave them. |
| `guides.max_searches` / `guides.max_fetches` | `3` / `3` | Claude API only: per-question caps. |
| `game_guides` | `{}` | A guide link per game, e.g. `{"Control Resonant": "https://www.ign.com/wikis/control-resonant"}`. Claude reads it first. Set it in **Settings → Game guides** while the game runs, or here. |

Each quick question also has its own **Look up** switch: *Translate the text
on screen* skips lookups by default, since the screenshot is enough.

How each provider applies it:

- **Claude (API key):** Anthropic's server-side web search and web fetch.
  Each search costs $10 per 1,000 (one cent) from your API balance; reading a
  page costs only its tokens (capped at ~8,000 per page). With
  `only_these_sites` both tools get `allowed_domains`.
- **Claude Code (your subscription):** Claude Code's own WebSearch and
  WebFetch, on your plan's usage limits. With `only_these_sites`, page reads
  are pinned with `WebFetch(domain:…)` permission rules.
- **Other providers** answer from the screenshot alone.

The sites a Claude API answer used show under it ("Sources: ign.com"); Claude
Code ends its answer with a "Sources:" line.

## Quick questions

| Setting | Default | Notes |
|---|---|---|
| `quick_questions` | 4 presets on `fast` | A list of `{"question": "...", "tier": "fast" \| "balanced" \| "best"}`, up to 8. Each is a button in the panel; a press captures the current frame and asks that question on that level. An empty list hides the section. |
| `quick_close_menu` | `on` | Close the menu before capturing, so the screenshot shows the game rather than the menu. The answer arrives as a notification; tap it to open the full chat. Turn off to stay in the menu and read the answer there. |

Edit them in **Settings → Quick questions**: change the text, pick **Answered
by**, add or remove rows, then **Save quick questions**.

A quick question continues the current conversation, with the fresh
screenshot attached. Use **New conversation** when you switch games.

## Provider

### `provider`

`anthropic` | `claudecode` | `openai` | `llamacpp` | `local` | `ollama`. Which service questions go to.
Each provider keeps its own key, URL and models, so you can switch back and
forth without re-entering anything.

### Anthropic

| Setting | Default | Notes |
|---|---|---|
| `api_key` | *(empty)* | From <https://console.anthropic.com>. Also read from `ANTHROPIC_API_KEY` if unset. |
| `models` | Haiku 5.5 / Sonnet 5.5 / Opus 5.5 | `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5` on Fast / Balanced / Best. Use exact model IDs, no date suffix. |
| `max_tokens` | `4096` | Caps thinking **and** reply together. Claude Opus 5.5 always thinks, so leave headroom — if you see "ran out of tokens", raise this or lower `effort`. |
| `thinking` | `off` | Sends `thinking: {type: "adaptive"}` explicitly. Claude Opus 5.5 thinks either way; this only changes older models (Opus 4.8 / 4.7) that don't think unless asked. |
| `effort` | `low` | `low` · `medium` · `high` · `xhigh` · `max`. The main speed/quality dial. `low` suits mid-game questions; try `medium` for harder ones. |
| `server_side_fallbacks` | `on` | See below. Never sent for Haiku, which has no server-side fallback. |
| `base_url` | `https://api.anthropic.com` | Change only for a proxy. |

**Effort, not the thinking toggle, controls speed.** Claude Opus 5.5 rejects
`thinking: {type: "disabled"}` outright, so the plugin never sends it: with the
toggle off it simply leaves the field out. The API's own default effort on
Opus 5.5 is `medium`; the plugin always sends the configured value (`low` by
default) so answers come back quickly.

**`server_side_fallbacks`** asks the API to re-serve a request on another model
if its safety classifiers decline it, instead of handing back a refusal. This
is on by default because a false-positive refusal in the middle of a game is a
bad experience. It rides on a beta API flag; if your account does not have that
flag, the plugin notices the rejection, retries once without it, and carries on.
Turn it off if you would rather see refusals.

### Claude Code (`claudecode`)

Runs the `claude` CLI on the handheld, signed in with **your own** Claude
plan, for each question — no API key, no API credit. Install and sign in once
in Desktop Mode:

```bash
curl -fsSL https://claude.ai/install.sh | bash
claude auth login
```

| Setting | Default | Notes |
|---|---|---|
| `models` | `haiku` / `sonnet` / `opus` | Claude Code model aliases (or full model IDs) per level. |
| `max_turns` | `8` | Most steps (reads, searches) per question. |
| `timeout` | `180` | Seconds; a question with lookups takes ~20–40 s on Haiku. |
| `path` | *(empty)* | Leave empty to find `claude` on PATH or in `~/.local/bin`. |

Each question runs, in effect:

```bash
claude -p --output-format json --model haiku \
  --tools Read,WebSearch,WebFetch --allowedTools Read,WebSearch,WebFetch \
  --disallowedTools 'mcp__*' --permission-mode dontAsk --max-turns 8 \
  --append-system-prompt '<system prompt>' --add-dir <capture folder>
```

with the question (and screenshot path) on stdin. Only Read, WebSearch and
WebFetch exist for it; `mcp__*` removes claude.ai connectors such as Gmail or
Drive, which a game overlay should never reach. `ANTHROPIC_API_KEY` and
`ANTHROPIC_AUTH_TOKEN` are removed from its environment, since in this mode
either would override your subscription. Follow-ups resume the same Claude
Code session. **Check Claude Code** in Settings shows the installed version and
sign-in status (`claude auth status`); when the login lapses, run
`claude auth login` again.

The plugin never reads or stores your Claude login. Anthropic's terms allow
signing in to the unmodified Claude Code binary with your own plan; they do
not allow third-party apps to route requests through subscription
credentials on users' behalf, so this provider is meant for your own device —
see [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance).

### OpenAI

| Setting | Default | Notes |
|---|---|---|
| `api_key` | *(empty)* | Also read from `OPENAI_API_KEY` if unset. |
| `models` | `gpt-5-mini` on every level | Must accept images. Put a larger model on `balanced` / `best` if you want one — check OpenAI's models page for current names. |
| `base_url` | `https://api.openai.com` | Point at any OpenAI-compatible gateway. |
| `max_tokens` | `4096` | |

Newer OpenAI models replaced `max_tokens` with `max_completion_tokens`. The
plugin sends the old name, and if the API objects, retries with the new one —
you do not need to configure this.

**For LM Studio or `llama-server`, use the llama.cpp provider below** — it
needs no API key. (Pointing the OpenAI provider at them also works, but then
`api_key` must be non-empty, though the server ignores it.) Either way,
`base_url` must *not* end in `/v1`: the plugin appends `/v1/chat/completions`
itself. See [LOCAL_MODELS.md](LOCAL_MODELS.md).

### llama.cpp

`llama-server` speaks the OpenAI chat-completions API, so this uses the same
request format as OpenAI.

| Setting | Default | Notes |
|---|---|---|
| `base_url` | `http://localhost:8080` | Must be reachable **from the handheld**. |
| `models` | *(empty)* on every level | Leave empty: llama-server answers with the model it loaded. Set names only if it serves several (router mode). |
| `api_key` | *(empty)* | Only if llama-server was started with `--api-key`. |
| `max_tokens` | `2048` | |

Start it with a vision model **and its projector**, listening on the network:

```bash
llama-server -m model.gguf --mmproj mmproj.gguf --host 0.0.0.0 --port 8080
```

Without `--mmproj` the server accepts text but cannot see the screenshot.

### On this device (`local`)

The plugin runs llama.cpp in a rootless podman container on the handheld and
talks to it on `127.0.0.1`. One model serves all three levels.

| Setting | Default | Notes |
|---|---|---|
| `model` | `gemma-4-e4b` | One of `gemma-4-e4b`, `gemma-4-e2b`, `gemma-3-4b`, `qwen2.5-vl-3b`, `qwen2.5-vl-7b`. The Settings dropdown shows sizes and what each is good for. |
| `port` | `8181` | Loopback port the container publishes on. Change only if something else uses it. |
| `image` | `ghcr.io/ggml-org/llama.cpp:server-vulkan` | llama.cpp's Vulkan server build. |
| `context` | `8192` | Context size passed to llama-server (`--ctx-size`). Higher uses more memory. |
| `max_tokens` | `1024` | |

**Lifecycle.** **Start** in Settings (or any question) starts the container.
The first start pulls the image and downloads the model plus its vision
projector (`-hf`), which can take a while; the status line shows progress.
Asking during that first download returns a message with the progress instead
of waiting. Later starts take seconds; a question waits up to ~45 s for the
model to load. **Stop** removes the container and frees its memory; downloads
stay cached in `~/homebrew/data/decky-llm/models` until you uninstall.

**When it will not start**, the status line shows the reason and the end of
the container's log. Common causes: podman missing (SteamOS before 3.5), no
network on first start, or the GPU device not reachable from a rootless
container — `podman run --rm --device /dev/dri --group-add keep-groups
ghcr.io/ggml-org/llama.cpp:server-vulkan --list-devices` in Desktop Mode shows
whether llama.cpp can see the GPU.

### Ollama

| Setting | Default | Notes |
|---|---|---|
| `base_url` | `http://localhost:11434` | Must be reachable **from the handheld**. |
| `models` | `llama3.2-vision` on every level | Must be vision models. `qwen2.5vl` and `gemma3` also work. A small model on `fast` and a bigger one on `best` is a good split. |
| `api_key` | *(empty)* | Only if the server sits behind an authenticating proxy. |
| `max_tokens` | `2048` | Sent as `options.num_predict`. |

`localhost` means the handheld itself. If Ollama runs on another machine, use
that machine's LAN address — and start Ollama with `OLLAMA_HOST=0.0.0.0` so it
listens on more than the loopback interface. The same goes for llama.cpp's
`--host 0.0.0.0`.

**Pick from the server's models** in Settings queries `/api/tags` and turns the
three level fields into dropdowns of what the server has pulled. It doubles as
a connectivity check: nothing appearing usually means the URL is wrong or the
server is not reachable from the device.

## Capture

### `strategy`

`auto` (default) tries each method in order and uses the first that works:

| Strategy | Where it applies | Needs |
|---|---|---|
| `gamescopectl` | Game Mode | A gamescope build shipping `gamescopectl` (Bazzite and current SteamOS do). Verified on a ROG Ally X with Bazzite, gamescope 3.17 |
| `gamescope-atom` | Game Mode | `xprop` (package `xorg-xprop`) |
| `grim` | Desktop Mode, wlroots | `grim` |
| `spectacle` | Desktop Mode, KDE | `spectacle` |
| `import` | Desktop Mode, X11 | ImageMagick |

Pin a specific one once you know which works on your device — it removes the
per-capture cost of trying the ones that do not.

**When capture fails everywhere**, run **Test capture**. It reports:

- the X display and Wayland socket it found,
- whether it located a gamescope X display,
- which of the relevant binaries are installed.

Then work through:

0. **`gamescopectl` says "Failed to open GAMESCOPE_WAYLAND_DISPLAY"** — it
   could not find gamescope's socket. The plugin looks for `gamescope-N` in
   `/run/user/<uid>`; check it exists, and that `gamescopectl` works by hand
   (over SSH, with Game Mode running):
   ```bash
   export XDG_RUNTIME_DIR=/run/user/$(id -u) GAMESCOPE_WAYLAND_DISPLAY=gamescope-0
   gamescopectl screenshot /tmp/test.png && ls -la /tmp/test.png
   ```
1. **No binaries found** — install `xprop` (`xorg-xprop`) at minimum.
2. **`gamescope: not found` in Game Mode** — the plugin could not find a display
   whose root window carries a `GAMESCOPECTRL_*` property. Find the right
   display by hand and pin it in `capture.display`:
   ```bash
   for d in /tmp/.X11-unix/X*; do
     n=":${d##*/X}"
     echo "== $n"; DISPLAY=$n xprop -root 2>/dev/null | grep GAMESCOPECTRL
   done
   ```
3. **gamescope accepts the request but writes no file** — your gamescope build
   uses a different property name or output directory. Check with
   `DISPLAY=:1 xprop -root | grep -i screenshot`, and confirm what the built-in
   screenshot hotkey produces and where.
4. **Nothing works in Game Mode** — use Steam's own screenshot hotkey to confirm
   screenshotting works at all on the device, then file an issue with the
   **Test capture** output and your `gamescope --version`.

### `max_edge`

Default `1280`. The longest edge of the image after downscaling; `0` disables
downscaling. Providers price images by dimensions, so this is the main lever on
cost per question. Raise it if the model is missing small on-screen text.

Only shrinking is ever applied — a 720p capture is not upscaled to 1280.

### `format` and `jpeg_quality`

`jpeg` (default) is much smaller over the wire. Switch to `png` if you are
asking about fine detail or text that JPEG artefacts blur.

Both require an image converter (`magick`, `convert`, or `ffmpeg`). Without
one, the original PNG is sent unchanged at full resolution.

### `display`, `wayland_display`

Leave empty to auto-detect. Set them only when auto-detection picks the wrong
compositor socket — e.g. `display: ":1"`.

Decky runs plugin backends outside the graphical session, so `DISPLAY` and
`WAYLAND_DISPLAY` are usually unset; the plugin reconstructs them from
`/tmp/.X11-unix/` and `$XDG_RUNTIME_DIR`. These overrides are the escape hatch
when that guess is wrong.

## Conversation

| Setting | Default | Notes |
|---|---|---|
| `system_prompt` | *(see below)* | Steers what answers focus on, tone and length. |
| `include_context` | `on` | Send the running game, your playtime in it, and your device and OS with each question. See below. |
| `history_limit` | `12` | Turns resent with each question. |
| `resend_image_each_turn` | `off` | |
| `request_timeout` | `90` | Seconds. Raise it for a slow local Ollama model. |

**`history_limit`** trades context for cost: every resent turn is re-billed as
input. The turn carrying the screenshot is always kept, even when it falls
outside the window — losing it silently would make later answers subtly wrong.

**`resend_image_each_turn`** is off because the screenshot already sits in the
transcript being resent. Turn it on only if a provider seems to lose track of
the image across turns.

**`include_context`** fixes generic answers. With only a screenshot, a model
tends to describe the picture ("a dim, empty theater…"). With it on, every
question starts with a short block the transcript does not show:

```
[Context from the plugin, not typed by the player]
Game: Destiny 2 (Steam app 1085660)
Player's total playtime in this game: 80 h
Device: ASUS ROG Ally X RC72LA, Bazzite 43, Game Mode
```

The game and playtime come from Steam; the device from the firmware
(`/sys/devices/virtual/dmi/id`) and the OS from `/etc/os-release`. The panel
shows the detected game under **Quick questions**. Turn it off in **Settings →
Conversation** if you'd rather not send these details.

**`system_prompt`** defaults to instructions to use that context: identify the
game, read on-screen objectives and HUD text, answer what the player is trying
to do (where they are, what the objective means, what to do next) with
knowledge of that specific game, say so when unsure rather than invent, avoid
spoilers, and keep it short for a small screen. It also asks the model not to
emit internal XML tags, which keeps stray `<thinking>` markup out of replies
on older models that run without thinking; keep that line if you edit the
prompt. A settings file still holding an older built-in prompt word for word
is upgraded to the current one; an edited prompt is left alone.

## Resetting

**Reset to defaults** in Settings restores every value **and clears your stored
API keys**. There is no undo.
