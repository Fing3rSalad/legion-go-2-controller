import { ButtonItem, ConfirmModal, DropdownItem, Field, ModalRoot, PanelSection, PanelSectionRow, SliderField, ToggleField, showModal, staticClasses } from "@decky/ui";
import { definePlugin, callable, addEventListener, removeEventListener } from "@decky/api";
import { useState, useEffect, useCallback, useLayoutEffect, useRef } from "react";
import type { ComponentProps, ComponentType, ReactNode } from "react";
import { useTranslation } from "./i18n";
import type { MessageKey } from "./i18n";
import { RgbSection, watchSteamRgb } from "./rgb";
import { GyroTest, type Mode } from "./gyro-test";
import { FanSection } from "./fan";
import { VibrationSection, type VibrationField, type VibrationOverrides } from "./vibration";
import { FpsMouseSection } from "./fps-mouse";
import { watchActiveGame, type Button, type Controller } from "./game-profile";
import { UpdateButton } from "./update";
import { SettingsSection } from "./settings-section";
type OguiState = "checking" | "missing" | "update" | "waiting" | "ready" | "direct" | "unavailable";
type Status = { target: string; targetName: string; mode: Mode; state: string; message: string; buttons: Partial<Record<Button, string>>; buttonsActive: boolean; buttonMessage: string; ogui: {state: OguiState; preferred: string}; oguiMessage: string };
type ProfileStatus = {gameId: string | null; gameName: string; gameAmbiguous: boolean; profileEnabled: boolean; profileMessage: string;
  overlayAvailable: boolean; overlayState: string;
  gameProfile?: {overlayGuard?: boolean; vibration?: VibrationOverrides} | null};
type PluginStatus = Status & ProfileStatus & {
  oguiEnabled: boolean | null;
  oguiReboot: boolean;
  modules: Record<ModuleName, boolean>;
  moduleAvailable: Partial<Record<ModuleName, boolean>>;
  steamFilterState: "ready" | "pending" | "unverified" | null;
  steamFilterScheduleFailed: boolean;
  fanHandoffPending: boolean;
  retryOguiMs?: number;
  vibrationRevision: number;
  cpuProfile: { disabled: boolean; error: boolean; pending?: boolean; scope: string | null; available: boolean };
  gyroDsu: {installed: boolean; enabled: boolean; blocked: boolean; running: boolean;
    rightAvailable: boolean; error: MessageKey | null} | null;
};
const getStatus = callable<[refreshOgui: boolean],PluginStatus>("get_status");
const getPanelStatus = callable<[],PluginStatus>("get_panel_status");
const installOgui = callable<[],PluginStatus>("install_ogui_extension");
const restartSteam = callable<[],PluginStatus>("restart_steam");
const setController = callable<[Controller],PluginStatus>("set_controller");
const setMode = callable<[Mode],PluginStatus>("set_mode");
const setButton = callable<[Button,string],PluginStatus>("set_button");
const updateGameProfile = callable<[string, Button | VibrationField | "overlayGuard" | "controller" | "mode", string | boolean],PluginStatus>("update_game_profile");
const restartOverlay = callable<[string],PluginStatus>("restart_overlay");
const setGameProfileEnabled = callable<[string, boolean],PluginStatus>("set_game_profile_enabled");
const setCpuBoostDisabled = callable<[string | null, boolean],PluginStatus>("set_cpu_boost_disabled");
type BatteryProtectionStatus = {enabled: boolean | null; failed: boolean};
const getBatteryProtection = callable<[], BatteryProtectionStatus>("get_battery_protection");
const setBatteryProtection = callable<[boolean], BatteryProtectionStatus>("set_battery_protection");
const setGyroDsu = callable<[string | null, boolean, boolean],PluginStatus>("set_gyro_dsu");
const controllerSides = ["left", "right"] as const;
type ControllerBatteries = Partial<Record<typeof controllerSides[number], number>>;
const getControllerBatteries = callable<[], ControllerBatteries>("get_controller_batteries");
const saveDiagnostic = callable<[], string>("save_diagnostic");
const moduleLabels = {
  controller: "virtualController", gyro: "moduleGyro", dsu: "gyroDsu", buttons: "extraButtons",
  vibration: "vibration", fps: "fpsMouse", rgb: "moduleRgb", fan: "fanControl",
  filter: "moduleFilter", overlayGuard: "overlayGuard", profiles: "moduleProfiles", cpu: "moduleCpuBoost",
} satisfies Record<string, MessageKey>;
type ModuleName = keyof typeof moduleLabels;
const setOguiEnabled = callable<[boolean], PluginStatus>("set_ogui_enabled");
const setModule = callable<[ModuleName, boolean], PluginStatus>("set_module");
const controllers: {label: string; short: string; data: Controller; icon: string}[] = [
  {label:"Xbox One Elite", short:"Xbox", data:"xbox-elite", icon:"xboxelite.png"},
  {label:"DualSense Edge", short:"Edge", data:"ds5-edge", icon:"ps5.png"},
  {label:"Steam Deck", short:"Deck", data:"deck-uhid", icon:"steam_deck.svg"},
];
// Steam renders the notch label as a React child. Decky's type only declares text.
const LabeledSliderField = SliderField as ComponentType<Omit<ComponentProps<typeof SliderField>, "notchLabels"> & {
  notchLabels: {notchIndex: number; value: number; label: ReactNode}[];
}>;
const sliderSteps = {
  min: 0, step: 1, minimumDpadGranularity: 1,
  validValues: "steps" as const, notchTicksVisible: false, showValue: false,
};
const submenuDivider = {border: 0, borderTop: "1px solid rgba(255,255,255,0.12)", margin: "6px 16px"};
const fallbackController: Controller = "deck-uhid";
const oguiHelp: Record<OguiState, MessageKey | null> = {
  checking: "oguiChecking",
  missing: "oguiMissing",
  update: "oguiUpdate",
  waiting: "oguiWaiting",
  ready: null,
  direct: null,
  unavailable: "oguiUnavailable",
};
const modes: {label: MessageKey; data: Mode}[] = [
  {label:"left", data:"left"},
  {label:"right", data:"right"},
  {label:"both", data:"native"},
];
let lastSelectedButton: Button = "desktop";
const remappableButtons = [
  {id: "desktop", label: "Desktop", position: "buttonUpper"},
  {id: "page", label: "Page", position: "buttonLower"},
  {id: "m1", label: "M1", position: "buttonUpper"},
  {id: "m2", label: "M2", position: "buttonLower"},
] as const;
const functionKeys = Array.from({length:12}, (_value,index) => ({label:`F${index+1}`, data:`F${index+1}`}));

