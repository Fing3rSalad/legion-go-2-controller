import { DropdownItem, Field, PanelSection, PanelSectionRow, SliderField, ToggleField, gamepadSliderClasses } from "@decky/ui";
import { addEventListener, callable, removeEventListener } from "@decky/api";
import { useEffect, useRef, useState } from "react";
import type { MessageKey } from "./i18n";
import { applySteamRgb, findSteamRings, subscribeSteamRings, RGB_EFFECTS, STEAM_HUE_MAX, steamRgbSettings } from "./steam-rgb";
import type { RgbChanges, RgbEffect, RgbSettings } from "./steam-rgb";

type RgbStatus = {available: boolean; failed: boolean; steamSupported?: boolean} & Partial<RgbSettings>;

const readDriver = callable<[], RgbStatus>("get_rgb_status");
const setDriver = callable<[RgbChanges], RgbStatus>("set_rgb_settings");
const resumeRgb = callable<[], void>("rgb_resume");
const trackSteamBrightness = callable<[boolean, number, boolean], void>("track_steam_rgb_brightness");
const effectLabels: Record<RgbEffect, MessageKey> = {
  monocolor: "rgbStatic", breathe: "rgbBreathing", chroma: "rgbChroma", rainbow: "rgbRainbow",
};
const hasColor = (effect?: RgbEffect) => effect === "monocolor" || effect === "breathe";
const hasSpeed = (effect?: RgbEffect) => effect !== undefined && effect !== "monocolor";
const legacySliderTrack = gamepadSliderClasses?.SliderTrack;
const hueTrackSelector = legacySliderTrack ? `:is(.SliderTrack, .${legacySliderTrack})` : ".SliderTrack";
const hueStyle = `
  .legion-go-2-hue ${hueTrackSelector} {
    --left-track-color: transparent;
    --colored-toggles-main-color: transparent;
    background: linear-gradient(to right, #f00, #ff0, #0f0, #0ff, #00f, #f0f);
  }
`;

const refreshPanel = new Set<(target?: Rings) => void>();
type Rings = Awaited<ReturnType<typeof findSteamRings>>;

async function remember(target: Rings, explicit = false) {
  const ring = target?.ring;
  if (ring?.supports_brightness && typeof ring.enabled === "boolean"
      && typeof ring.brightness === "number" && ring.brightness >= 0 && ring.brightness <= 1) {
    await trackSteamBrightness(ring.enabled, Math.round(ring.brightness * 100), explicit);
  }
}

export function watchSteamRgb() {
  let active = true;
  let revision = 0;
  let suspended = false;
  let timer: ReturnType<typeof setTimeout>;
  let subscription: ReturnType<typeof subscribeSteamRings>;
  let startup: ReturnType<typeof setTimeout>;
  const startupDelays = [1000, 3000];
  const report = (error: unknown) => console.warn("Legion RGB:", error);
  const refresh = async (restore = 0, replay = false): Promise<void> => {
    if (!active || suspended) return;
    const id = ++revision;
    const target = await findSteamRings();
    if (!active || suspended || id !== revision) return;
    // The driver and Steam can disagree after resume. Recheck Steam before
    // changing only its brightness, never re-enable a disabled ring.
    if (restore > 0 && target?.ring.enabled && target.ring.supports_brightness
        && (target.ring.brightness === 0 || (replay && target.ring.brightness !== undefined
            && Math.round(target.ring.brightness * 100) === restore))) {
      await applySteamRgb(target, {brightness: restore});
      if (active && id === revision) await refresh();
      return;
    }
    await remember(target);
    if (active && id === revision) refreshPanel.forEach(listener => listener(target));
  };
  const changed = () => {
    if (!active || suspended) return;
    ++revision;
    clearTimeout(timer);
    timer = setTimeout(() => void refresh().catch(report), 80);
  };
  const connect = () => {
    if (subscription || !active) return;
    clearTimeout(startup);
    try { subscription = subscribeSteamRings(changed); } catch (error) { report(error); }
    // Decky can initialize before Steam registers the LED service.
    if (!subscription) {
      const delay = startupDelays.shift();
      if (delay) startup = setTimeout(() => { connect(); changed(); }, delay);
    }
  };
  const resume = () => {
    if (!active) return;
    clearTimeout(timer);
    suspended = false;
    connect();
    void resumeRgb().catch(report);
  };
  const suspend = () => {
    suspended = true;
    ++revision;
    clearTimeout(timer);
    // Also release the guard if the user cancels the suspend request.
    timer = setTimeout(resume, 15000);
  };
  const recovered = addEventListener<[number, boolean]>("rgb_resume", (brightness, replay) => {
    if (!active) return;
    clearTimeout(timer);
    suspended = false;
    connect();
    void refresh(brightness, replay).catch(report);
  });
  const system = globalThis.SteamClient?.System;
  const hooks: {unregister(): void}[] = [];
  try {
    const before = system?.RegisterForOnSuspendRequest?.(suspend);
    if (before) hooks.push(before);
    const after = system?.RegisterForOnResumeFromSuspend?.(resume);
    if (after) hooks.push(after);
  } catch (error) { report(error); }
  const visible = () => {
    if (!document.hidden) { connect(); changed(); }
  };
  document.addEventListener("visibilitychange", visible);
  window.addEventListener("pagehide", resume);
  connect();
  void refresh().catch(report);
  return () => {
    active = false;
    clearTimeout(startup);
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", visible);
    window.removeEventListener("pagehide", resume);
    removeEventListener("rgb_resume", recovered);
    hooks.forEach(hook => hook.unregister());
    subscription?.unregister();
  };
}

