# Legion Go 2 Controller

[Français](README.fr.md)

Decky plugin for the Lenovo Legion Go 2 on Bazzite. It lets you choose which physical gyro drives motion input, switch the virtual controller, remap the two buttons on the left controller, and adjust the joystick ring lighting.

<p>
  <img src="docs/capturetop.jpg" alt="Legion Go 2 Controller in Steam’s Quick Access Menu, showing the virtual controller and gyroscope settings" width="47%">
  <img src="docs/capturebottom.jpg" alt="Legion Go 2 Controller in Steam’s Quick Access Menu, showing the left controller buttons and joystick RGB settings" width="47%">
</p>

## Requirements

- Lenovo Legion Go 2 running **Bazzite** with **Decky Loader** and Bazzite’s **InputPlumber** setup.
- **OpenGamepadUI (OGUI)** for virtual controller switching. Install the plugin’s optional OGUI extension to switch controllers from Decky.

The plugin is designed for Bazzite with OpenGamepadUI. SteamOS, CachyOS, and other distributions are unsupported, and some features may be unavailable on them.

## Install

1. Download the `LegionGo2Controller-*.zip` asset from [GitHub Releases](https://github.com/Fing3rSalad/legion-go-2-controller/releases).
2. In Steam Gaming Mode, open Decky. Enable **Developer Mode** and choose **Install Plugin from ZIP** in the **Developer** menu. Select the downloaded ZIP.
3. Open **Legion Go 2 Controller** and select **Default**, **Right**, **Left**, or **Both** in the gyroscope section.
4. To change the virtual controller in Decky, select **Install OGUI extension** and then **Restart Steam**. Confirm after closing any open games.

The plugin follows Steam’s display language. It includes English, French, German and Spanish, with English as the fallback.

If you installed an earlier test build named **Legion Go 2 Gyro Selector**, uninstall that entry first. The current build reads the existing settings.

## Controls

- **Virtual controller** switches between Xbox One Elite, DualSense Edge and Steam Deck. The optional OpenGamepadUI extension saves the global selection. Game-specific OGUI profiles can override it. Xbox One Elite has no gyro.
- **Gyroscope** offers Default, Right, Left and Both. The plugin selects the motion sensors through the Lenovo HID driver, and InputPlumber sends motion to the virtual controller. The global gyro choice is restored automatically at startup.
- **Test gyroscopes** is available through **Gyroscope → Test** with Steam Deck and DualSense Edge. The 3D preview and its motion bars show readings from the selected physical sensors.
- **Left controller buttons** can be mapped to F1–F12, Insert, End, Esc and Tab. The default lower button opens OGUI. **Guide + B** also opens it.
- **Joystick RGB** shares the effect, brightness, and applicable color and speed settings with Steam’s Personalization menu when the Steam LED manager is available. Choose Solid, Breathing, Chroma, or Rainbow. The plugin uses `hid-lenovo-go` to restore the previous brightness if it drops to zero during resume.

Uninstalling the Decky plugin removes its OGUI extension and restores the original gyro sensor settings. If the controllers are off, a temporary task retries when they reconnect during the current boot. OGUI keeps the last global virtual controller setting.

The plugin also adds the physical Legion Go 2 controller to Steam’s ignore list to prevent duplicate players in local multiplayer. If the filter is pending, use **Restart Steam** at the top of the plugin. After uninstalling, restart Steam to remove the entries added by the plugin. Existing entries are preserved.

## Game profiles

Launch a Steam game or a non-Steam shortcut from Steam and turn on **Use a game profile**. The first activation starts with the current settings. Changes to the virtual controller, gyro or left buttons are saved immediately for that game. Turn the switch off or close the game to restore the global settings. A disabled profile keeps its settings for the next time it is enabled. RGB and fan settings are global.

When several games are open, the plugin uses the global settings and pauses editing until one game remains. The virtual controller setting uses the OpenGamepadUI extension. OpenGamepadUI’s own game-specific controller override takes precedence when present.

## Compatibility and feedback

Tested on a Lenovo Legion Go 2 running Bazzite, InputPlumber 0.84, Decky 3.3.1 and OpenGamepadUI 0.46.1. The plugin uses Decky’s root flag to configure the physical motion sensors through the Lenovo HID driver and apply button mappings through InputPlumber.

For a bug or suggestion, [open an issue](../../issues/new/choose). For a gyro bug, include the virtual controller, gyro source, whether the controllers were attached, and the Steam Input setting for the game.

## Credits

OpenAI Codex wrote the plugin code. Fing3rSalad defined the features, guided development, tested the plugin on his Legion Go 2, and maintains this repository.

## Build

```sh
npm ci --legacy-peer-deps
npm run build
python3 package_release.py
```

The installable archive appears in `build/`. The gyro decoder uses HID offsets documented by [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion).

## Fan control

Fan control is off by default. From **Fan → Fan control → Fan settings**, edit the shared curve or assign curves to the four firmware power modes. Choose stepped or interpolated curves, smoothing, or a fixed speed. Changes take effect when you select **Apply**. Use one fan-control utility at a time. Turning the switch off returns control to the firmware.

The fan controller uses GPLv3 code from [LeGo2 Fan Control](https://github.com/Rodpad/LeGo2-Fan-Control) by Luke Cama (Rodpad) and the [codingadventures fork](https://github.com/codingadventures/LeGo2-Fan-Control/tree/fe4c2023287856720f0c6c57dd73e866c7292a32). Undervoltologist contributed to reverse-engineering the embedded controller. The integrated version adapts lifecycle management, wake detection and thermal protection.

The combined plugin is distributed under [GPLv3](LICENSE). The [original MIT notice](LICENSE.MIT) and the existing third-party license notices are included. The installable archive contains the corresponding sources and build scripts.

Joystick RGB resume handling was adapted from [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion), whose lighting implementation credits [HueSync](https://github.com/honjow/HueSync). Their notices are included in [LICENSE.LEGIONGO2COMPANION](LICENSE.LEGIONGO2COMPANION) and [LICENSE.HUESYNC](LICENSE.HUESYNC).
