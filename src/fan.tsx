import { addEventListener, callable, removeEventListener } from "@decky/api";
import {
  ButtonItem, ConfirmModal, DropdownItem, Field, ModalRoot, PanelSection, PanelSectionRow,
  SliderField, ToggleField, showModal,
} from "@decky/ui";
import { useEffect, useRef, useState, type PointerEvent } from "react";
import type { MessageKey } from "./i18n";

type Translate = (key: MessageKey) => string;
type Point = [temperature: number, rpm: number];
const PROFILES = ["shared", "quiet", "balanced", "performance", "custom"] as const;
type Profile = typeof PROFILES[number];
const names: Record<Profile, MessageKey> = {
  shared: "fanShared", quiet: "fanQuiet", balanced: "fanBalanced", performance: "fanPerformance", custom: "fanCustom",
};
const MIN_RPM = 1500;
const MAX_RPM = 5200;

type Settings = {
  enabled: boolean;
  mode: "curve" | "fixed";
  fixedRpm: number;
  linked: boolean;
  stepped: boolean;
  smoothing: boolean;
  curves: Record<Profile, Point[]>;
};
type FanStatus = Settings & {
  modelSupported: boolean;
  available: boolean;
  failed: boolean;
  fault: boolean;
  conflict: boolean;
  releasing: boolean;
  stats: {temp: number; rpm: number; target: number; power: Profile} | null;
};
type Changes = Partial<Omit<Settings, "curves">> & {curves?: Partial<Settings["curves"]>};

const getStatus = callable<[], FanStatus>("get_fan_status");
const setSettings = callable<[Changes], FanStatus>("set_fan_settings");
const resetSettings = callable<[], FanStatus>("reset_fan_settings");

function FanMessage({t, status}: {t: Translate; status?: FanStatus}) {
  const message = status?.releasing ? "fanReleaseFailed" : status?.conflict ? "fanConflict" : status?.fault ? "fanFault" : null;
  return message ? <PanelSectionRow><Field description={t(message)} focusable={false}/></PanelSectionRow> : null;
}

export function FanSection({t, visible}: {t: Translate; visible: boolean}) {
  const [status, setStatus] = useState<FanStatus>();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<"read" | "action">();
  const busy = useRef(false);
  const revision = useRef(0);
  useEffect(() => {
    if (!visible || pending) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      const request = revision.current;
      let retry = false;
      try {
        const result = await getStatus();
        if (active && request === revision.current) {
          setStatus(result);
          setFailure(previous => previous === "read" ? undefined : previous);

        }
      } catch {
        if (active && request === revision.current) {
          setFailure(previous => previous ?? "read");
          retry = true;
        }
      } finally {
        if (active && !busy.current && request === revision.current && retry) timer = setTimeout(refresh, 3000);
      }
    };
    const handler = addEventListener<[FanStatus]>("fan_status", next => {
      if (!active || busy.current) return;
      ++revision.current;
      clearTimeout(timer);
      setStatus(next);
      setFailure(previous => previous === "read" ? undefined : previous);
    });
    void refresh();
    return () => {
      active = false;
      clearTimeout(timer);
      removeEventListener("fan_status", handler);
    };
  }, [visible, pending]);

  const toggle = async (enabled: boolean) => {
    if (busy.current) return;
    busy.current = true;
    ++revision.current;
    setPending(true);
    try {
      const result = await setSettings({enabled});
      setStatus(result);
      setFailure(result.failed ? "action" : undefined);
    } catch {
      setFailure("action");
    } finally {
      busy.current = false;
      setPending(false);
    }
  };
  if ((!status && !failure) || status?.modelSupported === false) {
    return <PanelSectionRow><Field description={t(status ? "fanUnavailable" : "detecting")} focusable={false}/></PanelSectionRow>;
  }

  return <>
    <PanelSectionRow>
      <ToggleField label={t("fanControl")} bottomSeparator={status?.enabled ? "none" : "standard"}
        checked={status?.enabled ?? false} disabled={!status?.available || pending}
        description={status && !status.available ? t("fanUnavailable") : undefined}
        onChange={enabled => void toggle(enabled)}/>
    </PanelSectionRow>
    {status?.enabled && <PanelSectionRow>
      <ButtonItem layout="below" disabled={pending}
        onClick={() => showModal(<FanSettings t={t} initial={status} onStatus={setStatus}/>)}>
        {t("fanSettings")}
      </ButtonItem>
    </PanelSectionRow>}
    <FanMessage t={t} status={status}/>
    {failure && <PanelSectionRow><Field description={t("requestFailed")} focusable={false}/></PanelSectionRow>}
  </>;
}

