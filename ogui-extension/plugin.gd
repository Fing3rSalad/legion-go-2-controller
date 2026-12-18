extends Plugin

const PROTOCOL := 1
const EXTENSION_VERSION := "0.1.12"
const CpuBoost := preload("cpu_boost.gd")
const PLUGIN_ID := "legion-gyro-ogui"
const ARCHIVE := "user://plugins/legion-gyro-ogui.zip"
const TARGET_JOURNAL := "user://plugins/legion-gyro-ogui-target.json"
const TARGETS := ["xbox-elite", "ds5-edge", "deck-uhid", "hori-steam"]
const TARGET_KEY := "gamepad_profile_target"
const GAMEPAD_SETTINGS_SCRIPT := "res://core/ui/card_ui/gamepad/gamepad_settings.gd"

var _settings: SettingsManager
var _launcher: LaunchManager
var _input_plumber: InputPlumberInstance
var _directory: String
var _session: String
var _last_request := ""
var _next_heartbeat := 0
var _temporary := ""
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
	_recover_target()
	_sync_startup_target.call_deferred()
	var timer := Timer.new()
	timer.wait_time = 0.25
	timer.process_mode = Node.PROCESS_MODE_ALWAYS
	add_child(timer)
	timer.timeout.connect(_poll)
	timer.start()
	_poll()


func _poll() -> void:
	if not FileAccess.file_exists(ARCHIVE):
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
	_cpu.poll(offset - _last_suspend_offset > 0.5)
	_last_suspend_offset = offset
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
			var result := _set_temporary(target, backend_pid, str(request.get("fallback", ""))) if backend_pid > 0 else _apply(target)
			_write("reply", {"version": PROTOCOL, "session": _session, "id": id, "result": result})
			_next_heartbeat = 0
	var now := Time.get_ticks_msec()
	if now >= _next_heartbeat:
		if _owner > 0 and not DirAccess.dir_exists_absolute("/proc/" + str(_owner)):
			_restore()
		var preferred: Variant = _settings.get_value("input", TARGET_KEY, "") if _temporary.is_empty() else _original
		_write("status", {"version": PROTOCOL, "extension": EXTENSION_VERSION, "session": _session,
			"tick": Time.get_unix_time_from_system(),
			"preferred": preferred if preferred != null else "",
			"temporary": _temporary, "cpu": _cpu.status()})
		_next_heartbeat = now + 1000


func _exit_tree() -> void:
	_cpu.release(true)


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
	if target.is_empty():
		return _restore()
	if not DirAccess.dir_exists_absolute("/proc/" + str(backend_pid)):
		return "owner_missing"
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
