import { findModuleExport } from "@decky/ui";

type Color = {r: number; g: number; b: number};
type Device = {
  id: number;
  name: string;
  enabled?: boolean;
  brightness?: number;
  color?: Color[];
  effect?: string;
  effects_available?: string[];
  supports_color?: boolean;
  supports_brightness?: boolean;
  supports_speed?: boolean;
  speed?: number;
};
type Reply = {BSuccess(): boolean};
type StateReply = Reply & {Body(): {toObject(): {
  state?: {is_service_available?: boolean; devices?: Device[]}
}}};
type Request = {device_id: number};
type Manager = {
  RegisterForNotifyStateChanged?(callback: () => number): {unregister(): void} | null;
  GetState(request: Record<string, never>): Promise<StateReply>;
  SetEnabled(request: Request & {enabled: boolean}): Promise<Reply>;
  SetBrightness(request: Request & {brightness: number}): Promise<Reply>;
  SetColor(request: Request & {color_index: number; color: Color}): Promise<Reply>;
  SetEffect(request: Request & {effect: string}): Promise<Reply>;
  SetSpeed?(request: Request & {speed: number}): Promise<Reply>;
};

export const RGB_EFFECTS = ["monocolor", "breathe", "chroma", "rainbow"] as const;
export type RgbEffect = typeof RGB_EFFECTS[number];
export type RgbChanges = Partial<{enabled: boolean; hue: number; brightness: number; effect: RgbEffect; speed: number}>;
export type RgbSettings = RgbChanges & {colorAvailable?: boolean};
export const STEAM_HUE_MAX = 300;
type Target = {manager: Manager; ring: Device};
let manager: Manager | undefined;

function effectFromSteam(effect?: string): RgbEffect | undefined {
  const canonical = effect === "manual" ? "monocolor" : effect === "breath" ? "breathe" : effect;
  return RGB_EFFECTS.find(value => value === canonical);
}

type Resolver = {findModuleScopeByVar?: (match: (value: unknown) => boolean) => unknown};

function isLedManager(value: any): value is Manager {
  return value?.SetBrightnessHandler?.name === "LEDManager.SetBrightness#1"
    && value?.GetStateHandler?.name === "LEDManager.GetState#1"
    && value?.SetColorHandler?.name === "LEDManager.SetColor#1"
    && typeof value.GetState === "function" && typeof value.SetEnabled === "function"
    && typeof value.SetBrightness === "function" && typeof value.SetColor === "function"
    && typeof value.SetEffect === "function";
}

function getManager() {
  if (manager) return manager;
  // Recent Steam Vite bundles keep LEDManager local to the module scope.
  // Decky returns the enclosing scope, so retain the matching variable itself.
  const resolver = (globalThis as typeof globalThis & {DFL?: Resolver}).DFL;
  try {
    resolver?.findModuleScopeByVar?.(value => {
      if (!isLedManager(value)) return false;
      manager = value;
      return true;
    });
  } catch (error) {
    console.warn("Legion RGB: Steam scope lookup failed", error);
  }
  if (!manager) {
    try { manager = findModuleExport(isLedManager); }
    catch (error) { console.warn("Legion RGB: Steam export lookup failed", error); }
  }
  if (manager) console.info("Legion RGB: Steam LEDManager detected");
  return manager;
}

export function subscribeSteamRings(changed: () => void) {
  return getManager()?.RegisterForNotifyStateChanged?.(() => {
    changed();
    return 1;
  });
}

async function readSteamRings(): Promise<Target | undefined> {
  try {
    const manager = getManager();
    if (!manager) return;
    const reply = await manager.GetState({});
    if (!reply.BSuccess()) return;
    const state = reply.Body().toObject().state;
    if (!state?.is_service_available) return;
    // Chroma and rainbow can suppress color controls without disabling the manager.
    const rings = state.devices?.filter(device => device.name === "#LED_JoystickRing"
      && Number.isInteger(device.id));
    if (rings?.length === 1) return {manager, ring: rings[0]};
  } catch (error) {
    console.warn("Legion RGB: LEDManager.GetState", error);
  }
}

