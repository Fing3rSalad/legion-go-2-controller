import { ButtonItem, ConfirmModal, DropdownItem, Field, PanelSection, PanelSectionRow, SliderField, ToggleField, showModal, staticClasses } from "@decky/ui";
import { definePlugin, callable } from "@decky/api";
import { useState, useEffect, useCallback, useLayoutEffect, useRef } from "react";
import type { ComponentProps, ComponentType, ReactNode } from "react";
import { useTranslation } from "./i18n";
import type { MessageKey } from "./i18n";
import { RgbSection, watchSteamRgb } from "./rgb";
import { GyroTest, type Mode } from "./gyro-test";
import { FanSection } from "./fan";
type Button = "desktop" | "page";
type Controller = "xbox-elite" | "ds5-edge" | "deck-uhid";
type OguiState = "checking" | "missing" | "update" | "waiting" | "ready" | "unavailable";
type Status = { target: string; targetName: string; mode: Mode; state: string; message: string; auto: boolean; calibrated: boolean; running: boolean; buttons: Partial<Record<Button, string>>; buttonsActive: boolean; buttonMessage: string; ogui: {state: OguiState; preferred: string}; oguiMessage: string };
const getStatus = callable<[refreshOgui: boolean],Status>("get_status");
const installOgui = callable<[],Status>("install_ogui_extension");
const restartSteam = callable<[],Status>("restart_steam");
const setController = callable<[Controller],Status>("set_controller");
const setMode = callable<[Mode],Status>("set_mode");
const setButton = callable<[Button,string],Status>("set_button");
const calibrate = callable<[],Status>("recalibrate");
const setAuto = callable<[boolean],Status>("set_auto");
const controllers: {label: string; short: string; data: Controller; icon: string}[] = [
  {label:"Xbox One Elite", short:"Xbox", data:"xbox-elite", icon:"xboxelite.png"},
  {label:"DualSense Edge", short:"Edge", data:"ds5-edge", icon:"ps5.png"},
  {label:"Steam Deck", short:"Deck", data:"deck-uhid", icon:"steam_deck.svg"},
];
// Steam renders the notch label as a React child. Decky's type only declares text.
const IconSliderField = SliderField as ComponentType<Omit<ComponentProps<typeof SliderField>, "notchLabels"> & {
  notchLabels: {notchIndex: number; value: number; label: ReactNode}[];
}>;
const sliderSteps = {
  min: 0, step: 1, minimumDpadGranularity: 1,
  validValues: "steps" as const, notchTicksVisible: false, showValue: false,
};
const fallbackController: Controller = "deck-uhid";
const oguiHelp: Record<OguiState, MessageKey | null> = {
  checking: "oguiChecking",
  missing: "oguiMissing",
  update: "oguiUpdate",
  waiting: "oguiWaiting",
  ready: null,
  unavailable: "oguiUnavailable",
};
const modes: {label: MessageKey; data: Mode}[] = [
  {label:"default", data:"native"},
  {label:"right", data:"right"},
  {label:"left", data:"left"},
  {label:"both", data:"both"},
];
const functionKeys = Array.from({length:12}, (_value,index) => ({label:`F${index+1}`, data:`F${index+1}`}));

