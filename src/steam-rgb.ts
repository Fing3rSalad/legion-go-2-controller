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

export async function findSteamRings(): Promise<Target | undefined> {
  try {
    // Match the native service descriptors so Steam can change its module IDs.
    manager ??= findModuleExport(value =>
      value?.SetBrightnessHandler?.name === "LEDManager.SetBrightness#1"
      && value?.GetStateHandler?.name === "LEDManager.GetState#1"
      && value?.SetColorHandler?.name === "LEDManager.SetColor#1"
      && typeof value.GetState === "function" && typeof value.SetEnabled === "function"
      && typeof value.SetBrightness === "function" && typeof value.SetColor === "function"
      && typeof value.SetEffect === "function");
    if (!manager) return;
    const reply = await manager.GetState({});
    if (!reply.BSuccess()) return;
    const state = reply.Body().toObject().state;
    if (!state?.is_service_available) return;
    // Chroma and rainbow can suppress color controls without disabling the manager.
    const rings = state.devices?.filter(device => device.name === "#LED_JoystickRing"
      && Number.isInteger(device.id));
    if (rings?.length === 1) return {manager, ring: rings[0]};
  } catch {
    // Older clients and clients starting up may not expose this service.
  }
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
  const current = adjustingEffect && changes.effect !== undefined ? (await findSteamRings())?.ring : ring;
  if (changes.hue !== undefined) {
    if (current?.id === device_id && current.supports_color && current.color?.length === 1) {
      check(await manager.SetColor({device_id, color_index: 0, color: colorFromHue(changes.hue)}));
    } else if (changes.effect === undefined) {
      throw new Error("Steam does not expose a color control for this effect");
    }
  }
  if (changes.brightness !== undefined) {
    check(await manager.SetBrightness({device_id, brightness: changes.brightness / 100}));
  } else if (changes.enabled === true && !ring.brightness) {
    check(await manager.SetBrightness({device_id, brightness: 1}));
  }
  if (changes.speed !== undefined) {
    if (current?.id !== device_id || !current.supports_speed || !manager.SetSpeed) {
      throw new Error("Steam does not expose a speed control for this effect");
    }
    check(await manager.SetSpeed({device_id, speed: changes.speed / 100}));
  }
  if (changes.enabled === true) check(await manager.SetEnabled({device_id, enabled: true}));
}