const GRAPH_WIDTH = 300;
const GRAPH_HEIGHT = 180;
const PLOT = {left: 38, right: 285, top: 24, bottom: 139};
const TEMP_TICKS = [0, 25, 50, 75, 100];
const RPM_TICKS = [MIN_RPM, 2500, 3500, 4500, MAX_RPM];
const graphX = (temp: number) => PLOT.left + temp / 100 * (PLOT.right - PLOT.left);
const graphY = (rpm: number) => PLOT.bottom - (rpm - MIN_RPM) / (MAX_RPM - MIN_RPM) * (PLOT.bottom - PLOT.top);
const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

function CurveGraph({points, selected, stepped, disabled, temp, t, select, update}: {
  points: Point[]; selected: number; stepped: boolean; disabled: boolean; temp?: number; t: Translate;
  select: (index: number) => void; update: (index: number, temperature: number, rpm: number) => void;
}) {
  const drag = useRef<number | null>(null);
  const line = points.map(([temperature, rpm], index) => {
    const x = graphX(temperature);
    const y = graphY(rpm);
    return stepped && index > 0 ? `H${x}V${y}` : `${index === 0 ? "M" : "L"}${x},${y}`;
  }).join(" ");
  const move = (event: PointerEvent<SVGSVGElement>) => {
    if (drag.current === null || disabled) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width * GRAPH_WIDTH;
    const y = (event.clientY - rect.top) / rect.height * GRAPH_HEIGHT;
    const temperature = Math.round((x - PLOT.left) / (PLOT.right - PLOT.left) * 100);
    const rpm = MIN_RPM + (PLOT.bottom - y) / (PLOT.bottom - PLOT.top) * (MAX_RPM - MIN_RPM);
    update(drag.current, temperature, Math.round(rpm / 50) * 50);
  };
  return <svg role="img" aria-label={t("fanCurve")} viewBox={`0 0 ${GRAPH_WIDTH} ${GRAPH_HEIGHT}`}
    style={{width: "100%", height: "auto", touchAction: "none", display: "block"}}
    onPointerMove={move} onLostPointerCapture={() => { drag.current = null; }}>
    <g fill="currentColor" fontSize="11" opacity=".8" aria-hidden="true">
      <text x={PLOT.left} y="12">{`${t("fanSpeed")} (${t("fanRpm")})`}</text>
      {TEMP_TICKS.map(temperature => <g key={temperature}>
        <line x1={graphX(temperature)} x2={graphX(temperature)} y1={PLOT.top} y2={PLOT.bottom}
          stroke="currentColor" strokeOpacity=".22"/>
        <text x={graphX(temperature)} y={PLOT.bottom + 16} textAnchor="middle">{temperature}</text>
      </g>)}
      {RPM_TICKS.map(rpm => <g key={rpm}>
        <line x1={PLOT.left} x2={PLOT.right} y1={graphY(rpm)} y2={graphY(rpm)}
          stroke="currentColor" strokeOpacity=".22"/>
        <text x={PLOT.left - 7} y={graphY(rpm)} textAnchor="end" dominantBaseline="middle">{rpm}</text>
      </g>)}
      <path d={`M${PLOT.left},${PLOT.top}V${PLOT.bottom}H${PLOT.right}`} fill="none"
        stroke="currentColor" strokeOpacity=".55"/>
      <text x={(PLOT.left + PLOT.right) / 2} y="174" textAnchor="middle">{`${t("fanTemperature")} (°C)`}</text>
    </g>
    {temp !== undefined && <line x1={graphX(clamp(temp, 0, 100))} x2={graphX(clamp(temp, 0, 100))}
      y1={PLOT.top} y2={PLOT.bottom} stroke="rgba(255,255,255,.55)" strokeDasharray="3 3"/>}
    <path d={line} fill="none" stroke="#1a9fff" strokeWidth="2"/>
    {points.map(([temperature, rpm], index) => <g key={index}>
      <circle cx={graphX(temperature)} cy={graphY(rpm)} r={index === selected ? 6 : 4}
        fill={index === selected ? "#fff" : "#1a9fff"}/>
      <circle cx={graphX(temperature)} cy={graphY(rpm)} r="12" fill="transparent"
        style={{cursor: disabled ? "default" : "grab"}}
        onPointerDown={event => {
          if (disabled) return;
          event.preventDefault();
          select(index);
          drag.current = index;
          event.currentTarget.ownerSVGElement?.setPointerCapture(event.pointerId);
        }}/>
    </g>)}
  </svg>;
}

