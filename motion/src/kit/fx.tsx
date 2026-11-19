// 2D environments and effects shared by the drawn styles (stickman, cartoon, anime, cinematic, kinetic...).
// Everything is SVG/CSS, sized from the frame, and driven by the frame number.
import React from "react";
import { AbsoluteFill, Easing, interpolate, random, useCurrentFrame, useVideoConfig } from "remotion";

const useT = () => { const f = useCurrentFrame(); const { fps } = useVideoConfig(); return f / fps; };
const useWH = () => { const { width, height } = useVideoConfig(); return { W: width, H: height }; };

/** sky: vertical gradient + optional sun or moon disc, stars, drifting clouds. Coordinates are 0-1 of the frame. */
export const Sky: React.FC<{ top?: string; bottom?: string; sun?: { x: number; y: number; r?: number; color?: string }; moon?: { x: number; y: number; r?: number };
  stars?: number; clouds?: number; cloudColor?: string; children?: React.ReactNode }> =
  ({ top = "#6fb7ff", bottom = "#cfe9ff", sun, moon, stars = 0, clouds = 0, cloudColor = "#ffffff", children }) => {
    const { W, H } = useWH();
    const t = useT();
    return (
      <AbsoluteFill style={{ background: `linear-gradient(180deg, ${top}, ${bottom})` }}>
        <svg width={W} height={H} style={{ position: "absolute" }}>
          {Array.from({ length: stars }, (_, i) => <circle key={i} cx={random("x" + i) * W} cy={random("y" + i) * H * 0.6} r={1 + random("r" + i) * 2}
            fill="#fff" opacity={0.4 + 0.6 * Math.abs(Math.sin(t * 2 + i))} />)}
          {sun && <><circle cx={sun.x * W} cy={sun.y * H} r={(sun.r ?? 0.08) * W * 2.2} fill={sun.color ?? "#ffd27a"} opacity={0.18} />
            <circle cx={sun.x * W} cy={sun.y * H} r={(sun.r ?? 0.08) * W} fill={sun.color ?? "#ffd27a"} /></>}
          {moon && <><circle cx={moon.x * W} cy={moon.y * H} r={(moon.r ?? 0.07) * W * 2} fill="#f4f6ff" opacity={0.1} />
            <circle cx={moon.x * W} cy={moon.y * H} r={(moon.r ?? 0.07) * W} fill="#f4f6ff" />
            <circle cx={moon.x * W + (moon.r ?? 0.07) * W * 0.3} cy={moon.y * H - (moon.r ?? 0.07) * W * 0.2} r={(moon.r ?? 0.07) * W * 0.18} fill="#dde1f0" /></>}
          {Array.from({ length: clouds }, (_, i) => {
            const w = W * (0.22 + random("cw" + i) * 0.2), y = H * (0.06 + random("cy" + i) * 0.3);
            const x = ((random("cx" + i) * (W + w) + t * (12 + i * 4)) % (W + w * 2)) - w;
            return <g key={i} fill={cloudColor} opacity={0.9}>
              <ellipse cx={x} cy={y} rx={w * 0.5} ry={w * 0.16} /><ellipse cx={x - w * 0.18} cy={y - w * 0.08} rx={w * 0.2} ry={w * 0.16} />
              <ellipse cx={x + w * 0.12} cy={y - w * 0.12} rx={w * 0.24} ry={w * 0.2} />
            </g>;
          })}
        </svg>
        {children}
      </AbsoluteFill>
    );
  };

