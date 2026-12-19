import { DialogButton } from "@decky/ui";
import { useId, useState, type ReactNode } from "react";

const rememberedSections = new Map<string, boolean>();

export function SettingsSection({ section, title, collapsedDivider, children }: {
  section: string;
  title: string;
  collapsedDivider?: ReactNode;
  children: (expanded: boolean) => ReactNode;
}) {
  const [expanded, setExpanded] = useState(() => rememberedSections.get(section) ?? false);
  const id = useId();

  const toggle = () => {
    const next = !expanded;
    rememberedSections.set(section, next);
    setExpanded(next);
  };

  return <>
    <div style={{display: "flex", padding: "8px 16px"}}>
      <DialogButton focusable onClick={toggle} aria-expanded={expanded} aria-controls={id}
        style={{width: "100%", minWidth: 0}}>
        <span style={{display: "flex", width: "100%", alignItems: "center",
          justifyContent: "space-between", gap: 12, textAlign: "left"}}>
          {title}
          <span aria-hidden="true" style={{
            width: 7, height: 7, flexShrink: 0, marginRight: 2,
            borderRight: "2px solid currentColor", borderBottom: "2px solid currentColor",
            transform: `rotate(${expanded ? 225 : 45}deg)`,
          }}/>
        </span>
      </DialogButton>
    </div>
    {!expanded && collapsedDivider}
    <div id={id}>{children(expanded)}</div>
  </>;
}
