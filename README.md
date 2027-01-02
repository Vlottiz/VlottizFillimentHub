<div align="center">

# 🪐 Orbit

**Your filament, profiles and spools, all in one place for OrcaSlicer.**

Build OrcaSlicer filament profiles that are dialled in for *your* printer, calibrate them step by step,
and always know what's left on every spool. Everything runs on your own computer.

[**⬇ Download for Windows**](https://github.com/Vlottiz/VlottizFillimentHub/releases/latest/download/Orbit-Setup.exe) ·
[Linux (AppImage)](https://github.com/Vlottiz/VlottizFillimentHub/releases/latest/download/Orbit-x86_64.AppImage) ·
[All releases](https://github.com/Vlottiz/VlottizFillimentHub/releases) ·
[☕ Buy me a coffee](https://buymeacoffee.com/reyobu)

Free, no account, no cloud. Updates itself.

<img src="docs/screenshots/profile.jpg" alt="A filament profile in Orbit: confidence score, what to calibrate next, speed limits, spools and walls" width="760">

</div>

## What it does

- 🧵 **Filaments:** a log of everything you've bought: brand, colour, price, store link, spools left and the specs on the box.
  Paste a store link, a data sheet or a photo of the label and the optional AI fills the form in.
- 🎛️ **Profiles:** OrcaSlicer filament presets built for your printer. Orbit starts from good defaults for the material,
  applies the maker's specs and caps anything your printer can't do. Every setting shows where it came from and how
  sure Orbit is, so you know what's worth calibrating.
- 🎯 **Calibrate:** step-by-step through Orca's calibration prints (temperature, flow, pressure advance, retraction, max
  flow, VFA). Type in what you read off the print, or let the AI read a photo, and the profile updates itself.
  **Link similar filaments** (say, four woods) and one calibration updates them all.
- 🚀 **Straight into Orca:** one click installs a profile into Orca. Pick what's in each toolhead in Orbit and the
  **Orbit Link** plugin loads it into Orca's filament slot, no restart.
- 🧮 **Spools:** what's left on every spool, taken off automatically as you print: read from the printer itself (Klipper
  / Moonraker, like the Snapmaker U1) or from Orca. **Will it fit?** checks a sliced plate against the spools loaded.
  Usage charts, costs per print, drying reminders and a "running low" list with buy-again links.
- 🏷️ **Spool tags:** printable QR tags and NFC tags. Tap one with your phone to see the spool, weigh it or load it.
- 🖨️ **Printers:** live camera, lights, home and bed levelling for Klipper printers, and what's loaded in each toolhead.
- 🤝 **Friends:** send a calibrated profile to a friend; they choose their printer and it's added for them.
- 🤖 **AI helper (optional):** runs a small AI model on your computer for reading spool labels, calibration photos and
  answering questions like "what temperature for PETG?". Nothing is sent anywhere.
- 🛟 **Safe:** every change is versioned, automatic daily and weekly backups, Orca preset snapshots, and a health check
  that tells you what still needs setting up.
- 🌌 **Pretty:** a space theme with Hubble, Webb and SpaceX pictures from NASA's public library.

## A quick tour

| | |
|---|---|
| <img src="docs/screenshots/filaments.jpg" alt="Filaments page" width="420"><br>**Filaments:** everything you own, with search, sort and pages. | <img src="docs/screenshots/add-filament.jpg" alt="Add filament form" width="420"><br>**Add a filament:** or paste a link / photo and let the AI fill it in. |
| <img src="docs/screenshots/profile-settings.jpg" alt="Profile settings with where each value came from" width="420"><br>**Every setting labelled:** calibrated, from the maker, your own, or a material default. | <img src="docs/screenshots/calibrate.jpg" alt="Calibration steps" width="420"><br>**Calibrate step by step:** what to print, how to judge it, what to type in. |
| <img src="docs/screenshots/spools.jpg" alt="Spools page with Will it fit and recent prints" width="420"><br>**Spools:** what's left, Will it fit?, running low and every print counted. | <img src="docs/screenshots/usage-charts.jpg" alt="Usage charts: filament and cost per week, by filament and by printer" width="420"><br>**Usage charts:** grams and cost per week, by filament and by printer. |
| <img src="docs/screenshots/printers.jpg" alt="Printers page with toolheads and camera" width="420"><br>**Printers:** toolheads, live camera, lights, home and bed levelling. | <img src="docs/screenshots/qr-swatch.jpg" alt="Print a QR swatch window" width="420"><br>**QR swatches:** print a tag with the profile in it; scan it to load the filament. |
| <img src="docs/screenshots/qr-plate.jpg" alt="A printed QR swatch plate in OrcaSlicer" width="420"><br>**The swatch itself:** a two-colour plate you print and keep with the spool. | <img src="docs/screenshots/phone-swatch.jpg" alt="The swatch page on a phone after scanning" width="300"><br>**Scan it with your phone:** see the settings, load it into a toolhead, or send it to your PC. |
| <img src="docs/screenshots/swatch-page.jpg" alt="The swatch page on a computer" width="380"><br>**No Orbit? No problem:** anyone who scans it can download the preset for Orca. | <img src="docs/screenshots/orca-filaments.jpg" alt="Orbit's presets in OrcaSlicer's filament list" width="420"><br>**In Orca:** your profiles in the filament list, grouped under your name. |
| <img src="docs/screenshots/spool-tags.jpg" alt="Spool tags: 3D-printed and NFC" width="420"><br>**Spool tags:** a printed tag opens the profile; an NFC tag opens that exact spool. | <img src="docs/screenshots/phone-pairing.jpg" alt="Pairing a phone" width="420"><br>**Pair your phone:** scan once, then load toolheads and weigh spools from the printer. |
| <img src="docs/screenshots/add-printer.jpg" alt="Add a printer: type its name" width="420"><br>**Add a printer:** type its name; Orbit fills in the details. | <img src="docs/screenshots/find-settings.jpg" alt="Find settings for a filament" width="420"><br>**Find settings:** see what Orca's profiles (and the web) use for this filament. |
| <img src="docs/screenshots/toolhead.jpg" alt="Choosing what's in a toolhead" width="420"><br>**Load a toolhead:** pick the filament and spool; it goes straight into Orca. | <img src="docs/screenshots/friends.jpg" alt="Friends page" width="420"><br>**Friends:** share profiles with people you trust. |
| <img src="docs/screenshots/ai-helper.jpg" alt="AI helper with Ask the AI and computer requirements" width="420"><br>**AI helper:** ask questions; checks your computer can run it. | <img src="docs/screenshots/orca-and-backup.jpg" alt="Orca and backup settings" width="420"><br>**Orca & backups:** where your filaments go in Orca, snapshots and backups. |
| <img src="docs/screenshots/health-check.jpg" alt="Health check: what still needs setting up" width="420"><br>**Health check:** what still needs doing, with a fix button for each. | <img src="docs/screenshots/backgrounds.jpg" alt="Background picker with NASA pictures" width="420"><br>**Backgrounds:** NASA pictures, random every few minutes or your favourites. |
| <img src="docs/screenshots/linked-profiles.jpg" alt="Linking similar profiles" width="420"><br>**Link similar filaments:** calibrate one wood, all four get the result. | <img src="docs/screenshots/fix-a-problem.jpg" alt="Fix a print problem" width="380"><br>**Fix a print problem:** describe it (or add a photo); get safe changes to try as a trial profile. |
| <img src="docs/screenshots/updates.jpg" alt="Updates and start with Windows" width="420"><br>**Updates:** Orbit updates itself and can start with Windows. | |

## Get started in 5 minutes

1. **Install:** run [Orbit-Setup.exe](https://github.com/Vlottiz/VlottizFillimentHub/releases/latest/download/Orbit-Setup.exe).
   Windows may say "Windows protected your PC" because the installer isn't signed: click **More info → Run anyway**.
2. **Say who you are:** Orbit asks for a username. It's the name your presets get in Orca, so they're easy to find.
3. **Add your printer:** type its name (there are hundreds in Orca's list, plus Orbit's own). Klipper printers can add
   their `printer.cfg` for exact limits. If it's already in Orca, **Printers → Link from Orca** instead.
4. **Add a filament → Make profile → Install into Orca.** Restart Orca once and it's in your filament list.
5. **Count prints:** on **Printers**, Orbit picks up a Klipper printer's address from Orca (or type its IP), and every
   print is taken off the spool in that toolhead. No printer link? **Spools** explains the Orca hook instead.
6. **Optional:** install the **Orbit Link** plugin (Settings → Phone & plugin) so picking a toolhead in Orbit loads it in
   Orca straight away, pair your phone, and turn on the AI helper.

**Settings → Health check** shows anything that still needs doing, with a button to fix each.

## What you need

- **Windows 10 or 11** (64-bit), or **Linux** (Ubuntu 22.04+, Mint 21+, Fedora, Arch and most others).
- **OrcaSlicer** (a recent version); **2.5.2 or newer** for the Orbit Link plugin (live slot loading).
- **Printer:** any printer Orca supports. Counting prints from the printer itself, the camera and the controls need
  Klipper with Moonraker (Snapmaker U1, Voron, Elegoo, Creality K1 with root, Qidi and many more).
- **AI helper (optional):** 8 GB RAM and 10 GB free disk at least; a graphics card makes it fast. Orbit checks your
  computer for you (Settings → AI helper).

<details>
<summary><b>Orbit used to be called Filament Forge</b> (nothing is lost)</summary>

- **Your data:** the first time Orbit starts, it renames your old `FilamentForge` data folder to `Orbit`.
- **The Orca hook:** the post-processing line in your process presets is updated to point at Orbit.
- **Friend and swatch links:** links you already made keep working.
- **The Orca plugin:** remove the old **Filament Forge Link** in Orca's Plugins window, then install **Orbit Link** (Settings → Phone & plugin).
</details>

---

# The full guide

## Run it

### Windows: the installer (easiest)
Download **Orbit-Setup.exe** from the repo's **Releases** page (or the latest run under **Actions → Build Orbit →
Artifacts → Orbit-windows**) and run it. It installs Orbit just for you, with no admin password, in
`%LOCALAPPDATA%\Programs\Orbit`, adds it to the Start menu (and the desktop, if you like), and can start it when you
sign in. Uninstall it from **Windows Settings → Apps**. Updates from inside Orbit replace the installed copy in place.

Your filaments, profiles, spools, history and settings are **not** in the program folder: they're in
`%LOCALAPPDATA%\Orbit`. Installing, updating, moving or uninstalling Orbit never touches them, so switching from the
plain `Orbit.exe` to the installer keeps everything. (To move them to another computer: **Settings → Backups →
Download backup**, then restore it there.)

`Orbit.exe` on its own still works too: put it in a folder of its own and double-click it.

Orbit opens in **its own app window** (no browser tabs or address bar), and a **planet icon** appears in the tray next to the clock:

- **Open Orbit:** opens the window again (or double-click the icon).
- **Start with Windows:** Orbit starts quietly in the tray when you sign in.
- **Open data folder.**
- **Quit Orbit:** stops everything, including the AI.

Closing the window doesn't quit: Orbit keeps running in the tray, so the Orca hook, your phone, friends and backups keep working.

Windows may warn the first time ("Windows protected your PC") because the exe isn't signed: click **More info → Run anyway**.

### Linux: the AppImage (any distro)
Download **Orbit-x86_64.AppImage** from **Releases**, then make it runnable and start it (once):

```bash
chmod +x ~/Downloads/Orbit-x86_64.AppImage
```

```bash
~/Downloads/Orbit-x86_64.AppImage
```

(Or right-click it → **Properties → Permissions → Allow executing as program**, then double-click.) It's one file that runs on
Ubuntu 22.04+, Mint 21+, Debian 12+, Fedora 36+, Arch, Pop!_OS and so on; nothing to install. Keep it somewhere permanent
(e.g. `~/Applications`) before the first run: Orbit then adds itself to your **app menu**, and Orca's print counting
points at that file.

- **Window:** if Chrome, Chromium, Edge, Brave or Vivaldi is installed (normal or Flatpak), Orbit opens in its own app
  window; otherwise in your default browser (e.g. Firefox).
- **Tray icon:** shows on KDE, Xfce, Cinnamon, MATE and most others. GNOME needs the "AppIndicator" extension
  (Ubuntu has it already). Without a tray, use **Settings → Updates → Orbit on this computer** for **Start at login** and
  **Quit Orbit**.
- **"Print anyway?"** pops up with `zenity` (GNOME and most desktops) or `kdialog` (KDE). Notifications use `notify-send`.
- If it won't start and says something about FUSE, run it with `APPIMAGE_EXTRACT_AND_RUN=1` in front, or install
  `fuse3` / `libfuse2` from your package manager.

**OrcaSlicer on Linux:** Orbit finds it however you installed it: the AppImage from Orca's GitHub releases, a distro
package, or **Flatpak** from Flathub (`io.github.softfever.OrcaSlicer`). If you have more than one, it uses the one whose
settings were saved most recently. Flatpak Orca runs its scripts in a sandbox that can't start Orbit, so for Flatpak the
usage hook is a small `curl` command that sends the G-code's grams to Orbit instead; it's added for you, and it still
stops the export if you answer **Stop** to "Print anyway?".

### From the source code (any OS)
You need Python 3.10 or newer ([python.org](https://www.python.org/downloads/); on Windows tick "Add Python to PATH").

- **Windows:** double-click `start.bat`
- **macOS / Linux:** run `./start.sh`

It sets up a private `.venv` folder and installs what it needs, then opens <http://127.0.0.1:8765>.

## Your data (and the AI) survive updates

Everything you make (filament log, profiles, history, photos, backups) **and the downloaded AI** is kept in one folder outside the app:

| OS | Folder |
|---|---|
| Windows | `%LOCALAPPDATA%\Orbit` |
| macOS | `~/Library/Application Support/Orbit` |
| Linux | `~/.local/share/orbit` |

So updating never loses anything or re-downloads the AI. If you used an older version that kept a `data` folder inside the app folder, it's moved there automatically the first time you start the new version. (Set `FORGE_DATA_DIR` to use a different folder.)

## Updating

**From inside Orbit:** Orbit checks for a new version a few times a day. When there is one, a banner says so; click
**Update now** (or **Settings → Updates**). Orbit downloads the new `Orbit.exe` (on Linux, the new
AppImage), swaps it in, and reopens by itself in a few seconds. Your data isn't touched, and there's a daily backup anyway.

Every change merged into `main` is built and published automatically as a GitHub Release, **Orbit 1.0.N**, where N is
the build number. That's what the in-app updater installs. To publish a specific version number, push a tag such as
`v1.2.0`.

**By hand:** download the new `Orbit.exe` (or `Orbit-x86_64.AppImage`) from **Releases** and replace the old one. From the source code: `git pull`
(or download the new zip) and start it again.

## Typical workflow

1. **Printers:** a Snapmaker U1 is already set up using the speeds and sizes from Orca's own U1 profile. Click **Import printer.cfg** and pick your config files (download them from the printer's Fluidd/Mainsail config page). That fills in temperature limits and nozzle size.
2. **Filaments:** add a spool. Copy the temperature range and density from the box or store page into "Manufacturer specs".
3. **Make profile:** builds the profile. Check the values, change anything you like, then **Save**.
4. **Export:** **Install into Orca** (then restart Orca), or **Export .json** and in Orca use **File → Import → Import Configs…**.
5. **Calibrate:** follow the steps (temperature → flow → pressure advance → retraction → max flow). After each test, enter the result, save, and re-export to Orca so the next test uses the new values.

## Importing presets (.json)

Click **Import .json** on the Filaments page, or drag one or more preset files (or a .zip of them) anywhere onto the app. Each one becomes:
- a **filament** in your log: brand, name and colour from the preset name, plus colour, cost and temperatures from its settings
- a **profile** with all its settings, matched to your printer from the `@Snapmaker U1` part of the name

Importing a preset that's already in the app updates that profile (with a history entry) instead of making a duplicate.

## Adding presets to OrcaSlicer

- **From the app (most reliable):** open the profile and click **Install into Orca**, then restart Orca. The profile shows whether it's in Orca and up to date; installing again updates it in place, never a second copy (older copies under its old name or from an imported bundle are removed). **Remove from Orca** takes it out again. Anything replaced or removed is backed up in **Settings → Backups → Snapshots** first.
- **By hand:** in Orca, **File → Import → Import Configs…** and pick the `.json` file.

Then pick it in the filament dropdown in the Prepare tab; it's under the user presets. If it isn't listed, make sure the Snapmaker U1 is the selected printer.

## VlottizFF bundle (recommended way to get presets into Orca)

For another computer: **Settings → Orca → Download VlottizFF bundle**. You get one `VlottizFF.orca_filament` file with all your profiles. In Orca: **File → Import → Import Configs…** and pick it. Your filaments then appear in the filament dropdown under **Bundle presets → VlottizFF**, the same way OrcaGen does.

To update, download a new bundle and import it the same way: it has the same id, so it replaces the old one. Orca treats bundle presets as read-only; make changes in this app and re-import.

## Walls

Each profile has a **Walls** section: outer and inner wall speed, outer wall acceleration, number of walls, and a note. Orca applies these from its **print settings** (not the filament preset), so set them there when you print with this filament; the app keeps them per filament, writes them into the filament's Notes in Orca, and warns when a wall speed needs more plastic than this filament can melt (its max volumetric speed). Your **VFA** calibration fills in the outer wall speed, and **Fix a print problem → Rough / uneven walls** can try slower walls in a trial profile.

## Fixing print problems

On a profile, click **Fix a print problem**. Add a photo and a sentence or two (or pick the problem from the list yourself).

- **The AI only diagnoses.** It picks from a fixed list of common problems (stringing, under-extrusion, warping, bulging corners…) and says how sure it is and what it saw. It never invents settings.
- **The app suggests the changes**: small, well-known steps for that problem, kept within your filament's temperature range and your printer's limits, at most two at a time so you can tell what helped. Problems that aren't caused by the filament (like ringing) get tips instead.
- **You get the final say.** What you write counts strongly ("wavy lines" points at VFA, "strings" at stringing), weak guesses are dropped, and you can untick anything wrong or add a problem it missed before anything is changed.
- **Print settings too.** For problems that aren't the filament (VFA, ringing) it tells you which Orca print setting to change; for VFA it uses the speed your VFA calibration found smoothest.
- **Make a trial profile** to try the changes as a copy; your original isn't touched. Print with it, then click **It's better** (copies the changes into the original, marked "Proven in a print"), **Not better** (deletes the trial), or **Keep as its own profile**.

Every report, with its photos, is kept under **Print problems** on the profile.

Photos are shrunk to 1024 px before the AI sees them, and the AI's context (how much it can take in at once) defaults to 16k, enough for up to 4 photos. You can change it in the AI tab.

## QR swatches

On a profile, click **Print QR swatch** to download a `.3mf` plate with a QR code on top. Every square of the code is
at least **1.5 mm**, so phones can read it off a 0.4 mm nozzle print; the plate grows to whatever size that needs
(you can make it bigger, not smaller). Choose what the code holds:

- **Full settings** (default): the whole profile is packed into the code, so anyone can scan it and save the `.json`
  or the **VlottizFF bundle**, even with your PC off. About 65 × 65 squares: a **107 mm** plate.
- **Quick scan**: just the filament's name, material and colour (41 × 41 squares, a **71 mm** plate). Scanning it
  brings the filament up in *your* app; the settings stay in the app.

- **Two-colour** (best scanning): the QR code is a separate 0.6 mm part. In Orca, give "QR code (second colour)" a dark filament in another toolhead.
- **Hollowed out** (one colour): the dark squares are cut almost all the way through, so their shadows form the code.

The filament's name is printed under the code (you can change the text in the dialog, or leave it blank).

**Swatch check:** however you scan a swatch, the app walks you through three steps: **(1) In Orbit?** (adds it if missing; if the app's copy has changed since the swatch was printed, it lists the differences and lets you use the swatch's values or keep the app's), **(2) In OrcaSlicer?** (installs or updates it), and **(3) Which toolhead is it loaded in?** (or just adding it). The app remembers what's in each toolhead: see the Printers page (with **unload**) and the badge on the profile. Orca itself still needs you to pick the filament for that slot on the Prepare tab.

**Getting a swatch into the app:**
- **Scan swatch** (Filaments page): hold the swatch up to your PC's webcam, or upload a photo of it. The app reads the code and imports the profile.
- On the scan page (phone or PC): **Add to Orbit on this computer** opens the app and imports it, if the app is running on that computer. On a phone, **Save or send** the .json or bundle instead.
- Or paste the link your phone shows into **Scan swatch → Paste a swatch link**.

**Scanning shows nothing?** Reprint it: older swatches had squares under 1 mm. Print the code in a *different, darker, matte* filament than the plate (same filament = invisible code); silk and other shiny filaments reflect light and are hard to read, so use a matte plate for silk. Check that GitHub Pages is turned on (below), and try scanning in good light from about 15–20 cm. Without the scan page, you can still get the profile: copy the link your phone shows, and in the app use **Filaments → Paste swatch link**.

**One-time setup:** the scan page is `docs/index.html` in this repo. Turn on GitHub Pages: repo **Settings → Pages → Deploy from a branch → main → /docs → Save**. (If it's set to `/ (root)` instead, a small redirect page sends swatch links on to `docs/`, so either works.) The page address (default `https://vlottiz.github.io/VlottizFillimentHub/`) can be changed in the QR dialog.

## Reaching 100%

**Bed temperatures** (profile → Settings) list every plate Orca has, the way Orca shows them: Cool Plate (SuperTack),
Cool Plate, Textured Cool Plate, Engineering Plate, Smooth PEI / High Temp Plate and Textured PEI Plate, each with a first
layer and an other-layers value. 0 means the filament isn't for that plate (Orca warns if you slice on it). New
profiles start from the material (PLA: 35 °C on the cool plates; PETG: 70 °C on SuperTack, not for the cool plates;
Engineering follows the smooth PEI value). Profiles from before get these once, and Orca is updated. The chamber's
target and minimal temperatures are there too (blank uses the printer's).

The confidence score reaches 100% when every key setting is either **calibrated** or **proven in a print**. Each profile lists what's holding it back, biggest gains first: run the calibration that sets it, or for settings no test covers (bed temperatures, fans), click **It worked in a print** once a print has come out well.

Which values were calibrated is saved in the preset's **Notes** (visible in Orca's filament settings), so it survives exporting and importing again.

## Your username = your group in Orca

The first time you open the app it asks for a **username**. That's your group name in Orca: your presets are named
`<username> Giantarm PLA Silk Silver @Snapmaker U1`, so they sort together in Orca's filament list, and it's used as
the vendor, which Orca uses to group presets. It's also the name friends see when you share ("Vlottiz's Giantarm PLA
Silk Silver"). The real brand stays in the app and in the name.

Change it under **Settings → Orca → Change username** (or on the Friends page). The app offers to rename the presets
it already put in Orca, so you don't end up with old and new copies (restart Orca afterwards). A friend's filament
keeps their name in Orca ("Vlottiz's …"), not yours. If you used the app before usernames, it starts as **VlottizFF**,
so nothing changes unless you change it.

## How exported presets work in Orca

Exported presets inherit from Orca's matching generic preset (e.g. `Generic PETG @System`), so Orca fills in anything this app doesn't manage, such as filament G-code. Every setting the app does manage is written into the file, so your tuned values don't depend on the parent preset. You can change or clear the parent on the profile page.

Each exported preset names the exact Orca printer preset it's for (the printer's "Orca printer preset name", e.g. `Snapmaker U1 (0.4 nozzle)`), so it shows up when that printer is selected. That name must match the printer's name in Orca exactly.

### Preset not showing in Orca?
- **Restart Orca.** It only reads user presets when it starts.
- **Logged in to Orca?** Orca reads presets from your account's folder, not `default`. The install dialog picks the folder Orca is using; check it.
- **Select the right printer** on the Prepare tab: the one named in the preset.
- **Re-export or re-install** presets made with an older version of this app: those were missing the `version` field Orca needs, and named only "@Snapmaker U1".

Orca's folders:

| OS | Location |
|---|---|
| Windows | `%APPDATA%\OrcaSlicer\user\<account>\filament` |
| macOS | `~/Library/Application Support/OrcaSlicer/user/<account>/filament` |
| Linux | `~/.config/OrcaSlicer/user/<account>/filament` |

`<account>` is `default` when you're not logged in to Orca. If your Orca lives elsewhere, set the `ORCA_CONFIG_DIR` environment variable to the folder before starting the app.

## AI helper

**Ask the AI** (Settings → AI helper): type a plain question, like "what temperature for PETG?", "how do I stop
stringing?" or "how much Rosewood do I have left?". It knows 3D printing, OrcaSlicer and Orbit, and it's given your
printers, what's loaded in each toolhead and what's left on your spools, so it can answer about your own setup. It runs
on your computer like the rest of the AI helper.

**What your computer needs** (shown in the same tab, checked against your computer):

| | Minimum | Recommended |
|---|---|---|
| System | Windows 10/11, Linux or macOS 12+, 64-bit | Same |
| Memory (RAM) | 8 GB | 16 GB or more |
| Free disk space | 10 GB | 20 GB |
| Processor | 4 cores, 64-bit (any PC from about 2015) | 8 cores |
| Graphics card | Not needed (answers take 30-90 s) | NVIDIA or AMD with 8 GB (a few seconds) |

With less than 12 GB of memory, choose the lighter `gemma3:4b` model.


Open the **AI** tab and click **Download & start**. The app:

1. Detects your graphics card (NVIDIA, AMD, or none).
2. Downloads Ollama's portable build (~1.6 GB, plus an AMD add-on if needed) into `data/ollama`, checking its checksum.
3. Downloads the AI model (default `qwen2.5vl:7b`, ~6 GB, which reads text and photos).
4. Runs it in the background **only while Orbit is open**. Closing the app stops it. On Windows it's tied to the app's process, so even closing the window or a crash kills it. Elsewhere, a leftover from a crash is cleaned up on the next launch.

It only starts when you switch it on. Between questions the engine sits idle; the model itself stays in graphics memory
for 2 minutes after an answer so follow-ups are quick. **Settings → AI helper → After each answer** changes that
(right away, 2 minutes or 10 minutes), and **Free graphics memory now** clears it at once. Your next question loads
the model again (a few seconds).

After the first setup it starts automatically with the app in a few seconds. Then use **Fill in with AI** at the top of the Add filament form.

How it stays accurate:
- The app downloads and cleans the page itself. The model only reads text and fills a fixed form, so it can't wander off.
- It must quote the sentence each value came from, and the app checks that quote is really on the page. Green outline: found on the page. Amber: check it yourself. Values outside sensible ranges are ignored.

Other ways to run it (AI tab → Settings):
- **Docker:** runs the `ollama/ollama` container while the app is open and removes it on close. GPU support needs an NVIDIA card.
- **My own Ollama:** point it at an Ollama you already run.

Tips: big stores like Amazon often block apps. The maker's own page, the technical data sheet PDF, or a screenshot work best. **Remove AI files** frees the disk space again.

## Setting up your printer

Typing your printer's name searches OrcaSlicer's own printer library (a few hundred presets, found wherever Orca is
installed), then Orbit's built-in list of about 60 popular printers (Bambu Lab, Prusa, Creality, Elegoo, Anycubic, Qidi,
Flashforge, Sovol, Snapmaker, Voron, RatRig and more), so setup works even without Orca. Built-in specs are the maker's
published numbers: check them on the Details step.


The first time you open Orbit (after your username), and whenever you click **Printers → Add printer**:

1. **Find it:** start typing your printer's name, like *Centauri*, *X1 Carbon* or *U1*. Orbit searches OrcaSlicer's own
   list of printers (hundreds of them, offline) and fills in the bed size, speeds, nozzle and toolheads.
   Not listed? Choose **My printer isn't listed** and type its name.
2. **Klipper (optional):** printers running Klipper (Snapmaker U1, Voron, Sovol SV08, Qidi…) keep their exact
   limits in `printer.cfg`. The wizard explains how to download it from the printer's web page (Mainsail or Fluidd)
   and reads it. Bambu Lab, Prusa and Elegoo Centauri printers don't have one: skip this step.
3. **Check the details:** empty boxes are highlighted. **Find missing details** has the AI read spec pages on the web
   for your printer. It only uses numbers that are written on those pages, and lists the pages it used. Each box shows
   where its value came from (Orca, printer.cfg, web, or you).

If you set up your own printer, Orbit offers to remove the example Snapmaker U1 it starts with.

## Printers from Orca (live)

**Printers → Link from Orca** lists the printers you've set up in OrcaSlicer (the one selected in Orca now is first).
Pick one and its toolheads, nozzle, bed size and speed limits come across, with no `printer.cfg` needed, so this works
for any printer Orca knows (a Centauri Carbon, a Bambu, anything). After that the app **follows Orca**: change a
filament slot or the printer's settings in Orca and the Printers page updates within a few seconds. Orca writes its
slots to its own settings file straight away; the app only reads that file and never changes it.

If you choose a toolhead in the app (after scanning a swatch), the app keeps your choice until you next change that
printer's filaments in Orca. Pushing a filament *into* an Orca slot from the app needs Orca's plugin system
(Orca 2.5.2 or newer); that's the next step.

## Where your filaments go in Orca

**Settings → Orca → Where your filaments go in Orca** has three switches:

- **Put them in their own sub-menu** (on for new users): Orca's filament list shows one line,
  **Bundle presets › Vlottiz Orbit** (your username), like OrcaGen. Inside it, filaments are named exactly as in Orbit,
  with no username in front. Changing your username just renames the sub-menu: the presets, your filament slots and
  your projects keep working. Off: each filament is its own line in User presets, with your username in front (how
  Orbit worked before; if you've used Orbit before, it stays off until you switch it on).
  Switching moves the filaments already in Orca. Each old file is kept in **Snapshots**, and with Orca closed your
  filament slots are moved to the new names too.
- **Split it by material** (with the sub-menu on): one sub-menu per material, side by side under Bundle presets:
  **Vlottiz Orbit · PLA**, **Vlottiz Orbit · PETG** and so on. Orca can't put sub-menus inside sub-menus, so this is
  as close as it gets to sorting by material. Switching moves what's already in Orca (and your filament slots, with
  Orca closed). Change a filament's material and its profiles follow: with "keep them up to date" on, their presets
  move to the new material's sub-menu and your filament slots go with them (with Orca closed).
- **Add new profiles to Orca and keep them up to date** (on for new users): a profile you make or duplicate goes
  straight into Orca, and when you change one (an edit, a calibration, a restore, a linked profile), its presets in
  Orca are rewritten straight away: the normal one and its HF one, whichever are there. The HF preset shares
  everything with the normal one except its High flow values (max flow, pressure advance, temperatures, retraction,
  flow ratio): tests printed on a high-flow toolhead (flow rate, stringing, pressure advance, max flow) only change
  those. The VFA test isn't used for HF.
- **On a profile:** **Add to Orca** asks which presets you want: **Normal**, **High flow** (its HF values) or **Both**
  (for printers where some toolheads are high flow and some aren't). It picks the one that matches your toolheads.
  Once it's in, the button reads **✓ In Orca**: click it to take the profile out of Orca again (the file is kept in
  Snapshots), and it goes back to **Add to Orca**.
- **Without a restart:** with the Orca plugin 0.4 or newer running, Orca reloads Orbit's sub-menus a few seconds after
  anything changes (added, updated, removed, moved, split by material, username renamed). Without it, restart Orca.
- **Profiles page filters:** under the search, pick a **material**, **In Orca / Not in Orca**, and **HF preset in Orca /
  HF calibrated / No HF preset**. A ✓ next to a profile means it's in Orca; the high-flow nozzle means its HF preset is.
- To sort your User presets by material too: Orca → Preferences → **Group user filament presets → By type**.
- If you edit one of these in Orca and save it, Orca saves your edit as a new User preset. Change filaments in Orbit
  instead: with "keep them up to date" on, Orca gets the change by itself.
- **Settings → Orca** also lists the filament presets in Orca that Orbit doesn't know yet (20 a page), each with
  **Import as profile**.

## What's in each toolhead

On **Printers**, click a toolhead (T1–T4) to say what's in it: pick one of your filament profiles (the ones already in
Orca are listed first) and which spool it is (so prints come off the right one). With a printer linked to Orca,
changing a slot in Orca also updates it here.

**Also put it in Orca's filament slot** (ticked by default) changes Orca too:
- **Orca plugin running:** right away, no restart.
- **Orca closed:** the app sets that slot in Orca's settings, so it's loaded when you open Orca. It installs the preset
  into Orca first if it isn't there. The previous settings file is kept as `OrcaSlicer.conf.ff-backup`.
- **Orca open without the plugin:** Orca can't be changed from outside while it's running (it saves its own settings
  over any change). The app says so: pick it on Orca's Prepare tab, close Orca and save again, or start the plugin.

**New filament in Orca:** when you put a filament in an Orca slot that the app doesn't have, a banner asks
*"New filament detected on U1 T2: Panchroma PLA. Would you like to make Panchroma PLA in Orbit?"*

- **Yes** opens a form filled in from Orca's preset (brand, name, material, colour). Save it and it goes into your
  **Filaments** log. It can also become a profile with Orca's settings, and it's set as what's in that toolhead.
  Type a **weight on the spool** (optional) and it's added on **Spools** too, so you can see how much is left.
- **No** stops it asking about that filament again.
- **Generic presets** (Generic PLA, Generic PETG…) ask each time one is loaded into a slot, because they could be
  any filament. Say what it really is (brand, name) when you answer Yes.
- It only asks when a slot **changes** to that filament. Restarting Orca or opening a project doesn't ask again.
- Filaments you already have are recognised even when Orca adds the project file to the name
  (`…@Snapmaker U1(my print.3mf)`), or when they were made under an older username.
- Choosing what's in that toolhead yourself (on Printers) also answers the question.

**Cancelled or failed prints:** the app counts a print when Orca exports or sends it; it can't see the printer, so it
doesn't know if you cancel. On **Spools → Recent prints**, click **failed part way** (and say how far it got) or
**didn't print**, and the spool gets the filament back.

### High flow hotends (e.g. Phaetus Liber for the U1)

A high-flow hotend melts plastic faster, so the same filament wants different values on it: a higher max flow,
usually more pressure advance, sometimes a hotter nozzle. Orbit keeps both sets.

- **Say which toolheads have one:** on **Printers**, click a toolhead and set **Hotend** to **High flow**. It gets an
  **HF** tag.
- **Each profile gets High flow values** (profile page → **High flow hotend**). Max flow starts as an estimate from
  the maker's lab results for the Liber (PLA +66 %, ABS +87 %, PETG +43 % over the stock U1 hotend, never above
  55 mm³/s). Everything else stays the same as the standard value until you change it. Type a value to set it
  yourself; leave a box empty to go back to the estimate.
- **Calibrate on the high-flow toolhead:** on **Calibrate**, pick **Printed on → High flow hotend**. The result goes
  into the High flow values only; the standard ones stay as they are. Linked profiles get it too.
- **What's still to calibrate:** once a toolhead is High flow, the profile's High flow card lists the values that are
  still an estimate or the standard one (max flow, pressure advance, nozzle temperature, retraction, flow ratio).
  Click one to open its test on Calibrate, set to High flow.
- **Picking the HF preset in Orca** is the same filament and the same spool: Orbit marks that toolhead High flow
  and doesn't ask about a new filament.
- **In Orca it's a second preset** starting with **HF**, e.g. *HF VlottizFF Matte Black @Snapmaker U1*, so you can
  tell them apart in Orca's narrow filament box. Loading a filament into a high-flow toolhead puts the HF preset in
  that slot. **Install into Orca** adds it too once you have a high-flow
  toolhead, and **Remove from Orca** removes both.
- **Tidier filament list in Orca:** Orca → Preferences → Behaviour → **Group user filament presets → By type** puts
  your presets in PLA ›, PETG ›, TPU ›, ABS › sub-menus. (Orca only groups one level deep.)
- **Filaments not to use in one:** the maker says CF/GF-filled filaments, wood PLA and TPU can clog a high-flow hotend.
  Orbit warns you when you load one into a high-flow toolhead, and marks the toolhead **⚠ not for high flow**.
- Set **High flow hotend max flow** on the printer (Edit) if yours isn't 55 mm³/s. A max-flow test on high flow raises
  it for you.

## Spools

Each filament can have several spools, numbered **#1, #2, #3…**. Add them from **Spools → + Add spool** (or from the
profile page, or when you scan a swatch and pick a toolhead: it asks which spool you loaded).

