import { callable } from "@decky/api";
import { ButtonItem, ModalRoot } from "@decky/ui";
import { useEffect, useRef, useState } from "react";
import type { MessageKey } from "./i18n";

type Side = "left" | "right";
export type Mode = "native" | "left" | "right" | "both";
type Vector = [number, number, number];
type Rotation = [number, number, number, number];
type Sensor = { rate: Vector; attachment: "portable" | "detached" | "unknown" };
type Frame = { time: number; sensors: Record<Side, Sensor>; output: Vector | null };
type Props = { t: (key: MessageKey) => string; mode: Mode; closeModal?: () => void };
const getGyroTest = callable<[], Frame | null>("get_gyro_test");
const neutral: Rotation = [0, 0, 0, 1];
const sides = ["left", "right"] as const;
const axes = ["gyroPitch", "gyroYaw", "gyroRoll"] as const;

// The relay remaps the physical axes for gameplay. The model uses horizontal X,
// vertical Y and screen-normal Z, so its vertical and screen-normal axes are swapped.
function previewRate([x, y, z]: Vector, moving: [boolean, boolean, boolean]): Vector {
  const rate: Vector = [-x, -z, -y];
  for (const axis of [0, 1, 2] as const) {
    // Separate thresholds to leave and enter rest avoid flicker around zero.
    moving[axis] = Math.abs(rate[axis]) >= (moving[axis] ? 0.028 : 0.065);
    if (!moving[axis]) rate[axis] = 0;
  }
  return rate;
}

function integrate([x, y, z, w]: Rotation, [rx, ry, rz]: Vector, seconds: number): Rotation {
  const speed = Math.hypot(rx, ry, rz);
  if (speed === 0 || seconds <= 0 || seconds > 0.25) return [x, y, z, w];
  const halfAngle = speed * seconds / 2;
  const scale = Math.sin(halfAngle) / speed;
  const a = rx * scale;
  const b = ry * scale;
  const c = rz * scale;
  const d = Math.cos(halfAngle);
  const next: Rotation = [
    w * a + x * d + y * c - z * b,
    w * b - x * c + y * d + z * a,
    w * c + x * b - y * a + z * d,
    w * d - x * a - y * b - z * c,
  ];
  const length = Math.hypot(...next);
  return [next[0] / length, next[1] / length, next[2] / length, next[3] / length];
}

function transform([x, y, z, w]: Rotation) {
  const length = Math.hypot(x, y, z);
  if (length < 0.00001) return "none";
  return `rotate3d(${x / length},${y / length},${z / length},${2 * Math.atan2(length, w)}rad)`;
}

