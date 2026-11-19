// Roblox-like 3D: smooth plastic R6 avatars with drawn faces, a toy city, 3D fire and a moon. Use inside <World>.
import React, { useMemo } from "react";
import { random, useCurrentFrame, useVideoConfig } from "remotion";
import * as THREE from "three";

type V3 = [number, number, number];
const useT = () => { const f = useCurrentFrame(); const { fps } = useVideoConfig(); return f / fps; };
const BOX = new THREE.BoxGeometry(1, 1, 1);
const PLASTIC = new Map<string, THREE.Material>();
const pmat = (c: string) => {
  let m = PLASTIC.get(c);
  if (!m) { m = new THREE.MeshStandardMaterial({ color: c, roughness: 0.55, metalness: 0.05 }); PLASTIC.set(c, m); }
  return m;
};

/** a Roblox-style R6 avatar: smooth plastic body parts, a drawn face, hair and an accessory. About 2.5 units tall.
 *  path: [[t, x, z], ...] walks between points; face: smile | grin | laugh | shock | sad | angry | sleepy | worried;
 *  hair: messy | spiky | long | cap | bald (+ hairColor); accessory: none | halo | crown | headphones | glasses;
 *  action: none wave jump cheer point laugh lift fly fall hold (arms forward: holding hands) crash (spin + fall);
 *  look: fixed facing angle (radians, 0 = toward +z / the default camera). y: ground height. */
export const Avatar: React.FC<{ path: [number, number, number][]; y?: number; skin?: string; shirt?: string; pants?: string;
  hair?: string; hairColor?: string; face?: string; faceAt?: [number, string][]; accessory?: string; action?: string;
  actionFrom?: number; scale?: number; look?: number }> =
  ({ path, y = 0, skin = "#f5cd30", shirt = "#3a7bd5", pants = "#2c3e50", hair = "messy", hairColor = "#3b2a1a", face = "smile",
     faceAt, accessory = "none", action = "none", actionFrom = 0, scale = 1, look }) => {
    const t = useT();
    const ps = [...path].sort((a, b) => a[0] - b[0]);
    let i = 0;
    while (i < ps.length - 1 && ps[i + 1][0] <= t) i++;
    const A = ps[i], B = ps[Math.min(i + 1, ps.length - 1)];
    const k = B[0] > A[0] ? Math.min(1, Math.max(0, (t - A[0]) / (B[0] - A[0]))) : 0;
    const x = A[1] + (B[1] - A[1]) * k, z = A[2] + (B[2] - A[2]) * k;
    const walking = k > 0 && k < 1 && (B[1] !== A[1] || B[2] !== A[2]);
    const yaw = look ?? (walking ? Math.atan2(B[1] - A[1], B[2] - A[2]) : (ps.length > 1 ? Math.atan2(ps[ps.length - 1][1] - ps[0][1], ps[ps.length - 1][2] - ps[0][2]) : 0));
    const sw = walking ? Math.sin(t * 8) * 0.7 : 0;
    const act = t >= actionFrom ? action : "none", at = t - actionFrom;
    const lift = act === "jump" ? Math.abs(Math.sin(at * 5)) * 1.2 : act === "fly" ? Math.min(6, at * 2.5) + Math.sin(t * 3) * 0.2
      : act === "cheer" ? Math.abs(Math.sin(at * 7)) * 0.3 : 0;
    const tilt = act === "fall" || act === "crash" ? Math.min(Math.PI / 2, at * 3) : act === "fly" ? -0.5 : act === "laugh" ? Math.sin(t * 14) * 0.08 : 0;
    const spin = act === "crash" ? Math.min(at, 0.6) * 12 : 0;
    const armR = act === "wave" ? -2.7 + Math.sin(t * 10) * 0.4 : act === "cheer" || act === "lift" ? -3 : act === "point" ? -1.6
      : act === "fly" ? -3.1 : act === "hold" ? -1.4 : act === "laugh" ? -0.6 : -sw;
    const armL = act === "cheer" || act === "lift" ? -3 : act === "fly" ? -3.1 : act === "hold" ? -1.4 : act === "laugh" ? -0.6 : sw;
    let f = face;
    for (const [ft, fv] of [...(faceAt || [])].sort((a, b) => a[0] - b[0])) if (t >= ft) f = fv;
    if (act === "laugh") f = "laugh";
    const faceTex = useMemo(() => faceTexture(f), [f]);
    const part = (s: V3, c: string, p: V3) => <mesh geometry={BOX} material={pmat(c)} position={p} scale={s} castShadow />;
    return (
      <group userData={{ actor: true }} position={[x, y + lift, z]} rotation={[tilt, yaw + spin, 0]} scale={scale * 0.5}>
        <group position={[-0.5, 2, 0]} rotation={[-sw, 0, 0]}>{part([0.98, 2, 1], pants, [0, -1, 0])}</group>
        <group position={[0.5, 2, 0]} rotation={[sw, 0, 0]}>{part([0.98, 2, 1], pants, [0, -1, 0])}</group>
        {part([2, 2, 1], shirt, [0, 3, 0])}
        <group position={[-1.5, 3.9, 0]} rotation={[armL, 0, act === "cheer" ? 0.3 : 0]}>{part([0.98, 2, 1], skin, [0, -0.9, 0])}</group>
        <group position={[1.5, 3.9, 0]} rotation={[armR, 0, act === "cheer" ? -0.3 : 0]}>{part([0.98, 2, 1], skin, [0, -0.9, 0])}</group>
        <mesh position={[0, 4.6, 0]} castShadow material={pmat(skin)}><cylinderGeometry args={[0.62, 0.62, 1.2, 24]} /></mesh>
        <mesh position={[0, 4.6, 0.625]}><planeGeometry args={[1, 0.9]} /><meshBasicMaterial map={faceTex} transparent /></mesh>
        {hair !== "bald" && <Hair kind={hair} color={hairColor} />}
        {accessory === "halo" && <mesh position={[0, 5.75, 0]} rotation={[Math.PI / 2, 0, 0]}><torusGeometry args={[0.55, 0.07, 8, 32]} />
          <meshStandardMaterial color="#ff3b3b" emissive="#ff1a1a" emissiveIntensity={0.8} /></mesh>}
        {accessory === "crown" && <mesh position={[0, 5.55, 0]}><cylinderGeometry args={[0.55, 0.5, 0.45, 8, 1, true]} />
          <meshStandardMaterial color="#f2c230" metalness={0.6} roughness={0.3} side={THREE.DoubleSide} /></mesh>}
        {accessory === "headphones" && <mesh position={[0, 4.9, 0]} rotation={[0, 0, Math.PI / 2]}><torusGeometry args={[0.72, 0.09, 8, 24, Math.PI]} />
          <meshStandardMaterial color="#222" /></mesh>}
        {accessory === "glasses" && <mesh position={[0, 4.75, 0.64]}><boxGeometry args={[0.9, 0.18, 0.02]} /><meshStandardMaterial color="#111" /></mesh>}
      </group>
    );
  };