const settle = () => new Promise<void>(resolve => setTimeout(resolve, 90));
let steamReady = false;

export async function findSteamRings(): Promise<Target | undefined> {
  const target = await readSteamRings();
  if (target) steamReady = true;
  if (target || !steamReady) return target;
  // A transient GetState failure during an edit must not switch writers.
  await settle();
  const retry = await readSteamRings();
  if (!retry) throw new Error("Steam LEDManager temporarily unavailable");
  return retry;
}

export function steamRgbSettings({manager, ring}: Target): RgbSettings {
  const {r = 0, g = 0, b = 0} = ring.color?.[0] ?? {};
  const max = Math.max(r, g, b);
  const delta = max - Math.min(r, g, b);
  let sector = 0;
  if (delta > 0) {
    sector = (max === r ? (g - b) / delta : max === g ? 2 + (b - r) / delta : 4 + (r - g) / delta);
  }
  return {
    enabled: ring.enabled === true,
    hue: (Math.round(sector * 60) + 360) % 360,
    brightness: Math.round((ring.brightness ?? 0) * 100),
    effect: effectFromSteam(ring.effect),
    colorAvailable: ring.supports_color === true && ring.color?.length === 1,
    speed: ring.supports_speed && typeof manager.SetSpeed === "function" && ring.speed !== undefined
      ? Math.round(ring.speed * 100) : undefined,
  };
}

function colorFromHue(hue: number): Color {
  const channel = (offset: number) => {
    const position = (offset + hue / 60) % 6;
    return 1 - Math.max(0, Math.min(position, 4 - position, 1));
  };
  return {r: channel(5), g: channel(3), b: channel(1)};
}

export async function applySteamRgb({manager, ring}: Target, changes: RgbChanges) {
  const device_id = ring.id;
  const check = (reply: Reply) => {
    if (!reply.BSuccess()) throw new Error("Steam did not accept the RGB setting");
  };
  if (changes.enabled === false) check(await manager.SetEnabled({device_id, enabled: false}));
  if (changes.effect !== undefined) {
    const effects = ring.effects_available;
    const effect = effects?.length
      ? effects.find(value => effectFromSteam(value) === changes.effect) : changes.effect;
    if (!effect) throw new Error("Steam did not expose the requested RGB effect");
    check(await manager.SetEffect({device_id, effect}));
  }
  const adjustingEffect = changes.hue !== undefined || changes.speed !== undefined;
  let current = ring;
  if (adjustingEffect) {
    const ready = (device: Device) => device.id === device_id
      && (changes.effect === undefined || effectFromSteam(device.effect) === changes.effect)
      && (changes.hue === undefined || (device.supports_color && device.color?.length === 1))
      && (changes.speed === undefined || device.supports_speed);
    // Steam may publish the new effect before its color/speed capabilities.
    for (let attempt = 0; !ready(current) && attempt < 3; attempt++) {
      if (attempt) await settle();
      const next = await findSteamRings();
      if (!next || next.ring.id !== device_id) throw new Error("Steam LED device changed");
      current = next.ring;
    }
    if (!ready(current)) throw new Error("Steam RGB effect controls unavailable");
  }
  if (changes.hue !== undefined) {
    check(await manager.SetColor({device_id, color_index: 0, color: colorFromHue(changes.hue)}));
  }
  if (changes.brightness !== undefined) {
    check(await manager.SetBrightness({device_id, brightness: changes.brightness / 100}));
  }
  if (changes.speed !== undefined) {
    if (!manager.SetSpeed) {
      throw new Error("Steam does not expose a speed control for this effect");
    }
    check(await manager.SetSpeed({device_id, speed: changes.speed / 100}));
  }
  if (changes.enabled === true) check(await manager.SetEnabled({device_id, enabled: true}));
}