function LegionGoIcon() {
  const segment = "M13.45 23.91A12 12 0 0 0 23.04 7.3L18.66 9.83A7 7 0 0 1 13.45 18.85Z";
  return <svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true">
    <path d={segment}/>
    <path d={segment} transform="rotate(120 12 12)"/>
    <path d={segment} transform="rotate(240 12 12)"/>
  </svg>;
}

function ControllerTitle() {
  const titleRef = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const header = titleRef.current?.parentElement;
    const titleClass = staticClasses.Title;
    if (!header || !titleClass) return;

    const addedClass = !header.classList.contains(titleClass);
    const ensureTitleClass = () => {
      if (!header.classList.contains(titleClass)) header.classList.add(titleClass);
    };
    ensureTitleClass();

    // Keep the title of a focused setting clear of the sticky header.
    const scroller = header.parentElement;
    const window = header.ownerDocument.defaultView;
    // Steam can rewrite the header's class after resume without remounting this title.
    const classObserver = window?.MutationObserver ? new window.MutationObserver(ensureTitleClass) : undefined;
    classObserver?.observe(header, {attributes: true, attributeFilter: ["class"]});
    const scrollerStyle = scroller && window?.getComputedStyle(scroller);
    const scrollable = scrollerStyle?.overflowY === "auto" || scrollerStyle?.overflowY === "scroll";
    const previousPadding = scroller?.style.scrollPaddingTop;
    const minimumPadding = Number.parseFloat(scrollerStyle?.scrollPaddingTop ?? "") || 0;
    const updatePadding = () => {
      if (scroller && scrollable) {
        scroller.style.scrollPaddingTop = `${Math.max(minimumPadding, header.offsetHeight + 56)}px`;
      }
    };
    updatePadding();
    const observer = scrollable && window?.ResizeObserver ? new window.ResizeObserver(updatePadding) : undefined;
    observer?.observe(header);
    return () => {
      classObserver?.disconnect();
      observer?.disconnect();
      if (scroller && scrollable) scroller.style.scrollPaddingTop = previousPadding ?? "";
      if (addedClass) header.classList.remove(titleClass);
    };
  }, []);
  return <span ref={titleRef} style={{alignSelf:"center", minWidth:0}}>Legion Go 2</span>;
}

function ControllerNotch({label, short, icon}: typeof controllers[number]) {
  const [unavailable, setUnavailable] = useState(false);
  return <span title={label} aria-label={label}
    style={{display:"inline-flex", alignItems:"center", flexDirection:"column", gap:"3px"}}>
    {!unavailable && <img alt="" width={44} height={28}
      style={{objectFit:"contain", filter:"grayscale(1) invert(1) brightness(.6) contrast(4)"}}
      src={`https://steamloopback.host/images/controller/controller_config_controller_${icon}`}
      onError={() => setUnavailable(true)}/>}
    {short}
  </span>;
}
const controllerNotches = controllers.map((option, index) => ({
  label: <ControllerNotch {...option}/>, notchIndex: index, value: index,
}));