const Hair: React.FC<{ kind: string; color: string }> = ({ kind, color }) => {
  const m = pmat(color);
  if (kind === "cap") return <><mesh position={[0, 5.2, 0]} material={m}><sphereGeometry args={[0.66, 20, 12, 0, Math.PI * 2, 0, Math.PI / 2]} /></mesh>
    <mesh position={[0, 5.22, 0.55]} material={m}><boxGeometry args={[1, 0.08, 0.6]} /></mesh></>;
  if (kind === "long") return <><mesh position={[0, 5.15, -0.05]} material={m}><sphereGeometry args={[0.7, 20, 12, 0, Math.PI * 2, 0, Math.PI / 1.8]} /></mesh>
    <mesh position={[0, 4.3, -0.38]} material={m}><boxGeometry args={[1.3, 1.6, 0.4]} /></mesh></>;
  const spikes = kind === "spiky" ? 9 : 7;
  return <>
    <mesh position={[0, 5.15, 0]} material={m}><sphereGeometry args={[0.7, 20, 12, 0, Math.PI * 2, 0, Math.PI / 2]} /></mesh>
    {Array.from({ length: spikes }, (_, i) => {
      const a = (i / spikes) * Math.PI * 2;
      return <mesh key={i} position={[Math.sin(a) * 0.45, 5.45 + (kind === "spiky" ? 0.15 : 0), Math.cos(a) * 0.45]}
        rotation={[Math.cos(a) * 0.6, 0, -Math.sin(a) * 0.6]} material={m}><coneGeometry args={[0.22, kind === "spiky" ? 0.8 : 0.5, 6]} /></mesh>;
    })}
  </>;
};

