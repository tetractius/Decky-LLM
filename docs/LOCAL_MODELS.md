# Running against a local model

Point the plugin at a vision model running on your own machine instead of a
hosted API. Nothing leaves your network, there is no per-question cost, and you
can iterate on prompts without watching a bill.

The trade is that the handheld now depends on a second machine being awake and
reachable, and that local vision models are noticeably weaker at *knowing
things about games* than the hosted frontier models. See
[Choosing a model](#choosing-a-model) for what that means in practice.

Two servers are covered here:

| | Good for | Plugin provider |
|---|---|---|
| [**LM Studio**](#lm-studio) | Getting running in ten minutes, trying models | **llama.cpp** |
| [**llama.cpp**](#llamacpp) | Headless boxes, scripting, pinning exact versions | **llama.cpp** |

Both speak the OpenAI chat-completions API without needing a key, which is
what the plugin's **llama.cpp** provider is for. Ollama also works and has its
own provider — see [CONFIGURATION.md](CONFIGURATION.md#ollama).

No second machine? The **On this device** provider runs a small vision model
on the handheld itself — see the
[README](../README.md#4-run-a-model-on-the-handheld-itself). This page is for
when you want a bigger model than a handheld can hold.

---

## The thing that will bite you first

Worth reading before you start, because it fails in a way that does not
obviously point at the cause.

**Do not put `/v1` in the Server URL.**

The plugin appends `/v1/chat/completions` itself. LM Studio's server panel
displays its endpoint as `http://localhost:1234/v1`, and pasting that verbatim
produces a request to `/v1/v1/chat/completions`, which comes back as a 404 that
reads like the model does not exist.

```
correct    http://192.168.1.50:1234
wrong      http://192.168.1.50:1234/v1
```

**If you use the OpenAI provider instead**, it needs a non-empty API key even
though your server ignores it — put any placeholder, e.g. `local`. The
llama.cpp provider needs no key, which is why it is the one to use.

---

## Networking

The handheld and the machine running the model have to be on the same network,
and the server has to listen on more than loopback.

Find your Mac's LAN address:

```bash
ipconfig getifaddr en0        # Wi-Fi
ipconfig getifaddr en1        # Ethernet / dongle
```

On the Ubuntu box:

```bash
hostname -I | awk '{print $1}'
```

Use that address in the plugin's Base URL — `localhost` in the plugin's
settings means *the handheld itself*, which is not where your model is.

Then confirm the handheld can actually reach it. From an SSH session on the
Deck, or Konsole in Desktop Mode:

```bash
curl -s http://192.168.1.50:1234/v1/models | head -c 400
```

If that hangs or refuses, it is one of: the server bound to `127.0.0.1`, the
host firewall, or Wi-Fi client isolation on the router. macOS may also pop a
firewall prompt the first time the server binds — accept it.

> A sleeping Mac serves nothing. `System Settings → Lock Screen → Turn display
> off on power adapter when inactive → Never`, or `caffeinate -s` in a terminal
> while you are testing.

---

## LM Studio

### Install and load a model

1. Install from <https://lmstudio.ai> and open it.
2. **Discover** tab (magnifier). Search for a model from the
   [table below](#choosing-a-model) — start with `Qwen2.5-VL-7B-Instruct`.
   Look for the yellow eye badge; it marks vision-capable models. Without it
   the model will silently ignore your screenshot or error on it.
3. Pick a quant. `Q4_K_M` is the default worth starting from.
4. **Chat** tab → load the model → drag any image into the chat box to confirm
   vision works locally before involving the handheld at all.

On Apple Silicon LM Studio offers both GGUF (llama.cpp) and MLX builds of many
models. MLX is typically faster on an M4 Max, but vision support lands later
for MLX than for GGUF — if an MLX build ignores images, fall back to the GGUF.

### Start the server

**GUI:** **Developer** tab → toggle **Status: Running**. Then enable **Serve on
Local Network** — this is the setting that makes it reachable from the
handheld, and it is off by default.

**CLI:**

```bash
lms server start --port 1234
lms load qwen2.5-vl-7b-instruct
lms ps                                   # what is loaded
```

Verify from the Mac itself:

```bash
curl -s http://localhost:1234/v1/models | python3 -m json.tool
```

The `id` field of the model you loaded is what goes in the plugin's Model
field.

### Plugin settings

**Settings → Provider → llama.cpp (self-hosted)**

| Field | Value |
|---|---|
| Server URL | `http://192.168.1.50:1234` — your Mac's LAN IP, **no `/v1`** |
| API key | leave empty |
| Fast / Balanced / Best model | the `id` from `/v1/models`, e.g. `qwen2.5-vl-7b-instruct`. LM Studio serves whichever model is named, so you can put a small model on Fast and a bigger one on Best |
| Max tokens | `1024` |

And under **Conversation**, raise `request_timeout` from `90` to `180`. The
first question after a model loads pays for the weights being paged in, and a
32B answering a 1280px screenshot can genuinely take over a minute.

---

## llama.cpp

### Install

```bash
brew install llama.cpp
```

Or build with Metal enabled:

```bash
git clone https://github.com/ggml-org/llama.cpp
cd llama.cpp
cmake -B build -DGGML_METAL=ON
cmake --build build --config Release -j
```

On the Ubuntu/ROCm box, swap `-DGGML_METAL=ON` for `-DGGML_HIPBLAS=ON` and see
llama.cpp's own build docs — ROCm support moves faster than any snapshot of it
here would stay true.

### Run the server

Vision models need **two** files: the language model GGUF and a `mmproj`
projector GGUF that encodes images. `-hf` fetches both when the repo ships
them:

```bash
llama-server \
  -hf ggml-org/Qwen2.5-VL-7B-Instruct-GGUF \
  --host 0.0.0.0 \
  --port 8080 \
  -ngl 99 \
  -c 8192
```

With files you already have on disk:

```bash
llama-server \
  -m ~/models/Qwen2.5-VL-32B-Instruct-Q4_K_M.gguf \
  --mmproj ~/models/mmproj-Qwen2.5-VL-32B-f16.gguf \
  --host 0.0.0.0 --port 8080 -ngl 99 -c 8192
```

What the flags are doing:

- `--host 0.0.0.0` — listen on every interface. Without this the handheld
  cannot connect, no matter what Base URL you set.
- `-ngl 99` — put every layer on the GPU. On unified memory this is what you
  want; anything left on CPU is dramatically slower.
- `-c 8192` — context. Images are expensive in tokens; a 1280px screenshot plus
  a few turns of conversation will use more than you expect. Raise it if you
  see context-overflow errors, lower it to save memory.
- `--mmproj` — the vision projector. **Omit it and the server starts fine, then
  ignores every image you send.** If the model answers your questions but never
  seems to have looked at the screenshot, this is the first thing to check.

Confirm it is up:

```bash
curl -s http://localhost:8080/v1/models | python3 -m json.tool
```

### Plugin settings

Identical to LM Studio, with port `8080` — and leave the three model fields
empty: `llama-server` serves the one model it loaded regardless of what you ask
for.

### Raising the Metal memory ceiling

macOS caps how much unified memory the GPU may wire down at roughly 75% of
physical RAM — about 48 GB of your 64 GB. That is the limit you hit when a
model that "should fit" fails to load or falls back to CPU. To raise it for the
current boot:

```bash
sudo sysctl iogpu.wired_limit_mb=57344     # 56 GB
```

Leave at least 8 GB for the rest of the system. This resets on reboot, which is
a feature — if you overshoot and the machine misbehaves, restart it.

---

## Choosing a model

Your question — *given a game screenshot and knowledge of which game it is,
answer questions about it* — is really three capabilities, and they do not come
bundled:

1. **Reading the screen.** HUD numbers, item names, quest text, subtitles. This
   is OCR on small, stylised, low-contrast text over a busy background, and it
   is the single biggest differentiator between models here.
2. **Understanding the scene.** What is happening, where the player is, what
   the UI state means.
3. **Knowing the game.** Where that boss's weakness is, what that item does.

Local models are competitive at (1) and (2). They are **substantially weaker at
(3)** than Claude or GPT — a 32B model has read far less about *Elden Ring*
than a frontier model has, and for anything indie or released recently it will
confabulate confidently. Plan around that; see
[Getting the most out of a local model](#getting-the-most-out-of-a-local-model).

### On the M4 Max, 64 GB

Sizes are the model file at `Q4_K_M`; add roughly 1–2 GB for the vision
projector and a few more for context.

| Model | Size | Why |
|---|---|---|
| **Qwen2.5-VL 7B** | ~5 GB | **Start here.** Not because it is the best, but because it loads in seconds and proves your whole chain works. Surprisingly decent OCR for the size. |
| **Qwen2.5-VL 32B** | ~20 GB | **The recommendation.** Best OCR-on-game-UI per gigabyte in this class, and the Qwen-VL line is explicitly trained on screenshots and UI grounding, which is exactly your input. Comfortable speed on an M4 Max. |
| **Gemma 3 27B** | ~17 GB | The alternative if your questions lean toward *knowing about the game* rather than *reading the screen*. Broader world knowledge than Qwen at a similar size; weaker at small text. |
| **Mistral Small 3.2 24B** | ~14 GB | Fast, solid all-rounder, good instruction-following. A reasonable middle if 32B feels sluggish. |
| **Qwen2.5-VL 72B** | ~41 GB | The quality ceiling that still fits. Needs the `sysctl` above. Expect single-digit tokens/sec on your 14-core M4 Max — fine for one careful question, tedious for a conversation. |

If Qwen3-VL builds are available by the time you read this, they supersede the
Qwen2.5-VL entries at the same sizes — the 30B-A3B mixture-of-experts variant
is the interesting one, since only ~3B parameters are active per token, making
it far faster than its footprint suggests. Check for a GGUF with a matching
`mmproj` before committing to it; vision support in the tooling usually trails
the model release by a few weeks.

**A note on your specific machine.** The 14-core M4 Max is the 410 GB/s memory
bandwidth variant (the 16-core is 546 GB/s). Generation speed on a dense model
is bandwidth-bound, so expect roughly 25% slower token generation than
benchmarks quoted for a maxed M4 Max. It does not change which model you should
pick — it does mean the 72B will feel worse than the numbers you read online.

### Is the 128 GB Ryzen AI Max worth it here?

Probably not for this, and it is worth being specific about why.

The Ryzen AI Max+ 395 pairs 128 GB of unified LPDDR5X with roughly **256 GB/s**
of memory bandwidth — more capacity than your Mac, but noticeably *less*
bandwidth. Since dense-model generation is bandwidth-bound, a 32B model will
generate tokens **slower** there than on the M4 Max, despite the larger memory.

It wins in two situations:

- **Large mixture-of-experts models.** A model with 100B+ total parameters but
  only a few billion active per token needs the capacity but not the bandwidth
  — precisely the shape Strix Halo suits. If a large MoE vision model is
  available, that box runs it and the Mac cannot.
- **You want an always-on headless server.** A Linux box you never close the
  lid on is a materially better host for something a handheld depends on than a
  laptop that sleeps.

Against it: ROCm multimodal support in llama.cpp is fussier than Metal, and
you will spend time on it that you would not spend on the Mac.

**Verdict:** develop and evaluate on the M4 Max. Only add the AMD box if you
decide you want this running unattended, or if a large MoE VLM turns out to
answer your game questions materially better than a 32B dense one — test that
on rented hardware before buying anything.

---

## Getting the most out of a local model

**Tell it the game.** This is the highest-leverage change available to you, and
it directly addresses where local models are weak. Editing the system prompt in
Settings to name the game moves the model from *recall* (bad) to *reasoning
about text you gave it* (good):

```
You are a concise in-game assistant. The user is playing Elden Ring.
Answer from what is visible in the screenshot. If the answer depends on
game knowledge you are not certain of, say so in one sentence rather
than guessing.
```

That last clause matters more locally than it does with a hosted model.

**Prefer PNG over JPEG for text.** `capture.format: png` in Settings. JPEG
artefacts around small stylised HUD glyphs are exactly what breaks local OCR,
and the bandwidth saving is irrelevant on your LAN.

**Do not lower `max_edge` to make it faster.** It is tempting, and it is the
wrong lever — 1280 is already near the floor for reading a health bar or an
item tooltip. If it is too slow, use a smaller *model*, not a smaller image.
Use the [test harness](../local-test/README.md)'s `--max-edge` sweep to find
where your chosen model stops being able to read the HUD.

**Raise `request_timeout` to 180.** Covers the first-question model load.

**Turn off `resend_image_each_turn`.** It is off by default. Leave it there —
re-encoding the image every turn is far more expensive locally than the
equivalent API cost.

---

## Trying it without a handheld

`local-test/` in this repo runs the plugin's real provider and conversation
code against a screenshot on disk, so you can iterate on models and prompts
entirely on your Mac before installing anything on the Deck.

```bash
python3 local-test/probe_server.py --base-url http://localhost:1234
python3 local-test/sim_chat.py --image shot.png --base-url http://localhost:1234
```

See [local-test/README.md](../local-test/README.md).
