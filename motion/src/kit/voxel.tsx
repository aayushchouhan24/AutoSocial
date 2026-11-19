// 3D voxel worlds (Minecraft-like / Roblox-like) for AI-written scenes. Pixel-art textures are generated in code
// (no image files), geometry and materials are shared, so a village of thousands of blocks renders fast.
// Everything is driven by the frame number: no randomness that changes between renders.
import React, { useMemo } from "react";
import { AbsoluteFill, Easing, interpolate, random, useCurrentFrame, useVideoConfig } from "remotion";
import { ThreeCanvas } from "@remotion/three";
import { useFrame, useThree } from "@react-three/fiber";
import * as THREE from "three";

const useT = () => {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  return f / fps;
};
type V3 = [number, number, number];

// ------------------------------------------------------------------ pixel textures (16x16, nearest filter)
type Paint = (px: (x: number, y: number, c: string) => void, r: (x: number, y: number) => number) => void;
const shade = (hex: string, k: number) => {
  const c = new THREE.Color(hex);
  c.offsetHSL(0, 0, k);
  return "#" + c.getHexString();
};
const noise = (base: string, amt = 0.07): Paint => (px, r) => {
  for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) px(x, y, shade(base, (r(x, y) - 0.5) * 2 * amt));
};
const PAINT: Record<string, Paint> = {
  grass_top: noise("#5d9b3a", 0.08),
  grass_side: (px, r) => { noise("#7a5432", 0.07)(px, r); for (let x = 0; x < 16; x++) { const d = 3 + Math.floor(r(x, 99) * 3); for (let y = 0; y < d; y++) px(x, y, shade("#5d9b3a", (r(x, y) - 0.5) * 0.15)); } },
  dirt: noise("#7a5432", 0.08),
  stone: noise("#7d7d7d", 0.07),
  cobble: (px, r) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) { const edge = (x + Math.floor(r(Math.floor(y / 4), 7) * 4)) % 5 === 0 || y % 4 === 0; px(x, y, shade(edge ? "#5a5a5a" : "#8a8a8a", (r(x, y) - 0.5) * 0.12)); } },
  plank: (px, r) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) { const seam = y % 4 === 3 || (x === (Math.floor(y / 4) * 7) % 16); px(x, y, shade(seam ? "#6e4f2a" : "#a57c47", (r(x, y) - 0.5) * 0.08)); } },
  log: (px, r) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) px(x, y, shade(x % 4 === 0 ? "#4a3420" : "#6b4a2b", (r(x, y) - 0.5) * 0.1)); },
  log_top: (px, r) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) { const d = Math.max(Math.abs(x - 7.5), Math.abs(y - 7.5)); px(x, y, shade(d > 6.5 ? "#6b4a2b" : Math.floor(d) % 2 ? "#b88a52" : "#9c7442", (r(x, y) - 0.5) * 0.06)); } },
  leaves: (px, r) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) px(x, y, r(x, y) < 0.12 ? "#00000000" : shade("#3f7f2a", (r(x, y) - 0.5) * 0.2)); },
  glass: (px) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) px(x, y, x === 0 || y === 0 || x === 15 || y === 15 ? "#d8eef7" : (x === y + 3 || x === y + 4) && x < 9 ? "#ffffff88" : "#bfe6ff30"); },
  window_lit: (px) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) px(x, y, x === 0 || y === 0 || x === 15 || y === 15 || x === 7 || x === 8 || y === 7 || y === 8 ? "#6e4f2a" : "#ffc965"); },
  window_dark: (px) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) px(x, y, x === 0 || y === 0 || x === 15 || y === 15 || x === 7 || x === 8 || y === 7 || y === 8 ? "#4a3420" : "#1a2333"); },
  door: (px, r) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) px(x, y, shade(x === 0 || x === 15 || y === 0 ? "#4a3420" : (x === 12 && y === 9) ? "#c9c9c9" : "#7a5a33", (r(x, y) - 0.5) * 0.06)); },
  brick: (px, r) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) { const m = y % 4 === 3 || (x + (Math.floor(y / 4) % 2) * 4) % 8 === 7; px(x, y, m ? "#c9c0b0" : shade("#9c4a35", (r(x, y) - 0.5) * 0.1)); } },
  sand: noise("#dccf8f", 0.05), gravel: noise("#8b8580", 0.14), snow: noise("#eef3f7", 0.03),
  water: noise("#3366cc", 0.05), lava: noise("#ff7a1a", 0.12), obsidian: noise("#1b1328", 0.08),
  gold: noise("#f2c230", 0.08), diamond: noise("#5fe0d8", 0.08), iron: noise("#d8d0c8", 0.05), coal: noise("#2c2c2c", 0.1),
  wool: noise("#e9e9e9", 0.04), hay: (px, r) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) px(x, y, shade(y % 5 === 0 ? "#8a6d1f" : "#c9a43a", (r(x, y) - 0.5) * 0.12)); },
  farmland: (px, r) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) px(x, y, shade(x % 4 < 2 ? "#4f3520" : "#5e4026", (r(x, y) - 0.5) * 0.08)); },
  crops: (px, r) => { for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) px(x, y, r(x, y) < 0.45 ? "#00000000" : shade("#7fbf3a", (r(x, y) - 0.5) * 0.3)); },
};
const TEX = new Map<string, THREE.Texture>();
const tex = (name: string) => {
  let t = TEX.get(name);
  if (t) return t;
  const cv = document.createElement("canvas");
  cv.width = cv.height = 16;
  const g = cv.getContext("2d")!;
  const paint = PAINT[name] ?? noise(name.startsWith("#") ? name : "#888888", 0.06);
  paint((x, y, c) => { g.fillStyle = c; g.fillRect(x, y, 1, 1); }, (x, y) => random(`${name}-${x}-${y}`));
  t = new THREE.CanvasTexture(cv);
  t.magFilter = THREE.NearestFilter;
  t.minFilter = THREE.NearestFilter;
  t.colorSpace = THREE.SRGBColorSpace;
  TEX.set(name, t);
  return t;
};
const MAT = new Map<string, THREE.Material | THREE.Material[]>();
const GLOW = new Set(["lava", "window_lit", "glowstone", "torch"]);
const SEE = new Set(["glass", "leaves", "water", "crops"]);
const std = (name: string) => new THREE.MeshStandardMaterial({
  map: tex(name), roughness: 0.95, transparent: SEE.has(name), opacity: name === "water" ? 0.8 : 1, alphaTest: name === "leaves" || name === "crops" ? 0.5 : 0,
  emissive: GLOW.has(name) ? new THREE.Color(name === "lava" ? "#ff6a00" : "#ffb347") : new THREE.Color("#000"), emissiveIntensity: GLOW.has(name) ? 0.9 : 0,
  emissiveMap: GLOW.has(name) ? tex(name) : null, side: SEE.has(name) ? THREE.DoubleSide : THREE.FrontSide,
});
/** material for a block type (faces: +x -x +y -y +z -z for grass/log) */
export const blockMat = (type: string): THREE.Material | THREE.Material[] => {
  let m = MAT.get(type);
  if (m) return m;
  if (type === "grass") { const s = std("grass_side"); m = [s, s, std("grass_top"), std("dirt"), s, s]; }
  else if (type === "log") { const s = std("log"), tp = std("log_top"); m = [s, s, tp, tp, s, s]; }
  else m = std(type);
  MAT.set(type, m);
  return m;
};
const BOX = new THREE.BoxGeometry(1, 1, 1);