const modelStyle = `
  .legion-gyro-model { width: min(86%, 340px); aspect-ratio: 56 / 25; margin: 10px auto 14px;
    perspective: 700px; }
  .legion-gyro-view, .legion-gyro-body { display: grid; grid-template-columns: 1fr 5fr 1fr;
    grid-template-rows: 1fr; height: 100%; transform-style: preserve-3d; }
  .legion-gyro-body { grid-area: 1 / 1 / 2 / 4; }
  .legion-gyro-piece { position: relative; min-width: 0; transform-style: preserve-3d; }
  .legion-gyro-face, .legion-gyro-shell { position: absolute; inset: 0; border-radius: inherit;
    box-sizing: border-box; border: 1px solid #626b78; }
  .legion-gyro-face { background: linear-gradient(140deg, #343a44, #161a21 72%); backface-visibility: hidden;
    transform: translateZ(2px); }
  .legion-gyro-shell { background: #292f37; }
  .legion-gyro-shell:last-child { background: linear-gradient(#303641, #1a1e26); }
  .legion-gyro-screen { grid-area: 1 / 2; border-radius: 5px; }
  .legion-gyro-screen .legion-gyro-face { border: 0; }
  .legion-gyro-display { position: absolute; inset: 0; border-radius: inherit;
    background: linear-gradient(147deg,#142438,#1b4260 45%,#21334b 46%,#101722 95%);
    box-shadow: inset 0 0 0 4px #080b10, inset 0 0 0 5px #39414d; }
  .legion-gyro-vent { position: absolute; top: 16%; left: 16%; width: 68%; height: 16%; border-radius: 3px;
    background: repeating-linear-gradient(90deg, #13171d 0 3px, #3b434e 3px 5px); }
  .legion-gyro-kickstand { position: absolute; inset: 54% 3% 4%; border: 1px solid #4d5560; border-radius: 4px;
    background: #252a32; }
  .legion-gyro-grip.left { grid-area: 1 / 1; border-radius: 30% 5% 7% 36% / 15% 4% 5% 19%; }
  .legion-gyro-grip.right { grid-area: 1 / 3; border-radius: 5% 30% 36% 7% / 4% 15% 19% 5%; }
  .legion-gyro-grip.detached.left { left: -9px; }
  .legion-gyro-grip.detached.right { left: 9px; }
  .legion-gyro-stick { position: absolute; left: 50%; width: 35%; aspect-ratio: 1; border: 2px solid #53baf5;
    border-radius: 50%; background: radial-gradient(circle,#3c4552 38%,#101317 77%);
    transform: translateX(-50%); box-shadow: 0 2px 3px #07080c; }
  .legion-gyro-grip.left .legion-gyro-stick { top: 23%; }
  .legion-gyro-grip.right .legion-gyro-stick { top: 47%; }
  .legion-gyro-shortcuts, .legion-gyro-extra { position: absolute; width: 24%; left: 38%; top: 8%;
    display: flex; flex-direction: column; gap: 3px; }
  .legion-gyro-extra { top: 76%; }
  .legion-gyro-shortcuts i, .legion-gyro-extra i { height: 3px; border-radius: 3px;
    background: #13171e; border: 1px solid #59616c; }
  .legion-gyro-dpad { position: absolute; width: 40%; aspect-ratio: 1; left: 30%; top: 49%;
    background: linear-gradient(#474e59,#1a1e24); clip-path: polygon(33% 0,67% 0,67% 33%,100% 33%,100% 67%,
      67% 67%,67% 100%,33% 100%,33% 67%,0 67%,0 33%,33% 33%); }
  .legion-gyro-abxy { position: absolute; width: 54%; aspect-ratio: 1; top: 20%; left: 23%;
    display: grid; grid-template: repeat(3,1fr) / repeat(3,1fr); }
  .legion-gyro-abxy span { background: #14181e; border: 1px solid #67707d; border-radius: 50%;
    display: grid; place-items: center; color: #e4e6ed; font-size: 6px; line-height: 1; }
  .legion-gyro-abxy span:nth-child(1) { grid-area: 1 / 2; }
  .legion-gyro-abxy span:nth-child(2) { grid-area: 2 / 1; }
  .legion-gyro-abxy span:nth-child(3) { grid-area: 2 / 3; }
  .legion-gyro-abxy span:nth-child(4) { grid-area: 3 / 2; }
  .legion-gyro-touchpad { position: absolute; inset: 70% 22% 10%; background: #171b22;
    border: 1px solid #535d6a; border-radius: 4px; }
`;

function Shell({ depth, screen = false }: { depth: number; screen?: boolean }) {
  const layers = Array.from({ length: depth / 2 + 1 }, (_, index) => index * 2);
  return <>{layers.map(layer => <div key={layer} className="legion-gyro-shell"
    style={{ transform: `translateZ(-${layer}px)` }}>
    {screen && layer === depth && <><div className="legion-gyro-vent"/><div className="legion-gyro-kickstand"/></>}
  </div>)}</>;
}

function Grip({ side, rotation }: { side: Side; rotation?: Rotation }) {
  return <div className={`legion-gyro-piece legion-gyro-grip ${side}${rotation ? " detached" : ""}`}
    style={rotation && { transform: transform(rotation) }}>
    <div className="legion-gyro-face">
      <div className="legion-gyro-shortcuts"><i/><i/></div>
      <div className="legion-gyro-stick"/>
      {side === "left" ? <>
        <div className="legion-gyro-dpad"/>
        <div className="legion-gyro-extra"><i/><i/></div>
      </> : <>
        <div className="legion-gyro-abxy"><span>Y</span><span>X</span><span>B</span><span>A</span></div>
        <div className="legion-gyro-touchpad"/>
      </>}
    </div>
    <Shell depth={12}/>
  </div>;
}