const FACES = new Map<string, THREE.Texture>();
const faceTexture = (face: string) => {
  let tx = FACES.get(face);
  if (tx) return tx;
  const c = document.createElement("canvas");
  c.width = 128; c.height = 112;
  const g = c.getContext("2d")!;
  g.fillStyle = "#1b1b1b"; g.strokeStyle = "#1b1b1b"; g.lineWidth = 7; g.lineCap = "round";
  const eye = (x: number, y: number, r = 9, h = 13) => {
    g.fillStyle = "#1b1b1b"; g.beginPath(); g.ellipse(x, y, r, h, 0, 0, Math.PI * 2); g.fill();
    g.fillStyle = "#fff"; g.beginPath(); g.arc(x - 3, y - 5, 3.5, 0, Math.PI * 2); g.fill(); g.fillStyle = "#1b1b1b";
  };
  if (face === "sleepy" || face === "laugh") { g.beginPath(); g.moveTo(30, 46); g.quadraticCurveTo(43, 34, 56, 46); g.moveTo(72, 46); g.quadraticCurveTo(85, 34, 98, 46); g.stroke(); }
  else if (face === "shock") { eye(42, 42, 11, 15); eye(86, 42, 11, 15); }
  else if (face === "angry") { eye(42, 48); eye(86, 48); g.beginPath(); g.moveTo(26, 26); g.lineTo(54, 38); g.moveTo(102, 26); g.lineTo(74, 38); g.stroke(); }
  else if (face === "worried" || face === "sad") { eye(42, 46); eye(86, 46); g.beginPath(); g.moveTo(28, 34); g.lineTo(54, 26); g.moveTo(100, 34); g.lineTo(74, 26); g.stroke(); }
  else { eye(42, 44); eye(86, 44); }
  g.beginPath();
  if (face === "shock") { g.ellipse(64, 86, 10, 14, 0, 0, Math.PI * 2); g.fill(); }
  else if (face === "sad" || face === "worried") { g.arc(64, 104, 20, Math.PI * 1.15, Math.PI * 1.85); g.stroke(); }
  else if (face === "angry") { g.moveTo(46, 90); g.lineTo(82, 90); g.stroke(); }
  else if (face === "grin" || face === "laugh") { g.arc(64, 70, 26, 0.08 * Math.PI, 0.92 * Math.PI); g.closePath(); g.fill(); g.fillStyle = "#fff"; g.fillRect(48, 72, 32, 7); }
  else { g.arc(64, 70, 22, 0.15 * Math.PI, 0.85 * Math.PI); g.stroke(); }
  tx = new THREE.CanvasTexture(c);
  tx.colorSpace = THREE.SRGBColorSpace;
  FACES.set(face, tx);
  return tx;
};

/** a toy-town city (Roblox look): road grid every `block` units (6 wide, crossing at x=0 and z=0), sidewalks,
 *  plain coloured buildings with windows, round trees, and a yellow corner shop near (7, -7) when shop.
 *  Streets are empty: a camera at y 2-4 on a road (x or z = 0) looks down a street. */