/** one block at grid position p ([x, y, z], y up). type: grass dirt stone cobble plank log leaves glass brick sand
 *  gravel snow water lava obsidian gold diamond iron coal wool hay farmland crops window_lit window_dark door, or a #hex color */
export const Block: React.FC<{ p: V3; type?: string; size?: number; glow?: boolean }> = ({ p, type = "grass", size = 1 }) => (
  <mesh geometry={BOX} material={blockMat(type)} position={p} scale={size} castShadow receiveShadow />
);

/** a flat textured floor of size x size blocks (one mesh: cheap). y = top surface height */
export const Flat: React.FC<{ size?: number; type?: string; y?: number; at?: [number, number] }> = ({ size = 60, type = "grass_top", y = 0, at = [0, 0] }) => {
  const m = useMemo(() => {
    const t = tex(type).clone();
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(size, size);
    t.needsUpdate = true;
    return new THREE.MeshStandardMaterial({ map: t, roughness: 1 });
  }, [type, size]);
  return <mesh rotation={[-Math.PI / 2, 0, 0]} position={[at[0], y, at[1]]} material={m} receiveShadow><planeGeometry args={[size, size]} /></mesh>;
};

/** a straight path strip (gravel by default) from a to b along x or z, 1-3 wide, lying on the floor */
export const Path: React.FC<{ from: [number, number]; to: [number, number]; width?: number; type?: string; y?: number }> = ({ from, to, width = 2, type = "gravel", y = 0.01 }) => {
  const len = Math.hypot(to[0] - from[0], to[1] - from[1]);
  const m = useMemo(() => { const t = tex(type).clone(); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(width, len); t.needsUpdate = true; return new THREE.MeshStandardMaterial({ map: t, roughness: 1 }); }, [type, width, len]);
  const ang = Math.atan2(to[0] - from[0], to[1] - from[1]);
  return <mesh rotation={[-Math.PI / 2, 0, ang]} position={[(from[0] + to[0]) / 2, y, (from[1] + to[1]) / 2]} material={m} receiveShadow><planeGeometry args={[width, len]} /></mesh>;
};

/** blocky hills: size x size columns (grass on dirt, sand and water low). Same seed/height as groundAt. */
export const Terrain: React.FC<{ size?: number; seed?: string; height?: number; water?: boolean; snow?: boolean }> =
  ({ size = 24, seed = "w", height = 4, water = true, snow = false }) => {
    const cols: React.ReactNode[] = [];
    for (let x = -size / 2; x < size / 2; x++) for (let z = -size / 2; z < size / 2; z++) {
      const top = colH(x, z, seed, height);
      const isWater = water && top <= 0;
      cols.push(<Block key={`${x},${z}`} p={[x, isWater ? 0 : top, z]} type={isWater ? "water" : top <= 1 && water ? "sand" : snow && top >= height - 1 ? "snow" : "grass"} />);
      if (!isWater && top > 0) cols.push(<Block key={`${x},${z}d`} p={[x, top - 1, z]} type="dirt" />);
    }
    return <>{cols}</>;
  };
