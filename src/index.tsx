import { ButtonItem, ConfirmModal, DropdownItem, Field, ModalRoot, PanelSection, PanelSectionRow, SliderField, ToggleField, showModal, staticClasses } from "@decky/ui";
import { definePlugin, callable } from "@decky/api";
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
type OguiState = "checking" | "missing" | "update" | "waiting" | "ready" | "unavailable";
type Status = { target: string; targetName: string; mode: Mode; state: string; message: string; buttons: Partial<Record<Button, string>>; buttonsActive: boolean; buttonMessage: string; ogui: {state: OguiState; preferred: string}; oguiMessage: string };
type ProfileStatus = {gameId: string | null; gameName: string; gameAmbiguous: boolean; profileEnabled: boolean; profileMessage: string;
  gameProfile?: {vibration?: VibrationOverrides} | null};
type PluginStatus = Status & ProfileStatus & {
  modules: Record<ModuleName, boolean>;
  moduleAvailable: Partial<Record<ModuleName, boolean>>;
  steamFilterState: "ready" | "pending" | "unverified" | null;
  steamFilterScheduleFailed: boolean;
  fanHandoffPending: boolean;
  vibrationRevision: number;
  gyroDsu: {installed: boolean; enabled: boolean; blocked: boolean; running: boolean;
    rightAvailable: boolean; error: MessageKey | null} | null;
};
const getStatus = callable<[refreshOgui: boolean],PluginStatus>("get_status");
const installOgui = callable<[],PluginStatus>("install_ogui_extension");
const restartSteam = callable<[],PluginStatus>("restart_steam");
const setController = callable<[Controller],PluginStatus>("set_controller");
const setMode = callable<[Mode],PluginStatus>("set_mode");
const setButton = callable<[Button,string],PluginStatus>("set_button");
const updateGameProfile = callable<[string, Button | VibrationField | "controller" | "mode", string | boolean],PluginStatus>("update_game_profile");
const setGameProfileEnabled = callable<[string, boolean],PluginStatus>("set_game_profile_enabled");
const setGyroDsu = callable<[string | null, boolean, boolean],PluginStatus>("set_gyro_dsu");
const moduleLabels = {
  controller: "virtualController", gyro: "moduleGyro", dsu: "gyroDsu", buttons: "extraButtons",
  vibration: "vibration", fps: "fpsMouse", rgb: "moduleRgb", fan: "fanControl",
  filter: "moduleFilter", profiles: "moduleProfiles",
} satisfies Record<string, MessageKey>;
type ModuleName = keyof typeof moduleLabels;
const setModule = callable<[ModuleName, boolean], PluginStatus>("set_module");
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
  {label:"left", data:"left"},
  {label:"right", data:"right"},
  {label:"both", data:"native"},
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

