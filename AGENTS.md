# Legion Go 2 Controller

Decky plugin for the Lenovo Legion Go 2 on Bazzite. It uses InputPlumber for gyro routing and button mappings, an optional OpenGamepadUI (OGUI) extension for virtual controller selection, and Steam's LED manager or the `hid-lenovo-go` driver for the joystick rings.

## Build and package

```sh
npm ci --legacy-peer-deps
npx tsc --noEmit
npm run build
python3 package_release.py
```

The installable archive is `build/LegionGo2Controller-v<VERSION>.zip`. Keep the version in `package.json`, `package-lock.json`, and the Quick Access Menu footer in sync. Preserve the `LegionGo2GyroSelector` archive directory so upgrades keep existing settings.

## Code and validation

- `src/` contains the Decky interface and translations. Update English, French, German and Spanish together when changing user-facing text.
- `backend/` contains the Python sources. The packaging script places them at the plugin archive root so Decky can load `main.py` and its sibling modules.
- `backend/handle_gyro.py` selects physical motion sensors through the Lenovo HID driver. `backend/main.py` supervises the native button worker in `backend/relay.py`, and `backend/profile_route.py` handles temporary InputPlumber profiles and recovery. Preserve restoration after shutdown, unload and failed startup. Avoid changes to Bazzite's packages or installed services.
- `backend/ogui_bridge.py` and `ogui-extension/` manage the saved virtual controller and CPU Boost. Preserve per-game OGUI overrides and verify the actual target separately.
- For changes to the gyro or controller lifecycle, test the three native gyro modes, the three supported targets, attaching and detaching the controllers, suspend and resume, switching to Desktop Mode and back, and reboot. Check that the selected mode and mappings survive and that DualSense Edge regains the selected gyro mode after leaving Xbox One Elite. For DSU changes, check the right-only stream and UDP port release after closing the active game or uninstalling.
- For RGB changes, check synchronization in both directions between Steam and Decky and verify recovery after suspend. For performance claims, record the test duration, the gyro mode, whether the panel was open, and whether CPU figures include child processes.
- For game profiles, test a Steam game and a non-Steam shortcut, closing a game with Decky closed, and restoration when switching to a game without a profile. Check that the OGUI global controller and Decky global gyro and buttons persist independently from the game profile.
- For fan changes, run `python3 -m unittest discover -s tests`. On the Legion, check temperature and RPM readback, power-mode switching, wake recovery and firmware handoff on disable and unload. Use only one fan controller during hardware tests.

## Delivery

Transfer test ZIPs to the maintainer's Legion when it is available over the configured SSH connection. Verify the SHA-256 after transfer and keep local connection details and credentials out of the repository. Publish a GitHub release when the maintainer asks. Verify that the tag matches the build sources and the attached ZIP matches the tested archive.

Include both links below in every GitHub release and prerelease description. Always use `main` for the guides, even when publishing from a version tag. Verify both URLs in the published description.

[English guide](https://github.com/Fing3rSalad/legion-go-2-controller/blob/main/README.md) · [Guide en français](https://github.com/Fing3rSalad/legion-go-2-controller/blob/main/README.fr.md)
