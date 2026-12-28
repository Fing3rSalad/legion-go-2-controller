extends Plugin

const PROTOCOL := 1
const EXTENSION_VERSION := "0.1.18"
const CpuBoost := preload("cpu_boost.gd")
const PLUGIN_ID := "legion-gyro-ogui"
const ARCHIVE := "user://plugins/legion-gyro-ogui.zip"
const TARGET_JOURNAL := "user://plugins/legion-gyro-ogui-target.json"
const TARGETS := ["xbox-elite", "ds5-edge", "deck-uhid", "hori-steam"]
const TARGET_KEY := "gamepad_profile_target"
const BUTTON_REQUEST := "/run/legion-go-2-buttons.json"
const DEFAULT_PROFILE := "user://data/gamepad/profiles/global_default_overlay.json"
const BUTTON_PROFILE := "user://plugins/legion-gyro-buttons.json"
const PROFILE_KEY := "gamepad_profile"
var _button_pid := 0
var _button_name := ""
var _button_target := ""
var _rejected_copy := ""
const GAMEPAD_SETTINGS_SCRIPT := "res://core/ui/card_ui/gamepad/gamepad_settings.gd"
const EDITOR_STATE := "res://assets/state/states/gamepad_settings.tres"

var _settings: SettingsManager
var _launcher: LaunchManager
var _input_plumber: InputPlumberInstance
var _directory: String
var _session: String
var _last_request := ""
var _temporary := ""
var _expected_target := ""
var _owner := 0
var _fallback := ""
var _original: Variant = null
var _recorded_targets: Array = []
var _composite_name := "Lenovo Legion Go 2"
var _cpu := CpuBoost.new()
var _last_suspend_offset := 0.0
var _remove_at := 0


func _ready() -> void:
	var runtime_dir := OS.get_environment("XDG_RUNTIME_DIR")
	if runtime_dir.is_empty():
		return
	_directory = runtime_dir.path_join(PLUGIN_ID)
	if DirAccess.make_dir_recursive_absolute(_directory) != OK:
		return
	_settings = load("res://core/global/settings_manager.tres") as SettingsManager
	_launcher = load("res://core/global/launch_manager.tres") as LaunchManager
	_input_plumber = load("res://core/systems/input/input_plumber.tres") as InputPlumberInstance
	if not _settings or not _launcher or not _input_plumber:
		return
	var product_name := FileAccess.open("/sys/class/dmi/id/product_name", FileAccess.READ)
	if product_name and product_name.get_as_text().strip_edges() == "83E1":
		_composite_name = "Lenovo Legion Go"
	_session = Crypto.new().generate_random_bytes(16).hex_encode()
	_cpu.setup(_directory, _launcher, _read_path, _write_path, get_tree())
	_last_suspend_offset = _suspend_offset()
	_release_buttons()
	_settings.setting_changed.connect(_protect_saved_profile)
	_input_plumber.composite_device_added.connect(_check_devices)
	_recover_target()
	_sync_startup_target.call_deferred()
	var timer := Timer.new()
	# Share the required liveness heartbeat with file mailbox delivery.
	timer.wait_time = 1.0
	timer.process_mode = Node.PROCESS_MODE_ALWAYS
	add_child(timer)
	timer.timeout.connect(_poll)
	timer.start()
	_poll(true)
	_notify_controller()


func _notify_controller() -> void:
	_write_path(_directory + "-controller.json", {"session": _session})


func _poll(starting := false) -> void:
	if not FileAccess.file_exists(ARCHIVE):
		_release_buttons()
		var now := Time.get_ticks_msec()
		if _remove_at == 0:
			_remove_at = now + 60000
		if not _cpu.release() and now < _remove_at:
			return
		_restore()
		var loader := load("res://core/global/plugin_loader.tres") as PluginLoader
		loader.unload_plugin.call_deferred(PLUGIN_ID)
		return
	var offset := _suspend_offset()
	var resumed := offset - _last_suspend_offset > 0.5
	_cpu.poll(resumed)
	_last_suspend_offset = offset
	if resumed:
		_notify_controller()
	var request := _read_request()
	var id: String = str(request.get("id", ""))
	var target: Variant = request.get("target")
	var expiry: Variant = request.get("until")
	var owner_value: Variant = request.get("owner")
	var backend_pid := int(owner_value) if owner_value is float or owner_value is int else 0
	if (request.get("version") == PROTOCOL and request.get("session") == _session
			and id.length() == 32 and id != _last_request
			and (target in TARGETS or (backend_pid > 0 and target == ""))
			and (expiry is float or expiry is int)):
		var remaining: float = expiry - Time.get_unix_time_from_system()
		if remaining > 0 and remaining <= 6:
			_last_request = id
			_expected_target = ""
			var result := _set_temporary(target, backend_pid, str(request.get("fallback", ""))) if backend_pid > 0 else _apply(target)
			_write("reply", {"version": PROTOCOL, "session": _session, "id": id, "result": result,
				"expected": _expected_target})
	if _owner > 0 and not DirAccess.dir_exists_absolute("/proc/" + str(_owner)):
		_restore()
	# PluginLoader runs before the editor connects its signals. Wait for the
	# first existing heartbeat so startup cannot blacklist a valid relay.
	if not starting:
		_sync_buttons()
	var preferred: Variant = _settings.get_value("input", TARGET_KEY, "") if _temporary.is_empty() else _original
	_write("status", {"version": PROTOCOL, "extension": EXTENSION_VERSION, "session": _session,
		"tick": Time.get_unix_time_from_system(),
		"preferred": preferred if preferred != null else "",
		"temporary": _temporary, "cpu": _cpu.status()})


