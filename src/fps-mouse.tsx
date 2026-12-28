import { addEventListener, callable, removeEventListener } from "@decky/api";
import { DropdownItem, Field, PanelSection, PanelSectionRow } from "@decky/ui";
import { useEffect, useRef, useState } from "react";
import type { MessageKey } from "./i18n";

type Status = { dpi: number | null; options: number[]; failed: boolean };
const getDpi = callable<[], Status>("get_fps_dpi");
const setDpi = callable<[number], Status>("set_fps_dpi");

export function FpsMouseSection({t, visible}: {t: (key: MessageKey) => string; visible: boolean}) {
  const [status, setStatus] = useState<Status>();
  const [failed, setFailed] = useState(false);
  const [pending, setPending] = useState(false);
  const busy = useRef(false);
  const revision = useRef(0);

  const recordStatus = (result: Status) => {
    setStatus(previous => ({
      ...result,
      options: result.options.length ? result.options : previous?.options ?? [],
    }));
    setFailed(result.failed);
  };

  useEffect(() => {
    if (!visible) return;
    let active = true;
    let reading = false;
    const refresh = async () => {
      if (busy.current || reading || document.hidden) return;
      reading = true;
      const request = ++revision.current;
      try {
        const result = await getDpi();
        if (active && request === revision.current) {
          recordStatus(result);
        }
      } catch {
        if (active && request === revision.current) {
          recordStatus({dpi: null, options: [], failed: true});
        }
      } finally {
        reading = false;
      }
    };
    void refresh();
    const handler = addEventListener<[]>("panel_changed", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      active = false;
      removeEventListener("panel_changed", handler);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [visible]);

  const apply = async (dpi: number) => {
    if (busy.current) return;
    busy.current = true;
    ++revision.current;
    setPending(true);
    try {
      const result = await setDpi(dpi);
      recordStatus(result);
    } catch {
      setFailed(true);
    } finally {
      busy.current = false;
      setPending(false);
    }
  };

  return <PanelSection title={t("fpsMouse")}>
    {!!status?.options.length && status.dpi != null && <PanelSectionRow>
      <DropdownItem label={t("fpsMouseDpi")} description={t("fpsMouseHint")}
        rgOptions={status.options.map(data => ({label: `${data} DPI`, data}))}
        selectedOption={status.dpi} disabled={pending}
        onChange={({data}) => void apply(data)}/>
    </PanelSectionRow>}
    {(!status?.options.length || status.dpi == null) && !failed &&
      <PanelSectionRow><Field description={t(status ? "fpsMouseWaiting" : "detecting")} focusable={false}/></PanelSectionRow>}
    {failed && <PanelSectionRow><Field description={t("requestFailed")} focusable={false}/></PanelSectionRow>}
  </PanelSection>;
}
