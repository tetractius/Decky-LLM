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

### Option A — from a ZIP (recommended)

1. Download `decky-llm.zip` from the
   [releases page](https://github.com/tetractius/Decky-LLM/releases).
2. Put it somewhere the device can read it (a USB stick, `~/Downloads`, or
   `scp` it over).
3. In Game Mode: `···` → plug icon → gear icon → **Settings**.
4. Turn on **Developer mode**.
5. A **Developer** tab appears. Open it → **Install Plugin from ZIP**.
6. Point it at the ZIP and confirm.

Decky installs to `~/homebrew/plugins/decky-llm` and reloads. **Decky LLM**
should now be in the plugin list.

### Option B — from the plugin store

Once the plugin is accepted into the
[decky-plugin-database](https://github.com/SteamDeckHomebrew/decky-plugin-database),
it appears in the built-in store: `···` → plug icon → shop icon → search for
**Decky LLM** → **Install**. No developer mode needed.

### Option C — over SSH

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
2. Tap **Settings**.
3. Pick your provider, paste an API key, tap **Save changes**.
4. Tap **Test provider**. A green line saying the model replied means you are
   set.
5. Tap **Test capture**. It reports what the capture layer can see and takes a
   test shot.
6. Tap **Back to chat**, then **Capture current frame**, type a question, and
   **Ask**.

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

Install the newer ZIP the same way — Decky replaces the old directory. Settings
survive, because they live outside the plugin directory. New settings
introduced by an update get their default values automatically.

## Uninstalling

`···` → plug icon → gear icon → find **Decky LLM** → **Uninstall**.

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