func _exit_tree() -> void:
	if _settings and _input_plumber:
		_release_buttons()
	_cpu.release(true)


func _check_devices(device: CompositeDevice) -> void:
	if device.name != _composite_name or _input_plumber.get_composite_devices().size() > 1:
		_release_buttons()


func _editors(state: State) -> Array[Control]:
	var editors: Array[Control] = []
	for connection in state.state_entered.get_connections():
		var handler: Callable = connection["callable"]
		var editor := handler.get_object() as Control
		if not editor or handler.get_method() != &"_on_state_entered":
			continue
		var script := editor.get_script() as Script
		if script and script.resource_path == GAMEPAD_SETTINGS_SCRIPT:
			editors.append(editor)
	return editors


func _guard_editor() -> bool:
	# Connect after OGUI's synchronous loader, before the user can edit anything.
	# Without a known editor lifecycle, leave the relay in charge.
	var state := load(EDITOR_STATE) as State
	if not state or _editors(state).is_empty():
		return false
	if state.state_entered.is_connected(_edit_original):
		state.state_entered.disconnect(_edit_original)
	return state.state_entered.connect(_edit_original) == OK


func _edit_original(_from: State) -> void:
	# GamepadSettings saves its profile object on exit, even for target-only
	# changes. Give it a fresh editable original, never the runtime mappings.
	if _button_name.is_empty():
		return
	var state := load(EDITOR_STATE) as State
	for editor in _editors(state):
		var profile := editor.get("profile") as InputPlumberProfile
		if profile and profile.name == _button_name:
			var original := InputPlumberProfile.load(DEFAULT_PROFILE)
			editor.set("profile", original)
			if original:
				editor.call("_update_mapping_elements")
			else:
				push_warning("OGUI global profile unavailable, skipping editor save")


func _protect_saved_profile(_section := "", _key := "", _value: Variant = null) -> void:
	# SettingsManager saves the entire config before emitting setting_changed.
	# Repair the disk copy only, without persisting other temporary overrides.
	if _button_pid == 0 and not _section.is_empty():
		return
	var saved := ConfigFile.new()
	if saved.load(_settings.settings_file) == OK and saved.get_value("input", PROFILE_KEY, "") == BUTTON_PROFILE:
		saved.set_value("input", PROFILE_KEY, DEFAULT_PROFILE)
		if saved.save(_settings.settings_file) != OK:
			push_warning("Unable to restore the saved OGUI profile path")


func _release_buttons() -> void:
	if _settings.get_value("input", PROFILE_KEY, "") == BUTTON_PROFILE:
		_settings.set_value("input", PROFILE_KEY, DEFAULT_PROFILE, false)
	_protect_saved_profile()
	if not _button_name.is_empty():
		for device: CompositeDevice in _input_plumber.get_composite_devices():
			if device.name == _composite_name and device.profile_name == _button_name:
				InputPlumber.load_target_modified_profile(device, DEFAULT_PROFILE, _button_target)
	_button_pid = 0
	_button_name = ""
	_button_target = ""
	DirAccess.remove_absolute(ProjectSettings.globalize_path(BUTTON_PROFILE))
	# Match InputPlumber.load_target_modified_profile's character-set rstrip.
	for target in TARGETS:
		var path := BUTTON_PROFILE.rstrip(".json") + "_" + str(target) + ".json"
		DirAccess.remove_absolute(ProjectSettings.globalize_path(path))