/** city skyline silhouettes from the bottom up to `top` (0-1). lit: random lit windows. speed: parallax drift px/s */
export const Skyline: React.FC<{ top?: number; color?: string; seed?: string; lit?: boolean; windowColor?: string; speed?: number; y?: number }> =
  ({ top = 0.55, color = "#1f2a44", seed = "sky", lit = false, windowColor = "#ffd27a", speed = 0, y = 1 }) => {
    const { W, H } = useWH();
    const t = useT();
    const bs: React.ReactNode[] = [];
    let x = -40 - ((t * speed) % 200);
    let i = 0;
    while (x < W + 40) {
      const w = W * (0.06 + random(seed + "w" + i) * 0.09), h = H * (y - top) * (0.35 + random(seed + "h" + i) * 0.65);
      bs.push(<rect key={i} x={x} y={H * y - h} width={w} height={h} fill={color} />);
      if (lit) for (let wy = H * y - h + 14; wy < H * y - 14; wy += 22) for (let wx = x + 8; wx < x + w - 10; wx += 18)
        if (random(`${seed}${i}${wx}${wy}`) > 0.62) bs.push(<rect key={`${i}-${wx}-${wy}`} x={wx} y={wy} width={8} height={10} fill={windowColor} opacity={0.9} />);
      x += w + 2;
      i++;
    }
    return <svg width={W} height={H} style={{ position: "absolute", left: 0, top: 0 }}>{bs}</svg>;
  };

/** rolling hills (layers from back to front) */
export const Hills: React.FC<{ y?: number; colors?: string[]; seed?: string }> = ({ y = 0.7, colors = ["#7bbf6a", "#5aa44f", "#3f8a3c"], seed = "hill" }) => {
  const { W, H } = useWH();
  return <svg width={W} height={H} style={{ position: "absolute" }}>
    {colors.map((c, k) => {
      const base = H * (y + k * 0.06), amp = H * 0.05;
      const pts = Array.from({ length: 9 }, (_, i) => `${(i / 8) * W},${base - Math.sin(i * 1.3 + random(seed + k) * 6) * amp}`);
      return <path key={k} d={`M0,${H} L${pts.join(" L")} L${W},${H} Z`} fill={c} />;
    })}
  </svg>;
};

/** a flat-cartoon house: x,y = bottom-centre (px), w = width px. lit windows glow; door can open */
export const House2D: React.FC<{ x: number; y: number; w?: number; wall?: string; roof?: string; lit?: boolean; doorOpen?: boolean; sign?: string }> =
  ({ x, y, w = 260, wall = "#f2d7a8", roof = "#c4553b", lit = false, doorOpen = false, sign }) => {
    const h = w * 0.7;
    return <svg style={{ position: "absolute", left: x - w / 2 - 20, top: y - h * 1.55, overflow: "visible" }} width={w + 40} height={h * 1.6}>
      <g transform="translate(20,0)">
        <polygon points={`${-w * 0.08},${h * 0.62} ${w / 2},${h * 0.05} ${w * 1.08},${h * 0.62}`} fill={roof} stroke="#2b2b2b" strokeWidth={5} strokeLinejoin="round" />
        <rect x={0} y={h * 0.6} width={w} height={h * 0.95} fill={wall} stroke="#2b2b2b" strokeWidth={5} />
        {[0.18, 0.62].map((fx, i) => <rect key={i} x={w * fx} y={h * 0.78} width={w * 0.2} height={h * 0.22} rx={6} fill={lit ? "#ffd56b" : "#7fb6d9"} stroke="#2b2b2b" strokeWidth={4} />)}
        <rect x={w * 0.42} y={h * 1.12} width={w * 0.16} height={h * 0.43} fill={doorOpen ? "#2b1d14" : "#8a5a3a"} stroke="#2b2b2b" strokeWidth={4} />
        {sign && <><rect x={w * 0.12} y={h * 0.66} width={w * 0.76} height={h * 0.1} fill="#fff" stroke="#2b2b2b" strokeWidth={3} />
          <text x={w / 2} y={h * 0.74} textAnchor="middle" fontFamily="Inter, sans-serif" fontWeight={800} fontSize={h * 0.07} fill="#2b2b2b">{sign}</text></>}
      </g>
    </svg>;
  };