function Modules({initial, onStatus, closeModal}: {
  initial: PluginStatus; onStatus: (status: PluginStatus) => void; closeModal?: () => void;
}) {
  const {t} = useTranslation();
  const [status, setStatus] = useState(initial);
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);
  const busy = useRef(false);
  const [exporting, setExporting] = useState(false);
  const [exportFailed, setExportFailed] = useState(false);
  const [savedLog, setSavedLog] = useState("");
  const cpuHandoff = status.modules.cpu === false && (status.cpuProfile?.pending || status.cpuProfile?.error);
  const exportLog = async () => {
    if (busy.current) return;
    busy.current = true;
    setExporting(true);
    setExportFailed(false);
    setSavedLog("");
    try {setSavedLog(await saveDiagnostic());}
    catch {setExportFailed(true);}
    finally {busy.current = false; setExporting(false);}
  };
  useEffect(() => {
    if (pending || (!status.fanHandoffPending && !cpuHandoff)) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      clearTimeout(timer);
      try {
        const next = await getStatus(false);
        if (active && !busy.current) setStatus(next);
        if (active && next.retryOguiMs) timer = setTimeout(refresh, next.retryOguiMs);
      } catch {
        if (active) timer = setTimeout(refresh, 3000);
      }
    };
    const handler = addEventListener<[]>("panel_changed", refresh);
    void refresh();
    return () => {
      active = false;
      clearTimeout(timer);
      removeEventListener("panel_changed", handler);
    };
  }, [pending, status.fanHandoffPending, cpuHandoff]);
  const change = async (name: ModuleName | "ogui", enabled: boolean) => {
    if (busy.current) return;
    busy.current = true;
    setPending(true);
    setFailed(false);
    try {
      const next = name === "ogui" ? await setOguiEnabled(enabled) : await setModule(name, enabled);
      setStatus(next);
      onStatus(next);
      setFailed((name === "ogui" ? next.oguiEnabled : next.modules[name]) !== enabled);
    } catch (error) {
      setFailed(true);
      console.error("Legion Go 2 Controller:", error);
    } finally {
      busy.current = false;
      setPending(false);
    }
  };
  return <ModalRoot onCancel={closeModal}>
    <div style={{maxHeight: "68vh", overflowY: "auto"}}>
      <PanelSection title={t("modules")}>
        {typeof status.oguiEnabled === "boolean" && <PanelSectionRow>
          <ToggleField label={t("oguiToggle")} checked={status.oguiEnabled}
            description={status.oguiReboot ? t("oguiPending") : <span style={{whiteSpace: "pre-line"}}>{t("oguiTooltip")}</span>}
            disabled={pending || exporting} onChange={enabled => void change("ogui", enabled)}/>
        </PanelSectionRow>}
        <PanelSectionRow><Field description={t("modulesHelp")} focusable={false}/></PanelSectionRow>
        {(Object.keys(moduleLabels) as ModuleName[]).map(name => {
          const supported = status.moduleAvailable[name] !== false;
          const description = name === "fan" && status.fanHandoffPending ? "fanHandoffPending" :
            name === "cpu" && !status.modules.cpu && status.cpuProfile?.error ? "gameCpuFailed" :
            name === "cpu" && !status.modules.cpu && status.cpuProfile?.pending ? "moduleCpuHandoff" :
            name === "filter" && status.steamFilterScheduleFailed && status.steamFilterState === "pending" ? "moduleFilterScheduleFailed" :
            name === "filter" && status.steamFilterState === "pending" ? "moduleFilterRestart" : undefined;
          return <PanelSectionRow key={name}>
            <ToggleField label={t(moduleLabels[name])} checked={supported && status.modules[name]}
              description={description ? t(description) : undefined}
            disabled={pending || exporting || !supported} onChange={enabled => void change(name, enabled)}/>
          </PanelSectionRow>;
        })}
        {failed && <PanelSectionRow><Field description={t("requestFailed")} focusable={false}/></PanelSectionRow>}
        <PanelSectionRow>
          <ButtonItem layout="below" description={t("diagnosticPrivacy")}
            disabled={pending || exporting} onClick={() => void exportLog()}>
            {t(exporting ? "diagnosticSaving" : "diagnosticSave")}
          </ButtonItem>
        </PanelSectionRow>
        {(savedLog || exportFailed) && <PanelSectionRow>
          <Field description={<span role="status">{exportFailed ? t("diagnosticSaveFailed")
            : `${t("diagnosticSaved")} · ${savedLog}`}</span>} focusable={false}/>
        </PanelSectionRow>}
      </PanelSection>
    </div>
  </ModalRoot>;
}

function usePanelVisibility(panel: React.RefObject<HTMLDivElement | null>) {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const element = panel.current;
    const doc = element?.ownerDocument;
    const view = doc?.defaultView;
    if (!element || !doc || !view) return;

    let intersects = false;
    const update = () => {
      const style = view.getComputedStyle(element);
      setVisible(intersects && !doc.hidden && style.visibility === "visible"
        && !element.closest('[hidden], [aria-hidden="true"]'));
    };
    // Observe the whole pane so scrolling past the indicator does not count
    // as closing it. Quick tabs can keep inactive panes mounted.
    const intersection = new IntersectionObserver(([entry]) => {
      intersects = !!entry?.isIntersecting
        && entry.intersectionRect.width > 0 && entry.intersectionRect.height > 0;
      update();
    });
    const attributes = new MutationObserver(update);
    for (let ancestor: HTMLElement | null = element; ancestor; ancestor = ancestor.parentElement) {
      attributes.observe(ancestor, {attributes: true, attributeFilter: ["class", "style", "hidden", "aria-hidden"]});
    }
    doc.addEventListener("visibilitychange", update);
    intersection.observe(element);
    return () => {
      intersection.disconnect();
      attributes.disconnect();
      doc.removeEventListener("visibilitychange", update);
    };
  }, [panel]);
  return visible;
}