const colH = (x: number, z: number, seed: string, height: number) =>
  Math.floor((Math.sin(x * 0.35 + random(seed) * 6) + Math.cos(z * 0.3 + random(seed + "z") * 6) + 2) / 4 * height);
/** y to stand things on at a Terrain column (same seed/height/water as the Terrain) */
export const groundAt = (x: number, z: number, seed = "w", height = 4, water = true) => {
  const t = colH(x, z, seed, height);
  return water && t <= 0 ? 0.5 : t + 0.5;
};

export const Tree: React.FC<{ p: V3; h?: number }> = ({ p, h = 4 }) => (
  <>
    {Array.from({ length: h }, (_, i) => <Block key={i} p={[p[0], p[1] + i, p[2]]} type="log" />)}
    {[-2, -1, 0, 1, 2].flatMap(x => [-2, -1, 0, 1, 2].flatMap(z => [0, 1].map(y => Math.abs(x) + Math.abs(z) + y < 4 &&
      <Block key={`${x}${y}${z}`} p={[p[0] + x, p[1] + h - 1 + y, p[2] + z]} type="leaves" />)))}
    <Block p={[p[0], p[1] + h + 1, p[2]]} type="leaves" />
  </>
);

// ------------------------------------------------------------------ buildings and props
/** a cottage. p = front-left corner on the ground (y = floor level). Door faces +z (toward the default camera).
 *  lit: windows glow; lightsOffAt: second at which its lights go off (for "lights turn off one by one"). */
export const House: React.FC<{ p: V3; w?: number; d?: number; h?: number; wall?: string; frame?: string; roof?: string;
  lit?: boolean; lightsOffAt?: number; chimney?: boolean; rot?: number }> =
  ({ p, w = 5, d = 5, h = 3, wall = "plank", frame = "log", roof = "brick", lit = true, lightsOffAt, chimney = true, rot = 0 }) => {
    const t = useT();
    const on = lit && (lightsOffAt == null || t < lightsOffAt);
    const blocks = useMemo(() => {
      const out: { p: V3; type: string; win?: boolean }[] = [];
      const doorX = Math.floor(w / 2);
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) for (let z = 0; z < d; z++) {
        const edgeX = x === 0 || x === w - 1, edgeZ = z === 0 || z === d - 1;
        if (!edgeX && !edgeZ) continue;
        const corner = edgeX && edgeZ;
        if (z === d - 1 && x === doorX && y < 2) { if (y === 0) out.push({ p: [x, y, z + 0.45], type: "door" }); continue; }
        const isWin = !corner && y === 1 && ((edgeZ && x % 2 === 1 && x !== doorX) || (edgeX && z % 2 === 1));
        out.push({ p: [x, y, z], type: corner ? frame : isWin ? "WIN" : wall, win: isWin });
      }
      for (let k = 0; k <= Math.ceil(Math.min(w, d) / 2); k++)                            // stepped roof
        for (let x = -1 + k; x <= w - k; x++) for (let z = -1 + k; z <= d - k; z++)
          if (x === -1 + k || x === w - k || z === -1 + k || z === d - k) out.push({ p: [x, h + k, z], type: roof });
      if (chimney) for (let y = h; y < h + Math.ceil(Math.min(w, d) / 2) + 2; y++) out.push({ p: [w - 2, y, 1], type: "cobble" });
      return out;
    }, [w, d, h, wall, frame, roof, chimney]);
    return (
      <group position={p} rotation={[0, rot, 0]}>
        {blocks.map((b, i) => <Block key={i} p={b.p} type={b.type === "WIN" ? (on ? "window_lit" : "window_dark") : b.type} />)}
        {on && <pointLight position={[w / 2, 1.2, d / 2]} intensity={2.5} distance={7} color="#ffb860" />}
      </group>
    );
  };

/** a village: houses in two rows along a gravel road (road along x at z = 0). lightsOff = [start, every] makes
 *  every house's lights go off one by one from `start`, `every` seconds apart. Returns houses at known spots:
 *  house k sits at x = -span/2 + k * spacing, north row z = -9, south row z = 3. */
export const Village: React.FC<{ houses?: number; spacing?: number; seed?: string; lightsOff?: [number, number]; lit?: boolean }> =
  ({ houses = 8, spacing = 8, seed = "v", lightsOff, lit = true }) => {
    const t = useT();
    const per = Math.ceil(houses / 2), span = per * spacing;
    const walls = ["plank", "cobble", "plank", "brick", "plank"], roofs = ["brick", "plank", "cobble", "log"];
    const list = Array.from({ length: houses }, (_, k) => {
      const row = k % 2, i = Math.floor(k / 2);
      const w = 5 + Math.floor(random(seed + k) * 2), d = 5;
      const x = -span / 2 + i * spacing, z = row ? 3 : -9;
      return { k, p: [x, 0.5, z] as V3, w, d, rot: row ? Math.PI : 0, wall: walls[k % walls.length], roof: roofs[(k * 3) % roofs.length] };
    });
    const order = [...list].sort((a, b) => random(seed + "o" + a.k) - random(seed + "o" + b.k));
    return (
      <>
        <Flat size={Math.max(60, span + 30)} />
        <Path from={[-span / 2 - 6, 0]} to={[span / 2 + 6, 0]} width={3} />
        {list.map(h => <House key={h.k} p={h.rot ? [h.p[0] + h.w, h.p[1], h.p[2] + h.d] : h.p} w={h.w} d={h.d} rot={h.rot} wall={h.wall} roof={h.roof} lit={lit}
          lightsOffAt={lightsOff ? lightsOff[0] + order.indexOf(h) * lightsOff[1] : undefined} />)}
        {list.filter(h => h.k % 3 === 0).map(h => <Tree key={"t" + h.k} p={[h.p[0] + spacing / 2 + 0.5, 0.5, h.rot ? 9 : -12]} />)}
        {list.filter(h => h.k % 2 === 0).map(h => <LampPost key={"l" + h.k} p={[h.p[0] + spacing / 2, 0.5, -2]} lit={lit && (!lightsOff || t < lightsOff[0] + houses * lightsOff[1])} />)}
      </>
    );
  };

