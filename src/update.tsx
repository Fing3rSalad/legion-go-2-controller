import { callable, toaster } from "@decky/api";
import { ButtonItem, ConfirmModal, DialogButton, showModal } from "@decky/ui";
import { useEffect, useRef, useState } from "react";
import { version } from "../package.json";
import type { MessageKey } from "./i18n";

type Release = {status:"current" | "error"} |
  {status:"saved" | "conflict"; path:string; version:string; notes:string} |
  {status:"available"; version:string; path:string; token:string; notes:string};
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

function ReleaseNotes({body}: {body:string}) {
  const box = useRef<HTMLDivElement>(null);
  const [overflow, setOverflow] = useState(false);
  useEffect(() => {
    const node = box.current;
    if (!node) return;
    const measure = () => setOverflow(node.scrollHeight > node.clientHeight + 1);
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    measure();
    return () => observer.disconnect();
  }, []);
  // Keep GitHub content as plain text, including any embedded HTML.
  const text = body.replace(/\r/g, "").replace(/^#{1,6}\s+/gm, "")
    .replace(/^[-*] /gm, "• ").replace(/!?\[([^\]\n]+)\]\([^)\n]*\)/g, "$1")
    .replace(/\*\*([^*\n]+)\*\*/g, "$1").replace(/`([^`\n]+)`/g, "$1");
  function scroll(direction:number) {
    const node = box.current;
    if (node) node.scrollTop += direction * Math.max(1, node.clientHeight - 24);
  }
  return <div style={{display:"flex", gap:10, marginBottom:12}}>
    <div ref={box} style={{flex:1, minWidth:0, maxHeight:"30vh", overflowY:"auto",
      whiteSpace:"pre-wrap", overflowWrap:"anywhere", fontSize:15, lineHeight:1.4}}>{text}</div>
    {overflow && <div style={{display:"flex", flexDirection:"column", gap:6}}>
      <DialogButton style={{minWidth:44}} onClick={() => scroll(-1)}>↑</DialogButton>
      <DialogButton style={{minWidth:44}} onClick={() => scroll(1)}>↓</DialogButton>
    </div>}
  </div>;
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
    if (!token && "version" in result) {
      const available = result.status === "available";
      const message = available ? "updateConfirm" : result.status === "saved" ? "updateSaved" : "updateConflict";
      showModal(<ConfirmModal strTitle={t("updateNotes") + " · " + result.version}
        strDescription={<>
          <ReleaseNotes body={result.notes || t("updateNoNotes")}/>
          <div style={{fontSize:14, overflowWrap:"anywhere"}}>{t(message).replace("{path}", result.path)}</div>
        </>}
        bAlertDialog={!available} strOKButtonText={t(available ? "updateDownload" : "updateClose")}
        strCancelButtonText={t("cancel")}
        onOK={available ? () => void check(result.token) : undefined}/>);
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