function DetachedControllerIcon({side}: {side: typeof controllerSides[number]}) {
  return <svg viewBox="0 0 24 58" width="23" height="55" fill="none" stroke="currentColor"
    strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {side === "left" ? <>
      <path d="M21.5 2 10 5C4 7 2 10 2 16v21c0 8 2 13 6 16l13.5 3Z"/>
      <circle cx="10" cy="15.5" r="4.25"/>
      <path d="m16 8 2.8 2.8M16 12l2.8 2.8M12 23v10m-5-5h10M11 39h4.5M11 44h4.5"/>
    </> : <>
      <path d="M2.5 2 14 5c6 2 8 5 8 11v21c0 8-2 13-6 16L2.5 56Z"/>
      <path d="m5 10 2.8-2.8M5 14l2.8-2.8"/>
      <g fill="currentColor" stroke="none">
        <circle cx="13.5" cy="12" r="1.25"/>
        <circle cx="17.5" cy="16" r="1.25"/>
        <circle cx="13.5" cy="20" r="1.25"/>
        <circle cx="9.5" cy="16" r="1.25"/>
      </g>
      <circle cx="11" cy="27.5" r="4.25"/>
      <rect x="6" y="35" width="10" height="10" rx="1.6"/>
      <path d="M23 18v6m0 4v6"/>
    </>}
  </svg>;
}

function ControllerBatteryRow({t, locale, visible}: {
  t: (key: MessageKey) => string; locale: string; visible: boolean;
}) {
  const [batteries, setBatteries] = useState<ControllerBatteries>({});
  useEffect(() => {
    setBatteries({});
    if (!visible) return;
    let active = true;
    void getControllerBatteries().then(snapshot => {
      if (active) setBatteries(snapshot);
    }).catch(() => undefined);
    return () => {active = false;};
  }, [visible]);

  const percent = new Intl.NumberFormat(locale, {style: "percent"});
  if (!visible || !Object.keys(batteries).length) return null;
  return <div onFocus={event => event.currentTarget.scrollIntoView({block: "nearest", inline: "nearest"})}>
    <PanelSection title={t("controllerBattery")}>
      <PanelSectionRow>
        <Field focusable highlightOnFocus childrenLayout="below" childrenContainerWidth="max">
          <div style={{display: "flex", justifyContent: "space-evenly", gap: 12}}>
            {controllerSides.map(side => {
              const level = batteries[side];
              return level === undefined ? null : <div key={side}
                style={{display: "flex", alignItems: "center", gap: 9}}>
                <DetachedControllerIcon side={side}/>
                <div>
                  <div style={{fontSize: "0.85em"}}>{t(side)}</div>
                  <strong>{percent.format(level / 100)}</strong>
                </div>
              </div>;
            })}
          </div>
        </Field>
      </PanelSectionRow>
    </PanelSection>
  </div>;
}

function BatteryProtection({t, visible}: {t: (key: MessageKey) => string; visible: boolean}) {
  const [status, setStatus] = useState<BatteryProtectionStatus>();
  const [pending, setPending] = useState(false);
  const applying = useRef(false);
  const revision = useRef(0);
  useEffect(() => {
    if (!visible || applying.current) return;
    const request = ++revision.current;
    let active = true;
    void getBatteryProtection().then(result => {
      if (active && request === revision.current) setStatus(result);
    }).catch(() => {
      if (active && request === revision.current) setStatus({enabled: null, failed: true});
    });
    return () => {active = false;};
  }, [visible]);

  const change = async (enabled: boolean) => {
    if (applying.current) return;
    applying.current = true;
    ++revision.current;
    setPending(true);
    try {
      setStatus(await setBatteryProtection(enabled));
    } catch {
      setStatus({enabled: null, failed: true});
    } finally {
      applying.current = false;
      setPending(false);
    }
  };

  if (status?.enabled == null) {
    if (status && !status.failed) return null;
    return <PanelSectionRow>
      <Field label={t("batteryProtection")} description={t(status?.failed ? "batteryProtectionFailed" : "detecting")}
        focusable={false}/>
    </PanelSectionRow>;
  }
  return <PanelSectionRow>
    <ToggleField label={t("batteryProtection")}
      description={t(status?.failed ? "batteryProtectionFailed" : "batteryProtectionLimit")}
      checked={status.enabled} disabled={pending}
      onChange={value => void change(value)}/>
  </PanelSectionRow>;
}

function OverlayGuardToggle({description, ...props}: ComponentProps<typeof ToggleField>) {
  const [focused, setFocused] = useState(false);
  return <div onFocusCapture={() => setFocused(true)}
    onBlurCapture={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false);
    }}>
    <ToggleField {...props} highlightOnFocus description={focused ? description : undefined}/>
  </div>;
}

