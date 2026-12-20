# Architecture

## The shape of a Decky plugin

Decky Loader runs two halves that talk over an RPC bridge:

- **Frontend** — TypeScript/React injected into Steam's own CEF UI. It renders
  into the Quick Access Menu and, optionally, its own router page.
- **Backend** — a Python class in `main.py`, instantiated by the loader. Its
  `async` methods are callable from the frontend by name.

Decky adds `<plugin>/py_modules` to `sys.path`, so backend code can be split
into a real package instead of living in one file.

```
Quick Access Menu (CEF)                     Decky Loader (Python)
┌───────────────────────────┐               ┌──────────────────────────────┐
│ index.tsx                 │               │ main.py                      │
│  ├── ChatPanel            │  callable()   │  (only file importing decky) │
│  ├── SettingsPanel        │ ────────────▶ │   ├── Settings               │
│  └── ChatPage (route)     │ ◀──────────── │   ├── ChatSession            │
│        │                  │   envelope    │   │     ├── capture          │
│        └── api.ts         │               │   │     └── providers        │
└───────────────────────────┘               │   └── errors / log / http    │
                                            └──────────────────────────────┘
                                                          │
                                     ┌────────────────────┼────────────────────┐
                                     ▼                    ▼                    ▼
                              gamescope / X11        api.anthropic.com    your Ollama
                              screenshot tools       api.openai.com          server
```

## Layout

```
main.py                       Decky adapter. The only decky import.
py_modules/decky_llm/
  ├── settings.py             Load/save/mask settings. Owns validation.
  ├── capture.py              Screenshot strategies + post-processing.
  ├── providers.py            Anthropic / OpenAI / Ollama adapters.
  ├── chat.py                 Conversation state and turn windowing.
  ├── http.py                 stdlib JSON-over-HTTPS transport.
  ├── errors.py               Typed errors with user-facing messages.
  └── log.py                  Decky logger with a stdlib fallback.
src/
  ├── index.tsx               definePlugin, tab switch, route registration.
  ├── api.ts                  Typed callables; unwraps the result envelope.
  ├── types.ts                Shapes mirrored from the backend.
  ├── routes.ts               Router paths.
  ├── lib/format.ts           Pure presentation helpers (unit-tested).
  └── components/             ChatPanel, ChatPage, SettingsPanel, Transcript.
tests/                        pytest suite for the backend.
```

## Design decisions

### Nothing under `py_modules/` imports `decky`

`decky` only exists inside the loader. Confining it to `main.py` means the whole
backend imports on a plain desktop, which is what makes `tests/` a normal pytest
suite rather than something that needs a Steam Deck. `log.py` is the one place
that reaches for `decky`, and it falls back to stdlib logging when the import
fails.

### The backend never raises across the RPC boundary

Decky turns a raised exception into a generic failure with no message, which is
useless in a UI. Every callable is wrapped by the `@result` decorator in
`main.py` and resolves to:

```python
{"ok": True,  "data": ...}
{"ok": False, "error": {"code", "message", "detail", "status", "retryable"}}
```

`message` is written for a person to read; `detail` carries the upstream text.
`api.ts` unwraps this and throws a typed `ApiError`, so component code uses
ordinary try/catch.

### API keys never reach the frontend

`Settings.public()` masks every secret before it crosses the bridge. The
frontend renders masks, and `update()` on the way back drops any secret that is
empty or still masked — so the UI can round-trip the value it was given without
wiping the real key. Clearing a key is an explicit `null`.

This matters more than it might seem: the frontend runs inside Steam's CEF
context, shared with everything else Steam renders.

### The standard library instead of the provider SDKs

Decky plugins run on the loader's own Python interpreter. There is no
virtualenv and no install step, so `anthropic` and `openai` are only available
if vendored into the plugin ZIP — which drags in httpx and pydantic for what is,
here, a single POST per question. The plugin also has to speak to Ollama, which
has no SDK worth the dependency. One ~100-line `http.py` covers all three.

The cost is real and worth stating: no automatic retries with backoff, no
streaming helpers, and provider API changes have to be tracked by hand. If this
grows into something that needs tool use or streaming, vendoring the SDK is the
right next move.

### Blocking work runs off the event loop

`urllib` and `subprocess` are blocking, and Decky runs every installed plugin on
one shared asyncio loop. Calling them straight from an `async def` would stall
the loader — and every other plugin — for the length of the request, which for a
question can be tens of seconds.

So each blocking callable goes through `off_thread()` in `main.py`, which is
`asyncio.to_thread`. If you add a method that talks to the network, runs a
subprocess, or does anything else slow, wrap it the same way. This is easy to
forget and produces a bug that only shows up as "the whole Quick Access Menu
freezes".