/** a shop front (like the yellow corner store): full-width facade band at the bottom part of the frame */
export const Shop2D: React.FC<{ y?: number; h?: number; color?: string; name?: string }> = ({ y = 0.35, h = 0.4, color = "#f4d423", name = "" }) => {
  const { W, H } = useWH();
  return <svg width={W} height={H} style={{ position: "absolute" }}>
    <rect x={0} y={H * y} width={W} height={H * h} fill={color} stroke="#2b2b2b" strokeWidth={6} />
    <rect x={W * 0.38} y={H * (y + h * 0.35)} width={W * 0.24} height={H * h * 0.65} fill="#5b4636" stroke="#2b2b2b" strokeWidth={5} />
    {[0.08, 0.7].map((fx, i) => <rect key={i} x={W * fx} y={H * (y + h * 0.3)} width={W * 0.22} height={H * h * 0.35} fill="#9fd0ea" stroke="#2b2b2b" strokeWidth={5} />)}
    {name && <text x={W / 2} y={H * (y + h * 0.2)} textAnchor="middle" fontFamily="Inter, sans-serif" fontWeight={900} fontSize={W * 0.06} fill="#2b2b2b">{name}</text>}
  </svg>;
};

/** fog: drifting translucent layers. density 0-1 (1 = thickest); keys [[t, d]] to roll it in. Capped so characters
 *  stay readable through it; for a full white-out draw a light AbsoluteFill over it */
