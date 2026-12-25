import { DialogButton } from "@decky/ui";
import { useId, useState, type ReactNode } from "react";
import "./styles.css";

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
    <div className="settings-section-header">
      <DialogButton focusable onClick={toggle} aria-expanded={expanded} aria-controls={id}
        className="settings-section-button">
        <span className="settings-section-button-inner">
          {title}
          <span aria-hidden="true" className={`chevron ${expanded ? 'chevron-expanded' : ''}`}/>
        </span>
      </DialogButton>
    </div>
    {!expanded && collapsedDivider}
    <div id={id}>{children(expanded)}</div>
  </>;
}
