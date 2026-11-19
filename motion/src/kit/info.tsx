// Explainer pieces: numbers, maps, timelines, lower thirds, calendars, icons, phone frame, donut chart.
import React from "react";
import { Easing, interpolate, random, spring, useCurrentFrame, useVideoConfig } from "remotion";

const useT = () => { const f = useCurrentFrame(); const { fps } = useVideoConfig(); return f / fps; };
const ease = (t: number, a: number, b: number) => interpolate(t, [a, b], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.out(Easing.cubic) });
const FONT = "Montserrat, Inter, system-ui, sans-serif";

/** a number counting up from `from` to `to` between seconds at..at+dur, at x,y px (centre) */
export const CountUp: React.FC<{ to: number; from?: number; at?: number; dur?: number; x: number; y: number; size?: number; prefix?: string; suffix?: string;
  color?: string; label?: string; decimals?: number }> =
  ({ to, from = 0, at = 0.2, dur = 1.6, x, y, size = 160, prefix = "", suffix = "", color = "#fff", label, decimals = 0 }) => {
    const t = useT();
    const v = from + (to - from) * ease(t, at, at + dur);
    return <div style={{ position: "absolute", left: x, top: y, transform: "translate(-50%, -50%)", textAlign: "center", fontFamily: FONT, color }}>
      <div style={{ fontWeight: 900, fontSize: size, lineHeight: 1, fontVariantNumeric: "tabular-nums", textShadow: "0 8px 30px rgba(0,0,0,.35)" }}>
        {prefix}{v.toLocaleString(undefined, { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}{suffix}</div>
      {label && <div style={{ fontWeight: 600, fontSize: size * 0.22, opacity: 0.85, marginTop: size * 0.1 }}>{label}</div>}
    </div>;
  };

/** a drawn town map (streets grid on paper) with a route that draws itself between seconds at..at+dur and a pin at the end.
 *  route: points in 0-1 map coords. Placed in the box x,y,w,h px. */
export const MapRoute: React.FC<{ x: number; y: number; w: number; h: number; route?: [number, number][]; at?: number; dur?: number;
  paper?: string; ink?: string; routeColor?: string; seed?: string; labels?: { x: number; y: number; text: string }[] }> =
  ({ x, y, w, h, route = [[0.1, 0.85], [0.1, 0.5], [0.45, 0.5], [0.45, 0.2], [0.85, 0.2]], at = 0.3, dur = 2.5, paper = "#f3e6c4", ink = "#6b5a3a",
     routeColor = "#d2402f", seed = "map", labels = [] }) => {
    const t = useT();
    const k = ease(t, at, at + dur);
    const pts = route.map(([px, py]) => [px * w, py * h]);
    const len = pts.slice(1).reduce((s, p, i) => s + Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1]), 0);
    const end = (() => { let left = len * k; for (let i = 1; i < pts.length; i++) { const d = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
      if (left <= d) return [pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * left / d, pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * left / d]; left -= d; } return pts[pts.length - 1]; })();
    return <svg style={{ position: "absolute", left: x, top: y }} width={w} height={h}>
      <rect width={w} height={h} rx={14} fill={paper} stroke={ink} strokeWidth={4} />
      {Array.from({ length: 7 }, (_, i) => <line key={"v" + i} x1={w * (0.08 + i * 0.14 + random(seed + i) * 0.02)} y1={h * 0.04} x2={w * (0.08 + i * 0.14)} y2={h * 0.96} stroke={ink} strokeWidth={i % 3 ? 3 : 7} opacity={0.5} />)}
      {Array.from({ length: 6 }, (_, i) => <line key={"h" + i} x1={w * 0.04} y1={h * (0.1 + i * 0.17)} x2={w * 0.96} y2={h * (0.1 + i * 0.17 + random(seed + "h" + i) * 0.03)} stroke={ink} strokeWidth={i % 2 ? 3 : 7} opacity={0.5} />)}
      {Array.from({ length: 14 }, (_, i) => <rect key={"b" + i} x={w * (0.1 + random(seed + "bx" + i) * 0.8)} y={h * (0.12 + random(seed + "by" + i) * 0.76)} width={w * 0.05} height={h * 0.04} fill={ink} opacity={0.35} />)}
      <path d={`M${pts.map(p => p.join(",")).join(" L")}`} stroke={routeColor} strokeWidth={8} fill="none" strokeLinecap="round" strokeLinejoin="round"
        strokeDasharray={`${len * k} ${len}`} />
      <g transform={`translate(${end[0]},${end[1]})`}><circle r={16} fill={routeColor} stroke="#fff" strokeWidth={5} /></g>
      {labels.map((l, i) => <text key={i} x={l.x * w} y={l.y * h} fontFamily={FONT} fontWeight={800} fontSize={h * 0.045} fill={ink} textAnchor="middle">{l.text}</text>)}
    </svg>;
  };