export const LampPost: React.FC<{ p: V3; lit?: boolean }> = ({ p, lit = true }) => (
  <>
    {[0, 1, 2].map(y => <mesh key={y} geometry={BOX} material={blockMat("log")} position={[p[0], p[1] + y, p[2]]} scale={[0.25, 1, 0.25]} />)}
    <mesh geometry={BOX} material={blockMat(lit ? "window_lit" : "window_dark")} position={[p[0], p[1] + 3, p[2]]} scale={0.5} />
    {lit && <pointLight position={[p[0], p[1] + 3, p[2]]} intensity={1.5} distance={6} color="#ffcf80" />}
  </>
);

export const Torch: React.FC<{ p: V3; lit?: boolean }> = ({ p, lit = true }) => (
  <>
    <mesh geometry={BOX} material={blockMat("log")} position={[p[0], p[1], p[2]]} scale={[0.15, 0.6, 0.15]} />
    <mesh geometry={BOX} material={blockMat(lit ? "torch" : "coal")} position={[p[0], p[1] + 0.38, p[2]]} scale={0.18} />
    {lit && <pointLight position={[p[0], p[1] + 0.5, p[2]]} intensity={2} distance={8} color="#ff9a3c" />}
  </>
);

/** an armor stand (wooden pole and arms) wearing armor: "iron" | "gold" | "diamond" | "leather" | "none" */
export const ArmorStand: React.FC<{ p: V3; armor?: string; rot?: number }> = ({ p, armor = "iron", rot = 0 }) => {
  const a = { iron: "iron", gold: "gold", diamond: "diamond", leather: "#7a4a2a" }[armor as "iron"];
  return (
    <group position={p} rotation={[0, rot, 0]}>
      <mesh geometry={BOX} material={blockMat("plank")} position={[0, -0.45, 0]} scale={[0.8, 0.1, 0.8]} />
      <mesh geometry={BOX} material={blockMat("log")} position={[0, 0.4, 0]} scale={[0.15, 1.6, 0.15]} />
      <mesh geometry={BOX} material={blockMat("log")} position={[0, 0.95, 0]} scale={[1, 0.12, 0.15]} />
      {a && <><mesh geometry={BOX} material={blockMat(a)} position={[0, 0.7, 0]} scale={[0.8, 0.7, 0.45]} />
        <mesh geometry={BOX} material={blockMat(a)} position={[0, 1.45, 0]} scale={[0.55, 0.5, 0.55]} />
        <mesh geometry={BOX} material={blockMat(a)} position={[0, 0.05, 0]} scale={[0.7, 0.5, 0.4]} /></>}
    </group>
  );
};

/** a hollow room (you see its inside): floor, walls, ceiling. p = centre of the floor. For basements, caves, halls. */
export const Room: React.FC<{ p?: V3; w?: number; d?: number; h?: number; floor?: string; wall?: string; ceiling?: string }> =
  ({ p = [0, 0, 0], w = 16, d = 16, h = 6, floor = "stone", wall = "cobble", ceiling = "stone" }) => {
    const plane = (type: string, rw: number, rh: number) => { const t = tex(type).clone(); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(rw, rh); t.needsUpdate = true; return new THREE.MeshStandardMaterial({ map: t, roughness: 1, side: THREE.DoubleSide }); };
    const m = useMemo(() => ({ f: plane(floor, w, d), c: plane(ceiling, w, d), wx: plane(wall, d, h), wz: plane(wall, w, h) }), [w, d, h, floor, wall, ceiling]);
    return (
      <group position={p}>
        <mesh rotation={[-Math.PI / 2, 0, 0]} material={m.f} receiveShadow><planeGeometry args={[w, d]} /></mesh>
        <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, h, 0]} material={m.c}><planeGeometry args={[w, d]} /></mesh>
        <mesh position={[0, h / 2, -d / 2]} material={m.wz}><planeGeometry args={[w, h]} /></mesh>
        <mesh position={[0, h / 2, d / 2]} rotation={[0, Math.PI, 0]} material={m.wz}><planeGeometry args={[w, h]} /></mesh>
        <mesh position={[-w / 2, h / 2, 0]} rotation={[0, Math.PI / 2, 0]} material={m.wx}><planeGeometry args={[d, h]} /></mesh>
        <mesh position={[w / 2, h / 2, 0]} rotation={[0, -Math.PI / 2, 0]} material={m.wx}><planeGeometry args={[d, h]} /></mesh>
      </group>
    );
  };

