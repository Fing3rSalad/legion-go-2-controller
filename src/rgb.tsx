import { DropdownItem, Field, PanelSection, PanelSectionRow, SliderField, ToggleField, gamepadSliderClasses } from "@decky/ui";
import { callable } from "@decky/api";
import { useEffect, useState } from "react";
import type { MessageKey } from "./i18n";
import { applySteamRgb, findSteamRings, RGB_EFFECTS, STEAM_HUE_MAX, steamRgbSettings } from "./steam-rgb";
import type { RgbChanges, RgbEffect, RgbSettings } from "./steam-rgb";

type RgbStatus = {available: boolean; failed: boolean; steamSupported?: boolean} & Partial<RgbSettings>;

const readDriver = callable<[], RgbStatus>("get_rgb_status");
const setDriver = callable<[RgbChanges], RgbStatus>("set_rgb_settings");
const trackDriver = callable<[], RgbStatus>("track_rgb_settings");
const trackSteamBrightness = callable<[boolean, number], void>("track_steam_rgb_brightness");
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

let steamSample: {expires: number; reading: ReturnType<typeof findSteamRings>} | undefined;

function readSteamRings(fresh = false) {
  const now = performance.now();
  if (fresh || !steamSample || now >= steamSample.expires) {
    steamSample = {expires: now + 1500, reading: findSteamRings()};
  }
  return steamSample.reading;
}

export function watchSteamRgb() {
  let active = true;
  let timer: ReturnType<typeof setTimeout>;
  const sample = async () => {
    try {
      const target = await readSteamRings();
      const ring = target?.ring;
      if (active && ring?.supports_brightness && typeof ring.enabled === "boolean"
          && typeof ring.brightness === "number" && ring.brightness >= 0 && ring.brightness <= 1) {
        await trackSteamBrightness(ring.enabled, Math.round(ring.brightness * 100));
      }
    } catch {
      // The service and Decky backend can become available independently during startup.
    } finally {
      if (active) timer = setTimeout(sample, 2000);
    }
  };
  void sample();
  return () => {active = false; clearTimeout(timer);};
}

async function readRgb(fresh = false): Promise<RgbStatus> {
  const steam = await readSteamRings(fresh);
  return steam ? {...steamRgbSettings(steam), available:true, failed:false} : readDriver();
}

async function setRgb(changes: RgbChanges): Promise<RgbStatus> {
  const steam = await readSteamRings(true);
  if (!steam) return setDriver(changes);
  try {
    await applySteamRgb(steam, changes);
    await trackDriver();
    return readRgb(true);
  } catch (error) {
    console.error("Legion Go 2 Controller:", error);
    return {...await readRgb(true), failed: true};
  }
}

export function RgbSection({t, expanded, visible}: {
  t: (key: MessageKey) => string; expanded: boolean; visible: boolean;
}) {
  const [status, setStatus] = useState<RgbStatus>();
  const [draft, setDraft] = useState<RgbChanges>({});
  const [applying, setApplying] = useState<RgbChanges>();
  const [failure, setFailure] = useState<"read" | "action">();

  useEffect(() => {
    if (!visible || applying) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        const value = await readRgb();
        if (active) {
          setStatus(value);
          setFailure(previous => previous === "read" ? undefined : previous);
        }
      } catch {
        if (active) setFailure(previous => previous ?? "read");
      } finally {
        if (active) timer = setTimeout(refresh, 2000);
      }
    };
    void refresh();
    return () => {active = false; clearTimeout(timer);};
  }, [visible, applying]);

  useEffect(() => {
    if (applying || !Object.keys(draft).length) return;
    const timer = setTimeout(() => {
      setApplying(draft);
      setDraft({});
      setFailure(undefined);
      void setRgb(draft).then(value => {
        setStatus(value);
        setFailure(value.failed ? "action" : undefined);
      }).catch(() => setFailure("action")).finally(() => setApplying(undefined));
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