export const Fog2D: React.FC<{ density?: number; keys?: [number, number][]; color?: string }> = ({ density = 0.6, keys, color = "#e9eef2" }) => {
  const { W, H } = useWH();
  const t = useT();
  const d = keys && keys.length > 1 ? interpolate(t, keys.map(k => k[0]), keys.map(k => k[1]), { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) : keys ? keys[0][1] : density;
  return <AbsoluteFill style={{ pointerEvents: "none" }}>
    <AbsoluteFill style={{ background: color, opacity: Math.min(0.42, d * 0.5) }} />
    <svg width={W} height={H} style={{ position: "absolute", opacity: Math.min(0.75, d * 1.1) }}>
      <defs><filter id="fogblur"><feGaussianBlur stdDeviation={W * 0.03} /></filter></defs>
      {Array.from({ length: 10 }, (_, i) => <ellipse key={i} cx={((random("fx" + i) * W * 1.6 + t * (20 + i * 6)) % (W * 1.6)) - W * 0.3}
        cy={H * (0.15 + random("fy" + i) * 0.8)} rx={W * 0.45} ry={H * 0.09} fill={color} opacity={0.55} filter="url(#fogblur)" />)}
    </svg>
  </AbsoluteFill>;
};

/** a 2D flame (in a hand, a torch): x,y = base point px, size = height px */
export const Flame2D: React.FC<{ x: number; y: number; size?: number; from?: number }> = ({ x, y, size = 160, from = 0 }) => {
  const t = useT();
  if (t < from) return null;
  const g = Math.min(1, (t - from) * 4);
  const s = size * g, wob = (k: number) => Math.sin(t * 18 + k) * s * 0.06;
  const flame = (sc: number, c: string, k: number) =>
    <path d={`M${-s * 0.3 * sc},0 C${-s * 0.45 * sc},${-s * 0.45 * sc} ${-s * 0.05 * sc + wob(k)},${-s * 0.6 * sc} ${wob(k + 1)},${-s * sc} C${s * 0.12 * sc + wob(k + 2)},${-s * 0.6 * sc} ${s * 0.45 * sc},${-s * 0.4 * sc} ${s * 0.3 * sc},0 Z`} fill={c} />;
  return <svg style={{ position: "absolute", left: x, top: y, overflow: "visible" }} width={1} height={1}>
    <circle cx={0} cy={-s * 0.35} r={s * 0.75} fill="#ff9a3c" opacity={0.18} />
    {flame(1, "#ff4a1a", 0)}{flame(0.75, "#ff9a2a", 2)}{flame(0.45, "#fff1a8", 4)}
  </svg>;
};

/** god rays from a point (0-1 coords) */
export const LightRays: React.FC<{ x?: number; y?: number; color?: string; count?: number; opacity?: number }> = ({ x = 0.5, y = -0.05, color = "#fff2c8", count = 9, opacity = 0.18 }) => {
  const { W, H } = useWH();
  const t = useT();
  return <svg width={W} height={H} style={{ position: "absolute", mixBlendMode: "screen", pointerEvents: "none" }}>
    <defs><linearGradient id="ray" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={color} stopOpacity={opacity} /><stop offset="1" stopColor={color} stopOpacity={0} /></linearGradient></defs>
    {Array.from({ length: count }, (_, i) => {
      const a = -0.9 + (i / (count - 1)) * 1.8 + Math.sin(t * 0.5 + i) * 0.03, len = H * 1.4, wd = 0.05 + random("rw" + i) * 0.06;
      const ox = x * W, oy = y * H;
      return <polygon key={i} fill="url(#ray)" points={`${ox},${oy} ${ox + Math.sin(a - wd) * len},${oy + Math.cos(a - wd) * len} ${ox + Math.sin(a + wd) * len},${oy + Math.cos(a + wd) * len}`} />;
    })}
  </svg>;
};

/** anime speed lines converging on a point (0-1 coords) */
export const SpeedLines: React.FC<{ x?: number; y?: number; color?: string; count?: number; inner?: number }> = ({ x = 0.5, y = 0.5, color = "#ffffff", count = 70, inner = 0.28 }) => {
  const { W, H } = useWH();
  const f = useCurrentFrame();
  const R = Math.hypot(W, H);
  return <svg width={W} height={H} style={{ position: "absolute", pointerEvents: "none" }}>
    {Array.from({ length: count }, (_, i) => {
      const a = random(`sl${i}${f % 3}`) * Math.PI * 2, r0 = R * (inner + random(`sr${i}${f % 3}`) * 0.12), wd = 0.004 + random(`sw${i}`) * 0.01;
      const cx = x * W, cy = y * H;
      return <polygon key={i} fill={color} opacity={0.85} points={`${cx + Math.cos(a) * r0},${cy + Math.sin(a) * r0} ${cx + Math.cos(a - wd) * R},${cy + Math.sin(a - wd) * R} ${cx + Math.cos(a + wd) * R},${cy + Math.sin(a + wd) * R}`} />;
    })}
  </svg>;
};

/** anime impact frame: at second `at`, a few frames of inverted black/white with speed lines */
export const ImpactFrame: React.FC<{ at: number; dur?: number }> = ({ at, dur = 0.18 }) => {
  const t = useT();
  if (t < at || t > at + dur) return null;
  return <AbsoluteFill style={{ backdropFilter: "invert(1) grayscale(1) contrast(3)", pointerEvents: "none" }}><SpeedLines color="#000" count={50} inner={0.2} /></AbsoluteFill>;
};

/** soft glow blob (magic, light, a power) */
export const Glow: React.FC<{ x: number; y: number; r?: number; color?: string; pulse?: boolean }> = ({ x, y, r = 120, color = "#7fd4ff", pulse = true }) => {
  const t = useT();
  const k = pulse ? 1 + Math.sin(t * 4) * 0.08 : 1;
  return <div style={{ position: "absolute", left: x - r * k, top: y - r * k, width: r * 2 * k, height: r * 2 * k, borderRadius: "50%",
    background: `radial-gradient(circle, ${color} 0%, ${color}88 30%, transparent 70%)`, mixBlendMode: "screen", pointerEvents: "none" }} />;
};

/** a whole-frame push-in / pull-out with easing between seconds a and b (wrap a shot in it) */
export const Push: React.FC<{ from?: number; to?: number; a?: number; b?: number; ox?: number; oy?: number; children?: React.ReactNode }> =
  ({ from = 1, to = 1.15, a = 0, b, ox = 0.5, oy = 0.5, children }) => {
    const t = useT();
    const { durationInFrames, fps } = useVideoConfig();
    const s = interpolate(t, [a, b ?? durationInFrames / fps], [from, to], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.cubic) });
    return <AbsoluteFill style={{ transform: `scale(${s})`, transformOrigin: `${ox * 100}% ${oy * 100}%` }}>{children}</AbsoluteFill>;
  };