/** stairs going down (or up) from p, n steps, toward -z by default */
export const Stairs: React.FC<{ p: V3; n?: number; down?: boolean; type?: string; width?: number }> = ({ p, n = 6, down = true, type = "cobble", width = 2 }) => (
  <>{Array.from({ length: n }, (_, i) => Array.from({ length: width }, (_, k) =>
    <Block key={`${i}-${k}`} p={[p[0] + k, p[1] + (down ? -i : i), p[2] - i]} type={type} />))}</>
);

/** smoke rising from a point (chimneys) */
export const Smoke: React.FC<{ p: V3; count?: number }> = ({ p, count = 8 }) => {
  const t = useT();
  return <>{Array.from({ length: count }, (_, i) => {
    const k = ((t * 0.35 + i / count) % 1);
    return <mesh key={i} geometry={BOX} position={[p[0] + Math.sin(i * 7 + t) * 0.3 * k, p[1] + k * 5, p[2] + Math.cos(i * 3) * 0.3 * k]} scale={0.3 + k * 0.5}>
      <meshStandardMaterial color="#d9d9d9" transparent opacity={0.55 * (1 - k)} />
    </mesh>;
  })}</>;
};

// ------------------------------------------------------------------ characters
const SKINS = {
  steve: { head: "#c69c6d", shirt: "#3aa6a6", pants: "#3b3b9e" }, noob: { head: "#f5cd30", shirt: "#0d69ac", pants: "#a3c34f" },
  zombie: { head: "#5c9a4a", shirt: "#3aa6a6", pants: "#3b3b9e" }, robot: { head: "#b0b8c0", shirt: "#7d8790", pants: "#4b545c" },
  villager: { head: "#bd8b72", shirt: "#7a5230", pants: "#7a5230" }, farmer: { head: "#bd8b72", shirt: "#c9b26a", pants: "#7a5230" },
  smith: { head: "#bd8b72", shirt: "#2f2f2f", pants: "#2f2f2f" }, shadow: { head: "#0b0b10", shirt: "#0b0b10", pants: "#0b0b10" },
} as const;
type Skin = keyof typeof SKINS | { head: string; shirt: string; pants: string };

/** blocky character walking along `path` ([[t, x, z], ...]); villager/farmer/smith skins have robes and big noses;
 *  "shadow" is an all-black silhouette with glowing eyes. action: none wave jump mine dance hammer cross (arms crossed) */
export const Blocky: React.FC<{ path: [number, number, number][]; y?: number; skin?: Skin; action?: string; actionFrom?: number; scale?: number; hat?: string; face?: number }> =
  ({ path, y = 0.5, skin = "steve", action = "none", actionFrom = 0, scale = 1, hat, face }) => {
    const t = useT();
    const S = typeof skin === "object" ? skin : SKINS[skin];
    const robe = skin === "villager" || skin === "farmer" || skin === "smith";
    const ps = [...path].sort((a, b) => a[0] - b[0]);
    let i = 0;
    while (i < ps.length - 1 && ps[i + 1][0] <= t) i++;
    const A = ps[i], B = ps[Math.min(i + 1, ps.length - 1)];
    const k = B[0] > A[0] ? Math.min(1, Math.max(0, (t - A[0]) / (B[0] - A[0]))) : 0;
    const x = A[1] + (B[1] - A[1]) * k, z = A[2] + (B[2] - A[2]) * k;
    const walking = k > 0 && k < 1 && (B[1] !== A[1] || B[2] !== A[2]);
    const yaw = face ?? (walking ? Math.atan2(B[1] - A[1], B[2] - A[2]) : (ps.length > 1 ? Math.atan2(ps[ps.length - 1][1] - ps[0][1], ps[ps.length - 1][2] - ps[0][2]) : 0));
    const sw = walking ? Math.sin(t * 9) * 0.6 : 0;
    const act = t >= actionFrom ? action : "none";
    const jump = act === "jump" ? Math.abs(Math.sin((t - actionFrom) * 5)) * 0.8 : 0;
    const armR = act === "wave" ? -2.6 + Math.sin(t * 10) * 0.4 : act === "mine" || act === "hammer" ? -1.2 + Math.sin(t * 12) * 0.9 : act === "dance" ? Math.sin(t * 8) * 2 : -sw;
    const armL = act === "dance" ? -Math.sin(t * 8) * 2 : sw;
    const bob = act === "dance" ? Math.abs(Math.sin(t * 8)) * 0.15 : 0;
    const box = (args: V3, color: string, pos: V3, key?: string) =>
      <mesh key={key} position={pos} castShadow><boxGeometry args={args} /><meshStandardMaterial color={color} roughness={0.85} /></mesh>;
    return (
      <group userData={{ actor: true }} position={[x, y + jump + bob, z]} rotation={[0, yaw, 0]} scale={scale * 0.5}>
        {robe ? box([1, 3, 0.6], S.shirt, [0, 1.5, 0]) : <>
          <group position={[0, 1.5, 0]} rotation={[-sw, 0, 0]}>{box([0.45, 1.5, 0.45], S.pants, [-0.24, -0.75, 0])}</group>
          <group position={[0, 1.5, 0]} rotation={[sw, 0, 0]}>{box([0.45, 1.5, 0.45], S.pants, [0.24, -0.75, 0])}</group>
          {box([0.95, 1.5, 0.5], S.shirt, [0, 2.25, 0])}</>}
        {act === "cross" || robe && act === "none" ? box([1.2, 0.4, 0.4], S.shirt, [0, 2.3, 0.35]) : <>
          <group position={[-0.7, 2.9, 0]} rotation={[armL, 0, 0]}>{box([0.42, 1.4, 0.42], robe ? S.shirt : S.head, [0, -0.6, 0])}</group>
          <group position={[0.7, 2.9, 0]} rotation={[armR, 0, 0]}>{box([0.42, 1.4, 0.42], robe ? S.shirt : S.head, [0, -0.6, 0])}</group></>}
        {box(robe ? [0.9, 1.1, 0.9] : [0.95, 0.95, 0.95], S.head, [0, 3.5, 0])}
        {robe && box([0.22, 0.5, 0.25], shade(S.head, -0.08), [0, 3.3, 0.55])}
        {skin === "shadow" ? <>{box([0.16, 0.08, 0.02], "#ff3030", [-0.2, 3.6, 0.48])}{box([0.16, 0.08, 0.02], "#ff3030", [0.2, 3.6, 0.48])}</>
          : <>{box([0.14, 0.12, 0.02], "#1b1b1b", [-0.2, 3.6, robe ? 0.46 : 0.48])}{box([0.14, 0.12, 0.02], "#1b1b1b", [0.2, 3.6, robe ? 0.46 : 0.48])}</>}
        {skin === "noob" && box([0.4, 0.06, 0.02], "#1b1b1b", [0, 3.3, 0.48])}
        {hat && box([1.05, 0.25, 1.05], hat, [0, 4.1, 0])}
      </group>
    );
  };