/** a horizontal timeline whose items appear one by one (items[i].at seconds) */
export const Timeline: React.FC<{ items: { label: string; sub?: string; at: number }[]; y: number; x?: number; w?: number; color?: string }> =
  ({ items, y, x = 80, w = 920, color = "#fff" }) => {
    const t = useT();
    const n = items.length;
    return <div style={{ position: "absolute", left: x, top: y, width: w, fontFamily: FONT, color }}>
      <div style={{ position: "absolute", top: 22, left: 0, height: 6, borderRadius: 3, background: color, opacity: 0.3, width: w }} />
      <div style={{ position: "absolute", top: 22, left: 0, height: 6, borderRadius: 3, background: color, width: w * ease(t, items[0]?.at ?? 0, items[n - 1]?.at ?? 1) }} />
      {items.map((it, i) => { const p = ease(t, it.at, it.at + 0.4); return <div key={i} style={{ position: "absolute", left: (w / Math.max(1, n - 1)) * i - 60, width: 120, textAlign: "center", opacity: p, transform: `translateY(${(1 - p) * 20}px)` }}>
        <div style={{ width: 50, height: 50, borderRadius: 25, background: color, margin: "0 auto" }} />
        <div style={{ fontWeight: 800, fontSize: 30, marginTop: 10 }}>{it.label}</div>{it.sub && <div style={{ fontSize: 22, opacity: 0.8 }}>{it.sub}</div>}</div>; })}
    </div>;
  };

/** documentary lower third: name/title bar sliding in at `at` */
export const LowerThird: React.FC<{ title: string; sub?: string; at?: number; x?: number; y?: number; accent?: string }> =
  ({ title, sub, at = 0.3, x = 70, y, accent = "#e8b04b" }) => {
    const t = useT();
    const { height } = useVideoConfig();
    const p = ease(t, at, at + 0.5);
    return <div style={{ position: "absolute", left: x, top: y ?? height * 0.72, fontFamily: FONT, transform: `translateX(${(1 - p) * -60}px)`, opacity: p }}>
      <div style={{ display: "flex", alignItems: "stretch" }}><div style={{ width: 8, background: accent, marginRight: 16 }} />
        <div><div style={{ color: "#fff", fontWeight: 800, fontSize: 44, textShadow: "0 3px 12px rgba(0,0,0,.6)" }}>{title}</div>
          {sub && <div style={{ color: "#ddd", fontWeight: 500, fontSize: 28, textShadow: "0 3px 12px rgba(0,0,0,.6)" }}>{sub}</div>}</div></div>
    </div>;
  };

/** a tear-off calendar page ("TODAY" / a day number) at x,y px; flips to `nextDay` at `flipAt` */
export const Calendar: React.FC<{ x: number; y: number; size?: number; day: number | string; month?: string; header?: string; color?: string;
  nextDay?: number | string; flipAt?: number }> =
  ({ x, y, size = 320, day, month = "", header: h = "TODAY", color = "#2f6fd6", nextDay, flipAt }) => {
    const hexy = /^#?[0-9a-f]{3,8}$/i.test(h);          // a colour passed as the header text: use it as the colour
    const header = hexy ? "TODAY" : h, headerBg = hexy ? (h.startsWith("#") ? h : "#" + h) : color;
    const t = useT();
    const flipped = nextDay != null && flipAt != null && t >= flipAt;
    const fp = flipAt != null ? ease(t, flipAt, flipAt + 0.35) : 0;
    const page = (d: number | string, rot = 0, op = 1) => <div style={{ position: "absolute", inset: 0, background: "#fff", borderRadius: 16, overflow: "hidden", boxShadow: "0 10px 30px rgba(0,0,0,.35)",
      transform: `rotateX(${rot}deg)`, transformOrigin: "top", opacity: op, fontFamily: FONT }}>
      <div style={{ background: headerBg, color: "#fff", fontWeight: 900, fontSize: size * 0.16, textAlign: "center", padding: size * 0.05 }}>{header}</div>
      <div style={{ textAlign: "center", fontWeight: 900, fontSize: size * 0.5, color: "#1b1b1b", lineHeight: 1.2 }}>{d}</div>
      <div style={{ textAlign: "center", fontWeight: 600, fontSize: size * 0.1, color: "#555" }}>{month}</div>
    </div>;
    return <div style={{ position: "absolute", left: x - size / 2, top: y - size * 0.6, width: size, height: size * 1.2, perspective: 900 }}>
      {nextDay != null && page(nextDay)}
      {(!flipped || fp < 1) && page(day, -fp * 100, 1 - fp * 0.6)}
    </div>;
  };

