# Configuration

Everything here is editable from the plugin's **Settings** panel. The same
values live in `~/homebrew/settings/decky-llm/settings.json`, which you can edit
directly if you prefer — restart the loader afterwards
(`sudo systemctl restart plugin_loader`).

> The settings file contains your API keys in plaintext. It is written with
> mode `0600` inside a `0700` directory. Do not commit it, and do not paste it
> into a bug report.

## Provider

### `provider`

`anthropic` | `openai` | `ollama`. Which service questions go to. Each provider
keeps its own key and model, so you can switch back and forth without
re-entering anything.

### Anthropic

| Setting | Default | Notes |
|---|---|---|
| `api_key` | *(empty)* | From <https://console.anthropic.com>. Also read from `ANTHROPIC_API_KEY` if unset. |
| `model` | `claude-opus-5` | Use the exact model ID. Do not append a date suffix. |
| `max_tokens` | `1024` | Caps the reply. With thinking on, this caps thinking **and** reply together — raise it if answers get cut off. |
| `thinking` | `off` | Off gives faster, cheaper answers, which is usually what you want mid-game. Turn it on for genuinely hard questions. |
| `effort` | `low` | `low` · `medium` · `high` · `xhigh` · `max`. |
| `server_side_fallbacks` | `on` | See below. |
| `base_url` | `https://api.anthropic.com` | Change only for a proxy. |

**`thinking` and `effort` interact.** Claude Opus 5 rejects `xhigh` and `max`
effort while thinking is disabled — the plugin catches that combination when you
save rather than letting you discover it as a failed question. Either turn
thinking on, or keep effort at `high` or below.

**`server_side_fallbacks`** asks the API to re-serve a request on another model
if its safety classifiers decline it, instead of handing back a refusal. This
is on by default because a false-positive refusal in the middle of a game is a
bad experience. It rides on a beta API flag; if your account does not have that
flag, the plugin notices the rejection, retries once without it, and carries on.
Turn it off if you would rather see refusals.

### OpenAI

| Setting | Default | Notes |
|---|---|---|
| `api_key` | *(empty)* | Also read from `OPENAI_API_KEY` if unset. |
| `model` | `gpt-4o` | Must be a vision-capable model. |
| `base_url` | `https://api.openai.com` | Point at any OpenAI-compatible gateway. |
| `max_tokens` | `1024` | |

Newer OpenAI models replaced `max_tokens` with `max_completion_tokens`. The
plugin sends the old name, and if the API objects, retries with the new one —
you do not need to configure this.

**This is also the provider to use for LM Studio and `llama-server`.** Two
things catch people out: `base_url` must *not* end in `/v1` (the plugin appends
`/v1/chat/completions` itself), and `api_key` must be non-empty even though a
local server ignores it. See [LOCAL_MODELS.md](LOCAL_MODELS.md).

### Ollama

| Setting | Default | Notes |
|---|---|---|
| `base_url` | `http://localhost:11434` | Must be reachable **from the handheld**. |
| `model` | `llama3.2-vision` | Must be a vision model. `llava` and `qwen2.5vl` also work. |
| `api_key` | *(empty)* | Only if the server sits behind an authenticating proxy. |
| `max_tokens` | `1024` | Sent as `options.num_predict`. |

`localhost` means the handheld itself. If Ollama runs on your desktop, use that
machine's LAN address — and start Ollama with `OLLAMA_HOST=0.0.0.0` so it
listens on more than the loopback interface.

**List models on the server** in Settings queries `/api/tags`, which doubles as
a connectivity check: an empty list usually means the URL is wrong or the server
is not reachable from the device.

## Capture

### `strategy`

`auto` (default) tries each method in order and uses the first that works:

| Strategy | Where it applies | Needs |
|---|---|---|
| `gamescopectl` | Game Mode | A gamescope build shipping `gamescopectl` |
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
| `system_prompt` | *(see below)* | Steers tone and length. |
| `history_limit` | `12` | Turns resent with each question. |
| `resend_image_each_turn` | `off` | |
| `request_timeout` | `90` | Seconds. Raise it for a slow local Ollama model. |

**`history_limit`** trades context for cost: every resent turn is re-billed as
input. The turn carrying the screenshot is always kept, even when it falls
outside the window — losing it silently would make later answers subtly wrong.

**`resend_image_each_turn`** is off because the screenshot already sits in the
transcript being resent. Turn it on only if a provider seems to lose track of
the image across turns.

**`system_prompt`** defaults to a short instruction that tells the model it is
talking to someone mid-game on a small screen, to answer briefly, and not to
emit internal XML tags. That last clause matters when Anthropic thinking is
disabled — it keeps stray `<thinking>` markup out of the reply. Keep it if you
edit the prompt.

## Resetting

**Reset to defaults** in Settings restores every value **and clears your stored
API keys**. There is no undo.
