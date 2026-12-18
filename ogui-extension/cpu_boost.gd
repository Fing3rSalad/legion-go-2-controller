extends RefCounted

const POLICY := "cpu-boost.json"
const RECOVERY := "cpu-boost-recovery.json"
const MAX_POLICY_BYTES := 262144
const PERFORMANCE_MENU := "res://core/ui/common/quick_bar/performance_menu.gd"

var _directory: String
var _read: Callable
var _write: Callable
var _launcher: LaunchManager
var _manager: Resource
var _station: PowerStationInstance
var _tree: SceneTree
var _observed_cpu: Resource
var _event_check_at := 0
var _next_event_check := 0
var _displayed_boost: Variant = null
var _policy: Dictionary = {}
var _owner_check_key: Array = []
var _owner_check_at := 0
var _owner_alive := false
var _baseline: Variant = null
var _handled_request: Variant = null
var _patched_profile: PerformanceProfile
var _loaded_profile: PerformanceProfile
var _native_boost: bool
var _error := false
var _stopping := false
var _retry_at := 0
var _application := 0
var _pending_boost: Variant = null
var _confirm_at := 0
var _confirm_until := 0
var _startup_check_at := 0
var _cleanup_pending := false


func setup(directory: String, launcher: LaunchManager, read: Callable, write: Callable, tree: SceneTree) -> void:
	_directory = directory
	_launcher = launcher
	_read = read
	_write = write
	_tree = tree
	_manager = load("res://core/systems/performance/performance_manager.tres") as Resource
	_station = load("res://core/systems/performance/power_station.tres") as PowerStationInstance
	if not _manager or not _manager.has_signal("profile_loaded") or not _manager.has_signal("profile_applied"):
		return
	_baseline = _read.call(_directory.path_join(RECOVERY)).get("boost")
	if not _baseline is bool:
		_baseline = null
	_manager.connect("profile_loaded", _profile_loaded)
	_manager.connect("profile_applied", _profile_applied)
	_tree.node_added.connect(_menu_added)
	_startup_check_at = Time.get_ticks_msec() + 10000


func status() -> Dictionary:
	return {"available": _connected(), "error": _error, "pending": _pending_boost != null,
		"id": _policy.get("id", "")}


func _connected() -> bool:
	return _manager != null and _station != null and _manager.is_connected("profile_loaded", _profile_loaded)


func _available() -> bool:
	return _connected() and _station.is_running() and _station.cpu != null


func _load_policy() -> void:
	var candidate: Dictionary = _read.call(_directory.path_join(POLICY), MAX_POLICY_BYTES)
	var owner: Variant = candidate.get("owner")
	var started: Variant = candidate.get("owner_start")
	if ((owner is int or owner is float) and int(owner) > 0
			and _owner_running(int(owner), started)
			and candidate.get("games") is Dictionary and candidate.get("id") is String):
		_policy = candidate
	else:
		_policy = {}


func _owner_running(pid: int, started: Variant) -> bool:
	# Check the start time so a reused Linux PID cannot keep an obsolete policy active.
	if OS.get_name() == "Linux":
		var identity := [pid, started]
		var now := Time.get_ticks_msec()
		if identity == _owner_check_key and now < _owner_check_at:
			return _owner_alive
		_owner_check_key = identity
		_owner_check_at = now + 1000
		_owner_alive = _check_linux_owner(pid, started)
		return _owner_alive
	return OS.is_process_running(pid)


func _check_linux_owner(pid: int, started: Variant) -> bool:
	var file := FileAccess.open("/proc/" + str(pid) + "/stat", FileAccess.READ)
	if not file or not started is String:
		return false
	var stat := file.get_line()
	var end := stat.rfind(") ")
	if end < 0:
		return false
	var fields := stat.substr(end + 2).split(" ", false)
	return fields.size() > 19 and fields[0] != "Z" and fields[19] == started