const ICONS: Record<string, string> = {
  fire: "M12 2c1 4 6 6 6 12a6 6 0 0 1-12 0c0-3 2-5 3-6 0 2 1 3 2 3 0-3-1-6 1-9z", bolt: "M13 2 4 14h7l-1 8 9-12h-7z",
  wing: "M2 14c6-1 10-5 12-11 2 5 1 9-2 12 3 0 6-1 8-3-1 4-5 7-10 7H2z", map: "M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2zM9 4v14M15 6v14",
  home: "M3 11 12 3l9 8v10h-6v-6H9v6H3z", heart: "M12 21s-8-5-8-11a5 5 0 0 1 8-3 5 5 0 0 1 8 3c0 6-8 11-8 11z", star: "M12 2l3 7 7 .6-5.4 4.7L18 21l-6-3.6L6 21l1.4-6.7L2 9.6 9 9z",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zm10 3a3 3 0 1 0 0-6 3 3 0 0 0 0 6z", cloud: "M7 18a5 5 0 0 1 0-10 6 6 0 0 1 11 2 4 4 0 0 1-1 8z",
  hand: "M8 21V9a2 2 0 0 1 4 0v4-7a2 2 0 0 1 4 0v8-5a2 2 0 0 1 4 0v8a6 6 0 0 1-6 6h-2a6 6 0 0 1-4-2l-4-5a2 2 0 0 1 3-2l1 1",
  check: "M4 12l5 5L20 6", x: "M5 5l14 14M19 5 5 19", muscle: "M4 15c0-5 3-9 6-9l2 3-2 2 3 1c3 0 7 2 7 5 0 2-2 4-5 4H8c-2 0-4-2-4-6z",
  moon: "M20 14A8 8 0 1 1 10 4a7 7 0 0 0 10 10z", sun: "M12 7a5 5 0 1 1 0 10 5 5 0 0 1 0-10zM12 1v3M12 20v3M1 12h3M20 12h3M4 4l2 2M18 18l2 2M4 20l2-2M18 6l2-2",
  person: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zm-8 9c0-4 4-7 8-7s8 3 8 7z", clock: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2",
};
/** a simple icon (fire bolt wing map home heart star eye cloud hand check x muscle moon sun person clock), pops in at `at` */
export const Icon: React.FC<{ name: string; x: number; y: number; size?: number; color?: string; bg?: string; at?: number }> =
  ({ name, x, y, size = 160, color = "#fff", bg, at = 0 }) => {
    const f = useCurrentFrame();
    const { fps } = useVideoConfig();
    const p = spring({ frame: f - at * fps, fps, config: { damping: 11, mass: 0.6 } });
    const filled = !["map", "check", "x", "sun", "clock", "hand"].includes(name);
    return <div style={{ position: "absolute", left: x - size / 2, top: y - size / 2, width: size, height: size, transform: `scale(${p})`, borderRadius: "28%",
      background: bg, display: "grid", placeItems: "center" }}>
      <svg viewBox="0 0 24 24" width={size * (bg ? 0.6 : 1)} height={size * (bg ? 0.6 : 1)} fill={filled ? color : "none"} stroke={color} strokeWidth={filled ? 0 : 2.2} strokeLinecap="round" strokeLinejoin="round">
        <path d={ICONS[name] ?? ICONS.star} /></svg>
    </div>;
  };

/** a phone frame (product / app shots); children render inside the screen */
export const Phone: React.FC<{ x: number; y: number; h?: number; tilt?: number; children?: React.ReactNode; screen?: string }> =
  ({ x, y, h = 900, tilt = 0, children, screen = "#0f172a" }) => {
    const w = h * 0.49;
    return <div style={{ position: "absolute", left: x - w / 2, top: y - h / 2, width: w, height: h, borderRadius: w * 0.14, background: "#111", padding: w * 0.04,
      boxShadow: "0 40px 80px rgba(0,0,0,.5), inset 0 0 0 3px #333", transform: `perspective(1600px) rotateY(${tilt}deg)` }}>
      <div style={{ position: "relative", width: "100%", height: "100%", borderRadius: w * 0.1, overflow: "hidden", background: screen }}>{children}
        <div style={{ position: "absolute", top: w * 0.03, left: "50%", width: w * 0.3, height: w * 0.07, marginLeft: -w * 0.15, borderRadius: 99, background: "#000" }} /></div>
    </div>;
  };

/** a donut chart with a % that fills between at..at+dur */
export const Donut: React.FC<{ pct: number; x: number; y: number; size?: number; color?: string; track?: string; at?: number; dur?: number; label?: string }> =
  ({ pct, x, y, size = 360, color = "#38bdf8", track = "rgba(255,255,255,.15)", at = 0.2, dur = 1.5, label }) => {
    const t = useT();
    const k = ease(t, at, at + dur) * pct / 100, r = size * 0.4, c = 2 * Math.PI * r;
    return <div style={{ position: "absolute", left: x - size / 2, top: y - size / 2, width: size, height: size, fontFamily: FONT }}>
      <svg width={size} height={size}><circle cx={size / 2} cy={size / 2} r={r} stroke={track} strokeWidth={size * 0.1} fill="none" />
        <circle cx={size / 2} cy={size / 2} r={r} stroke={color} strokeWidth={size * 0.1} fill="none" strokeDasharray={`${c * k} ${c}`} strokeLinecap="round" transform={`rotate(-90 ${size / 2} ${size / 2})`} /></svg>
      <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", textAlign: "center", color: "#fff" }}>
        <div><div style={{ fontWeight: 900, fontSize: size * 0.24 }}>{Math.round(k * 100)}%</div>{label && <div style={{ fontSize: size * 0.07, opacity: 0.8 }}>{label}</div>}</div></div>
    </div>;
  };
