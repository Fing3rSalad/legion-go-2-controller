import { callable } from "@decky/api";
import { ButtonItem, DropdownItem, Field, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { useEffect, useRef, useState } from "react";
import type { MessageKey } from "./i18n";

const levels = {
  off: "vibrationOff", low: "vibrationLow", medium: "vibrationMedium", high: "vibrationHigh",
} as const;
type Level = keyof typeof levels;
export type VibrationOverrides = { intensity?: Level; touchpad?: boolean };
export type VibrationField = "vibrationIntensity" | "vibrationTouchpad";
type Status = { intensity: Level | null; touchpad: boolean | null; canTest: boolean; failed: boolean };

const getStatus = callable<[], Status>("get_vibration_status");
const setSetting = callable<["intensity" | "touchpad", Level | boolean], Status>("set_vibration_setting");
const testVibration = callable<[], Status>("test_vibration");

export function VibrationSection({t, visible, gameId, overrides, hardwareRevision, disabled, onProfileChange}: {
  t: (key: MessageKey) => string;
  visible: boolean;
  gameId: string | null;
  overrides?: VibrationOverrides;
  hardwareRevision?: number;
  disabled: boolean;
  onProfileChange: (gameId: string, field: VibrationField, value: Level | boolean) => void;
}) {
  const [status, setStatus] = useState<Status>();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState(false);
  const busy = useRef(false);
  const revision = useRef(0);
  const overrideIntensity = overrides?.intensity;
  const overrideTouchpad = overrides?.touchpad;

  useEffect(() => {
    if (!visible) return;
    let active = true;
    const refresh = async () => {
      if (busy.current) return;
      const request = ++revision.current;
      try {
        const result = await getStatus();
        if (active && request === revision.current) {
          setStatus(result);
          setFailure(result.failed);
        }
      } catch {
        if (active && request === revision.current) setFailure(true);
      }
    };
    const onVisible = () => { if (!document.hidden) void refresh(); };
    void refresh();
    document.addEventListener("visibilitychange", onVisible);
    return () => { active = false; document.removeEventListener("visibilitychange", onVisible); };
  }, [visible, gameId, overrideIntensity, overrideTouchpad, hardwareRevision]);

  const apply = async (action: () => Promise<Status>) => {
    if (busy.current) return;
    busy.current = true;
    ++revision.current;
    setPending(true);
    setFailure(false);
    try {
      const result = await action();
      setStatus(result);
      setFailure(result.failed);
    } catch {
      setFailure(true);
    } finally {
      busy.current = false;
      setPending(false);
    }
  };

  if (!failure && (!status || (status.intensity === null && status.touchpad === null))) {
    return <PanelSection title={t("vibration")}>
      <PanelSectionRow>
        <Field description={t(status ? "vibrationUnavailable" : "detecting")} focusable={false}/>
      </PanelSectionRow>
    </PanelSection>;
  }

  const intensityOptions =
    Object.entries(levels).map(([data, key]) => ({label: t(key), data: data as Level}));

  return <PanelSection title={t("vibration")}>
    {status?.intensity != null && <PanelSectionRow>
      <DropdownItem label={t("vibrationIntensity")} bottomSeparator="none"
        rgOptions={intensityOptions}
        selectedOption={overrideIntensity ?? status.intensity} disabled={pending || disabled}
        onChange={({data}) => {
          if (gameId) onProfileChange(gameId, "vibrationIntensity", data);
          else void apply(() => setSetting("intensity", data));
        }}/>
    </PanelSectionRow>}
    {status?.intensity != null && <PanelSectionRow>
      <ButtonItem layout="below" bottomSeparator="none" disabled={pending || disabled || !status.canTest}
        onClick={() => void apply(testVibration)}>
        {t("vibrationTest")}
      </ButtonItem>
    </PanelSectionRow>}
    {status?.touchpad != null && <PanelSectionRow>
      <ToggleField label={t("vibrationTouchpad")} checked={overrideTouchpad ?? status.touchpad} disabled={pending || disabled}
        onChange={value => {
          if (gameId) onProfileChange(gameId, "vibrationTouchpad", value);
          else void apply(() => setSetting("touchpad", value));
        }}/>
    </PanelSectionRow>}
    {failure && <PanelSectionRow><Field description={t("requestFailed")} focusable={false}/></PanelSectionRow>}
  </PanelSection>;
}
