# Testing

## Running the tests

```bash
make test          # both suites
make test-py       # Python backend  (pytest)
make test-js       # frontend logic  (vitest)
```

Directly:

```bash
python3 -m pip install pytest pytest-cov
python3 -m pytest -v
python3 -m pytest --cov --cov-report=term-missing

pnpm run test
pnpm run test:watch
```

No Steam Deck, no Decky Loader, and no network access are needed. Nothing under
`py_modules/` imports `decky`, and every test that would otherwise make an HTTP
request monkeypatches the transport.

## What is covered

### Python — `tests/`

| File | Covers |
|---|---|
| `test_settings.py` | Default merging across upgrades, corrupt-file recovery, file permissions, secret masking and the masked round-trip, validation rules |
| `test_providers.py` | Request shape per provider, response parsing, refusal handling, HTTP status → message mapping, the two retry quirks |
| `test_capture.py` | Strategy ordering and fallback, pinned-strategy behaviour, session-environment discovery, graceful degradation with no converter |
| `test_chat.py` | Turn bookkeeping, image attachment rules (including recaptures mid-conversation), history windowing, model levels, one question at a time, and that base64 never reaches the frontend view |
| `test_local_llm.py` | The on-device model manager with podman faked: the exact `podman run` command (loopback-only port, GPU, cache), every status phase, telling a first download from a quick start, start/stop, `ensure_ready` waiting vs explaining, and the provider end to end |
| `test_install.py` | Runs `install.sh` for real against a fake Decky home: download and pinned versions, local ZIPs, refusing a ZIP that is not the plugin, provider setup (file mode `0600`, existing settings kept, the key never on a command line), uninstall and `--purge` |

Some of these are guarding specific, non-obvious decisions rather than
mechanics:

- `test_never_sends_sampling_parameters` — the Claude 4.7+ family answers
  `temperature` with a 400. Easy to reintroduce by copying an older example.
- `test_never_sends_disabled_thinking_at_any_effort` — Claude Opus 5.5 answers
  `thinking: {type: "disabled"}` with a 400, at every effort level.
- `test_sending_the_mask_back_does_not_wipe_the_key` — the UI hands back the
  masked value whenever any unrelated field is edited.
- `test_a_failed_request_does_not_leave_a_dangling_user_turn` — otherwise
  retrying after a rate limit duplicates your question in the transcript.
- `test_the_screenshot_turn_survives_falling_out_of_the_window` — a silently
  dropped image produces confidently wrong answers.
- `test_refusal_raises_before_content_is_read` — on an Anthropic refusal
  `content` is empty, so anything indexing it would raise `IndexError` instead
  of showing a useful message.

### Frontend — `src/lib/format.test.ts`

Covers the pure presentation helpers: byte and token formatting, error
flattening, truncation, mask detection, integer parsing.

**The React components are not unit-tested.** They import `@decky/ui`, which
expects Steam's client globals to exist in the CEF context; standing up a mock
of that surface would test the mock, not the plugin. The logic worth testing was
deliberately pulled out into `src/lib/` where it can be tested honestly, and the
components are covered by the on-device smoke test below.

Type-checking catches the rest:

```bash
pnpm run typecheck
```

## What is not covered, and why

**Real screenshot capture.** It needs a live compositor. The strategy-selection
logic around it is tested with fakes; whether `gamescopectl` actually exists on
your device is what **Test capture** is for.

**Real provider calls.** They need keys and cost money. Request construction and
response parsing are tested against recorded shapes; **Test provider** in
Settings is the live check.

For a live check that costs nothing, point `local-test/` at a model running on
your own machine — it drives the real `ChatSession` and provider adapters
against a screenshot on disk, so everything except capture is exercised
end-to-end. See [local-test/README.md](../local-test/README.md).

**The Decky RPC bridge.** Owned by Decky Loader.

## On-device smoke test

Run this after any change that touches capture, the RPC surface, or the panel
layout — it is the part CI cannot reach.

1. Install the build (see [INSTALL.md](INSTALL.md)).
2. Start a game and let it reach a recognisable frame.
3. `···` → plug icon → **Decky LLM**.
4. **Settings** → **Test capture**. Expect a strategy name and no error.
5. **Settings** → **Test provider**. Expect the model to reply.
6. **Back to chat** → **Capture current frame**. Expect a preview thumbnail of
   the *game*, not the Steam overlay.
7. Ask "What game is this?". Expect a correct answer.
8. Ask a follow-up. Expect it to still know what the screenshot showed.
9. **Open full chat**, confirm the transcript renders, send one more question.
10. Close the menu. Confirm the game is responsive and never lost focus.
11. Reopen the panel. Confirm the conversation is still there — state lives in
    the backend, so this must survive the panel unmounting.
12. Tap a **quick question**. Expect the menu to close, then a notification
    with the start of the answer within a few seconds. Tap the notification:
    the full chat opens with the whole answer.
13. Reopen the panel and check the thumbnail from step 12 shows the game with
    **no menu over it**. If the menu still appears, raise
    `MENU_CLOSE_DELAY_MS` in `src/quick.ts`.
14. Tap a quick question and immediately reopen the menu. Expect an
    **Answering** row with a spinner, replaced by the answer when it lands.
15. In the same conversation, **Capture again** on a different frame and ask a
    follow-up. Expect the answer to be about the *new* frame.
16. **On this device**: Settings → Provider → On this device → **Start**.
    Expect the status to go through downloading (with GB counting up), loading,
    then **Ready**. Ask a quick question; note the answer time and the FPS dip.
    **Stop** and confirm memory is freed.

Also worth checking once per release:

- **New conversation** clears the transcript.
- An invalid API key produces a readable error, not a silent failure.
- With Ollama's server switched off, the error names the unreachable host.

## Debugging on the device

**Backend logs**

```bash
tail -f ~/homebrew/logs/decky-llm/*.log
journalctl -u plugin_loader -f
```

**Frontend console** — Steam's CEF debugger listens on port 8081. From a
machine on the same network:

```
http://<device-ip>:8081
```

Pick the Steam UI target and open the console. `console.log` from the plugin
lands here, as do React errors.

**Enable verbose plugin logging** by adding `"debug"` to `flags` in
`plugin.json` and reinstalling.

## Adding tests

Backend tests go in `tests/`; `conftest.py` already puts `py_modules/` on the
path and provides `settings_dir` and `settings` fixtures. Keep them offline —
monkeypatch `providers.post_json` or `capture.STRATEGIES` rather than reaching
out.

Frontend tests go next to the module as `*.test.ts` under `src/lib/`. If you
find yourself wanting to test a component, that is usually a sign the logic
inside it should move to `src/lib/` first.
