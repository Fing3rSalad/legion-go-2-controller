import { callable } from "@decky/api";
import { ButtonItem, ModalRoot } from "@decky/ui";
import { useEffect, useRef, useState } from "react";
import type { MessageKey } from "./i18n";

type Side = "left" | "right";
export type Mode = "native" | "left" | "right";
type Vector = [number, number, number];
type Rotation = [number, number, number, number];
type Sensor = { rate: Vector; attachment: "portable" | "detached" | "unknown" };
type Frame = { time: number; sensors: Record<Side, Sensor> };
type Props = { t: (key: MessageKey) => string; mode: Mode; closeModal?: () => void };
const getGyroTest = callable<[], Frame | null>("get_gyro_test");
const neutral: Rotation = [0, 0, 0, 1];
const sides = ["left", "right"] as const;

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
  .legion-gyro-model { width: min(84%, 340px); aspect-ratio: 2.12; margin: 10px auto 14px;
    perspective: 700px; }
  .legion-gyro-view, .legion-gyro-body { display: grid; grid-template-columns: 15fr 70fr 15fr;
    grid-template-rows: 1fr; height: 100%; transform-style: preserve-3d; }
  .legion-gyro-body { grid-area: 1 / 1 / 2 / 4; }
  .legion-gyro-piece { position: relative; min-width: 0; transform-style: preserve-3d; }
  .legion-gyro-face, .legion-gyro-shell { position: absolute; inset: 0; border-radius: inherit;
    box-sizing: border-box; }
  .legion-gyro-face { background: linear-gradient(140deg, #4a505a, #171b21 80%);
    backface-visibility: hidden; transform: translateZ(2px); }
  .legion-gyro-shell { background: #30353d; }
  .legion-gyro-shell:last-child { background: linear-gradient(#373d47, #1d222a); }
  .legion-gyro-screen { grid-area: 1 / 2; margin-block: 1.6% 0.6%; border-radius: 3px; }
  .legion-gyro-screen .legion-gyro-face { display: grid; place-items: center;
    background: #080b10; box-shadow: inset 0 0 0 1px #505864, inset 0 0 0 2px #20252c; }
  .legion-gyro-display { width: 92%; aspect-ratio: 16 / 10; border-radius: 2px;
    background: radial-gradient(ellipse at 68% 28%, #264054, transparent 70%),
      linear-gradient(144deg, #142236, #0d131c 76%);
    box-shadow: 0 0 0 1px #282f38; }
  .legion-gyro-vent { position: absolute; top: 16%; left: 16%; width: 68%; height: 16%; border-radius: 3px;
    background: repeating-linear-gradient(90deg, #13171d 0 3px, #3b434e 3px 5px); }
  .legion-gyro-kickstand { position: absolute; inset: 54% 3% 4%; border: 1px solid #4d5560; border-radius: 3px;
    background: #252a32; }
  .legion-gyro-grip.left { grid-area: 1 / 1; margin-right: 1px;
    --grip-outline: polygon(100% 1%, 95% 0, 76% 1%, 47% 4%, 25% 8%, 12% 13%, 4% 19%, 0 25%,
      0 66%, 3% 76%, 11% 85%, 22% 91%, 33% 94%, 100% 100%); }
  .legion-gyro-grip.right { grid-area: 1 / 3; margin-left: 1px;
    --grip-outline: polygon(0 1%, 5% 0, 24% 1%, 53% 4%, 75% 8%, 88% 13%, 96% 19%, 100% 25%,
      100% 66%, 97% 76%, 89% 85%, 78% 91%, 67% 94%, 0 100%); }
  .legion-gyro-grip .legion-gyro-face, .legion-gyro-grip .legion-gyro-shell { clip-path: var(--grip-outline); }
  .legion-gyro-grip .legion-gyro-face { background: linear-gradient(to right, #525863, #353b44 14%,
    #262b32 35%, #191d23 88%, #414650 100%); }
  .legion-gyro-grip.right .legion-gyro-face { background: linear-gradient(to left, #525863, #353b44 14%,
    #262b32 35%, #191d23 88%, #414650 100%); }
  .legion-gyro-grip.detached.left { left: -24%; }
  .legion-gyro-grip.detached.right { left: 24%; }
  .legion-gyro-stick { position: absolute; width: 55%; aspect-ratio: 1;
    border-radius: 50%; background: conic-gradient(from 25deg, #b680ff, #ce83ed, #65bff2, #6cd9ec, #b680ff);
    box-shadow: 0 0 0 1px #11141a, 0 2px 3px #101217; }
  .legion-gyro-stick::after { content: ""; position: absolute; inset: 12%; border-radius: 50%;
    background: radial-gradient(circle, #31353b 43%, #4b5057 60%, #11141a 77%);
    box-shadow: 0 0 0 1px #15181e; }
  .legion-gyro-grip.left .legion-gyro-stick { top: 15%; left: 13%; }
  .legion-gyro-grip.right .legion-gyro-stick { top: 36.5%; left: 10%; }
  .legion-gyro-shortcuts, .legion-gyro-extra { position: absolute; width: 20%;
    display: flex; flex-direction: column; gap: 5px; }
  .legion-gyro-shortcuts { top: 9%; right: 7%; }
  .legion-gyro-grip.right .legion-gyro-shortcuts { left: 7%; right: auto; }
  .legion-gyro-extra { top: 62%; left: 55%; gap: 8px; }
  .legion-gyro-shortcuts i, .legion-gyro-extra i { height: 3px; border-radius: 2px;
    background: #13171e; box-shadow: inset 0 1px #717781, 0 1px #111318; }
  .legion-gyro-shortcuts i { transform: rotate(38deg); }
  .legion-gyro-grip.right .legion-gyro-shortcuts i { transform: rotate(-38deg); }
  .legion-gyro-dpad { position: absolute; width: 60%; aspect-ratio: 1; left: 30%; top: 36%;
    border-radius: 50%; background: #171a20; box-shadow: inset 0 0 0 1px #6b7179, 0 1px 2px #12151a; }
  .legion-gyro-dpad::after { content: ""; position: absolute; inset: 9%;
    background: linear-gradient(#4b5059,#252a32); clip-path: polygon(33% 0,67% 0,67% 33%,100% 33%,100% 67%,
      67% 67%,67% 100%,33% 100%,33% 67%,0 67%,0 33%,33% 33%); }
  .legion-gyro-abxy { position: absolute; width: 58%; aspect-ratio: 1; top: 14%; right: 7%;
    display: grid; grid-template: repeat(3,1fr) / repeat(3,1fr); gap: 1px; }
  .legion-gyro-abxy span { background: #14181e; border-radius: 50%; box-shadow: inset 0 1px #757b84, 0 1px #101319;
    display: grid; place-items: center; color: #e4e6ed; font-size: 5px; line-height: 1; }
  .legion-gyro-abxy span:nth-child(1) { grid-area: 1 / 2; }
  .legion-gyro-abxy span:nth-child(2) { grid-area: 2 / 1; }
  .legion-gyro-abxy span:nth-child(3) { grid-area: 2 / 3; }
  .legion-gyro-abxy span:nth-child(4) { grid-area: 3 / 2; }
  .legion-gyro-touchpad { position: absolute; width: 55%; aspect-ratio: 1; left: 8%; top: 56%;
    box-sizing: border-box; background: #22262d; border: 1px solid #545b66; border-radius: 3px; }
  .legion-gyro-side-buttons { position: absolute; top: 27%; right: 0; width: 8%;
    height: 34%; display: grid; gap: 3px; }
  .legion-gyro-side-buttons i { border-radius: 3px 0 0 3px; background: #353a42;
    box-shadow: inset 1px 0 #737a83; }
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
        <div className="legion-gyro-side-buttons"><i/><i/></div>
      </>}
    </div>
    <Shell depth={12}/>
  </div>;
}

export function GyroTest({ t, mode, closeModal }: Props) {
  const [{ frame, receiving }, setPreview] = useState<{ frame: Frame | null; receiving: boolean }>({
    frame: null, receiving: false,
  });
  const rotation = useRef<Record<Side, Rotation>>({ left: neutral, right: neutral });
  const moving = useRef<Record<Side, [boolean, boolean, boolean]>>({
    left: [false, false, false], right: [false, false, false],
  });
  const last = useRef<Frame | null>(null);
  const continuous = useRef(false);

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
          } else if (continuous.current) {
            const rate = previewRate(sample.sensors[side].rate, moving.current[side]);
            rotation.current[side] = integrate(rotation.current[side], rate, sample.time - previous.time);
          }
        }
      }
      if (sample) {
        last.current = sample;
        setPreview({ frame: sample, receiving: true });
      } else {
        for (const side of sides) moving.current[side].fill(false);
        setPreview(preview => preview.receiving ? { ...preview, receiving: false } : preview);
      }
      continuous.current = sample !== null;
      timer = setTimeout(poll, sample ? 50 : 250);
    };
    void poll();
    return () => { open = false; clearTimeout(timer); };
  }, []);

  const leftDetached = frame?.sensors.left.attachment === "detached";
  const rightDetached = frame?.sensors.right.attachment === "detached";
  const visibleRotation = (side: Side) =>
    mode === "native" || mode === side ? rotation.current[side] : neutral;
  const bodySide = leftDetached ? "right" : rightDetached || mode === "left" ? "left" : "right";
  const bodyRotation = !frame || (leftDetached && rightDetached)
    ? neutral : visibleRotation(bodySide);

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
    <p style={{ margin: "0 0 12px", fontSize: 13 }}>{t(receiving ? "gyroTestHint" : "gyroTestWaiting")}</p>
    <ButtonItem layout="below" onClick={() => {
      rotation.current = { left: neutral, right: neutral };
      for (const side of sides) moving.current[side].fill(false);
      continuous.current = false;
      setPreview(preview => ({ ...preview }));
    }}>{t("gyroTestRecenter")}</ButtonItem>
  </ModalRoot>;
}