function FanSettings({t, initial, onStatus, closeModal}: {
  t: Translate; initial: FanStatus; onStatus: (status: FanStatus) => void; closeModal?: () => void;
}) {
  const [status, setStatus] = useState(initial);
  const [changes, setChanges] = useState<Changes>({});
  const [selectedProfile, setSelectedProfile] = useState<Exclude<Profile, "shared">>(
    initial.stats && initial.stats.power !== "shared" ? initial.stats.power : "balanced",
  );
  const [selected, setSelected] = useState(0);
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState(false);

  useEffect(() => {
    if (pending) return;
    const handler = addEventListener<[FanStatus]>("fan_status", next => {
      setStatus(next);
      onStatus(next);
    });
    return () => { removeEventListener("fan_status", handler); };
  }, [onStatus, pending]);

  const current = {...status, ...changes};
  const profile = current.linked ? selectedProfile : "shared";
  const points = changes.curves?.[profile] ?? status.curves[profile];
  const [temperature, rpm] = points[selected];
  const dirty = Object.keys(changes).length > 0;
  const edit = (value: Changes) => setChanges(previous => ({...previous, ...value}));
  const updatePoint = (index: number, temp: number, speed: number) => {
    setChanges(previous => {
      const curve = previous.curves?.[profile] ?? status.curves[profile];
      const min = index === 0 ? 0 : curve[index - 1][0] + 1;
      const max = index === curve.length - 1 ? 100 : curve[index + 1][0] - 1;
      const point: Point = [index === 0 ? 0 : index === curve.length - 1 ? 100 : clamp(temp, min, max),
        clamp(speed, MIN_RPM, MAX_RPM)];
      return {...previous, curves: {...previous.curves, [profile]: curve.map((old, i) => i === index ? point : old)}};
    });
  };
  const apply = async (operation: () => Promise<FanStatus>) => {
    setPending(true);
    try {
      const result = await operation();
      setStatus(result);
      onStatus(result);
      setFailure(result.failed);
      if (!result.failed) setChanges({});
    } catch {
      setFailure(true);
    } finally {
      setPending(false);
    }
  };

  return <ModalRoot onCancel={closeModal}>
    <div style={{maxHeight: "68vh", overflowY: "auto"}}>
      <PanelSection title={t("fanSettings")}>
        {status.stats && <PanelSectionRow>
          <Field label={`${status.stats.temp} °C · ${status.stats.rpm} ${t("fanRpm")}`}
            description={`${t("fanTarget")} ${status.stats.target} ${t("fanRpm")} · ${t(names[status.stats.power])}`}
            focusable={false}/>
        </PanelSectionRow>}
        <FanMessage t={t} status={status}/>
        <PanelSectionRow>
          <DropdownItem label={t("fanMode")} selectedOption={current.mode} disabled={pending}
            rgOptions={[{data: "curve" as const, label: t("fanCurve")}, {data: "fixed" as const, label: t("fanFixed")}]}
            onChange={option => edit({mode: option.data})}/>
        </PanelSectionRow>
        {current.mode === "curve" ? <>
          <PanelSectionRow>
            <ToggleField label={t("fanLink")} checked={current.linked} disabled={pending} onChange={linked => edit({linked})}/>
          </PanelSectionRow>
          {current.linked && <PanelSectionRow>
            <DropdownItem label={t("fanProfile")} selectedOption={selectedProfile} disabled={pending}
              rgOptions={PROFILES.slice(1).map(data => ({data: data as Exclude<Profile, "shared">, label: t(names[data])}))}
              onChange={option => setSelectedProfile(option.data)}/>
          </PanelSectionRow>}
          <PanelSectionRow>
            <CurveGraph points={points} selected={selected} stepped={current.stepped} disabled={pending}
              temp={status.stats?.temp} t={t} select={setSelected} update={updatePoint}/>
          </PanelSectionRow>
          <PanelSectionRow>
            <DropdownItem label={t("fanPoint")} selectedOption={selected} disabled={pending}
              rgOptions={points.map(([temp], index) => ({data: index, label: `${temp} °C`}))}
              onChange={option => setSelected(option.data)}/>
          </PanelSectionRow>
          {selected > 0 && selected < points.length - 1 && <PanelSectionRow>
            <SliderField label={t("fanTemperature")} layout="below" min={points[selected - 1][0] + 1}
              max={points[selected + 1][0] - 1} step={1} value={temperature} valueSuffix=" °C"
              showValue disabled={pending || points[selected + 1][0] - points[selected - 1][0] <= 2}
              onChange={value => updatePoint(selected, Math.round(value), rpm)}/>
          </PanelSectionRow>}
          <PanelSectionRow>
            <SliderField label={t("fanSpeed")} layout="below" min={MIN_RPM} max={MAX_RPM} step={50}
              value={rpm} valueSuffix={` ${t("fanRpm")}`} showValue disabled={pending}
              onChange={value => updatePoint(selected, temperature, Math.round(value))}/>
          </PanelSectionRow>
          <PanelSectionRow>
            <ToggleField label={t("fanStepped")} checked={current.stepped} disabled={pending}
              onChange={stepped => edit({stepped})}/>
          </PanelSectionRow>
          <PanelSectionRow>
            <ToggleField label={t("fanSmoothing")} checked={current.smoothing} disabled={pending}
              onChange={smoothing => edit({smoothing})}/>
          </PanelSectionRow>
        </> : <PanelSectionRow>
          <SliderField label={t("fanSpeed")} layout="below" min={MIN_RPM} max={MAX_RPM}
            step={50} value={current.fixedRpm} valueSuffix={` ${t("fanRpm")}`} showValue disabled={pending}
            onChange={value => edit({fixedRpm: Math.round(value)})}/>
        </PanelSectionRow>}
        {failure && <PanelSectionRow><Field description={t("requestFailed")} focusable={false}/></PanelSectionRow>}
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={pending || !dirty} onClick={() => void apply(() => setSettings(changes))}>
            {t("fanApply")}
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={pending} onClick={() => showModal(
            <ConfirmModal strTitle={t("fanReset")} strDescription={t("fanResetConfirm")}
              strOKButtonText={t("fanReset")} strCancelButtonText={t("cancel")}
              onOK={() => void apply(resetSettings)}/>,
          )}>{t("fanReset")}</ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    </div>
  </ModalRoot>;
}