func _sync_buttons() -> void:
	# LaunchManager reloads the global profile on focus changes. Supply the
	# mappings in that very load, without changing user or per-game JSON.
	var current: String = _settings.get_value("input", PROFILE_KEY, "")
	if _button_pid > 0:
		if current == BUTTON_PROFILE and DirAccess.dir_exists_absolute("/proc/" + str(_button_pid)) and FileAccess.file_exists(BUTTON_REQUEST):
			return
		_release_buttons()
		current = _settings.get_value("input", PROFILE_KEY, "")
	if current != DEFAULT_PROFILE or not FileAccess.file_exists(BUTTON_REQUEST):
		_rejected_copy = ""
		return
	var request := _read_path(BUTTON_REQUEST)
	var pid := int(request.get("pid", 0))
	var target := str(request.get("target", ""))
	var label := str(request.get("name", ""))
	if label == _rejected_copy:
		return
	if pid <= 0 or target not in TARGETS or not DirAccess.dir_exists_absolute("/proc/" + str(pid)):
		return
	_rejected_copy = label
	var devices := _input_plumber.get_composite_devices()
	if devices.size() != 1 or devices[0].name != _composite_name:
		return
	# Only the stock overlay has a known reversible layout. Custom profiles
	# continue to use the relay, including any OGUI game-specific overrides.
	if FileAccess.get_sha256(DEFAULT_PROFILE) != "c855e7f99986f3552b15611a675ab331956198fc47319c81902e28383ee0e597":
		return
	if str(devices[0].profile_name) != label.trim_suffix(" OGUI"):
		return
	var profile := _read_path(DEFAULT_PROFILE)
	var rules: Array = request.get("mapping", [])
	if rules.is_empty() or not profile.has("mapping"):
		return
	for rule in rules:
		for old in profile.mapping.duplicate():
			if old.source_event == rule.source_event:
				profile.mapping.erase(old)
	profile.mapping.append_array(rules)
	profile.name = label
	if _guard_editor() and _write_path(BUTTON_PROFILE, profile):
		_rejected_copy = ""
		_button_pid = pid
		_button_name = label
		_button_target = target
		_settings.set_value("input", PROFILE_KEY, BUTTON_PROFILE, false)


func _suspend_offset() -> float:
	return Time.get_unix_time_from_system() - Time.get_ticks_msec() / 1000.0


func _apply(target: String) -> String:
	var previous: Variant = _settings.get_value("input", TARGET_KEY, null)
	_settings.set_value("input", TARGET_KEY, target)
	var saved := ConfigFile.new()
	if saved.load(_settings.settings_file) != OK or saved.get_value("input", TARGET_KEY, "") != target:
		if previous == null:
			_settings.erase_section_key("input", TARGET_KEY, false)
		else:
			_settings.set_value("input", TARGET_KEY, previous, false)
		return "save_failed"

	return _apply_device(target, false)


func _set_temporary(target: String, backend_pid: int, fallback: String) -> String:
	if not DirAccess.dir_exists_absolute("/proc/" + str(backend_pid)):
		return "owner_missing"
	if target.is_empty():
		if not _temporary.is_empty():
			return _restore()
		# The extension may have restarted before Decky saw the game exit.
		var preferred: Variant = _settings.get_value("input", TARGET_KEY, null)
		return _apply_device(preferred if preferred in TARGETS else fallback, true, true)
	var section := _game_section()
	var game_target: String = _settings.get_value(section, TARGET_KEY, "") if not section.is_empty() else ""
	if not game_target.is_empty():
		_restore()
		_sync_gamepad_settings(game_target)
		return "game_override"
	var previous: Variant = _settings.get_value("input", TARGET_KEY, null)
	if _temporary.is_empty():
		if fallback not in TARGETS and previous not in TARGETS:
			return "save_failed"
		_fallback = fallback
		_original = previous
	elif previous != _temporary:
		# A deliberate change in OGUI supersedes this session's Decky selection.
		_forget_target()
		return "game_override"
	var targets := _recorded_targets.duplicate()
	if target not in targets:
		targets.append(target)
	if not _write_path(TARGET_JOURNAL, {"original": _original, "targets": targets}):
		return "save_failed"
	_recorded_targets = targets
	# LaunchManager and the overlay consult this setting when reloading InputPlumber.
	# Keep the scoped value in memory. The journal also covers incidental OGUI saves.
	if previous != target:
		_settings.set_value("input", TARGET_KEY, target, false)
	var result := _apply_device(target, false, true)
	if result == "saved":
		_temporary = target
		_owner = backend_pid
	else:
		_put_target(previous, false)
		if _temporary.is_empty():
			_forget_target()
	return result


func _restore() -> String:
	if _temporary.is_empty():
		return "saved"
	var current: Variant = _settings.get_value("input", TARGET_KEY, null)
	if current != _temporary and current != _original:
		_expected_target = str(current)
		_forget_target()
		return "saved"
	if current != _original or FileAccess.file_exists(TARGET_JOURNAL):
		if not _restore_setting(_original, _recorded_targets):
			return "save_failed"
	var target: String = _original if _original in TARGETS else _fallback
	var result := _apply_device(target, true, true)
	if result == "saved" or result == "device_missing":
		_forget_target()
		return "saved"
	return result