// ------------------------------------------------------------------ the stage: sky, light, camera
const LOOKS: Record<string, { sky: string; fog: string; sun: string; sunI: number; amb: number; ambC: string; sunPos: V3 }> = {
  day: { sky: "#8ec9ff", fog: "#bfe0ff", sun: "#fff4e0", sunI: 1.8, amb: 0.75, ambC: "#ffffff", sunPos: [12, 25, 8] },
  golden: { sky: "#ffb36b", fog: "#ffc58a", sun: "#ffc27a", sunI: 1.7, amb: 0.6, ambC: "#ffd9b0", sunPos: [-20, 8, 6] },
  sunset: { sky: "#ff8a5c", fog: "#e8836a", sun: "#ff9a5a", sunI: 1.4, amb: 0.5, ambC: "#ffb59a", sunPos: [-25, 5, 4] },
  dusk: { sky: "#3d4a7a", fog: "#4a5585", sun: "#8f9ad6", sunI: 0.6, amb: 0.4, ambC: "#9aa6e0", sunPos: [-20, 6, 10] },
  night: { sky: "#142048", fog: "#18244c", sun: "#b4c4ff", sunI: 0.75, amb: 0.55, ambC: "#7f92e0", sunPos: [10, 20, -10] },
  cave: { sky: "#0b0b10", fog: "#0e0e14", sun: "#ffe2b8", sunI: 0.35, amb: 0.45, ambC: "#ffcf9a", sunPos: [0, 20, 6] },
};
const lerpC = (a: string, b: string, k: number) => "#" + new THREE.Color(a).lerp(new THREE.Color(b), k).getHexString();
// keyframes sorted, with equal times nudged apart (interpolate needs strictly increasing times)
export const clean = <K extends number[]>(keys: K[]): K[] => {
  const ks = [...keys].sort((a, b) => a[0] - b[0]);
  for (let i = 1; i < ks.length; i++) if (ks[i][0] <= ks[i - 1][0]) ks[i] = [ks[i - 1][0] + 0.001, ...ks[i].slice(1)] as K;
  return ks;
};
const keyed = (t: number, keys: [number, ...number[]][]) => {
  const ks = clean(keys);
  const n = ks[0].length - 1;
  return Array.from({ length: n }, (_, j) => ks.length === 1 ? ks[0][j + 1] : interpolate(t, ks.map(k => k[0]), ks.map(k => k[j + 1]),
    { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.cubic) }));
};

/** camera keyframes that circle a point: start/end angle in degrees, radius, height. Never goes inside things
 *  placed away from the circle. Use as <World cam={orbit(...)} look={center}> */
export const orbit = (center: V3, radius: number, height: number, fromDeg: number, toDeg: number, t0: number, t1: number, steps = 8): [number, number, number, number][] =>
  Array.from({ length: steps + 1 }, (_, i) => {
    const a = ((fromDeg + (toDeg - fromDeg) * i / steps) * Math.PI) / 180;
    return [t0 + (t1 - t0) * i / steps, center[0] + Math.sin(a) * radius, center[1] + height, center[2] + Math.cos(a) * radius];
  });