function Content({syncWatchers, readCachedStatus}: {
  syncWatchers: (status: PluginStatus) => void;
  readCachedStatus: () => PluginStatus | undefined;
}) {
  const { t, statusText, locale } = useTranslation();
  const panel = useRef<HTMLDivElement>(null);
  const panelVisible = usePanelVisibility(panel);
  const [status,setStatus] = useState(readCachedStatus);
  const [statusConfirmed, setStatusConfirmed] = useState(false);
  const [busy,setBusy] = useState(false);
  const [failure,setFailure] = useState<"read" | "action">();
  const [gyroPreview,setGyroPreview] = useState<Mode>();
  const [controllerPreview,setControllerPreview] = useState<Controller>();
  const [selectedButton, setSelectedButton] = useState<Button>(lastSelectedButton);
  const [dsuInstallScope,setDsuInstallScope] = useState<string | null>();
  const buttonWritePending = useRef(false);
  const firstStatus = useRef(true);
  const statusRevision = useRef(0);
  const gyroNotches = modes.map(({label}, index) => ({label:t(label), notchIndex:index, value:index}));
  const buttonActions = [
    {label:t("buttonDefault"), data:"default"},
    ...functionKeys,
    {label:t("insert"), data:"Insert"},
    {label:t("end"), data:"End"},
    {label:t("escape"), data:"Escape"},
    {label:t("tab"), data:"Tab"},
    {label:t("enter"), data:"Enter"},
    {label:t("mouseLeft"), data:"MouseLeft"},
    {label:t("mouseRight"), data:"MouseRight"},
    {label:t("mouseMiddle"), data:"MouseMiddle"},
    {label:t("steamKeyboard"), data:"SteamKeyboard"},
  ];
  const selectedAction = status?.buttons?.[selectedButton] ?? "default";
  useEffect(() => {
    if (busy) return;
    let alive = true;
    let reading = false;
    let refreshOgui = firstStatus.current || panelVisible;
    let queued = false;
    let retryMs: number | undefined;
    let timer: ReturnType<typeof setTimeout>;
    const update = async (read: () => Promise<PluginStatus>) => {
      const revision = statusRevision.current;
      try {
        const next = await read();
        if (!alive || statusRevision.current !== revision) return;
        setStatus(next);
        retryMs = next.retryOguiMs;
        setStatusConfirmed(true);
        syncWatchers(next);
        setFailure(previous => previous === "read" ? undefined : previous);
      } catch (error) {
        if (!alive || statusRevision.current !== revision) return;
        retryMs = 3000;
        setFailure(previous => previous ?? "read");
        console.error("Legion Go 2 Controller:", error);
      }
    };
    const refresh = async () => {
      if (reading) { queued = true; return; }
      queued = false;
      clearTimeout(timer);
      reading = true;
      if (firstStatus.current) {
        // Read the current profile before asking OGUI to check its extension.
        await update(getPanelStatus);
        if (!alive) return;
        firstStatus.current = false;
      }
      const force = refreshOgui;
      refreshOgui = false;
      await update(() => getStatus(force));
      reading = false;
      if (alive && (queued || refreshOgui || retryMs)) timer = setTimeout(refresh, queued || refreshOgui ? 0 : retryMs);
    };
    const onVisible = () => {
      if (document.hidden) return;
      refreshOgui = true;
      void refresh();
    };
    const handler = addEventListener<[]>("panel_changed", refresh);
    void refresh();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      clearTimeout(timer);
      removeEventListener("panel_changed", handler);
      document.removeEventListener("visibilitychange", onVisible);
    };
  },[busy, syncWatchers, panelVisible]);
  const invoke = useCallback(async (fn:()=>Promise<PluginStatus>) => {
    statusRevision.current += 1;
    setBusy(true);setFailure(undefined);
    try {
      const next = await fn();
      setStatus(next);
      syncWatchers(next);
    }
    catch(error){
      setFailure("action");
      console.error("Legion Go 2 Controller:", error);
    }
    finally {setBusy(false);}
  },[syncWatchers]);
  const enabled = (name: ModuleName) => status?.modules[name] !== false;
  const gyroMode = status?.mode;
  const xbox = status?.target === "xbox-elite";
  const hasControllerSettings = enabled("vibration") || enabled("fps") || enabled("rgb");
  const showFan = enabled("fan") && status?.moduleAvailable?.fan !== false;
  const dsu = status?.gyroDsu;
  const gyroEnabled = enabled("gyro");
  const showGyroTest = gyroEnabled && !xbox;
  const gyroBlocked = xbox;
  const gyroConfirmation = ["nativeActive", "nativeRestored", "rightActive", "leftActive"]
    .includes(status?.message ?? "");
  const gyroMessage = failure ? t("requestFailed") : gyroPreview ? t("applyingGyro") :
    !status ? t("inputConnecting") :
    gyroBlocked || gyroConfirmation ? "" : statusText(status.message);
  const oguiState = status?.ogui.state ?? "checking";
  const canSwitchController = oguiState === "ready" || oguiState === "direct";
  const gameId = status?.gameId;
  const gameAmbiguous = status?.gameAmbiguous ?? false;
  const inputsLocked = !statusConfirmed || busy || gameAmbiguous;
  const profileEnabled = status?.profileEnabled ?? false;
  const profileGame = profileEnabled ? gameId ?? null : null;
  const overlayError = status?.overlayState === "offline" || status?.overlayState === "error";
  const buttonInputsLocked = inputsLocked || !status || !enabled("buttons");

  const dsuInstallOffered = !!dsu && !dsu.blocked && !dsu.installed && dsuInstallScope === profileGame;
  const dsuDescription = dsu?.blocked ? "gyroDsuBlocked" :
    dsu?.enabled && dsu.running && !dsu.rightAvailable ? "gyroDsuRightUnavailable" : "gyroDsuRight";
  const controllerMode = controllers.find(option => option.data ===
    (profileEnabled ? status?.target : status?.ogui.preferred || status?.target))?.data;
  const currentController = controllers.find(option => option.data === (controllerPreview ?? controllerMode));
  const activeControllerName = status?.targetName || t(status ? "controllerMissing" : "detecting");
  const controllerMismatch = !profileEnabled && status?.targetName && status.ogui.preferred
    && status.target !== status.ogui.preferred;
  const help = oguiHelp[oguiState];
  useEffect(() => {
    if (inputsLocked) return;
    let apply: () => Promise<PluginStatus>;
    let clear: () => void;
    if (controllerPreview) {
      clear = () => setControllerPreview(undefined);
      if (controllerPreview === controllerMode || !canSwitchController) {
        clear();
        return;
      }
      apply = () => profileGame ? updateGameProfile(profileGame, "controller", controllerPreview) : setController(controllerPreview);
    } else if (gyroPreview) {
      clear = () => setGyroPreview(undefined);
      if (gyroPreview === gyroMode || gyroBlocked) {
        clear();
        return;
      }
      apply = () => profileGame ? updateGameProfile(profileGame, "mode", gyroPreview) : setMode(gyroPreview);
    } else {
      return;
    }
    // Let the slider cross intermediate positions before applying the selection.
    const timer = setTimeout(() => {
      void invoke(apply).finally(clear);
    }, 350);
    return () => clearTimeout(timer);
  },[controllerMode, controllerPreview, gameId, gyroMode, gyroPreview, inputsLocked, invoke, canSwitchController, profileGame, gyroBlocked]);
  // A queued slider change belongs to the settings that were active when it was made.
  useEffect(() => {
    setControllerPreview(undefined);
    setGyroPreview(undefined);
    setDsuInstallScope(undefined);
  }, [gameId, gameAmbiguous, profileEnabled]);
  const applyButton = async (option: unknown) => {
    const action = buttonActions.find(({data}) => data === option);
    if (buttonInputsLocked || buttonWritePending.current || !action) return;
    // Steam can unmount the panel while completing a dropdown selection.
    // The backend verifies that the profile captured by this option is still active.
    buttonWritePending.current = true;
    try {
      await invoke(() => profileGame
        ? updateGameProfile(profileGame, selectedButton, action.data)
        : setButton(selectedButton, action.data));
    } finally {
      buttonWritePending.current = false;
    }
  };
  const filterPending = status?.steamFilterState === "pending";
  const filterUnverified = status?.steamFilterState === "unverified";
  const restartSteamButton = <PanelSectionRow>
    <ButtonItem layout="below" disabled={busy || !statusConfirmed} onClick={() => showModal(
      <ConfirmModal strTitle={t("restartSteam")}
        strDescription={t("restartConfirm")}
        strOKButtonText={t("restartSteam")} strCancelButtonText={t("cancel")}
        onOK={() => void invoke(restartSteam)}/>
    )}>{t("restartSteam")}</ButtonItem>
  </PanelSectionRow>;
  const restartMessage = status?.oguiMessage &&
    <PanelSectionRow><div>{statusText(status.oguiMessage)}</div></PanelSectionRow>;
  const oguiInstallButton = (oguiState === "missing" || oguiState === "update") &&
    <PanelSectionRow><ButtonItem layout="below" disabled={busy || !statusConfirmed} onClick={() => invoke(installOgui)}>
      {t(oguiState === "missing" ? "installOgui" : "updateOgui")}
    </ButtonItem></PanelSectionRow>;
  const oguiRestartRequired = !filterPending && oguiState === "waiting";
  return <div ref={panel} style={{paddingTop:12}}>
    <ControllerBatteryRow t={t} locale={locale} visible={panelVisible}/>
    {filterPending && <PanelSection>
      {restartSteamButton}
      {restartMessage}
      {status?.steamFilterScheduleFailed && <PanelSectionRow>
        <Field description={t("moduleFilterScheduleFailed")} focusable={false}/>
      </PanelSectionRow>}
    </PanelSection>}
    {filterUnverified && <PanelSection>
      <PanelSectionRow><Field description={t("steamFilterUnverified")} focusable={false}/></PanelSectionRow>
    </PanelSection>}
    {(enabled("controller") || enabled("cpu")) &&
      (oguiInstallButton || oguiRestartRequired || (!filterPending && restartMessage)) && <PanelSection>
      {oguiInstallButton}
      {oguiRestartRequired && restartSteamButton}
      {!filterPending && restartMessage}
    </PanelSection>}
    {enabled("profiles") && gameAmbiguous && <PanelSection>
      <PanelSectionRow><Field description={t("gameProfileAmbiguous")} focusable={false}/></PanelSectionRow>
    </PanelSection>}
    {enabled("profiles") && status && gameId && <PanelSection>
      <PanelSectionRow>
        <ToggleField label={t("useGameProfile")} description={status.gameName || gameId} checked={profileEnabled}
          disabled={!statusConfirmed || busy || !!controllerPreview || !!gyroPreview}
          onChange={enabled => invoke(() => setGameProfileEnabled(gameId, enabled))}/>
      </PanelSectionRow>
      {status.profileMessage && <PanelSectionRow><Field description={statusText(status.profileMessage)} focusable={false}/></PanelSectionRow>}
    </PanelSection>}
    {enabled("controller") && <PanelSection title={t("virtualController")}>
      {canSwitchController ? <PanelSectionRow>
        <LabeledSliderField {...sliderSteps} layout="below" max={controllers.length - 1} notchCount={controllers.length}
          label={currentController?.label || t("defaultController")}
          description={controllerPreview ? t("controllerApplying")
            : controllerMismatch ? `${t("activeController")} · ${activeControllerName}`
            : oguiState === "direct" ? t("directController") : undefined}
          value={controllers.findIndex(option => option.data === (currentController?.data ?? fallbackController))}
          notchLabels={controllerNotches} disabled={inputsLocked}
          onChange={value => {
            const option = controllers[value];
            if (option && !inputsLocked) {
              setControllerPreview(option.data === controllerMode ? undefined : option.data);
            }
          }}
        />
      </PanelSectionRow> : <PanelSectionRow>
        <Field label={activeControllerName} description={help ? t(help) : undefined} focusable={false}/>
      </PanelSectionRow>}
      {canSwitchController && !controllerMode && !controllerPreview &&
        <PanelSectionRow><ButtonItem disabled={inputsLocked} onClick={() => invoke(
          () => profileGame ? updateGameProfile(profileGame, "controller", fallbackController) : setController(fallbackController))}>
          {t("chooseSteamDeck")}
        </ButtonItem></PanelSectionRow>}
      {profileGame && status?.overlayAvailable && !controllerPreview && <>
        <PanelSectionRow>
          <OverlayGuardToggle label={t("overlayGuard")} description={t("overlayGuardHelp")}
            checked={status.gameProfile?.overlayGuard === true} disabled={inputsLocked}
            onChange={value => invoke(() => updateGameProfile(profileGame, "overlayGuard", value))}/>
        </PanelSectionRow>
        {overlayError && status.gameProfile?.overlayGuard && <PanelSectionRow>
          <ButtonItem layout="below" disabled={inputsLocked} onClick={() => invoke(() => restartOverlay(profileGame))}>
            {t("overlayRestart")}
          </ButtonItem>
        </PanelSectionRow>}
      </>}
      {!status?.gameId && status?.profileMessage && <PanelSectionRow>
        <Field description={statusText(status.profileMessage)} focusable={false}/>
      </PanelSectionRow>}
    </PanelSection>}
    {(gyroEnabled || dsu) && <PanelSection title={gyroEnabled ? t("gyro") : undefined}>
      {gyroEnabled && <>
        {!xbox && <PanelSectionRow>
          <SliderField {...sliderSteps} layout="below" max={modes.length - 1} notchCount={modes.length}
            value={Math.max(0, modes.findIndex(option => option.data === (gyroPreview ?? gyroMode)))}
            notchLabels={gyroNotches} disabled={inputsLocked || gyroBlocked || !status}
            bottomSeparator="none"
            onChange={value => {
              const option = modes[value];
              if (option && !inputsLocked && !gyroBlocked) {
                setGyroPreview(option.data === gyroMode ? undefined : option.data);
              }
            }}
          />
        </PanelSectionRow>}
        {gyroMessage && <PanelSectionRow><Field description={gyroMessage} focusable={false} bottomSeparator={dsu ? "none" : "standard"}/></PanelSectionRow>}
        {xbox && <PanelSectionRow>
          <Field description={t("xboxUnavailable")} focusable={false} bottomSeparator={dsu ? "none" : "standard"}/>
        </PanelSectionRow>}
        {status && !gyroBlocked && status.mode !== "native" && status.state === "error" &&
          <PanelSectionRow><ButtonItem layout="below" disabled={inputsLocked} onClick={()=>invoke(
            () => profileGame ? updateGameProfile(profileGame, "mode", status.mode) : setMode(status.mode))}>{t("reapplyNativeGyro")}</ButtonItem></PanelSectionRow>}
      </>}
      {dsu && <>
        <PanelSectionRow>
          <ToggleField label={t("gyroDsu")} description={t(dsuDescription)}
            bottomSeparator={showGyroTest ? "none" : "standard"}
            checked={!dsu.blocked && (dsu.enabled || dsuInstallOffered)} disabled={inputsLocked || dsu.blocked}
            onChange={enabled => {
              if (enabled && !dsu.installed) setDsuInstallScope(profileGame);
              else {
                setDsuInstallScope(undefined);
                if (dsu.installed) void invoke(() => setGyroDsu(profileGame, enabled, false));
              }
            }}/>
        </PanelSectionRow>
        {dsuInstallOffered && <PanelSectionRow>
          <ButtonItem layout="below" bottomSeparator={showGyroTest ? "none" : "standard"} disabled={inputsLocked}
            onClick={() => void invoke(() => setGyroDsu(profileGame, true, true))}>
            {t("gyroDsuInstall")}
          </ButtonItem>
        </PanelSectionRow>}
        {dsu.error && <PanelSectionRow>
          <Field description={t(dsu.error)} focusable={false} bottomSeparator={showGyroTest ? "none" : "standard"}/>
        </PanelSectionRow>}
      </>}
      {showGyroTest && <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy || !statusConfirmed}
          onClick={() => showModal(<GyroTest t={t} mode={gyroMode ?? "native"}/>)}>
          {t("gyroTestButton")}
        </ButtonItem>
      </PanelSectionRow>}
    </PanelSection>}
    {enabled("buttons") && <PanelSection title={t("extraButtons")}>
      <PanelSectionRow>
        <LabeledSliderField {...sliderSteps} layout="below" max={remappableButtons.length - 1}
          notchCount={remappableButtons.length}
          value={remappableButtons.findIndex(button => button.id === selectedButton)}
          notchLabels={remappableButtons.map((button, index) => ({
            notchIndex: index, value: index, label: <span style={{
              display: "inline-flex", flexDirection: "column", alignItems: "center",
              gap: 2, whiteSpace: "nowrap",
            }}>
              {button.label}
              <span style={{fontSize: "0.88em", opacity: 0.85}}>({t(button.position)})</span>
            </span>,
          }))}
          disabled={buttonInputsLocked}
          onChange={value => {
            const button = remappableButtons[value];
            if (buttonInputsLocked || !button || button.id === selectedButton) return;
            lastSelectedButton = button.id;
            setSelectedButton(button.id);
          }}/>
      </PanelSectionRow>
      <PanelSectionRow>
        <DropdownItem label={t("buttonAction")} rgOptions={buttonActions}
          selectedOption={selectedAction} disabled={buttonInputsLocked}
          onChange={({data}) => void applyButton(data)}/>
      </PanelSectionRow>
      {status?.buttonMessage && <PanelSectionRow><div>{statusText(status.buttonMessage)}</div></PanelSectionRow>}
      {status?.buttons && Object.keys(status.buttons).length > 0 && !status.buttonsActive && !status.buttonMessage &&
        <PanelSectionRow><div>{t("applyingButtons")}</div></PanelSectionRow>}
    </PanelSection>}
    {hasControllerSettings && <div style={{marginBlockStart: enabled("buttons") ? -18 : undefined}}>
      <SettingsSection section="controllerSettings" title={t("controllerSettings")}>
        {expanded => <>
          {expanded && <>
            {enabled("vibration") && <div style={{paddingBlockStart: 6}}>
              <VibrationSection t={t} visible={panelVisible} gameId={profileGame}
                overrides={profileGame ? status?.gameProfile?.vibration : undefined}
                hardwareRevision={status?.vibrationRevision}
                disabled={inputsLocked || !status} onProfileChange={(game, field, value) => void invoke(
                  () => updateGameProfile(game, field, value))}/>
            </div>}
            {enabled("fps") && <FpsMouseSection t={t} visible={panelVisible}/>}
          </>}
          {enabled("rgb") && <RgbSection t={t} expanded={expanded} visible={expanded && panelVisible}/>}
        </>}
      </SettingsSection>
    </div>}
    {hasControllerSettings && <hr aria-hidden="true" style={submenuDivider}/>}
    <SettingsSection section="systemSettings" title={t("systemSettings")}
      collapsedDivider={<hr aria-hidden="true" style={submenuDivider}/>}>
      {expanded => expanded && <PanelSection>
        {enabled("cpu") && <PanelSectionRow>
          <ToggleField label={t("disableCpuBoost")} checked={status?.cpuProfile?.disabled ?? false}
            description={status?.cpuProfile?.error ? t("gameCpuFailed") :
              oguiState === "direct" ? t(status?.cpuProfile?.available ? "cpuDirect" : "cpuUnavailable") :
              statusConfirmed && oguiState !== "ready" ? t("gameCpuOgui") : undefined}
            disabled={inputsLocked || !status?.cpuProfile?.available}
            onChange={disabled => invoke(() => setCpuBoostDisabled(status?.cpuProfile?.scope ?? null, disabled))}/>
        </PanelSectionRow>}
        <BatteryProtection t={t} visible={panelVisible}/>
        {showFan && <FanSection t={t} visible={panelVisible}/>}
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={!statusConfirmed || busy} onClick={() => {
            if (status) showModal(<Modules initial={status} onStatus={next => {
              statusRevision.current += 1;
              setStatus(next);
              syncWatchers(next);
            }}/>);
          }}>{t("modulesSelection")}</ButtonItem>
        </PanelSectionRow>
      </PanelSection>}
    </SettingsSection>
    {status?.fanHandoffPending && <PanelSection>
      <PanelSectionRow><Field description={t("fanHandoffPending")} focusable={false}/></PanelSectionRow>
    </PanelSection>}
    <PanelSection>
      <PanelSectionRow>
        <UpdateButton visible={panelVisible} t={t}/>
      </PanelSectionRow>
    </PanelSection>
  </div>;
}