func poll(resumed: bool) -> void:
	if _stopping:
		return
	var previous: Variant = _policy.get("id")
	_load_policy()
	_watch_cpu()
	var now := Time.get_ticks_msec()
	if (previous != _policy.get("id") or _requested() != _handled_request or resumed
			or ((_error or (_baseline is bool and _policy.is_empty())) and now >= _retry_at)):
		_retry_at = now + 5000
		_apply_boost()
	if _pending_boost != null and now >= _confirm_at:
		_confirm_boost(now)
	if _startup_check_at > 0 and now >= _startup_check_at:
		_startup_check_at = 0
		_check_update()
	if _event_check_at > 0 and now >= _event_check_at:
		_event_check_at = 0
		_next_event_check = now + 3000
		_check_update()


func _watch_cpu() -> void:
	var cpu: Resource = _station.cpu if _station else null
	if cpu == _observed_cpu:
		return
	if _observed_cpu and _observed_cpu.is_connected("updated", _cpu_updated):
		_observed_cpu.disconnect("updated", _cpu_updated)
	_observed_cpu = cpu
	if cpu and cpu.has_signal("updated"):
		cpu.connect("updated", _cpu_updated)
		_cpu_updated()


func _cpu_updated() -> void:
	if not _stopping and _event_check_at == 0 and (_requested() is bool or _baseline is bool):
		_event_check_at = maxi(Time.get_ticks_msec() + 250, _next_event_check)


func _check_update() -> void:
	if not _stopping and _pending_boost == null and (_requested() is bool or _baseline is bool):
		_apply_boost()


func _menu_added(node: Node) -> void:
	var script := node.get_script() as Script
	if script and script.resource_path == PERFORMANCE_MENU:
		_sync_menu.call_deferred(node)


func _sync_menu(node: Node) -> void:
	if not is_instance_valid(node) or not _displayed_boost is bool:
		return
	var control := node.get_node_or_null("CPUBoostButton") as Toggle
	if control and control.button_pressed != _displayed_boost:
		# Toggle.button_pressed updates its visual state without the pressed event that saves profiles.
		control.button_pressed = _displayed_boost


func _display_boost(boost: bool) -> void:
	_displayed_boost = boost
	for node in _tree.root.find_children("Performance", "Control", true, false):
		var script := node.get_script() as Script
		if script and script.resource_path == PERFORMANCE_MENU:
			_sync_menu(node)


func _requested() -> Variant:
	var games: Dictionary = _policy.get("games", {})
	var global_boost: Variant = _policy.get("global")
	if games.is_empty():
		return global_boost if global_boost is bool else null
	var app := _launcher.get_current_app()
	if not app:
		var running := _launcher.get_running()
		if running.size() == 1:
			app = running[0]
	var boost: Variant = games.get(str(app.app_id & 0xffffffff)) if app else null
	if boost is bool:
		return boost
	return global_boost if global_boost is bool else null


func _remember(boost: bool) -> bool:
	if _baseline == boost:
		return true
	if not _write.call(_directory.path_join(RECOVERY), {"boost": boost}):
		return false
	_baseline = boost
	_cleanup_pending = false
	return true


func _forget() -> void:
	var path := _directory.path_join(RECOVERY)
	_baseline = null
	_cleanup_pending = FileAccess.file_exists(path) and DirAccess.remove_absolute(path) != OK
	_error = _cleanup_pending
	if _cleanup_pending:
		_retry_at = Time.get_ticks_msec() + 5000


func _apply_boost() -> void:
	var desired: Variant = _requested()
	_handled_request = desired
	if _baseline == null and not _cleanup_pending:
		var recovery: Variant = _read.call(_directory.path_join(RECOVERY)).get("boost")
		if recovery is bool:
			_baseline = recovery
	var target: Variant = desired if desired is bool else _baseline
	if target == null:
		_pending_boost = null
		_error = false
		if _cleanup_pending:
			_forget()
		if _displayed_boost is bool and _available():
			_display_boost(_station.cpu.boost_enabled)
		_displayed_boost = null
		return
	if not _available():
		_pending_boost = null
		_error = true
		return
	var cpu := _station.cpu
	if _pending_boost == target:
		return
	var current: bool = cpu.boost_enabled
	if current == target and _pending_boost == null and not _cleanup_pending:
		_boost_confirmed(target)
		return
	if _baseline == null and not _remember(current):
		_error = true
		return
	# This is the hot path. Applying the profile here would reset other CPU and GPU settings.
	cpu.boost_enabled = target
	_await_confirmation(target)