export const City: React.FC<{ size?: number; block?: number; seed?: string; shop?: boolean; trees?: boolean }> =
  ({ size = 90, block = 28, seed = "city", shop = true, trees = true }) => {
    const items = useMemo(() => {
      const out: React.ReactNode[] = [];
      const cols = ["#d9d4c7", "#b9c4cf", "#c98f6b", "#e6dccd", "#9fb3a3", "#cfc2e0", "#a7a7a7", "#e8c39e"];
      const n = Math.ceil(size / block);
      for (let gx = -n; gx < n; gx++) for (let gz = -n; gz < n; gz++) {
        const cx = gx * block + block / 2, cz = gz * block + block / 2;
        for (let b = 0; b < 4; b++) {
          const ox = (b % 2 ? 1 : -1) * block / 4.6, oz = (b > 1 ? 1 : -1) * block / 4.6;
          const isShop = shop && gx === 0 && gz === -1 && b === 2;
          const h = isShop ? 5 : 6 + Math.floor(random(`${seed}${gx}${gz}${b}`) * 26);
          const w = block / 2 - 4.5;
          out.push(<mesh key={`${gx},${gz},${b}`} geometry={BOX} material={pmat(isShop ? "#f4d423" : cols[Math.floor(random(`c${seed}${gx}${gz}${b}`) * cols.length)])}
            position={[cx + ox, h / 2, cz + oz]} scale={[w, h, w]} castShadow receiveShadow />);
          if (isShop) out.push(<mesh key="door" position={[cx + ox, 1.3, cz + oz + w / 2 + 0.03]}><planeGeometry args={[1.8, 2.6]} /><meshStandardMaterial color="#5b4636" /></mesh>);
          else for (let fy = 2; fy < h - 1; fy += 3) out.push(<mesh key={`w${gx},${gz},${b},${fy}`} position={[cx + ox, fy, cz + oz + w / 2 + 0.02]}>
            <planeGeometry args={[w * 0.8, 1.1]} /><meshStandardMaterial color="#5b7896" roughness={0.3} metalness={0.2} /></mesh>);
          if (trees && random(`t${seed}${gx}${gz}${b}`) > 0.55) out.push(<RoundTree key={`t${gx},${gz},${b}`} p={[cx + ox + w / 2 + 1.2, 0, cz + oz - w / 2 - 1.2]} />);
        }
      }
      return out;
    }, [size, block, seed, shop, trees]);
    const n = Math.ceil(size / block);
    return (
      <>
        <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow material={pmat("#3d4752")}><planeGeometry args={[size * 2.5, size * 2.5]} /></mesh>
        {Array.from({ length: n * 2 }, (_, i) => Array.from({ length: n * 2 }, (_, j) => {
          const cx = (i - n) * block + block / 2, cz = (j - n) * block + block / 2;
          return <mesh key={`${i}-${j}`} position={[cx, 0.07, cz]} scale={[block - 6, 0.13, block - 6]} geometry={BOX} material={pmat("#bfc5cb")} receiveShadow />;
        }))}
        {items}
      </>
    );
  };
const RoundTree: React.FC<{ p: V3 }> = ({ p }) => (
  <group position={p}>
    <mesh position={[0, 1.2, 0]} material={pmat("#7a5432")} castShadow><cylinderGeometry args={[0.25, 0.3, 2.4, 8]} /></mesh>
    <mesh position={[0, 3.2, 0]} material={pmat("#4f9a3c")} castShadow><boxGeometry args={[2.6, 2.4, 2.6]} /></mesh>
  </group>
);

/** 3D fire (in a hand, on a torch, a campfire): flickering glowing blobs with a light. size 1 = a hand flame */
export const Fire: React.FC<{ p: V3; size?: number; light?: boolean; from?: number }> = ({ p, size = 1, light = true, from = 0 }) => {
  const t = useT();
  if (t < from) return null;
  const grow = Math.min(1, (t - from) * 3);
  return (
    <group position={p} scale={size * grow}>
      {Array.from({ length: 10 }, (_, i) => {
        const k = ((t * 1.8 + i / 10) % 1);
        return <mesh key={i} position={[Math.sin(i * 2.3 + t * 9) * 0.15 * (1 - k), k * 1.4, Math.cos(i * 1.7 + t * 7) * 0.15 * (1 - k)]}>
          <sphereGeometry args={[(1 - k) * 0.45 + 0.05, 10, 8]} />
          <meshBasicMaterial color={k < 0.3 ? "#fff3b0" : k < 0.6 ? "#ffa23a" : "#ff4a1a"} transparent opacity={0.85 * (1 - k * 0.7)} />
        </mesh>;
      })}
      {light && <pointLight position={[0, 0.6, 0]} color="#ff8a3a" intensity={6} distance={8} />}
    </group>
  );
};

/** a big moon (or sun) disc far away in the sky, unaffected by fog */
export const Moon: React.FC<{ p?: V3; size?: number; color?: string; glow?: boolean }> = ({ p = [0, 40, -120], size = 8, color = "#f2f4ff", glow = true }) => (
  <group position={p}>
    <mesh><sphereGeometry args={[size, 32, 24]} /><meshBasicMaterial color={color} fog={false} /></mesh>
    {glow && <mesh><sphereGeometry args={[size * 1.6, 32, 24]} /><meshBasicMaterial color={color} transparent opacity={0.12} fog={false} /></mesh>}
  </group>
);