export default definePlugin(() => {
  let stopRgb: (() => void) | undefined;
  let stopProfiles: (() => void) | undefined;
  let disposed = false;
  let retry: ReturnType<typeof setTimeout> | undefined;
  let cachedStatus: PluginStatus | undefined;
  const syncWatchers = (status: PluginStatus) => {
    if (disposed) return;
    cachedStatus = status;
    const {modules} = status;
    clearTimeout(retry);
    if (modules.rgb) stopRgb ??= watchSteamRgb();
    else {stopRgb?.(); stopRgb = undefined;}
    if (modules.profiles) stopProfiles ??= watchActiveGame();
    else {stopProfiles?.(); stopProfiles = undefined;}
  };
  const initialize = () => {
    if (cachedStatus || disposed) return;
    void getStatus(false).then(status => {
      if (!cachedStatus) syncWatchers(status);
    }).catch(() => {
      if (!cachedStatus && !disposed) retry = setTimeout(initialize, 1000);
    });
  };
  initialize();
  return {
    name: "Legion Go 2 Controller",
    titleView: <ControllerTitle/>,
    content: <Content syncWatchers={syncWatchers} readCachedStatus={() => cachedStatus}/>,
    icon: <LegionGoIcon/>,
    onDismount: () => {
      disposed = true;
      clearTimeout(retry);
      stopProfiles?.();
      stopRgb?.();
    },
  };
});
