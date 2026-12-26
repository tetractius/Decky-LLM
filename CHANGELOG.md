# Changelog

## 0.1.4

- **Answers are formatted.** Bold, italic, code, headings and bullets show as
  formatting instead of raw `**` and backticks, and links show only their text
  — tap one to open it in Steam's browser. Notifications get plain text with
  no link addresses.
- **Quick question editor fits the side menu**: "Answered by" and "Look things
  up" each get their own line, instead of wrapping into "Answere / d by" and
  "Lo / ok / up".

## 0.1.3

- **Fix: Claude Code (your subscription) and On this device could not be
  selected** — the Settings provider dropdown had its own list that missed
  them. It now comes from one shared list, with a test that it covers every
  provider.

## 0.1.2

- **Answers from game guides (Claude).** Claude can search and read
  walkthroughs and wikis (IGN, Fandom, Fextralife, GameFAQs, Game8, PowerPyx
  by default) with Anthropic's server-side web search and web fetch, limited
  to those sites and capped at 3 searches and 3 page reads per question. Give
  a game its own guide link in **Settings → Game guide** and Claude starts
  there. Answers list the sites they used. On by default; each search costs
  about a cent.
- Turns that the API pauses mid-lookup (`pause_turn`) are resumed.
- **Claude Code (your subscription).** A new provider runs Claude Code on the
  handheld with your own Claude plan instead of an API key: the screenshot is
  read from disk, only Read / WebSearch / WebFetch are available (connectors
  such as Gmail are removed), follow-ups resume the session, and the plugin
  never touches the login. **Check Claude Code** shows version and sign-in;
  **Install Claude Code** runs Anthropic's official installer, and **Sign in
  (experimental)** opens Anthropic's sign-in page in Steam's browser.
- **Game guides are shared by both Claude providers**, prefer listed sites
  rather than restrict to them (switchable), and each quick question can opt
  out of lookups (*Translate* does by default).
- The full chat and the panel's conversation open at the newest message and
  follow new answers.

## 0.1.1

- **Answers know your game.** Each question now carries the running game
  (from Steam), your playtime in it, and the device and OS, and a new default
  system prompt asks for game-specific answers: the on-screen objective, where
  you are, what to do next. Before, a quick question on a ROG Ally X got "a
  dim, empty theater…". On by default; **Settings → Conversation** turns it
  off. Settings files holding the old built-in prompt are upgraded.

- **Fix: screenshots in Game Mode on Bazzite / ROG Ally X.** The plugin did
  not tell `gamescopectl` where gamescope's socket is
  (`GAMESCOPE_WAYLAND_DISPLAY`), and asked for a screenshot without a file
  path, which gamescope 3.17 accepts but does not write anywhere findable.
  It now finds the `gamescope-N` socket and passes an explicit path.
- **Fix: system programs started by the plugin crashed** with "symbol lookup
  error" (seen with `gamescopectl`). Decky Loader is a bundled program whose
  `LD_LIBRARY_PATH` points at its own older libraries, and every program the
  plugin started inherited it. Screenshots, image conversion and the
  on-device model's podman now all start with the system's libraries.
- **Fix: "Could not reach api.anthropic.com ([SSL: CERTIFICATE_VERIFY_FAILED])"
  on Fedora-based systems such as Bazzite.** Decky's bundled Python looks for
  trusted root certificates where it was built and found none; the plugin now
  loads the system's certificate bundle when that happens.
- When every capture method fails, the error now includes each tool's own
  message instead of just "failed".

## 0.1.0

First release: one-press quick questions with per-question model levels;
Claude, OpenAI, llama.cpp, Ollama and an on-device model; the installer.