### Capture is a fallback chain, not a mechanism

Discussed in [CONFIGURATION.md § Capture](CONFIGURATION.md#capture). The short
version: gamescope's screenshot interface has changed between releases, and this
plugin targets two different distributions in two different session types. A
chain of five strategies plus a diagnostic button is more honest than picking
one and hoping.

`capture.py` keeps each strategy as a small function in a dict, so the ordering
logic is testable without any of them actually running — see
`tests/test_capture.py::TestStrategySelection`.

### Model levels

Providers never read a model name from settings themselves.
`Settings.provider_config(tier=...)` picks the active provider's section and
resolves `models[tier]` into a single `model` key, defaulting the tier to
`chat_tier`. `ChatSession.ask(question, tier)` passes the level through; quick
questions carry their own, typed questions pass none. Adapters then only ever
see `config["model"]` — `Provider.model()` turns an empty one into a readable
"no model set for the Fast level" error, except for llama.cpp, where an empty
model is valid and simply omitted.

The transcript records which model wrote each answer (`Turn.model`), and only
answer *text* is resent, so one conversation can move between levels — or
providers — freely.

### The on-device model

`local_llm.py` owns one rootless podman container running llama.cpp's Vulkan
server, published on `127.0.0.1` only. `LocalProvider` is the llama.cpp
adapter pointed at that port, plus one step before each request:
`ensure_ready()`, which starts the container if needed and waits through a
short load, but answers a first-time download with its progress instead of
blocking a question for minutes. Long work (image pull, `podman run`) happens
on a background thread; the Settings panel polls `local_status` while the
phase is moving. Download progress comes from the size of this model's files
in the cache folder, which is also how a cached model's quick start is told
apart from a real download. Every podman call and the health probe are
injected, so `tests/test_local_llm.py` covers all of it without a container.

### Anthropic request specifics

Two details in `providers.py` are not obvious and will bite anyone editing it:

- **No `temperature`, `top_p`, or `top_k`.** The Claude 4.7+ family rejects
  sampling parameters with a 400. There is a test asserting they stay absent.
- **Never `thinking: {type: "disabled"}`.** Claude Opus 5.5 (the default
  model) always thinks and answers `disabled` with a 400 at every effort level.
  With the thinking toggle off the plugin omits the field; with it on it sends
  `adaptive`. **Effort is the latency dial** — it is always sent explicitly
  (default `low`), because Opus 5.5's API default is `medium`. Thinking counts
  toward `max_tokens`, so the default is 4096, and a reply that spent the whole
  budget thinking surfaces as a readable "ran out of tokens" error rather than
  a blank answer.
- **Thinking blocks are not replayed.** The transcript stores only the text of
  each assistant turn, so follow-ups never resend thinking blocks and Opus
  5.5's preserved-thinking prefix check has nothing to bind to.

### The image is pinned to its turn

`ChatSession._wire_messages` resends a trailing window of turns, but always
keeps the turn that carries the screenshot even when it has scrolled out of the
window. Silently dropping the image would make later answers confidently wrong,
which is worse than one extra message of input tokens.

### Preview thumbnails are generated, not inlined

The panel shows a ~320px JPEG as a `data:` URL. The full capture is *not* used
as a fallback: pushing a megabyte of base64 across the plugin websocket to draw
a thumbnail is not a good trade. With no converter installed, the panel says so
instead.

## Why not stream

Streaming would be a real improvement — a handheld user staring at a spinner for
eight seconds feels every one of them. It is not here because Decky's RPC is
request/response. Doing it properly means:

1. Backend switches to SSE (`"stream": true`) and parses the event stream.
2. Each delta is pushed to the frontend via `decky.emit()`.
3. The frontend subscribes with `addEventListener` from `@decky/api` and
   accumulates.
4. Cancellation, partial-response handling, and per-provider event shapes
   (Anthropic SSE vs OpenAI chunks vs Ollama NDJSON) all need handling.

That is a meaningful chunk of work with three provider-specific paths, none of
which can be verified without a device. It is the most valuable next feature.

## Adding a provider

1. Subclass `Provider` in `providers.py`; implement `build()` and `parse()`.
   Override `complete()` only for quirks like a retry.
2. Register it in the `PROVIDERS` dict.
3. Add defaults under a new key in `settings.DEFAULTS` and to `PROVIDERS` in
   `settings.py`.
4. Mirror the settings shape in `src/types.ts` and add a block to
   `SettingsPanel.tsx`.
5. Add a test class to `tests/test_providers.py` asserting the request shape.
   No network required — `build()` is pure.
