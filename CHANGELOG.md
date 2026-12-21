# Changelog

## 0.1.1

- **Fix: screenshots in Game Mode on Bazzite / ROG Ally X.** The plugin did
  not tell `gamescopectl` where gamescope's socket is
  (`GAMESCOPE_WAYLAND_DISPLAY`), and asked for a screenshot without a file
  path, which gamescope 3.17 accepts but does not write anywhere findable.
  It now finds the `gamescope-N` socket and passes an explicit path.
- When every capture method fails, the error now includes each tool's own
  message instead of just "failed".

## 0.1.0

First release: one-press quick questions with per-question model levels;
Claude, OpenAI, llama.cpp, Ollama and an on-device model; the installer.