- **Weigh**: put the spool on a kitchen scale and enter the reading. With the empty spool's weight, the app works
  out what's really left and corrects its count. **No empty spool to weigh?** Weigh a *new* spool before using it and
  the app works out the empty weight (reading minus the 1 kg of filament). Or, on an opened spool, weigh it before and
  after printing: the app shows what the scale says you used next to what Orca counted, and corrects what's left.
- **Count prints from Orca**: the Spools page shows a line to paste into Orca's process settings, under
  **Others → Post-processing Scripts**. After every slice you export or send, Orca runs it. Orbit reads the
  grams each slot uses from the G-code and takes them off the spool loaded in that toolhead. It never changes the
  G-code. If the app is closed, the print is counted when it next starts.
  - **Keep it in all my Orca process presets** (on by default) adds that line to every process preset of yours,
    and to new ones within 30 seconds, so it isn't lost when you make or switch presets. It also updates the line
    if you move the app. Other post-processing scripts you have are kept.
  - Orca's own process presets (e.g. *0.20mm Standard @Snapmaker U1*) can't be changed. Save the one you use as
    your own preset in Orca once, and it gets the line.
  - Orca reads presets when it starts, so after making a new process preset, restart Orca once.
- **Not enough filament:** when you export or send a print and a loaded spool doesn't have enough left, Orca shows
  **"Print anyway?"** before it sends it. **No** stops Orca sending it (and nothing is taken off the spool), so you
  can swap in a fuller spool first. You also get a Windows notification and a banner in Orbit. Turn the question off
  on the Spools page if you only want the warning.
