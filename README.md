![Legion Go 2 Controller — Decky plugin for Bazzite](docs/legion-go-2-controller-banner.svg)

[![Downloads on GitHub (latest release)](https://img.shields.io/github/downloads/Fing3rSalad/legion-go-2-controller/latest/total?label=Downloads%20%28latest%20release%29&logo=github)](https://github.com/Fing3rSalad/legion-go-2-controller/releases/latest)

[Français](README.fr.md)

Decky plugin for the Lenovo Legion Go 2 on Bazzite, accessible from Steam’s Quick Access Menu.

The plugin follows Steam’s display language. It includes English, French, German and Spanish, with English as the fallback.

> [!WARNING]
> **InputPlumber 0.86.0 on Bazzite can reverse yaw with the Steam Deck virtual controller (`deck-uhid`).**
>
> - Select **DualSense Edge** in Legion Go 2 Controller to keep the default Steam Input gyro settings.
> - To keep the Steam Deck target, open the affected game's **Steam Input → Gyro** settings. Enable **Invert X** and set **Roll Influence** to **−100%**. This workaround is saved per game.
>
> **DSU gyro is unaffected.** A synchronized capture points to the Steam Input gyro-to-stick conversion. The HID report shows the expected yaw direction, while the virtual right stick moves in the opposite direction. [Valve Steam Input report (#14040)](https://github.com/ValveSoftware/steam-for-linux/issues/14040) · [InputPlumber report (#844)](https://github.com/ShadowBlip/InputPlumber/issues/844)

## Features

| Feature | What it does |
| :--- | :--- |
| **[Virtual controller](#controls)** | Switch between Xbox One Elite, DualSense Edge and Steam Deck with or without the OpenGamepadUI overlay. |
| **[CPU Boost](#cpu-boost)** | Disable CPU Boost globally or set it per game. Works with or without OGUI. |
| **[Battery protection](#battery-protection)** | Limit charging to 80% using the Lenovo Legion Go 2 conservation mode. |
| **[Gyro settings and tester](#controls)** | Choose Left, Right or Both. Test motion in a live 3D preview with Steam Deck or DualSense Edge. |
| **[DSU Gyro Server](#dsu-gyro-server)** | Share Legion Go 2 motion data with local apps that support DSU/Cemuhook. |
| **[Additional buttons](#controls)** | Select Desktop, Page, M1 or M2 on a four-position slider and choose its action. |
| **[Vibration](#controls)** | Set controller vibration intensity, test it, and switch touchpad haptics independently. |
| **[FPS mouse mode](#controls)** | Set the right controller’s sensitivity to 500, 800, 1,200 or 1,800 DPI. |
| **[Joystick RGB](#controls)** | Adjust effects, brightness, and applicable color and speed. Sync with Steam Personalization when available. |
| **[Fan control](#fan-control)** | Legion Go 2 only. Set a fixed speed, a shared curve, or separate curves for each firmware power mode. |
| **[Double input fix](#hide-the-duplicate-generic-x-box-pad)** | Hide the duplicate **Generic X-Box pad** in Steam to prevent extra players or double inputs in local multiplayer. |
| **[Per-game profiles](#game-profiles)** | Save the virtual controller, gyro source, DSU toggle, button mappings, vibration and CPU settings per game. Global settings return when the game closes. |
| **[Controller batteries](#controller-batteries)** | See the charge level of each detached controller when opening the panel. |
| **[Diagnostic log](#diagnostic-log)** | Save a support report directly to Downloads from Modules. |

### Steam Input gyro aiming

In the game’s Steam Input controller layout, set the horizontal gyro axis according to how you hold the controllers:

- **Yaw + Roll** when the controllers move together, either attached to the console or joined by a plastic grip.
- **Roll only** in split mode, with one controller in each hand like Joy-Cons.

These settings were tested in **Roboquest** on the Legion Go 2. Decky selects the active gyro sensors and Steam Input controls how their motion affects aiming.

<p align="center">
  <a href="docs/screenshots/gyro-tester.png?raw=true"><img src="docs/screenshots/gyro-tester.png" alt="Live 3D gyroscope test with the physical sensors selected" width="56%"></a>
</p>

## Requirements

- **Lenovo Legion Go 2** running **Bazzite**.
- **Experimental support** for the **Lenovo Legion Go 1** running **Bazzite** with **Legion Go 2 controllers**. Fan control and battery protection are available on the Legion Go 2.
- **Decky Loader** and Bazzite’s **InputPlumber** setup.
- With **OpenGamepadUI (OGUI)** enabled, install its extension for controller selection and CPU Boost. With OGUI disabled, Decky uses InputPlumber and Linux directly.

The plugin is designed for Bazzite. SteamOS, CachyOS, and other distributions are unsupported, and some features may be unavailable on them.

## Install

1. Download the `LegionGo2Controller-*.zip` asset from [GitHub Releases](https://github.com/Fing3rSalad/legion-go-2-controller/releases).
2. In Steam Gaming Mode, open Decky. Enable **Developer Mode** and choose **Install Plugin from ZIP** in the **Developer** menu. Select the downloaded ZIP.
3. If the OGUI overlay is enabled, select **Install OGUI extension** and then **Restart Steam** to switch controllers from Decky. Confirm after closing any open games. If you disabled the overlay in Bazzite Portal, reboot to use **Direct control via InputPlumber** automatically.

If you installed an earlier test build named **Legion Go 2 Gyro Selector**, uninstall that entry first. The current build reads the existing settings.

For updates, select the version button at the bottom of the plugin to check for a newer stable release and read its GitHub release notes. Choose **Download** to save the ZIP after SHA-256 verification, then install it through Decky’s **Developer** menu as in step 2.

## Quick Access Menu

By default, open **Legion Go 2 Controller** from the **Decky** tab in Steam’s Quick Access Menu. If you prefer a dedicated tab, install Quick Tab and pin **Legion Go 2 Controller** from its list of installed plugins. [Quick Tab on GitHub](https://github.com/moi952/decky-quick-tab)

<p align="center">
  <a href="docs/screenshots/controller-and-gyro.png?raw=true"><img src="docs/screenshots/controller-and-gyro.png" alt="Virtual controller, gyroscope source and DSU server" width="34%"></a>
  <a href="docs/screenshots/buttons-and-vibration.png?raw=true"><img src="docs/screenshots/buttons-and-vibration.png" alt="Additional button mapping, vibration and touchpad haptics" width="30%"></a>
  <a href="docs/screenshots/fps-and-rgb.png?raw=true"><img src="docs/screenshots/fps-and-rgb.png" alt="FPS mouse sensitivity and joystick RGB lighting" width="31%"></a>
</p>

## Controls

On Bazzite, the first switch under **System settings → Module selection** controls the OGUI overlay in Game Mode, just like Bazzite Portal. Reboot the console to apply the change or toggle again before rebooting to cancel. Steam menus and Decky remain available. This switch is hidden on SteamOS.

The main panel keeps the virtual controller, gyroscope, DSU toggle and additional button mappings within reach. Expand **Controller settings** for vibration, FPS mouse mode and joystick RGB. Expand **System settings** for CPU Boost, battery protection, fan control and module selection.

Open **System settings → Module selection** to hide and disable individual modules. Your settings are retained for re-enabling a module. Disabling **Per-game profiles** immediately restores the enabled modules’ global settings. Disabling **Fan control** returns control to the firmware. After toggling **Double input fix**, use **Restart Steam** when prompted to apply the change.

<p align="center">
  <a href="docs/screenshots/system-settings.png?raw=true"><img src="docs/screenshots/system-settings.png" alt="System settings for CPU Boost, battery protection, fan control and modules" width="27%"></a>
  <a href="docs/screenshots/modules.png?raw=true"><img src="docs/screenshots/modules.png" alt="Module selection and individual on/off switches" width="57%"></a>
</p>

- **Virtual controller** switches between Xbox One Elite, DualSense Edge and Steam Deck. Xbox One Elite has no native gyro. With OGUI enabled, the extension saves the global selection and OGUI game profiles can override it. With the overlay disabled, Decky saves a separate global choice and restores it when you leave a game profile. Turn off FPS mode before changing controllers.
- **Gyroscope** offers Left, Right and Both. **Both** restores the original Lenovo driver settings. InputPlumber sends motion to the virtual controller. The global gyro choice is restored automatically at startup.
- **Gyroscope test** sits under the DSU control in **Gyroscope** with Steam Deck and DualSense Edge. The 3D preview and its motion bars show readings from the selected physical sensors.
- In **Additional buttons** on the main panel, use the four-position slider to select Desktop or Page on the left controller, or M1 or M2 on the right. The **Action** menu shows the selected button’s current mapping. Choose a keyboard key (F1–F12, Insert, End, Esc, Tab, or Enter), a left, right, or middle mouse click, or **Steam keyboard** to open it in-game. Select **Default** to restore the original action. By default, Page opens OGUI. **Guide + B** also opens it.
- **Joystick RGB** shares the effect, brightness, and applicable color and speed settings with Steam’s Personalization menu when the Steam LED manager is available. Choose Solid, Breathing, Chroma, or Rainbow. The plugin uses `hid-lenovo-go` to restore the previous brightness if it drops to zero during resume.
- **Vibration** exposes the Lenovo driver’s controller intensity and a separate switch for touchpad haptics. **Test vibration** sends a short effect to the physical controller if controller vibration is enabled.
- **FPS mouse mode** sets the right controller’s sensitivity using the DPI steps reported by the Lenovo driver. The setting is shared across games and applies when the physical FPS switch is on.
- **Fan control** offers a fixed speed, a shared curve, or separate curves for each firmware power mode.
- **Duplicate controller filtering** automatically hides the Legion Go 2’s **Generic X-Box pad** entry in Steam. The selected virtual controller remains available.

Choose **Left** or **Right** when aiming with one detached controller. You have more freedom to rotate it in one hand, and moving the other controller won’t affect your aim. Choose **Both** when the controllers are attached and move together.

Uninstalling the Decky plugin removes its OGUI extension and restores the original gyro sensor settings. If the controllers are off, a temporary task retries when they reconnect during the current boot. OGUI keeps the last global virtual controller setting.

## Controller batteries

At the top of the panel, **Controller batteries** shows a drawing and the remaining charge for each detached controller that is powered on. The plugin reads the levels when you open the panel.

## Diagnostic log

The plugin keeps the latest 80 transitions in memory. To check a return to global settings, look for the game exit (`steam`), the expected controller (`target.expected`) and confirmation from InputPlumber. A delayed confirmation appears as `target.confirmed_late`. Times are in milliseconds since plugin startup, excluding suspend. Counters separate incoming signals from supervisor wake-ups because a single wake-up can handle several signals. Export the report before reloading Decky.

Open **System settings → Module selection** and choose **Save log to Downloads** to create a diagnostic text file you can attach to a GitHub issue. It includes system and driver versions, the active virtual controller, physical gyro states, DSU status, the Steam controller filter, fan control ownership, and recent plugin messages.

The first section checks system Python, libraries, Lenovo interfaces, InputPlumber methods and the Steam context at export time. File presence does not prove write access. The full report may include game IDs and error messages. Review it before sharing privately. Nothing is uploaded automatically.

To check a Legion Go 2 on SteamOS without installing the plugin, extract only `diagnostics.py` from the ZIP. In Desktop Mode, open a terminal in its folder and run `python3 -IB diagnostics.py` without sudo. This saves only the compatibility section to Downloads. Some Game Mode interfaces may be unavailable in Desktop Mode.

## DSU Gyro Server

1. Turn on **DSU Gyro Server** in Decky and select **Install DSU server** the first time.
2. In your game or emulator’s DSU/Cemuhook settings, enter host `127.0.0.1` and UDP port `26760`.

The server reads the right controller’s gyroscope and accelerometer. Selecting **Left** for native gyro turns the DSU switch off and disables it. Switching back to **Right** or **Both** restores the saved DSU setting. Decky displays **Right gyro unavailable** when the enabled server cannot read the right sensor.

The toggle is saved globally or in the active game profile. Closing a game restores the global setting. Uninstalling from Decky stops the server, frees the UDP port and removes the bundled executable. A short deferred cleanup removes the installation marker once Decky has removed the plugin folder.

The server is based on [LegionGoGyroDSU](https://github.com/Sooly890/LegionGoGyroDSU)
by Sooly. The bundled read-only fork, tested on Legion Go 2 controllers,
includes its corresponding source and license notices in `vendor/gyro-dsu`.

## Hide the duplicate Generic X-Box pad

The filter changes Steam’s controller ignore list. The physical controls keep working through InputPlumber and the selected virtual controller remains visible in Steam. If the filter is pending after installation, reinstallation or an update, use **Restart Steam** at the top of the plugin. The button for the filter disappears once both entries are present.

After uninstalling, restart Steam to remove the filter entries added by the plugin. Existing entries are preserved.

## Fan control

Fan control is off by default. In **System settings**, turn on **Fan control** and open **Fan settings**. There, choose a fixed speed or edit a shared curve or separate curves for the four firmware power modes. Curve settings include stepped or interpolated speeds and smoothing. Select **Apply** to save changes. Use one fan-control utility at a time.

<p align="center">
  <a href="docs/screenshots/fan-settings.png?raw=true"><img src="docs/screenshots/fan-settings.png" alt="Fan speed, temperature and part of the fan curve for Performance mode" width="56%"></a>
</p>

Turning the switch off returns control to the firmware. A temporary task also returns control to the firmware when Decky stops the plugin during uninstall, an update or a normal shutdown.

## Game profiles

**Steam overlay protection** is built into Legion Go 2 Controller in Game Mode. If you have the standalone Steam Overlay Guard plugin, uninstall it before using this feature. Enable a game profile and select DualSense Edge or Xbox One Elite. Once the target is active, turn on protection below the controller selector. It defaults to off for each game. Disabling it in **Modules** stops the relay and keeps your preferences.

Use it when Steam Input is disabled and the game responds to navigation in the Steam menu or Quick Access Menu. It does not check or change Steam Input. Steam Deck mode always bypasses protection. The opening button press can still reach the game, and an input may slip through during wake. Motion sensors remain available.

> [!WARNING]
> **Configure per-game profiles in Decky and keep the global profile in OpenGamepadUI (OGUI).** An OGUI game profile can override the virtual controller and button mappings you select in the plugin.
>
> In Game Mode, OGUI automatically saves changes when you leave its controller settings. Even if the overlay shows the current game, switching controllers can change the global setting. To limit the change to the current game, enable **Use a game profile** in Decky.

Launch a Steam game or a non-Steam shortcut from Steam and turn on **Use a game profile**. The first activation starts with the current settings. Changes to the virtual controller, gyro, DSU toggle or additional buttons are saved immediately for that game. Turn the switch off or close the game to restore the global settings. A disabled profile keeps its settings for the next time it is enabled. RGB, fan and battery protection settings are global.

When several games are open, the plugin uses the global settings and pauses editing until one game remains. Game profiles work in both controller modes.

The **Vibration** section uses the same controls for global settings and game profiles. If a game profile is active, changes are saved immediately for that game. A game profile follows the global settings for controls you haven’t changed there. Any global vibration settings you set in Decky are reapplied at startup.

When you close a game, the controllers may briefly vibrate as the plugin restores global vibration settings that differ from the game profile.

## CPU Boost

**Disable CPU Boost** appears in **System settings** and is off by default. It saves the global setting outside a game profile or the choice for the active game. The global setting resumes when the game closes and is reapplied at startup.

With OGUI enabled, CPU Boost control requires OpenGamepadUI extension **0.1.12**. After installing or updating the extension, use **Restart Steam** when prompted. The extension applies Boost changes without reapplying the TDP, SMT or active CPU core count.

Without OGUI, Decky uses the Linux CPUFreq boost switch when available. It verifies changes, checks again on wake and restores the previous state when the last override ends or the module is disabled.

If another tool manages Boost, turn off **CPU Boost control** in **System settings → Module selection** to release both global and game overrides. Your preferences are saved for when you re-enable the module, and the extension remains available for virtual controller selection.

## Battery protection

Open **System settings → Battery protection** on a Legion Go 2 with Lenovo charge-mode support. The switch enables the firmware’s conservation mode. In testing, charging stopped at 80% with the charger connected. Connecting the charger near 80% can leave the battery idle until its charge falls further.

Turn the switch off to allow standard charging above 80%. The setting is global and persisted across a reboot in testing. The firmware retains the selected mode if you uninstall the plugin.

## Compatibility and feedback

Tested on a Lenovo Legion Go 2 running Bazzite, InputPlumber 0.84, Decky 3.3.1 and OpenGamepadUI 0.46.1. The plugin uses Decky’s root flag to configure the physical motion sensors through the Lenovo HID driver and apply button mappings through InputPlumber.

For a bug or suggestion, [open an issue](../../issues/new/choose). For a gyro bug, include the virtual controller, gyro source, whether the controllers were attached, and the Steam Input setting for the game.

## Credits

OpenAI Codex wrote the plugin code. Fing3rSalad defined the features, guided development, tested the plugin on his Legion Go 2, and maintains this repository.

The fan controller uses GPLv3 code from [LeGo2 Fan Control](https://github.com/Rodpad/LeGo2-Fan-Control) by Luke Cama (Rodpad) and the [codingadventures fork](https://github.com/codingadventures/LeGo2-Fan-Control/tree/fe4c2023287856720f0c6c57dd73e866c7292a32). Undervoltologist contributed to reverse-engineering the embedded controller. The integrated version adapts lifecycle management, wake detection and thermal protection.

Joystick RGB resume handling was adapted from [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion), whose lighting implementation credits [HueSync](https://github.com/honjow/HueSync). Their notices are included in [LICENSE.LEGIONGO2COMPANION](licenses/LICENSE.LEGIONGO2COMPANION) and [LICENSE.HUESYNC](licenses/LICENSE.HUESYNC).

The combined plugin is distributed under [GPLv3](LICENSE). The [original MIT notice](licenses/LICENSE.MIT) and third-party notices are in [`licenses/`](licenses/). The installable archive contains these notices, the corresponding sources and the build scripts.

The force-feedback test was adapted from [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion/blob/402bc13ca2427c87b9ec77547c43fab13a363580/vibration_backend.py) by Rayek. The inherited vibration code credits piyush-tyagi-13 and M4ttiA. The notices are included in [LICENSE.LEGIONGO2COMPANION](licenses/LICENSE.LEGIONGO2COMPANION) and [LICENSE.VIBRATION-MIT](licenses/LICENSE.VIBRATION-MIT).

## Build

```sh
npm ci --legacy-peer-deps
npm run build
python3 package_release.py
```

The Python sources are in [`backend/`](backend/). The installable archive appears in `build/` and places `main.py` and its sibling modules at the plugin root for Decky.

The gyro decoder uses HID offsets documented by [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion).