// ------------------------------------------------------------------ shot templates (camera that always frames right)
type Cam = [number, number, number, number][];
/** Camera keyframes for a classic shot of a subject standing at `at` = [x, z] and facing `face` radians (0 = toward +z,
 *  the way Avatars/Blocky face by default). Spread the result into <World {...shot("close", {at: [0, 0]}, 4)}>.
 *  kinds: close (face fills the frame) | medium (waist up) | wide (whole body + surroundings) | low (hero from below) |
 *  high (looking down: small, lost) | over (over the shoulder of `at`, looking at `target`) | crowd (a group centred
 *  on `at`, `size` = group width) | aerial (high above, slow orbit) | follow (behind and beside a walker, from `at` to `target`).
 *  The camera always sits in FRONT of the face (or behind the shoulder for over/follow) and moves gently over `secs`. */
export const shot = (kind: string, o: { at: [number, number]; face?: number; target?: [number, number]; size?: number; head?: number; scale?: number },
  secs = 4): { cam: Cam; look: V3 } => {
  const [x, z] = o.at, f = o.face ?? 0, sc = o.scale ?? 1, head = (o.head ?? 2.3) * sc;
  const fx = Math.sin(f), fz = Math.cos(f);                        // the direction the subject faces
  const at = (d: number, h: number, side = 0): [number, number, number] =>
    [x + fx * d + Math.cos(f) * side, h, z + fz * d - Math.sin(f) * side];
  const k = (a: [number, number, number], b: [number, number, number]): Cam => [[0, ...a], [secs, ...b]];
  switch (kind) {
    case "close": return { cam: k(at(4.6 * sc, head + 0.1, 0.4), at(3.8 * sc, head + 0.05, 0.3)), look: [x, head, z] };
    case "medium": return { cam: k(at(8 * sc, head + 0.3, 1), at(7 * sc, head + 0.2, 0.6)), look: [x, head - 0.6 * sc, z] };
    case "wide": return { cam: k(at(15 * sc, 4.5, 3), at(13 * sc, 4, 1.5)), look: [x, 1.4, z] };
    case "low": return { cam: k(at(5.5 * sc, 0.7, 1), at(4.8 * sc, 0.6, 0.6)), look: [x, head + 0.4, z] };
    case "high": return { cam: k(at(7 * sc, 11, 1), at(6 * sc, 10, 0.5)), look: [x, 0.5, z] };
    case "aerial": {
      const r = o.size ?? 30;
      return { cam: Array.from({ length: 7 }, (_, i) => { const a = f + (i / 6) * 0.6 - 0.3; return [secs * i / 6, x + Math.sin(a) * r, r * 0.9, z + Math.cos(a) * r] as [number, number, number, number]; }),
        look: [x, 0, z] };
    }
    case "crowd": {
      const s = o.size ?? 8;
      return { cam: k(at(s * 1.25 + 4, 3.2, 0), at(s * 1.1 + 3, 3, 0)), look: [x, 1.6, z] };
    }
    case "over": {
      const [tx, tz] = o.target ?? [x + fx * 4, z + fz * 4];
      const dx = tx - x, dz = tz - z, L = Math.hypot(dx, dz) || 1;
      const bx = x - (dx / L) * 2.2 + (dz / L) * 0.9, bz = z - (dz / L) * 2.2 - (dx / L) * 0.9;
      return { cam: k([bx, head + 0.4, bz], [bx + (dx / L) * 0.4, head + 0.35, bz + (dz / L) * 0.4]), look: [tx, head - 0.1, tz] };
    }
    case "follow": {
      const [tx, tz] = o.target ?? [x + fx * 10, z + fz * 10];
      const dx = tx - x, dz = tz - z, L = Math.hypot(dx, dz) || 1, ux = dx / L, uz = dz / L;
      return { cam: [[0, x - ux * 6 + uz * 2.5, 3.2, z - uz * 6 - ux * 2.5], [secs, tx - ux * 6 + uz * 2.5, 3.2, tz - uz * 6 - ux * 2.5]], look: [tx, 1.6, tz] };
    }
    default: return { cam: k(at(8, 3, 1), at(7, 2.8, 0.6)), look: [x, 1.8, z] };
  }
};