func _game_section() -> String:
	var app := _launcher.get_current_app()
	return "game." + app.launch_item.name.to_lower() if app and app.launch_item else ""


func _put_target(target: Variant, persist: bool) -> void:
	if target != null:
		_settings.set_value("input", TARGET_KEY, target, persist)
	elif _settings.get_value("input", TARGET_KEY, null) != null:
		_settings.erase_section_key("input", TARGET_KEY, persist)
	elif persist:
		_settings.save()


func _restore_setting(original: Variant, targets: Array) -> bool:
	var saved := ConfigFile.new()
	if saved.load(_settings.settings_file) != OK:
		return false
	var disk: Variant = saved.get_value("input", TARGET_KEY, null)
	var persist: bool = disk != original and disk in targets
	_put_target(original, persist)
	return not persist or (saved.load(_settings.settings_file) == OK
		and saved.get_value("input", TARGET_KEY, null) == original)


func _recover_target() -> void:
	var journal := _read_path(TARGET_JOURNAL)
	var original: Variant = journal.get("original")
	var targets: Variant = journal.get("targets")
	if (original == null or original is String) and targets is Array:
		if _settings.get_value("input", TARGET_KEY, null) in targets:
			if not _restore_setting(original, targets):
				return
	_forget_target()


func _forget_target() -> void:
	DirAccess.remove_absolute(ProjectSettings.globalize_path(TARGET_JOURNAL))
	_temporary = ""
	_owner = 0
	_fallback = ""
	_original = null
	_recorded_targets = []


func _sync_startup_target() -> void:
	var section := _game_section()
	var target: String = _settings.get_value(section, TARGET_KEY, "") if not section.is_empty() else ""
	if target.is_empty():
		target = str(_settings.get_value("input", TARGET_KEY, ""))
	_sync_gamepad_settings(target)


func _sync_gamepad_settings(target: String) -> void:
	if target not in TARGETS:
		return
	# OGUI 0.46.1 uses this scene's cached target when a composite device appears.
	for settings in get_tree().root.find_children("GamepadSettings", "Control", true, false):
		var script := settings.get_script() as Script
		if script and script.resource_path == GAMEPAD_SETTINGS_SCRIPT:
			settings.set("profile_gamepad", target)


func _apply_device(target: String, restoring: bool, keep_active := false) -> String:
	if _button_pid > 0 and (target != _button_target or not DirAccess.dir_exists_absolute("/proc/" + str(_button_pid))):
		_release_buttons()
	var profile: String = _settings.get_value("input", "gamepad_profile",
		"user://data/gamepad/profiles/global_default.json")
	var section := _game_section()
	if not section.is_empty():
		var game_target: String = _settings.get_value(section, TARGET_KEY, "")
		if not game_target.is_empty():
			if not restoring:
				_sync_gamepad_settings(game_target)
				return "game_override"
			target = game_target
		var app_profile: String = _settings.get_value(section, "gamepad_profile", "")
		if not app_profile.is_empty():
			profile = app_profile
	_expected_target = target
	for device: CompositeDevice in _input_plumber.get_composite_devices():
		if device.name == _composite_name:
			if target not in TARGETS:
				return "save_failed"
			_sync_gamepad_settings(target)
			if keep_active:
				var gamepad_targets: Array[String] = []
				for active in device.get_target_devices():
					var path: String = active.get("dbus_path")
					if path.contains("/target/gamepad"):
						gamepad_targets.append(str(active.get("device_type")))
				if gamepad_targets.size() == 1 and gamepad_targets[0] == target:
					return "saved"
			# OGUI's controller settings screen adds a touchpad to these targets.
			InputPlumber.load_target_modified_profile(device, profile, target)
			var devices := PackedStringArray([target, "keyboard", "mouse"])
			if target in ["xbox-elite", "hori-steam"]:
				devices.append("touchpad")
			device.set_target_devices(devices)
			return "saved"
	return "device_missing"


func _read_request() -> Dictionary:
	return _read_path(_directory.path_join("request.json"))


func _read_path(path: String, max_bytes := 4096) -> Dictionary:
	var file := FileAccess.open(path, FileAccess.READ)
	if not file or file.get_length() > max_bytes:
		return {}
	var request: Variant = JSON.parse_string(file.get_as_text())
	return request if request is Dictionary else {}


func _write(name: String, data: Dictionary) -> void:
	_write_path(_directory.path_join(name + ".json"), data)


func _write_path(path: String, data: Dictionary) -> bool:
	path = ProjectSettings.globalize_path(path)
	var scratch := path + "." + _session
	var file := FileAccess.open(scratch, FileAccess.WRITE)
	if not file:
		return false
	file.store_string(JSON.stringify(data))
	file.close()
	if DirAccess.rename_absolute(scratch, path) != OK:
		DirAccess.remove_absolute(scratch)
		return false
	return true