function LegionGoIcon() {
  return <svg viewBox="0 0 32 24" width="28" height="22" fill="none" stroke="currentColor"
    strokeWidth="1.45" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M7.5 5.2h17c3.4 0 5.7 2.2 5.7 5.4v4.2c0 2.5-1.6 4-4.1 4h-1.6l-1.3-.7H8.8l-1.3.7H5.9c-2.5 0-4.1-1.5-4.1-4v-4.2c0-3.2 2.3-5.4 5.7-5.4Z"/>
    <rect x="7.5" y="5.2" width="17" height="12.9" rx="1"/>
    <circle cx="4.7" cy="10" r="1.1"/>
    <path d="M3.55 14.55h2.3m-1.15-1.15v2.3"/>
    <circle cx="27.35" cy="13.35" r="1.05"/>
    <path d="M26.55 16.2h1.6" strokeWidth="1.1"/>
    <g fill="currentColor" stroke="none">
      <circle cx="27.35" cy="8.15" r=".48"/>
      <circle cx="28.35" cy="9.15" r=".48"/>
      <circle cx="27.35" cy="10.15" r=".48"/>
      <circle cx="26.35" cy="9.15" r=".48"/>
    </g>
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

function Content() {
  const { t, statusText } = useTranslation();
  const [status,setStatus] = useState<Status>();
  const [busy,setBusy] = useState(false);
  const [failure,setFailure] = useState<"read" | "action">();
  const [gyroPreview,setGyroPreview] = useState<Mode>();
  const [controllerPreview,setControllerPreview] = useState<Controller>();
  const [calibrationRequested,setCalibrationRequested] = useState(false);
  const firstStatus = useRef(true);
  const gyroNotches = modes.map(({label}, index) => ({label:t(label), notchIndex:index, value:index}));
  const buttonActions = [
    {label:t("buttonDefault"), data:"default"},
    ...functionKeys,
    {label:t("insert"), data:"Insert"},
    {label:t("end"), data:"End"},
    {label:t("escape"), data:"Escape"},
    {label:t("tab"), data:"Tab"},
  ];
  useEffect(() => {
    if (busy) return;
    let alive = true;
    const update = (refreshOgui = false) => {getStatus(refreshOgui).then(s => {
      if (alive) {
        setStatus(s);
        setFailure(previous => previous === "read" ? undefined : previous);
      }
    }).catch(error => {
      if (alive) setFailure(previous => previous ?? "read");
      console.error("Legion Go 2 Controller:", error);
    });};
    const onVisible = () => { if (!document.hidden) update(true); };
    update(firstStatus.current);
    firstStatus.current = false;
    const interval = setInterval(() => update(),1000);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      clearInterval(interval);
      document.removeEventListener("visibilitychange", onVisible);
    };
  },[busy]);
  const invoke = useCallback(async (fn:()=>Promise<Status>) => {
    setBusy(true);setFailure(undefined);
    try {setStatus(await fn());}
    catch(error){
      setFailure("action");
      console.error("Legion Go 2 Controller:", error);
    }
    finally {setBusy(false);}
  },[]);
  const gyroMode = status?.mode;
  const xbox = status?.target === "xbox-elite";
  const calibrationInProgress = status?.state === "calibration";
  const showCalibrationHelp = calibrationRequested && (busy || status?.state === "starting");
  const calibrationDescription = calibrationRequested && calibrationInProgress ? statusText(status?.message)
    : showCalibrationHelp ? t("calibrationHelp") : undefined;
  const gyroConfirmation = ["nativeActive", "nativeRestored", "rightActive", "leftActive", "bothActive"]
    .includes(status?.message ?? "");
  const gyroMessage = failure ? t("requestFailed") : gyroPreview ? t("applyingGyro") :
    xbox ? t("xboxUnavailable") : !status ? t("inputConnecting") :
    gyroConfirmation || calibrationDescription ? "" : statusText(status.message);
  const oguiState = status?.ogui.state ?? "checking";
  const controllerMode = controllers.find(option => option.data === (status?.ogui.preferred || status?.target))?.data;
  const currentController = controllers.find(option => option.data === (controllerPreview ?? controllerMode));
  const activeControllerName = status?.targetName || t(status ? "controllerMissing" : "detecting");
  const controllerMismatch = status?.targetName && status.ogui.preferred
    && status.target !== status.ogui.preferred;
  const help = oguiHelp[oguiState];
  useEffect(() => {
    if (calibrationRequested && !busy && status?.state !== "starting" && !calibrationInProgress) {
      setCalibrationRequested(false);
    }
  }, [calibrationRequested, busy, status?.state, calibrationInProgress]);
  useEffect(() => {
    if (busy) return;
    let apply: () => Promise<Status>;
    let clear: () => void;
    if (controllerPreview) {
      clear = () => setControllerPreview(undefined);
      if (controllerPreview === controllerMode || oguiState !== "ready") {
        clear();
        return;
      }
      apply = () => setController(controllerPreview);
    } else if (gyroPreview) {
      clear = () => setGyroPreview(undefined);
      if (gyroPreview === gyroMode || xbox) {
        clear();
        return;
      }
      apply = () => setMode(gyroPreview);
    } else {
      return;
    }
    // Let the slider cross intermediate positions before applying the selection.
    const timer = setTimeout(() => {
      void invoke(apply).finally(clear);
    }, 350);
    return () => clearTimeout(timer);
  },[busy, controllerMode, controllerPreview, gyroMode, gyroPreview, invoke, oguiState, xbox]);
  return <div style={{paddingTop:12}}>
    <PanelSection title={t("virtualController")}>
      {oguiState === "ready" ? <PanelSectionRow>
        <IconSliderField {...sliderSteps} layout="below" max={controllers.length - 1} notchCount={controllers.length}
          label={currentController?.label || t("defaultController")}
          description={controllerPreview ? t("controllerApplying")
            : controllerMismatch ? `${t("activeController")} · ${activeControllerName}` : undefined}
          value={controllers.findIndex(option => option.data === (currentController?.data ?? fallbackController))}
          notchLabels={controllerNotches} disabled={busy}
          onChange={value => {
            const option = controllers[value];
            if (option && !busy) {
              setControllerPreview(option.data === controllerMode ? undefined : option.data);
            }
          }}
        />
      </PanelSectionRow> : <PanelSectionRow>
        <Field label={activeControllerName} description={help ? t(help) : undefined} focusable={false}/>
      </PanelSectionRow>}
      {oguiState === "ready" && !controllerMode && !controllerPreview &&
        <PanelSectionRow><ButtonItem disabled={busy} onClick={() => invoke(() => setController(fallbackController))}>
          {t("chooseSteamDeck")}
        </ButtonItem></PanelSectionRow>}
      {(oguiState === "missing" || oguiState === "update") &&
        <PanelSectionRow><ButtonItem disabled={busy} onClick={()=>invoke(installOgui)}>
          {t(oguiState === "missing" ? "installOgui" : "updateOgui")}
        </ButtonItem></PanelSectionRow>}
      {oguiState === "waiting" && <PanelSectionRow>
        <ButtonItem disabled={busy} onClick={() => showModal(
          <ConfirmModal strTitle={t("restartSteam")}
            strDescription={t("restartConfirm")}
            strOKButtonText={t("restartSteam")} strCancelButtonText={t("cancel")}
            onOK={() => void invoke(restartSteam)}/>
        )}>{t("restartSteam")}</ButtonItem>
      </PanelSectionRow>}
      {status?.oguiMessage && <PanelSectionRow><div>{statusText(status.oguiMessage)}</div></PanelSectionRow>}
    </PanelSection>
    <PanelSection title={t("gyro")}>
      <PanelSectionRow>
        <SliderField {...sliderSteps} layout="below" max={modes.length - 1} notchCount={modes.length}
          value={Math.max(0, modes.findIndex(option => option.data === (gyroPreview ?? gyroMode)))}
          notchLabels={gyroNotches} disabled={busy || xbox || !status}
          bottomSeparator={gyroMessage ? "none" : "standard"}
          onChange={value => {
            const option = modes[value];
            if (option && !busy && !xbox) {
              setGyroPreview(option.data === gyroMode ? undefined : option.data);
            }
          }}
        />
      </PanelSectionRow>
      {gyroMessage && <PanelSectionRow><Field description={gyroMessage} focusable={false} bottomSeparator="standard"/></PanelSectionRow>}
      {xbox && gyroMode !== "native" &&
        <PanelSectionRow><ButtonItem disabled={busy} onClick={()=>invoke(()=>setMode("native"))}>{t("gyroDefault")}</ButtonItem></PanelSectionRow>}
      {status && !xbox && status.mode !== "native" && ["stopped", "error"].includes(status.state) &&
        <PanelSectionRow><ButtonItem layout="below" disabled={busy} onClick={()=>invoke(()=>setMode(status.mode))}>{t("relayRestart")}</ButtonItem></PanelSectionRow>}
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy || !status}
          onClick={() => showModal(<GyroTest t={t} mode={xbox ? "native" : gyroMode ?? "native"}/>)}>
          {t("gyroTestButton")}
        </ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy || xbox || status?.mode==="native" || !status || calibrationInProgress || showCalibrationHelp}
          description={calibrationDescription} onClick={() => {
            setCalibrationRequested(true);
            return invoke(calibrate);
          }}>
          {t("recalibrate")}
        </ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <ToggleField label={t("autoResume")} checked={status?.auto ?? false} disabled={busy || !status} onChange={(v)=>invoke(()=>setAuto(v))}/>
      </PanelSectionRow>
    </PanelSection>
    <PanelSection title={t("leftButtons")}>
      <PanelSectionRow>
        <DropdownItem label={t("desktop")} rgOptions={buttonActions}
          selectedOption={status?.buttons?.desktop ?? "default"} disabled={busy || !status}
          onChange={option=>invoke(()=>setButton("desktop",option.data))}/>
      </PanelSectionRow>
      <PanelSectionRow>
        <DropdownItem label={t("page")} description={t("pageHelp")}
          rgOptions={buttonActions} selectedOption={status?.buttons?.page ?? "default"} disabled={busy || !status}
          onChange={option=>invoke(()=>setButton("page",option.data))}/>
      </PanelSectionRow>
      {status?.buttonMessage && <PanelSectionRow><div>{statusText(status.buttonMessage)}</div></PanelSectionRow>}
      {status?.buttons && Object.keys(status.buttons).length > 0 && !status.buttonsActive && !status.buttonMessage &&
        <PanelSectionRow><div>{t("applyingButtons")}</div></PanelSectionRow>}
    </PanelSection>
    <RgbSection t={t}/>
    <FanSection t={t}/>
    <PanelSection>
      <PanelSectionRow>
        <Field description={<span style={{display:"block", width:"100%", textAlign:"center"}}>v0.7.0</span>}
          focusable={false} bottomSeparator="none"/>
      </PanelSectionRow>
    </PanelSection>
  </div>;
}

export default definePlugin(() => ({
  name: "Legion Go 2 Controller",
  titleView: <ControllerTitle/>,
  content: <Content/>,
  icon: <LegionGoIcon/>,
  onDismount: watchSteamRgb(),
}));
