# Local test harness

Ask a model about a game screenshot from your desktop, without a Steam Deck,
without Decky Loader, and without installing anything.

These scripts drive the **real** plugin modules — the same `Settings`,
`ChatSession` and provider adapters the backend uses on the handheld. The only
thing replaced is capture: instead of asking gamescope for the current frame,
an image is read off disk and put through the same downscale-and-re-encode step
the real capture path applies. So the bytes and the JSON that reach your model
here are the bytes and JSON the handheld would have sent.

That makes this the right place to answer questions like *is this model good
enough?*, *does it read the HUD at 720px?*, and *does my system prompt help?* —
none of which you want to be iterating on while holding a Deck.

> Nothing here is part of the packaged plugin. `make package` does not include
> it, and none of it is imported by `main.py`.

## Requirements

Python 3.8+. No pip install, no dependencies.

ImageMagick or ffmpeg is optional but recommended — without one, `max_edge` and
the PNG/JPEG choice cannot be applied, and the harness sends your original file
at full size instead. It warns when this happens.

```bash
brew install imagemagick
```

## Setup

Start a model server first — see [../docs/LOCAL_MODELS.md](../docs/LOCAL_MODELS.md)
for LM Studio and llama.cpp instructions, including which model to pick.

Then drop a game screenshot into `frames/`. Anything PNG or JPEG works; the
scripts default to the newest file there. If the folder is empty a synthetic
frame is generated so the tools still run.

## 1. Check the server

```bash
python3 probe_server.py --base-url http://localhost:1234
```

Four checks, in order: is the URL reachable, what models are loaded, does a text
request work, and — the one worth having — **does an image request actually
work**.

That last check exists because a vision model served without its `mmproj`
projector starts up fine, accepts images, and silently ignores them. The only
symptom is answers that are vaguely wrong in a way you might blame on the model
being small. The probe sends an image containing one known word and checks
whether the reply contains it, so the failure is unambiguous.

```bash
python3 probe_server.py --provider ollama --base-url http://localhost:11434
python3 probe_server.py --skip-vision          # text-only model
```

## 2. Have a conversation

```bash
python3 sim_chat.py --image frames/elden-ring.png
```

Drops you in a REPL:

```
you > what am I looking at?
you > how much health do I have left?
you > /wire
```

| Command | |
|---|---|
| `/help` | the list |
| `/new` | fresh conversation, same screenshot |
| `/image <path>` | attach a different screenshot |
| `/history` | the transcript as the frontend would see it |
| `/wire` | **the exact JSON that would be POSTed**, base64 elided |
| `/settings` | resolved settings for this run |
| `/system <text>` | replace the system prompt mid-session |
| `/quit` | leave |

`/wire` is the one to reach for when something is wrong. It shows the URL, the
model name, the message list after history windowing, and how the image was
encoded — which is usually enough to see immediately whether the problem is
yours or the server's.

One-shot, for scripting:

```bash
python3 sim_chat.py --image shot.png --ask "What game is this?"
```

### Naming the game

```bash
python3 sim_chat.py --image shot.png --game "Elden Ring"
```

This rewrites the system prompt to name the game and to tell the model to admit
uncertainty rather than guess. With local models it is the single biggest
quality improvement available — they are far better at reasoning about a game
they have been *told* the name of than at recognising it. Compare a few answers
with and without it before settling on a system prompt for the plugin.

## 3. Calibrate the image size

```bash
python3 sim_chat.py --sweep --ask "What is my health?"
```

Asks the same question at 1600, 1280, 960, 720 and 512 px and prints each
answer with its timing. Find the smallest size that still answers correctly and
put that in the plugin's `capture.max_edge`.

Worth doing once per model. `max_edge` is the main lever on both latency and
whether small HUD text survives, and the right value is model-specific — a
model with strong OCR may be fine at 720 where another needs 1280.

Use a real screenshot for this. On the synthetic frame the file *size* does not
fall monotonically as you shrink it — flat blocks of colour compress better than
the resampled edges you get after downscaling — which is an artefact of the
generated image, not of the pipeline.

## Files

| | |
|---|---|
| `harness.py` | Shared setup: puts `py_modules/` on the path, builds `Settings` in a temp dir, attaches an image the way capture would |
| `probe_server.py` | Connectivity, model list, text check, vision check |
| `sim_chat.py` | The REPL, one-shot mode, and the `max_edge` sweep |
| `make_frame.py` | Generates a synthetic HUD frame with known values, plus the vision canary. Pure stdlib PNG writer |
| `frames/` | Put your screenshots here. Git-ignored |

## Common flags

| Flag | Default | |
|---|---|---|
| `--base-url` | `http://localhost:1234` | **No `/v1`** — the adapter appends it. The scripts warn if you include it |
| `--provider` | `llamacpp` | `llamacpp` for LM Studio and llama-server, `ollama` for Ollama, `openai` for any other OpenAI-compatible server |
| `--model` | first one the server lists | |
| `--api-key` | *(none)* | Only if the server checks one. With `--provider openai` a placeholder (`local`) is filled in, since that adapter refuses to build a request without a key |
| `--timeout` | `180` | Higher than the plugin's 90s default, because the first request pays for the model load |
| `--format` | `png` | The plugin defaults to `jpeg` for bandwidth; `png` keeps small text crisp, which matters more here |
| `--verbose` | off | Show the backend's own INFO logging |

## Settings are never touched

`build_settings()` writes into a fresh temp directory each run, so nothing here
can modify a real plugin installation's `settings.json` or read your stored API
keys. Configure everything through flags.