/** the 3D stage. cam: [[t, x, y, z], ...] camera positions; look: fixed target, or lookKeys [[t, x, y, z], ...];
 *  time: day | golden | sunset | dusk | night | cave, or timeKeys [[t, "sunset"], [t, "night"]] to change over the scene;
 *  fov (default 45, lower = more cinematic); stars at night. */
export const World: React.FC<{ cam?: [number, number, number, number][]; look?: V3; lookKeys?: [number, number, number, number][];
  time?: string; timeKeys?: [number, string][]; sky?: string; fog?: boolean; fogDensity?: number; fogKeys?: [number, number][];
  fogColor?: string; fov?: number; children?: React.ReactNode }> =
  ({ cam = [[0, 18, 12, 18]], look = [0, 1, 0], lookKeys, time = "day", timeKeys, sky, fog = true, fogDensity, fogKeys, fogColor, fov = 45, children }) => {
    const { width, height, durationInFrames, fps } = useVideoConfig();
    const t = useT();
    const pos = keyed(t, cam) as V3;
    const tgt = (lookKeys ? keyed(t, lookKeys) : look) as V3;
    let L = LOOKS[time] ?? LOOKS.day;
    if (timeKeys && timeKeys.length) {
      const ks = [...timeKeys].sort((a, b) => a[0] - b[0]);
      let i = 0;
      while (i < ks.length - 1 && ks[i + 1][0] <= t) i++;
      const A = LOOKS[ks[i][1]] ?? LOOKS.day, B = LOOKS[ks[Math.min(i + 1, ks.length - 1)][1]] ?? A;
      const k = ks[i + 1] ? Math.min(1, Math.max(0, (t - ks[i][0]) / (ks[i + 1][0] - ks[i][0]))) : 0;
      L = { sky: lerpC(A.sky, B.sky, k), fog: lerpC(A.fog, B.fog, k), sun: lerpC(A.sun, B.sun, k), sunI: A.sunI + (B.sunI - A.sunI) * k,
        amb: A.amb + (B.amb - A.amb) * k, ambC: lerpC(A.ambC, B.ambC, k), sunPos: A.sunPos.map((v, j) => v + (B.sunPos[j] - v) * k) as V3 };
    }
    const bg = sky ?? L.sky;
    const dark = new THREE.Color(bg).getHSL({ h: 0, s: 0, l: 0 }).l < 0.2;
    return (
      <AbsoluteFill style={{ background: (fogDensity ?? 0) > 0.5 || (fogKeys && fogKeys.some(f => f[1] > 0.5)) ? (fogColor ?? L.fog)
        : `linear-gradient(180deg, ${shade(bg, -0.08)} 0%, ${bg} 55%, ${L.fog} 100%)` }}>
        {dark && <Stars />}
        <ThreeCanvas width={width} height={height} camera={{ fov, position: pos, near: 0.1, far: 400 }} shadows="percentage" gl={{ alpha: true, antialias: true }}>
          <Cam pos={pos} look={tgt} fov={fov} secs={durationInFrames / fps}
            at={(s: number) => [keyed(s, cam) as V3, (lookKeys ? keyed(s, lookKeys) : look) as V3]} />
          {fog && <FogCtl color={fogColor ?? L.fog} density={fogKeys ? keyed(t, fogKeys as unknown as [number, ...number[]][])[0] : fogDensity}
            dist={Math.hypot(pos[0] - tgt[0], pos[1] - tgt[1], pos[2] - tgt[2])} />}
          <ambientLight intensity={L.amb} color={L.ambC} />
          <hemisphereLight args={[L.sky, "#3b2a1a", L.amb * 0.5]} />
          <directionalLight position={L.sunPos} intensity={L.sunI} color={L.sun} castShadow shadow-mapSize={[2048, 2048]}
            shadow-camera-left={-40} shadow-camera-right={40} shadow-camera-top={40} shadow-camera-bottom={-40} />
          {children}
        </ThreeCanvas>
      </AbsoluteFill>
    );
  };