function steamStatus(target: NonNullable<Rings>): RgbStatus {
  return {...steamRgbSettings(target), available:true, failed:false};
}

async function setRgb(changes: RgbChanges): Promise<RgbStatus> {
  const steam = await findSteamRings();
  if (!steam) return setDriver(changes);
  await applySteamRgb(steam, changes);
  const updated = await findSteamRings();
  if (!updated) throw new Error("Steam LED state unavailable after edit");
  await remember(updated, changes.brightness !== undefined || changes.enabled !== undefined);
  return steamStatus(updated);
}

export function RgbSection({t, expanded, visible}: {
  t: (key: MessageKey) => string; expanded: boolean; visible: boolean;
}) {
  const [status, setStatus] = useState<RgbStatus>();
  const [draft, setDraft] = useState<RgbChanges>({});
  const [applying, setApplying] = useState<RgbChanges>();
  const [failure, setFailure] = useState<"read" | "action">();

  const revision = useRef(0);
  const writing = useRef(false);
  const accept = (value: RgbStatus) => {
    setStatus(previous => value.available || !previous?.available ? value : previous);
  };

  useEffect(() => {
    if (!visible || !expanded) return;
    let active = true;
    const refresh = async (target?: Rings) => {
      if (writing.current) return;
      const id = ++revision.current;
      try {
        const steam = target ?? await findSteamRings();
        if (!active || id !== revision.current) return;
        const value = steam ? steamStatus(steam) : await readDriver();
        if (active && id === revision.current) {
          accept(value);
          setFailure(previous => value.available ? (previous === "read" ? undefined : previous) : "read");
        }
      } catch {
        if (active && id === revision.current) setFailure(previous => previous ?? "read");
      }
    };
    refreshPanel.add(refresh);
    void refresh();
    return () => {active = false; refreshPanel.delete(refresh);};
  }, [visible, expanded]);

  useEffect(() => {
    if (applying || !Object.keys(draft).length) return;
    const timer = setTimeout(() => {
      writing.current = true;
      ++revision.current;
      setApplying(draft);
      setDraft({});
      setFailure(undefined);
      void setRgb(draft).then(value => {
        accept(value);
        setFailure(value.failed || !value.available ? "action" : undefined);
      }).catch(error => {
        console.warn("Legion RGB: edit failed", Object.keys(draft), error);
        setFailure("action");
      }).finally(() => {
        writing.current = false;
        setApplying(undefined);
      });
    }, 180);
    return () => clearTimeout(timer);
  }, [applying, draft]);

  // Keep the edit queue alive while collapsed, with no controls in Steam's focus tree.
  if (!expanded) return null;

  const current = {...status, ...applying, ...draft};
  const edit = (changes: RgbChanges) => setDraft(previous => ({...previous, ...changes}));
  const changeEffect = (effect: RgbEffect) => setDraft(previous => {
    const next = {...previous, effect};
    if (!hasColor(effect)) delete next.hue;
    if (!hasSpeed(effect)) delete next.speed;
    return next;
  });
  const speedSlider = <PanelSectionRow>
    <SliderField bottomSeparator="none" label={t("rgbSpeed")} layout="below" min={0} max={100} step={2}
      value={current.speed ?? 0} showValue={false} disabled={status?.speed === undefined}
      onChange={value => edit({speed: Math.round(value)})}/>
  </PanelSectionRow>;
  const hue = current.hue ?? 0;
  return <PanelSection title={t("joystickRgb")}>
    {status?.available ? <>
      <PanelSectionRow>
        <ToggleField bottomSeparator="none" label={t("rgbLighting")} checked={current.enabled ?? false}
          onChange={enabled => edit({enabled})}/>
      </PanelSectionRow>
      <PanelSectionRow>
        <DropdownItem bottomSeparator="none" label={t("rgbEffect")} selectedOption={current.effect}
          rgOptions={RGB_EFFECTS.map(effect => ({data:effect, label:t(effectLabels[effect])}))}
          onChange={option => changeEffect(option.data)}/>
      </PanelSectionRow>
      {hasColor(current.effect) && <PanelSectionRow>
        <div className="legion-go-2-hue">
          <style>{hueStyle}</style>
          <SliderField bottomSeparator="none" layout="below" min={0} max={STEAM_HUE_MAX} step={1}
            minimumDpadGranularity={5} value={Math.min(hue, STEAM_HUE_MAX)} showValue={false}
            disabled={current.colorAvailable === false}
            label={<span>{t("rgbColor")} <span aria-hidden="true" style={{
              display:"inline-block", verticalAlign:"middle", width:12, height:12, borderRadius:"50%",
              marginInlineStart:4, backgroundColor:`hsl(${hue} 100% 50%)`,
            }}/></span>}
            onChange={value => edit({hue: Math.round(value)})}/>
        </div>
      </PanelSectionRow>}
      {!hasColor(current.effect) && hasSpeed(current.effect) && speedSlider}
      <PanelSectionRow>
        <SliderField bottomSeparator="none" label={t("rgbBrightness")} layout="below" min={0} max={100} step={1}
          minimumDpadGranularity={5} value={current.brightness ?? 0} showValue={true}
          valueSuffix="%" onChange={value => edit({brightness: Math.round(value)})}/>
      </PanelSectionRow>
      {current.effect === "breathe" && speedSlider}
    </> : <PanelSectionRow>
      <Field bottomSeparator="none" description={t(status ? "rgbUnavailable" : "detecting")} focusable={false}/>
    </PanelSectionRow>}
    {failure && <PanelSectionRow><Field bottomSeparator="none" description={t("requestFailed")} focusable={false}/></PanelSectionRow>}
  </PanelSection>;
}
