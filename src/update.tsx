import { callable, toaster } from "@decky/api";
import { ButtonItem, ConfirmModal, showModal } from "@decky/ui";
import { useEffect, useState } from "react";
import { version } from "../package.json";
import type { MessageKey } from "./i18n";

type Release = {status:"current" | "error"} |
  {status:"saved" | "conflict"; path:string} |
  {status:"available"; version:string; path:string; token:string};
const release = callable<[string], Release>("plugin_release");
const cacheKey = "LegionGo2Controller.update";
type Label = "updateCurrent" | "updateAvailable" | "updateRetry";
let pending: Promise<Release> | undefined;
let memory: string | undefined;

function day() {
  return version + "/" + new Date().toDateString() + "/";
}

function cached(): Label | undefined {
  let value = memory;
  try { value ??= localStorage.getItem(cacheKey) ?? undefined; } catch {}
  for (const key of ["updateCurrent", "updateAvailable", "updateRetry"] as const) {
    if (value === day() + key) return key;
  }
}

function label(result: Release): Label {
  return result.status === "current" ? "updateCurrent" :
    result.status === "error" ? "updateRetry" : "updateAvailable";
}

function lookup(token = "") {
  if (pending) return pending;
  const today = day();
  pending = release(token).catch((): Release => ({status:"error"})).then(result => {
    memory = today + label(result);
    try { localStorage.setItem(cacheKey, memory); } catch {}
    return result;
  }).finally(() => { pending = undefined; });
  return pending;
}

export function UpdateButton({visible, t}: {visible:boolean; t:(key:MessageKey) => string}) {
  const [status, setStatus] = useState<MessageKey>("updateChecking");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!visible) return;
    const previous = cached();
    if (previous && !pending) {
      setStatus(previous);
      return;
    }
    let active = true;
    setStatus("updateChecking");
    void lookup().then(result => { if (active) setStatus(label(result)); });
    return () => { active = false; };
  }, [visible]);

  async function check(token = "") {
    if (busy) return;
    setBusy(true);
    setStatus(token ? "updateDownloading" : "updateChecking");
    const result = await lookup(token);
    setStatus(label(result));
    setBusy(false);
    if (result.status === "available") {
      showModal(<ConfirmModal strTitle={t("updateVersion") + " " + result.version}
        strDescription={t("updateConfirm").replace("{path}", result.path)}
        strOKButtonText={t("updateDownload")} strCancelButtonText={t("cancel")}
        onOK={() => void check(result.token)}/>);
      return;
    }
    const body = result.status === "saved" ? t("updateSaved").replace("{path}", result.path)
      : result.status === "conflict" ? t("updateConflict").replace("{path}", result.path)
      : result.status === "current" ? t("updateCurrent") : t("updateFailed");
    toaster.toast({title:"Legion Go 2 Controller", body});
  }

  return <ButtonItem layout="below" disabled={busy} onClick={() => void check()}>
    <span style={{display:"flex", flexDirection:"column", textAlign:"center", lineHeight:1.2}}>
      <span>{t("updateVersion")} {version}</span>
      <span aria-live="polite" style={{fontSize:12}}>{t(status)}</span>
    </span>
  </ButtonItem>;
}