func _await_confirmation(boost: bool) -> void:
	_pending_boost = boost
	_error = false
	var now := Time.get_ticks_msec()
	_confirm_at = now + 500
	_confirm_until = now + 5000


func _confirm_boost(now: int) -> void:
	var desired: Variant = _requested()
	if _pending_boost != (desired if desired is bool else _baseline):
		_apply_boost()
		return
	if _available() and _station.cpu.boost_enabled == _pending_boost:
		_boost_confirmed(_pending_boost)
	elif now >= _confirm_until:
		_pending_boost = null
		_error = true
		_retry_at = now + 5000
	else:
		_confirm_at = now + 500


func _boost_confirmed(boost: bool) -> void:
	_pending_boost = null
	_error = false
	_display_boost(boost)
	if _requested() == null and boost == _baseline:
		_displayed_boost = null
		_forget()


func _profile_loaded(profile: PerformanceProfile) -> void:
	_finish_load()
	_loaded_profile = profile
	_finish_load.call_deferred()
	_load_policy()
	var desired: Variant = _requested()
	if desired is bool and _available() and profile.cpu_boost_enabled != desired:
		if not _remember(profile.cpu_boost_enabled):
			_error = true
			return
		_patched_profile = profile
		_native_boost = profile.cpu_boost_enabled
		profile.cpu_boost_enabled = desired
		_await_confirmation(desired)


func _profile_applied(profile: PerformanceProfile) -> void:
	var from_load := profile == _loaded_profile
	_finish_load()
	_application += 1
	var desired: Variant = _requested()
	if (not from_load and desired is bool and _baseline is bool
			and profile.cpu_boost_enabled == _displayed_boost):
		# OGUI reads the displayed button when saving any performance setting.
		# Restore its native Boost setting before that profile is saved.
		profile.cpu_boost_enabled = _baseline
	if desired == null and _baseline == null:
		_error = _cleanup_pending
		return
	# Manual OGUI changes can apply a profile without emitting profile_loaded.
	_follow_profile.call_deferred(profile.cpu_boost_enabled, _application)


func _follow_profile(native_boost: bool, application: int) -> void:
	if _stopping or application != _application:
		return
	if _baseline != null and not _remember(native_boost):
		_error = true
		return
	_apply_boost()


func _finish_load() -> void:
	_loaded_profile = null
	if _patched_profile != null:
		_patched_profile.cpu_boost_enabled = _native_boost
		_patched_profile = null


func release(force := false) -> bool:
	if not _read.is_valid():
		return true
	if not _stopping:
		_stopping = true
		_finish_load()
		_policy = {}
		_retry_at = 0
		if _manager and _manager.is_connected("profile_loaded", _profile_loaded):
			_manager.disconnect("profile_loaded", _profile_loaded)
			_manager.disconnect("profile_applied", _profile_applied)
		if _tree and _tree.node_added.is_connected(_menu_added):
			_tree.node_added.disconnect(_menu_added)
		if _observed_cpu and _observed_cpu.is_connected("updated", _cpu_updated):
			_observed_cpu.disconnect("updated", _cpu_updated)
		if _baseline == null and not _cleanup_pending:
			var pending: Variant = _read.call(_directory.path_join(RECOVERY)).get("boost")
			if pending is bool:
				_baseline = pending
	if _baseline == null:
		if _cleanup_pending:
			_forget()
		return not _cleanup_pending
	var now := Time.get_ticks_msec()
	if force or now >= _retry_at:
		_retry_at = now + 5000
		if _station and _station.is_running() and _station.cpu:
			if (_pending_boost != null and _pending_boost != _baseline) or _station.cpu.boost_enabled != _baseline:
				_station.cpu.boost_enabled = _baseline
				_pending_boost = null
			if _station.cpu.boost_enabled == _baseline:
				_display_boost(_baseline)
				_displayed_boost = null
				_forget()
	return _baseline == null and not _cleanup_pending
