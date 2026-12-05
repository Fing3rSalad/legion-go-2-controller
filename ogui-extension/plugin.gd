extends Plugin

const PROTOCOL := 1
const EXTENSION_VERSION := "0.1.2"
const PLUGIN_ID := "legion-gyro-ogui"
const ARCHIVE := "user://plugins/legion-gyro-ogui.zip"
const TARGETS := ["xbox-elite", "ds5-edge", "deck-uhid", "hori-steam"]
const TARGET_KEY := "gamepad_profile_target"

var _settings: SettingsManager
var _launcher: LaunchManager
var _input_plumber: InputPlumberInstance
var _directory: String
var _session: String
var _last_request := ""
var _next_heartbeat := 0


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
	_session = Crypto.new().generate_random_bytes(16).hex_encode()
	var timer := Timer.new()
	timer.wait_time = 0.25
	timer.process_mode = Node.PROCESS_MODE_ALWAYS
	add_child(timer)
	timer.timeout.connect(_poll)
	timer.start()
	_poll()


func _poll() -> void:
	if not FileAccess.file_exists(ARCHIVE):
		var loader := load("res://core/global/plugin_loader.tres") as PluginLoader
		loader.unload_plugin.call_deferred(PLUGIN_ID)
		return
	var request := _read_request()
	var id: String = str(request.get("id", ""))
	var target: Variant = request.get("target")
	var expiry: Variant = request.get("until")
	if (request.get("version") == PROTOCOL and request.get("session") == _session
			and id.length() == 32 and id != _last_request and target in TARGETS
			and (expiry is float or expiry is int)):
		var remaining: float = expiry - Time.get_unix_time_from_system()
		if remaining > 0 and remaining <= 6:
			_last_request = id
			var result := _apply(target)
			_write("reply", {"version": PROTOCOL, "session": _session, "id": id, "result": result})
			_next_heartbeat = 0
	var now := Time.get_ticks_msec()
	if now >= _next_heartbeat:
		_write("status", {"version": PROTOCOL, "extension": EXTENSION_VERSION, "session": _session,
			"tick": Time.get_unix_time_from_system(),
			"preferred": _settings.get_value("input", TARGET_KEY, "")})
		_next_heartbeat = now + 1000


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

	var profile: String = _settings.get_value("input", "gamepad_profile",
		"user://data/gamepad/profiles/global_default.json")
	var app := _launcher.get_current_app()
	if app and app.launch_item:
		var section := "game." + app.launch_item.name.to_lower()
		if _settings.get_value(section, TARGET_KEY, "") != "":
			return "game_override"
		var app_profile: String = _settings.get_value(section, "gamepad_profile", "")
		if not app_profile.is_empty():
			profile = app_profile
	for device: CompositeDevice in _input_plumber.get_composite_devices():
		if device.name == "Lenovo Legion Go 2":
			# OGUI's controller settings screen adds a touchpad to these targets.
			InputPlumber.load_target_modified_profile(device, profile, target)
			var devices := PackedStringArray([target, "keyboard", "mouse"])
			if target in ["xbox-elite", "hori-steam"]:
				devices.append("touchpad")
			device.set_target_devices(devices)
			return "saved"
	return "device_missing"


func _read_request() -> Dictionary:
	var file := FileAccess.open(_directory.path_join("request.json"), FileAccess.READ)
	if not file or file.get_length() > 4096:
		return {}
	var request: Variant = JSON.parse_string(file.get_as_text())
	return request if request is Dictionary else {}


func _write(name: String, data: Dictionary) -> void:
	var path := _directory.path_join(name + ".json")
	var scratch := path + "." + _session
	var file := FileAccess.open(scratch, FileAccess.WRITE)
	if not file:
		return
	file.store_string(JSON.stringify(data))
	file.close()
	if DirAccess.rename_absolute(scratch, path) != OK:
		DirAccess.remove_absolute(scratch)