function Modules({initial, onStatus, closeModal}: {
  initial: PluginStatus; onStatus: (status: PluginStatus) => void; closeModal?: () => void;
}) {
  const {t} = useTranslation();
  const [status, setStatus] = useState(initial);
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);
  const busy = useRef(false);
  useEffect(() => {
    if (pending || !status.fanHandoffPending) return;
    let active = true;
    const timer = setInterval(() => {
      void getStatus(false).then(next => {
        if (active && !busy.current) setStatus(next);
      }).catch(() => undefined);
    }, 1000);
    return () => {active = false; clearInterval(timer);};
  }, [pending, status.fanHandoffPending]);
  const change = async (name: ModuleName, enabled: boolean) => {
    if (busy.current) return;
    busy.current = true;
    setPending(true);
    setFailed(false);
    try {
      const next = await setModule(name, enabled);
      setStatus(next);
      onStatus(next);
      setFailed(next.modules[name] !== enabled);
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
        <PanelSectionRow><Field description={t("modulesHelp")} focusable={false}/></PanelSectionRow>
        {(Object.keys(moduleLabels) as ModuleName[]).map(name => {
          const supported = status.moduleAvailable[name] !== false;
          const description = name === "fan" && status.fanHandoffPending ? "fanHandoffPending" :
            name === "filter" && status.steamFilterScheduleFailed && status.steamFilterState === "pending" ? "moduleFilterScheduleFailed" :
            name === "filter" && status.steamFilterState === "pending" ? "moduleFilterRestart" : undefined;
          return <PanelSectionRow key={name}>
            <ToggleField label={t(moduleLabels[name])} checked={supported && status.modules[name]}
              description={description ? t(description) : undefined}
              disabled={pending || !supported} onChange={enabled => void change(name, enabled)}/>
          </PanelSectionRow>;
        })}
        {failed && <PanelSectionRow><Field description={t("requestFailed")} focusable={false}/></PanelSectionRow>}
      </PanelSection>
    </div>
  </ModalRoot>;
}

function Content({syncWatchers}: {syncWatchers: (status: PluginStatus) => void}) {
  const { t, statusText } = useTranslation();
  const [status,setStatus] = useState<PluginStatus>();
  const [busy,setBusy] = useState(false);
  const [failure,setFailure] = useState<"read" | "action">();
  const [gyroPreview,setGyroPreview] = useState<Mode>();
  const [controllerPreview,setControllerPreview] = useState<Controller>();
  const [dsuInstallScope,setDsuInstallScope] = useState<string | null>();
  const firstStatus = useRef(true);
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
  useEffect(() => {
    if (busy) return;
    let alive = true;
    const update = (refreshOgui = false) => {getStatus(refreshOgui).then(s => {
      if (alive) {
        setStatus(s);
        syncWatchers(s);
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
  },[busy, syncWatchers]);
  const invoke = useCallback(async (fn:()=>Promise<PluginStatus>) => {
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
  const dsu = status?.gyroDsu;
  const gyroBlocked = xbox;
  const gyroConfirmation = ["nativeActive", "nativeRestored", "rightActive", "leftActive"]
    .includes(status?.message ?? "");
  const gyroMessage = failure ? t("requestFailed") : gyroPreview ? t("applyingGyro") :
    !status ? t("inputConnecting") :
    gyroBlocked || gyroConfirmation ? "" : statusText(status.message);
  const oguiState = status?.ogui.state ?? "checking";
  const gameId = status?.gameId;
  const gameAmbiguous = status?.gameAmbiguous ?? false;
  const inputsLocked = busy || gameAmbiguous;
  const profileEnabled = status?.profileEnabled ?? false;
  const profileGame = profileEnabled ? gameId ?? null : null;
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
      if (controllerPreview === controllerMode || oguiState !== "ready") {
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
  },[controllerMode, controllerPreview, gameId, gyroMode, gyroPreview, inputsLocked, invoke, oguiState, profileGame, gyroBlocked]);
  // A queued slider change belongs to the settings that were active when it was made.
  useEffect(() => {
    setControllerPreview(undefined);
    setGyroPreview(undefined);
    setDsuInstallScope(undefined);
  }, [gameId, gameAmbiguous, profileEnabled]);
  const applyButton = (button: Button, key: string) => invoke(
    () => profileGame ? updateGameProfile(profileGame, button, key) : setButton(button, key));
  const filterPending = status?.steamFilterState === "pending";
  const filterUnverified = status?.steamFilterState === "unverified";
  const restartSteamButton = <PanelSectionRow>
    <ButtonItem layout="below" disabled={busy} onClick={() => showModal(
      <ConfirmModal strTitle={t("restartSteam")}
        strDescription={t("restartConfirm")}
        strOKButtonText={t("restartSteam")} strCancelButtonText={t("cancel")}
        onOK={() => void invoke(restartSteam)}/>
    )}>{t("restartSteam")}</ButtonItem>
  </PanelSectionRow>;
  const restartMessage = status?.oguiMessage &&
    <PanelSectionRow><div>{statusText(status.oguiMessage)}</div></PanelSectionRow>;
  return <div style={{paddingTop:12}}>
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
    {enabled("profiles") && gameAmbiguous && <PanelSection>
      <PanelSectionRow><Field description={t("gameProfileAmbiguous")} focusable={false}/></PanelSectionRow>
    </PanelSection>}
    {enabled("profiles") && status && gameId && <PanelSection>
      <PanelSectionRow>
        <ToggleField label={t("useGameProfile")} description={status.gameName || gameId} checked={profileEnabled}
          disabled={busy || !!controllerPreview || !!gyroPreview}
          onChange={enabled => invoke(() => setGameProfileEnabled(gameId, enabled))}/>
      </PanelSectionRow>
      {status.profileMessage && <PanelSectionRow><Field description={statusText(status.profileMessage)} focusable={false}/></PanelSectionRow>}
    </PanelSection>}
    {enabled("controller") && <PanelSection title={t("virtualController")}>
      {oguiState === "ready" ? <PanelSectionRow>
        <IconSliderField {...sliderSteps} layout="below" max={controllers.length - 1} notchCount={controllers.length}
          label={currentController?.label || t("defaultController")}
          description={controllerPreview ? t("controllerApplying")
            : controllerMismatch ? `${t("activeController")} · ${activeControllerName}` : undefined}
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
      {oguiState === "ready" && !controllerMode && !controllerPreview &&
        <PanelSectionRow><ButtonItem disabled={inputsLocked} onClick={() => invoke(
          () => profileGame ? updateGameProfile(profileGame, "controller", fallbackController) : setController(fallbackController))}>
          {t("chooseSteamDeck")}
        </ButtonItem></PanelSectionRow>}
      {(oguiState === "missing" || oguiState === "update") &&
        <PanelSectionRow><ButtonItem layout="below" disabled={busy} onClick={()=>invoke(installOgui)}>
          {t(oguiState === "missing" ? "installOgui" : "updateOgui")}
        </ButtonItem></PanelSectionRow>}
      {!filterPending && oguiState === "waiting" && restartSteamButton}
      {!filterPending && restartMessage}
      {!status?.gameId && status?.profileMessage && <PanelSectionRow>
        <Field description={statusText(status.profileMessage)} focusable={false}/>
      </PanelSectionRow>}
    </PanelSection>}
    {enabled("gyro") && <PanelSection title={t("gyro")}>
      {!xbox && <PanelSectionRow>
        <SliderField {...sliderSteps} layout="below" max={modes.length - 1} notchCount={modes.length}
          value={Math.max(0, modes.findIndex(option => option.data === (gyroPreview ?? gyroMode)))}
          notchLabels={gyroNotches} disabled={inputsLocked || gyroBlocked || !status}
          bottomSeparator={gyroMessage || xbox ? "none" : "standard"}
          onChange={value => {
            const option = modes[value];
            if (option && !inputsLocked && !gyroBlocked) {
              setGyroPreview(option.data === gyroMode ? undefined : option.data);
            }
          }}
        />
      </PanelSectionRow>}
      {gyroMessage && <PanelSectionRow><Field description={gyroMessage} focusable={false} bottomSeparator="standard"/></PanelSectionRow>}
      {xbox && <PanelSectionRow>
        <Field description={t("xboxUnavailable")} focusable={false} bottomSeparator="standard"/>
      </PanelSectionRow>}
      {status && !gyroBlocked && status.mode !== "native" && status.state === "error" &&
        <PanelSectionRow><ButtonItem layout="below" disabled={inputsLocked} onClick={()=>invoke(
          () => profileGame ? updateGameProfile(profileGame, "mode", status.mode) : setMode(status.mode))}>{t("reapplyNativeGyro")}</ButtonItem></PanelSectionRow>}
      {!xbox && <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy || !status}
          onClick={() => showModal(<GyroTest t={t} mode={gyroMode ?? "native"}/>)}>
          {t("gyroTestButton")}
        </ButtonItem>
      </PanelSectionRow>}
    </PanelSection>}
    {dsu && <PanelSection>
      <PanelSectionRow>
        <ToggleField label={t("gyroDsu")} description={t(dsuDescription)}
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
        <ButtonItem layout="below" disabled={inputsLocked}
          onClick={() => void invoke(() => setGyroDsu(profileGame, true, true))}>
          {t("gyroDsuInstall")}
        </ButtonItem>
      </PanelSectionRow>}
      {dsu?.error && <PanelSectionRow><Field description={t(dsu.error)} focusable={false}/></PanelSectionRow>}
    </PanelSection>}
    {enabled("buttons") && <PanelSection title={t("extraButtons")}>
      <PanelSectionRow>
        <DropdownItem label={t("desktop")} rgOptions={buttonActions}
          selectedOption={status?.buttons?.desktop ?? "default"} disabled={inputsLocked || !status}
          onChange={option=>applyButton("desktop",option.data)}/>
      </PanelSectionRow>
      <PanelSectionRow>
        <DropdownItem label={t("page")} description={t("pageHelp")}
          rgOptions={buttonActions} selectedOption={status?.buttons?.page ?? "default"} disabled={inputsLocked || !status}
          onChange={option=>applyButton("page",option.data)}/>
      </PanelSectionRow>
      {(["m1", "m2"] as const).map(button => <PanelSectionRow key={button}>
        <DropdownItem label={button.toUpperCase()} rgOptions={buttonActions}
          selectedOption={status?.buttons?.[button] ?? "default"} disabled={inputsLocked || !status}
          onChange={option=>applyButton(button,option.data)}/>
      </PanelSectionRow>)}
      {status?.buttonMessage && <PanelSectionRow><div>{statusText(status.buttonMessage)}</div></PanelSectionRow>}
      {status?.buttons && Object.keys(status.buttons).length > 0 && !status.buttonsActive && !status.buttonMessage &&
        <PanelSectionRow><div>{t("applyingButtons")}</div></PanelSectionRow>}
    </PanelSection>}
    {enabled("vibration") && <VibrationSection t={t} gameId={profileGame} overrides={profileGame ? status?.gameProfile?.vibration : undefined}
      hardwareRevision={status?.vibrationRevision}
      disabled={inputsLocked || !status} onProfileChange={(game, field, value) => void invoke(
        () => updateGameProfile(game, field, value))}/>}
    {enabled("fps") && <FpsMouseSection t={t}/>}
    {enabled("rgb") && <RgbSection t={t}/>}
    {enabled("fan") && <FanSection t={t}/>}
    {status?.fanHandoffPending && <PanelSection>
      <PanelSectionRow><Field description={t("fanHandoffPending")} focusable={false}/></PanelSectionRow>
    </PanelSection>}
    <PanelSection title={t("modulesSelection")}>
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={!status || busy} onClick={() => {
          if (status) showModal(<Modules initial={status} onStatus={next => {
            setStatus(next);
            syncWatchers(next);
          }}/>);
        }}>{t("modules")}</ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <Field description={<span style={{display:"block", width:"100%", textAlign:"center"}}>v1.0.0</span>}
          focusable={false} bottomSeparator="none"/>
      </PanelSectionRow>
    </PanelSection>
  </div>;
}

export default definePlugin(() => {
  let stopRgb: (() => void) | undefined;
  let stopProfiles: (() => void) | undefined;
  let disposed = false;
  let initialized = false;
  let retry: ReturnType<typeof setTimeout> | undefined;
  const syncWatchers = ({modules}: PluginStatus) => {
    if (disposed) return;
    initialized = true;
    clearTimeout(retry);
    if (modules.rgb) stopRgb ??= watchSteamRgb();
    else {stopRgb?.(); stopRgb = undefined;}
    if (modules.profiles) stopProfiles ??= watchActiveGame();
    else {stopProfiles?.(); stopProfiles = undefined;}
  };
  const initialize = () => {
    if (initialized || disposed) return;
    void getStatus(false).then(syncWatchers).catch(() => {
      if (!initialized && !disposed) retry = setTimeout(initialize, 1000);
    });
  };
  initialize();
  return {
    name: "Legion Go 2 Controller",
    titleView: <ControllerTitle/>,
    content: <Content syncWatchers={syncWatchers}/>,
    icon: <LegionGoIcon/>,
    onDismount: () => {
      disposed = true;
      clearTimeout(retry);
      stopProfiles?.();
      stopRgb?.();
    },
  };
});