function Axis({ label, rate }: { label: string; rate: number }) {
  const degrees = Math.round(rate * 180 / Math.PI);
  const length = Math.min(50, Math.abs(degrees) / 3.6);
  return <div style={{ display: "grid", gridTemplateColumns: "minmax(75px, auto) 1fr 64px",
    gap: 8, alignItems: "center", fontSize: 13, margin: "5px 0" }}>
    <span>{label}</span>
    <span style={{ position: "relative", height: 5, borderRadius: 3, background: "#424b56" }}>
      <span style={{ position: "absolute", left: degrees < 0 ? 50 - length + "%" : "50%",
        width: length + "%", height: "100%", background: "#1aa4ed" }}/>
      <span style={{ position: "absolute", left: "50%", top: -2, height: 9, width: 1, background: "#dce5ed" }}/>
    </span>
    <span style={{ textAlign: "right", fontVariantNumeric: "tabular-nums" }}>{degrees} °/s</span>
  </div>;
}

export function GyroTest({ t, mode, closeModal }: Props) {
  const [frame, setFrame] = useState<Frame | null>(null);
  const rotation = useRef<Record<Side, Rotation>>({ left: neutral, right: neutral });
  const moving = useRef<Record<Side, [boolean, boolean, boolean]>>({
    left: [false, false, false], right: [false, false, false],
  });
  const last = useRef<Frame | null>(null);

  useEffect(() => {
    let open = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      const sample = await getGyroTest().catch(() => null);
      if (!open) return;
      const previous = last.current;
      if (sample && previous) {
        for (const side of sides) {
          if (sample.sensors[side].attachment !== previous.sensors[side].attachment) {
            rotation.current[side] = neutral;
            moving.current[side].fill(false);
          } else {
            const rate = previewRate(sample.sensors[side].rate, moving.current[side]);
            rotation.current[side] = integrate(rotation.current[side], rate, sample.time - previous.time);
          }
        }
      }
      if (!sample) for (const side of sides) moving.current[side].fill(false);
      last.current = sample;
      setFrame(sample);
      timer = setTimeout(poll, sample ? 50 : 250);
    };
    void poll();
    return () => { open = false; clearTimeout(timer); };
  }, []);

  const leftDetached = frame?.sensors.left.attachment === "detached";
  const rightDetached = frame?.sensors.right.attachment === "detached";
  const visibleRotation = (side: Side) =>
    mode === "native" || mode === "both" || mode === side ? rotation.current[side] : neutral;
  const bodySide = leftDetached ? "right" : rightDetached || mode === "left" ? "left" : "right";
  const bodyRotation = !frame || (leftDetached && rightDetached)
    ? neutral : visibleRotation(bodySide);
  const output = frame?.output;

  return <ModalRoot closeModal={closeModal}>
    <h2 style={{ margin: "0 0 8px" }}>{t("gyroTest")}</h2>
    <style>{modelStyle}</style>
    <strong>{t("gyroTestPhysical")}</strong>
    <div className="legion-gyro-model" aria-hidden="true">
      <div className="legion-gyro-view">
        <div className="legion-gyro-body" style={{ transform: transform(bodyRotation) }}>
          <div className="legion-gyro-piece legion-gyro-screen">
            <div className="legion-gyro-face"><div className="legion-gyro-display"/></div>
            <Shell depth={8} screen/>
          </div>
          {!leftDetached && <Grip side="left"/>}
          {!rightDetached && <Grip side="right"/>}
        </div>
        {leftDetached && <Grip side="left" rotation={visibleRotation("left")}/>}
        {rightDetached && <Grip side="right" rotation={visibleRotation("right")}/>}
      </div>
    </div>
    <p style={{ margin: "0 0 12px", fontSize: 13 }}>{t(frame ? "gyroTestHint" : "gyroTestWaiting")}</p>
    <strong>{t("gyroTestOutput")}</strong>
    {output ? axes.map((axis, index) =>
      <Axis key={axis} label={t(axis)} rate={output[index]}/>)
      : <p style={{ fontSize: 13 }}>{t("gyroTestNoOutput")}</p>}
    <ButtonItem disabled={!frame} onClick={() => {
      rotation.current = { left: neutral, right: neutral };
      for (const side of sides) moving.current[side].fill(false);
      last.current = null;
      if (frame) setFrame({ ...frame });
    }}>{t("gyroTestRecenter")}</ButtonItem>
  </ModalRoot>;
}
