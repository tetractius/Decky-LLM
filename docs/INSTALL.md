# Installing

## Prerequisite: Decky Loader

Decky Loader must already be installed. If it is not:

- **Steam Deck / SteamOS** — follow the installer at
  <https://decky.xyz>. Switch to Desktop Mode, run the installer, return to
  Game Mode.
- **ROG Ally X on Bazzite** — Bazzite ships a Decky installer. In Desktop Mode:
  `ujust install-decky`, then return to Game Mode. If that recipe is not
  present on your image, the decky.xyz installer works the same way.

Confirm it works: press the `···` (Quick Access) button and look for the plug
icon at the bottom of the menu.

## Install the plugin

### Option A — the installer (easiest)

In **Desktop Mode**, open **Konsole** and run:

```bash
curl -fsSL https://raw.githubusercontent.com/tetractius/Decky-LLM/main/install.sh | bash
```

It:

1. checks Decky Loader is installed,
2. downloads the latest `decky-llm.zip` from the releases page and checks it is
   really this plugin,
3. installs it into `~/homebrew/plugins/decky-llm` (asking for your password —
   on a Steam Deck with none set, run `passwd` first),
4. asks which provider to use and takes your API key or server address. Paste
   the key with **Ctrl+Shift+V**; it is not shown on screen and never appears
   on a command line,
5. checks the key or server answers, and
6. restarts Decky.

Options (put them after `bash -s --`, e.g. `... | bash -s -- --no-setup`):

| Option | Does |
|---|---|
| `--version v0.2.0` | Install that release instead of the latest |
| `--zip PATH` | Install a ZIP you already have, without downloading |
| `--no-setup` | Skip the provider questions |
| `--uninstall` | Remove the plugin; add `--purge` to delete settings and keys too |

If you would rather read it before running it — reasonable for anything piped
into `bash` — download it first:

```bash
curl -fsSLO https://raw.githubusercontent.com/tetractius/Decky-LLM/main/install.sh
less install.sh
bash install.sh
```

### Option B — Install Plugin from URL (no terminal)

1. In Game Mode: `···` → plug icon → gear icon → **Settings**.
2. Turn on **Developer mode**.
3. Open the **Developer** tab → **Install Plugin from URL**.
4. Enter
   `https://github.com/tetractius/Decky-LLM/releases/latest/download/decky-llm.zip`
   and confirm.

### Option C — from a ZIP

As B, but download `decky-llm.zip` from the
[releases page](https://github.com/tetractius/Decky-LLM/releases), put it on
the device, and use **Install Plugin from ZIP**.

### Option D — from the plugin store

Once the plugin is accepted into the
[decky-plugin-database](https://github.com/SteamDeckHomebrew/decky-plugin-database),
it appears in the built-in store: `···` → plug icon → shop icon → search for
**Decky LLM** → **Install**. No developer mode needed.

### Option E — over SSH

See [BUILDING.md § Deploying to a device over SSH](BUILDING.md#deploying-to-a-device-over-ssh).

## Optional but recommended: an image converter

Without ImageMagick or ffmpeg on the device, the plugin still works, but:

- screenshots are sent at full resolution (slower, and more expensive per
  question), and
- the preview thumbnail in the panel is not shown.

SteamOS and Bazzite both usually ship ffmpeg already. To check, run **Test
capture** in the plugin's Settings — it reports which converter it found.

If none is found:

- **Bazzite** (mutable overlay): `rpm-ostree install ImageMagick`, then reboot.
- **SteamOS**: the root filesystem is read-only and gets replaced on update.
  Prefer a Flatpak or a `~/.local/bin` static build over `steamos-readonly
  disable`, which does not survive system updates.

## First run

1. `···` → plug icon → **Decky LLM**.
2. If the installer did not set up a provider: tap **Settings**, pick your
   provider, enter the key or server URL, tap **Save changes**.
3. Tap **Test provider**. It asks every model on the Fast / Balanced / Best
   levels for a one-word reply and lists who answered.
4. Tap **Test capture**. It reports what the capture layer can see and takes a
   test shot.
5. Tap **Back to chat**, start a game, and tap a quick question.

If **Test capture** fails, see
[CONFIGURATION.md § Capture](CONFIGURATION.md#capture).

## Where things live on the device

| Path | Contents |
|---|---|
| `~/homebrew/plugins/decky-llm/` | The plugin itself |
| `~/homebrew/settings/decky-llm/settings.json` | Your settings **and API keys** (mode `0600`) |
| `~/homebrew/data/decky-llm/` | Captured frames (the last few only) |
| `~/homebrew/logs/decky-llm/` | Plugin log output |

Exact paths come from Decky and may differ slightly by version; the plugin
reads them from Decky rather than hard-coding them.

## Updating

Run the installer again (add `--no-setup` to skip the questions), or install
the newer ZIP the same way as before — the old directory is replaced. Settings
survive, because they live outside the plugin directory. New settings
introduced by an update get their default values automatically.

## Uninstalling

`···` → plug icon → gear icon → find **Decky LLM** → **Uninstall**. Or, in
Desktop Mode:

```bash
curl -fsSL https://raw.githubusercontent.com/tetractius/Decky-LLM/main/install.sh | bash -s -- --uninstall --purge
```

This removes the plugin and its captured frames. **Your API keys in
`settings.json` are handled by Decky's own cleanup.** If you want to be certain
they are gone:

```bash
rm -rf ~/homebrew/settings/decky-llm
```

## Troubleshooting

**The plugin does not appear after installing**
Restart the loader: `sudo systemctl restart plugin_loader`, or reboot. Check
`~/homebrew/logs/decky-llm/` for an import error.

**"Something went wrong inside the plugin."**
That is the catch-all for an unexpected backend exception. The full traceback is
in the plugin log — please include it in a bug report.

**Everything works in Desktop Mode but not in Game Mode**
That is the gamescope capture path failing. Run **Test capture** in Game Mode
and see [CONFIGURATION.md § Capture](CONFIGURATION.md#capture).

## Enabling SSH

Only needed for development. In Desktop Mode:

```bash
sudo systemctl enable --now sshd
passwd            # set a password if the deck user does not have one
ip addr           # find the device's address
```

Do not leave SSH enabled on an untrusted network with a weak password.