// fog: density 0 = light haze (default), 1 = so thick you can barely see an arm's length
// fog never swallows the subject: whatever the density, the look target stays clearly visible
const FogCtl: React.FC<{ color: string; density?: number; dist?: number }> = ({ color, density, dist = 0 }) => {
  const d = Math.max(0, Math.min(1, density ?? 0));
  const near = Math.max(30 * (1 - d) + 0.5 * d, dist * 0.9), far = Math.max(110 * (1 - d) + 7 * d, dist * 3, near + 8);
  return <fog attach="fog" args={[color, near, far]} />;
};
// spring-arm camera (as in games): if a wall, building, block or tree stands between the subject and the camera,
// the camera moves in front of it, so a shot can never end up inside or behind scenery. Characters (userData.actor)
// and see-through things (glows, fire, glass) never push the camera.
const _ray = new THREE.Raycaster();
const isActor = (o: THREE.Object3D) => { for (let p: THREE.Object3D | null = o; p; p = p.parent) if (p.userData?.actor) return true; return false; };
const solid = (o: THREE.Object3D) => {
  const m = (o as THREE.Mesh).material as THREE.Material | THREE.Material[] | undefined;
  return !!(o as THREE.Mesh).isMesh && !!m && !(Array.isArray(m) ? m[0] : m).transparent && !((o as THREE.Mesh).material instanceof THREE.MeshBasicMaterial);
};
// first thing blocking the line from the subject (tgt) out to distance `dist` along `dir`, or null. Scenery always
// blocks; a character blocks in the middle and when the camera is inside or touching it (not the subject itself,
// not a foreground shoulder 1.2-3 units from the camera)
const blocked = (scene: THREE.Object3D, tgt: THREE.Vector3, dir: THREE.Vector3, dist: number) => {
  _ray.set(tgt.clone().addScaledVector(dir, 1), dir);
  _ray.near = 0;
  _ray.far = dist - 1;
  return _ray.intersectObjects(scene.children, true).find(h => solid(h.object) &&
    (!isActor(h.object) || (h.distance + 1 > 2.5 && (dist - (h.distance + 1) > 3 || dist - (h.distance + 1) < 1.2)))) ?? null;
};
// the camera direction raised by `deg` (like a crane: same distance and framing, higher up)
const raised = (dir: THREE.Vector3, deg: number) => {
  const side = new THREE.Vector3().crossVectors(dir, new THREE.Vector3(0, 1, 0));
  if (!deg || side.lengthSq() < 1e-6) return dir.clone();
  const d = dir.clone().applyAxisAngle(side.normalize(), (deg * Math.PI) / 180);
  return d.y > 0.95 ? dir.clone() : d;
};
/** how far (0-50 degrees) the camera must rise to see the subject past scenery; 50 when rising doesn't help */
export const liftNeeded = (scene: THREE.Object3D, pos: V3, look: V3) => {
  const tgt = new THREE.Vector3(...look), dir = new THREE.Vector3(...pos).sub(tgt);
  const dist = dir.length();
  if (dist < 2) return 0;
  dir.normalize();
  for (let deg = 0; deg <= 50; deg += 10) if (!blocked(scene, tgt, raised(dir, deg), dist)) return deg;
  return 50;
};
/** camera position for this frame: raised by `lift` degrees; if something still blocks, just in front of it */
export const clearShot = (scene: THREE.Object3D, pos: V3, look: V3, lift = 0): V3 => {
  const tgt = new THREE.Vector3(...look), dir0 = new THREE.Vector3(...pos).sub(tgt);
  const dist = dir0.length();
  if (dist < 2) return pos;
  const dir = raised(dir0.normalize(), lift);
  const hit = blocked(scene, tgt, dir, dist);
  return tgt.addScaledVector(dir, hit ? Math.max(1.4, hit.distance + 0.5) : dist).toArray() as V3;
};
const Cam: React.FC<{ pos: V3; look: V3; fov: number; at: (t: number) => [V3, V3]; secs: number }> = ({ pos, look, fov, at, secs }) => {
  const camera = useThree(s => s.camera) as THREE.PerspectiveCamera;
  const scene = useThree(s => s.scene);
  const place = () => {
    scene.updateMatrixWorld();
    // one lift for the whole shot (the most any moment of it needs), so the camera never jumps between frames
    let lift = 0;
    for (let i = 0; i <= 6 && lift < 50; i++) lift = Math.max(lift, liftNeeded(scene, ...at((secs * i) / 6)));
    camera.position.set(...clearShot(scene, pos, look, lift));
    camera.fov = fov;
    camera.updateProjectionMatrix();
    camera.lookAt(...look);
  };
  place();
  useFrame(place, -1);        // again right before drawing, once every child of this frame is in the scene
  return null;
};
const Stars: React.FC = () => {
  const { width, height } = useVideoConfig();
  return <svg width={width} height={height} style={{ position: "absolute" }}>
    {Array.from({ length: 140 }, (_, i) => <rect key={i} x={random("sx" + i) * width} y={random("sy" + i) * height * 0.55} width={2 + (i % 3)} height={2 + (i % 3)}
      fill="#fff" opacity={0.4 + random("so" + i) * 0.6} />)}
  </svg>;
};

/** colour grade over everything (put it after the World): warm -> cold over the scene, or a fixed tone */
export const Grade: React.FC<{ from?: "warm" | "cold" | "none"; to?: "warm" | "cold" | "none"; strength?: number }> = ({ from = "warm", to, strength = 0.22 }) => {
  const f = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const k = to ? f / Math.max(1, durationInFrames - 1) : 0;
  const C = { warm: [255, 150, 60], cold: [40, 90, 200], none: [0, 0, 0] };
  const a = C[from], b = C[to ?? from];
  const c = a.map((v, i) => Math.round(v + (b[i] - v) * k));
  const s = (to === "none" ? 1 - k : from === "none" ? k : 1) * strength;
  return <AbsoluteFill style={{ background: `rgb(${c.join(",")})`, opacity: s, mixBlendMode: "soft-light", pointerEvents: "none" }} />;
};

/** fade to black at the end (or from black at the start) over `dur` seconds */
export const Fade: React.FC<{ out?: boolean; dur?: number; at?: number }> = ({ out = true, dur = 0.6, at }) => {
  const t = useT();
  const { durationInFrames, fps } = useVideoConfig();
  const end = durationInFrames / fps;
  const s = at ?? (out ? end - dur : 0);
  const o = out ? interpolate(t, [s, s + dur], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })
    : interpolate(t, [s, s + dur], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return <AbsoluteFill style={{ background: "#000", opacity: o, pointerEvents: "none" }} />;
};