- **Recent prints**: mark a print as *didn't print* (all the filament goes back) or *failed part way* (you say how
  far), or move it to the spool it really used.

### Counting prints from the printer (no Orca hook needed)
Orca's usage hook only runs when the print settings in use carry it. A downloaded project (.3mf), Orca's calibration
prints (temperature tower, flow, ...) and prints started from the printer's screen bring their own settings, so they
weren't counted. For Klipper printers with Moonraker (the Snapmaker U1, Voron, Elegoo, ...) Orbit now reads the
**printer's own print history** every minute instead:

- A print is taken off the loaded spools as soon as it starts (within a minute), per toolhead, from the G-code on
  the printer.
- A cancelled or failed print counts only the share it really used.
- If Orca's hook already counted it, the two are linked, never counted twice.
- The printer's address comes from Orca's printer settings, or type it in **Printers → (your printer) → Set up**
  (the IP on the U1's screen). **Recent prints** lists what the printer did; prints from before Orbit started
  watching have a **Count it** button, in case you didn't already fix the spool by hand.

It doesn't need Orca open or the Orbit Link plugin running.

### Camera, lights, home and level bed (Printers page)
Once Orbit can reach your printer (see above), its card on **Printers** also shows:

- **The camera**, if the printer has one set up in Moonraker, with **Full screen**. MJPEG cameras stream live;
  others refresh a snapshot every second.
- **Lights**: a button for each light in the printer's Klipper setup (LEDs, NeoPixels, or a pin named like a light).
- **Home** (G28) and **Level bed**: homes, squares the gantry if the printer can (Z tilt / quad gantry), then probes a
  bed mesh. Both ask first, and wait while the printer is printing.

**Recent prints** (Spools page) shows 10, 25, 50 or 100 prints a page, with Newer / Older.

### Upgrades: light bar and stepper driver fan
Have one of these on your printer? Switch it on in **Settings → Upgrades** (or tick it when you add the printer) and its
controls show on the printer's card. Not switched on: you never see it. You can change it any time.

- **PopStatus light bar** (BIQU): on/off, brightness, night mode, and follow the printer or always show one effect. The bar
  needs [Pulsar](https://github.com/Vlottiz/U1-StatusBar) firmware (popstatus-custom works too, without night mode). The
  firmware it ships with can't be controlled by other apps.
- **Stepper driver fan**: an ESP32 running the [TMC2240 fan controller](https://github.com/Korvix/esp32-tmc2240-fan-controller).
  Driver and chamber temperature, fan speed, a 10-second fan test, and its target temperature or fan curves (curves need the
  fan-curve version of the firmware; chamber temperature too).
  Graphs of temperature, fan % and rpm for the last 10 minutes, hour or 6 hours; point at one to read all the values at
  that moment. Orbit records them while it's running, and starts fresh when it restarts. Orbit warns you if the fan stops
  turning, the drivers stay at 90 °C or hotter, or the fan stops answering during a print (while Orbit is open or in the tray).

**Find it** looks for the upgrade on your home network. If it doesn't turn up, type its address instead.

### Usage charts

**Spools → Usage**:
- **Totals:** filament used, number of prints, grams per print, and cost (where your filaments have a price).
- **Weekly charts:** filament per week and cost per week.
- **Rankings:** by filament and by printer.
- **Period:** 4 weeks, 12 weeks, 6 months or a year.

Hover a bar for its numbers, or open **Show as a table**. Prints you marked *didn't print* aren't counted.

### Will it fit?

As soon as you **slice** a plate in Orca (before exporting or sending), the **Printers** and **Spools** pages show
**Will it fit?**: for each toolhead the plate uses, how many grams it needs, how much the loaded spool has, and
whether it fits, is tight (less than 10% or 15 g to spare), or is short. It also says if Orca's filament for a
toolhead isn't the one Orbit has loaded there. If it won't fit, you get a Windows notification too.

Orbit reads the sliced G-code Orca keeps in its temporary folder, so there's nothing to set up.

### Spool tags: 3D-printed and NFC

Each spool has a permanent **tag ID** (8 letters and numbers, e.g. `GGB64MSR`). On **Spools**, click **Tag** on a spool.
There are two kinds of tag, for two jobs:

- **3D-printed tag → the profile.** A small plate with a QR code, the spool's **#number** and the filament. Scanning it
  opens the filament's profile (its settings, ready for Orca). Download the `.3mf` and print it in two colours (a
  filament per part in Orca), or one colour with hollow squares.
- **NFC tag → this spool.** Tap your phone on it (once your phone is paired with Orbit) to open that exact spool:
  - see what's left;
  - **weigh it** (type the scale reading);
  - **load it into a toolhead**, which also puts its filament in Orca's slot.

  NTAG213, 215 or 216 stickers and cards all work; the link is about 60 bytes. Three ways to write one:
  - **Android phone:** scan the QR code in the Tag window, tap **Write NFC tag**, and hold the tag to the phone
    (Chrome on Android).
  - **Any phone:** in the free **NFC Tools** app, choose **Write → Add a record → URL**, paste the link (Copy button),
    then **Write**.
  - **USB encoder:** paste the link, or load the `.ndef` file (or `.bin` tag memory). **All spools (.csv)** lists
    every spool's link for writing a batch.

No NFC yet? The **paper label** (62 × 29 mm) carries the same spool link as a QR code. The tag ID never changes, even
if you renumber the spool.

## Running low, costs and drying

- **Low filament warning:** when Orca reports a print that needs more than the loaded spool has left, a warning
  appears at the top of the app (e.g. "T2 has 40 g left, but Vase needs 65 g").
- **Cost per print:** add a price on the filament (Filaments page) or on a spool, and every print shows what its
  filament cost; spools show the total so far.
- **Drying:** each spool shows how long since it was opened or last dried, and when it's due again (PLA 30 days,
  PETG 14, TPU 7, nylon 3…), with the drying temperature and time for its material. Click **Dried** to log a dry and
  restart the countdown.
- **Running low:** the Spools page lists filaments with under 150 g (or 20% of a spool) left and no full spool
  waiting, with a **Buy more** link from the filament's store page.

## Look up settings

On a profile, **Look up settings** shows what others use for that filament, each value with its sources and a
confidence score:

- **OrcaSlicer's own filament profiles** (offline): Orca ships profiles for hundreds of brands. The app matches yours
  by brand, product name and material (silk only matches silk), prefers ones made for your printer, and counts a
  profile Orca keeps in several copies once. Only values the brand set itself count; Orca's generic defaults don't.
- **The web** (optional, needs the AI): searches "<brand> <filament> <printer> orca slicer settings", the AI reads
  the top pages, and any value not actually written on the page is dropped. Uses DuckDuckGo, or Brave Search if you
  add a free API key in the dialog (more reliable).

Each source has a weight: maker's site 1.0, Orca's profile 0.8, Printables/MakerWorld 0.6, forums 0.5, other sites
0.4; ×1.25 if it's for your printer, ×0.85 for another printer. The suggestion is the weighted middle value; the
confidence grows with how much weight agrees (up to 90%: only calibration or a real print reaches 100%). Tick the
values you want and **Use these**; they're marked **Looked up NN%** and count toward the profile's score. Your
calibrated or proven values are never changed.

## Reading calibration prints from photos

For tests whose answer is a label printed on the part (**temperature tower, flow pass 1 / pass 2 / YOLO, PA
pattern**), add a photo in the calibration step and click **Read my photo with the AI**. The AI picks the best
block using the same rules shown in the step, fills in its label, and says why and how sure it is. A label that
isn't a value the test prints, or isn't one the AI could actually read on the photo, is thrown out. Always check it
yourself before saving. Height tests (retraction, max flow, PA tower) still need calipers.

## Phone

Scan swatches with your phone and send them to the PC:

1. **Settings → Phone & plugin → Phone → Set up → Let my phone connect.** (Windows may ask about the network the first time: allow it on
   **private** networks.) A pairing QR code appears.
2. Scan it once with your phone's camera. The swatch page remembers your PC.
3. From then on, scanning a swatch with your phone shows two buttons:
   - **Already a profile? Load it into a toolhead.** Pick the toolhead (T1–T4) and the spool (or **+ new spool**),
     tap **Load in T2**, and it's done. Nothing to confirm on the PC: the toolhead and spool are set straight
     away, and Orca's filament slot changes too if the Orca plugin is running.
   - **New filament? Send it to my PC to add.** Pick the toolhead and send. A banner appears in Orbit on
     the PC: **Review** opens the swatch check (add it, install into Orca), with your phone's toolhead
     highlighted. Click it to confirm.

   You can also take a photo of a swatch on the phone page. Scanning a swatch on the PC (**Scan swatch**) has the
   same **Already a profile?** shortcut, which skips straight to picking the toolhead.

Your phone and PC must be on the same Wi-Fi with Orbit open. Only the phone page is reachable from the
network (port 8766), and only with your pairing code; **Unpair all phones** makes a new code.

**Phone says "Webpage not available" / `ERR_ADDRESS_UNREACHABLE`:** the phone can't find the PC at that address.
- **Wrong address:** a PC with a VPN, WSL, Hyper-V or VirtualBox has several addresses. In **Settings → Phone & plugin → Phone**, pick
  the one that starts like your phone's Wi-Fi address (e.g. both `192.168.50.x`), then scan the new pairing code.
- **Different network:** the phone must be on the same Wi-Fi, not mobile data or a guest network. Turn off "AP/client
  isolation" on mesh routers.
- **Firewall:** in Windows Security → Firewall → *Allow an app through firewall*, tick **Private** for Orbit,
  and make sure your Wi-Fi is a Private network in Windows.

## Orca plugin: load filaments into Orca's slots, no restart

Needs **OrcaSlicer 2.5.2 or newer**. **Settings → Phone & plugin → Orca plugin → Download the plugin**, install it from Orca's
**Plugins** dialog, and allow it to connect to `http://127.0.0.1` and run in the background when Orca asks. From
version 0.3 it **starts by itself whenever Orca opens** (from the plugin's `on_load`), so there's nothing to click.
If it ever shows as not connected, expand **Orbit Link** in Orca's Plugins dialog and click ▶. Filaments picked while
Orca was closed are loaded when it starts. Orbit tells you when the installed plugin is out of date. While it runs, choosing a toolhead in Orbit (after scanning a swatch,
or from your phone) also selects that filament in the same Orca filament slot. A filament Orca doesn't have yet is
written into your VlottizFF bundle and reloaded live. The other direction (slot changes in Orca showing here)
works without the plugin: **Printers → Link from Orca**. From version 0.4 it also reloads Orbit's sub-menus whenever
Orbit changes them, so new and edited filaments show up in Orca without a restart.

## Sharing with friends

**Friends** page:

1. Turn **File sharing on** (you share as your username, set when you first open the app).
2. **Make a friend link** and send it to one friend. When they open it (or paste it on their Friends page) with
   Orbit running, you're linked for good.
3. On any profile, **Share with a friend**. It arrives in their **Shared with you** list (and a banner) as
   **"<your username>'s <filament>"**, e.g. "Vlottiz's Giantarm PLA Silk Silver"; they choose **Add to my app** (and
   which of their printers it's for) or **Decline**. Settings, where each value came from (calibrated, proven, looked
   up…) and walls all come across, with the filament's real brand (your Orca group name isn't sent). You see
   **delivered ✓** once their app has it.

A shared filament is always its own profile, so it never changes one of theirs, even for the same filament. If you
share it again later, their "Vlottiz's …" copy is updated, but anything they calibrated or proved on it themselves
is kept.

How: the two apps talk through a relay ([ntfy.sh](https://ntfy.sh) by default: free, no account), with everything
encrypted (AES-GCM) using a key that only the two of you have, from the friend link. The relay only sees scrambled
data and a random mailbox name. If your friend's app is closed, the relay holds it for a while (12 hours on ntfy.sh)
and your app re-sends every 4 hours until their app confirms it, for up to a week. You can point both apps at your
own ntfy relay under **How it works / relay**. With sharing off, nothing is sent or fetched.

## Health check

**Settings → Health check** lists everything Orbit needs, worst first, each with a button that fixes it or takes you
there: your username, OrcaSlicer, your printer and its Orca link, the print-counting hook, the Orbit Link plugin, your
phone, backups, updates, NASA backgrounds, the AI helper, and toolheads with no spool picked. When something needs
looking at, a small number shows next to **Settings** in the top bar.

## If it freezes or crashes

- **Clicking inside Orbit's black window** used to pause the whole app until you pressed a key
  (a Windows console setting called QuickEdit). The app now turns that off for its window.
- **Crash details** go to `crash.log` in your data folder (`%LOCALAPPDATA%\Orbit` on Windows). That includes
  crashes that close the window. Send that file in with a bug report.

## Background: Hubble and Webb pictures from NASA
**Settings → Background** shows galaxies, nebulae, star clusters and deep fields from the Hubble and Webb space
telescopes, from NASA's public image library (no account needed). Orbit runs several searches once a day and keeps up to
240 pictures; ones it has shown are saved, so they work offline. Photos of telescope hardware, launches and talks are
left out (NASA's captions for those mention galaxies too).

- **Pictures to use:** deep space (Hubble and Webb), rocket launches (SpaceX Falcon 9, Falcon Heavy, Dragon, Starship),
  or both. The gallery can show each kind on its own.
- **Random** or **Random favourites**, changing each time Orbit starts or every 5 min, 10 min, 30 min, 1 h, 5 h or 24 h
  of real time (the clock keeps running while Orbit is closed). **Shuffle** (bottom left) picks another now.
- **Favourites:** tap the heart on any picture in the gallery; the **Favourites** filter shows just those.
- **One picture** (click it in the gallery) or **Plain stars**.
- **View picture** (bottom left, next to the credit) hides Orbit so you can see the whole picture; click anywhere,
  press Esc or **Back to Orbit** to return. The credit links to the picture on images.nasa.gov.
- Over a photo, cards and text get a darker backing so everything stays readable, even on bright pictures.
- **Reduce effects** (top of the page): solid panels instead of frosted glass, and nothing animates. Easier on older
  graphics cards and laptop batteries. Orbit also stops its live camera pictures while it's minimised or in the tray,
  and its timers wait until you're back, so it uses next to nothing while idle.

## Backups

**Automatic backups:** while Orbit runs, it makes a backup every day (kept for 7 days) and one every week (kept for
14 days), so you can always go back to any of the last 7 days, or up to two weeks. They're in the `backups` folder
inside your data folder, and listed under **Settings → Backups**, each with a **restore** button. Restoring keeps
a safety copy of your current data first.

**Settings → Backups**:

- **Snapshot Orca presets:** stores a copy of every user filament preset in Orca. Only changed files are saved again.
  **Snapshots** lists them (20 a page), newest first, each with **download**. Orbit also takes one before it changes or
  removes a preset file. Old ones are cleared by themselves: Orbit keeps the newest 10 of each preset, and everything
  from the last 30 days.
- **Download backup:** one zip with your whole log, profiles, history and photos. **Restore backup** puts it back and saves a safety copy of the current data first.
- **All profiles as Orca .json:** a zip of ready-to-import presets.

## Roadmap

- Look up community settings online and fold them into the confidence score
- Suggest calibration readings from photos of the test print
- Per-toolhead profiles for the U1

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Code layout: `forge/materials.py` (material defaults), `forge/tuning.py` (layering and confidence), `forge/klipper.py` (printer.cfg parser), `forge/calibration.py` (calibration maths), `forge/orca.py` (preset read/write), `forge/app.py` (API), `forge/static/` (UI).
