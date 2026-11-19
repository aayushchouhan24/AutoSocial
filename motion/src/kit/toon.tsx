// Flat-cartoon kid (full body, acts out beats like Stickman) and an anime close-up face. SVG, thick outlines.
import React from "react";
import { random, useCurrentFrame, useVideoConfig } from "remotion";
import { Beat, useBeats } from "./index";

const useT = () => { const f = useCurrentFrame(); const { fps } = useVideoConfig(); return f / fps; };
const OUT = "#2b2b2b";

/** a flat-cartoon kid that acts out `beats` (same Beat format as Stickman: x,y = feet in px; pose; mood; face).
 *  scale 1.6 (default) = about 600 px tall (a hero on a 1080x1920 frame); 1 = a background kid. hair: messy | spiky | ponytail | bob | cap | curly | bald. eyesClosed: [from, to] seconds.
 *  talkFrom/talkTo: mouth moves. blush on happy. Looks toward its facing direction. */
export const Kid: React.FC<{ beats: Beat[]; scale?: number; skin?: string; hair?: string; hairColor?: string; shirt?: string; pants?: string;
  shoes?: string; eyesClosed?: [number, number]; talkFrom?: number; talkTo?: number; prop?: "none" | "map" | "phone" | "torch" }> =
  ({ beats, scale = 1.6, skin = "#ffd9b8", hair = "messy", hairColor = "#3b2a1a", shirt = "#3a7bd5", pants = "#2c3e50", shoes = "#222",
     eyesClosed, talkFrom = -1, talkTo = -1, prop = "none" }) => {
    const t = useT();
    const { x, y, ang, face, mood } = useBeats(beats);
    const r = (d: number) => (d * Math.PI) / 180;
    const limb = (x0: number, y0: number, a1: number, a2: number, L: number) => {
      const x1 = x0 + Math.sin(r(a1)) * L, y1 = y0 + Math.cos(r(a1)) * L;
      const x2 = x1 + Math.sin(r(a1 + a2)) * L, y2 = y1 + Math.cos(r(a1 + a2)) * L;
      return { d: `M${x0},${y0} L${x1},${y1} L${x2},${y2}`, end: [x2, y2] as [number, number] };
    };
    const hipY = -120 - ang.lift * 1.1, neckY = hipY - 92, headR = 62, headY = neckY - headR + 8;
    const legL = limb(-14, hipY, ang.ll1, ang.ll2, 58), legR = limb(14, hipY, ang.rl1, ang.rl2, 58);
    const armL = limb(-30, neckY + 18, ang.la1, ang.la2, 50), armR = limb(30, neckY + 18, ang.ra1, ang.ra2, 50);
    const closed = (eyesClosed && t >= eyesClosed[0] && t <= eyesClosed[1]) || (t % 3.7) < 0.12;     // blink
    const talking = t >= talkFrom && t <= talkTo;
    const mo = talking ? (Math.sin(t * 22) + 1) * 0.5 : 0;
    const eyeY = headY + 4, ex = 22;
    const mouth = mood === "happy" ? `M-20,${headY + 26} Q0,${headY + 46} 20,${headY + 26}` : mood === "sad" ? `M-16,${headY + 38} Q0,${headY + 24} 16,${headY + 38}`
      : mood === "angry" ? `M-16,${headY + 32} L16,${headY + 32}` : `M-12,${headY + 30} Q0,${headY + 36} 12,${headY + 30}`;
    const hairPath = (() => {
      const top = headY - headR;
      if (hair === "spiky") return `M${-headR},${headY - 8} L${-headR + 6},${top - 10} L-30,${top + 14} L-18,${top - 22} L0,${top + 10} L14,${top - 26} L28,${top + 12} L46,${top - 16} L${headR - 4},${top + 20} L${headR},${headY - 8} Q0,${top - 4} ${-headR},${headY - 8} Z`;
      if (hair === "bob" || hair === "ponytail") return `M${-headR - 6},${headY + 26} Q${-headR - 14},${top - 6} 0,${top - 8} Q${headR + 14},${top - 6} ${headR + 6},${headY + 26} L${headR - 8},${headY - 10} Q0,${top + 26} ${-headR + 8},${headY - 10} Z`;
      if (hair === "curly") return Array.from({ length: 9 }, (_, i) => { const a = Math.PI + (i / 8) * Math.PI; return `M${Math.cos(a) * headR * 0.95},${headY + Math.sin(a) * headR * 0.95} m-18,0 a18,18 0 1,0 36,0 a18,18 0 1,0 -36,0`; }).join(" ");
      if (hair === "cap") return `M${-headR},${headY - 6} Q0,${top - 18} ${headR},${headY - 6} Z M${headR - 10},${headY - 10} L${headR + 40},${headY - 4} L${headR - 6},${headY + 2} Z`;
      if (hair === "bald") return "";
      return `M${-headR - 2},${headY + 4} Q${-headR - 8},${top - 8} -10,${top - 10} Q20,${top - 18} 40,${top - 4} Q${headR + 10},${top + 6} ${headR + 2},${headY + 4} Q${headR - 14},${top + 22} 18,${top + 18} Q0,${top + 30} -20,${top + 18} Q${-headR + 10},${top + 26} ${-headR - 2},${headY + 4} Z`;
    })();
    return (
      <svg style={{ position: "absolute", left: x - 220 * scale, top: y - 470 * scale, overflow: "visible" }} width={440 * scale} height={470 * scale} viewBox="-220 -470 440 470">
        <g transform={`scale(${face},1) rotate(${ang.lean * 0.6}, 0, ${hipY})`} strokeLinecap="round" strokeLinejoin="round">
          {/* back arm, legs */}
          <path d={armL.d} stroke={OUT} strokeWidth={28} fill="none" /><path d={armL.d} stroke={skin} strokeWidth={20} fill="none" />
          {[legL, legR].map((l, i) => <g key={i}><path d={l.d} stroke={OUT} strokeWidth={34} fill="none" /><path d={l.d} stroke={pants} strokeWidth={26} fill="none" />
            <ellipse cx={l.end[0] + 8} cy={l.end[1] + 4} rx={22} ry={12} fill={shoes} stroke={OUT} strokeWidth={4} /></g>)}
          {/* torso */}
          <rect x={-42} y={neckY + 6} width={84} height={hipY - neckY + 14} rx={26} fill={shirt} stroke={OUT} strokeWidth={6} />
          {/* front arm */}
          <path d={armR.d} stroke={OUT} strokeWidth={28} fill="none" /><path d={armR.d} stroke={skin} strokeWidth={20} fill="none" />
          <path d={`M30,${neckY + 18} l${Math.sin(r(ang.ra1)) * 26},${Math.cos(r(ang.ra1)) * 26}`} stroke={shirt} strokeWidth={24} />
          {prop === "map" && <g transform={`translate(${armR.end[0]},${armR.end[1]}) rotate(-8)`}><rect x={-10} y={-50} width={90} height={70} fill="#f3e3b5" stroke={OUT} strokeWidth={4} />
            <path d="M0,-30 Q25,-45 40,-20 T75,-25" stroke="#d24b3b" strokeWidth={4} fill="none" strokeDasharray="6 6" /></g>}
          {prop === "torch" && <g transform={`translate(${armR.end[0]},${armR.end[1]})`}><rect x={-6} y={-46} width={12} height={46} fill="#7a5432" stroke={OUT} strokeWidth={3} />
            <circle cx={0} cy={-56} r={18 + Math.sin(t * 20) * 3} fill="#ffb347" /><circle cx={0} cy={-60} r={9} fill="#fff1a8" /></g>}
          {prop === "phone" && <rect x={armR.end[0] - 12} y={armR.end[1] - 40} width={26} height={44} rx={5} fill="#222" stroke={OUT} strokeWidth={3} />}
          {/* head */}
          <circle cx={0} cy={headY} r={headR} fill={skin} stroke={OUT} strokeWidth={6} />
          {hair === "ponytail" && <path d={`M${-headR + 6},${headY - 10} q-60,20 -40,90 q20,-40 50,-60 Z`} fill={hairColor} stroke={OUT} strokeWidth={5} />}
          {hairPath && <path d={hairPath} fill={hairColor} stroke={OUT} strokeWidth={5} />}
          {closed ? <><path d={`M${-ex - 12},${eyeY} q12,8 24,0`} stroke={OUT} strokeWidth={5} fill="none" /><path d={`M${ex - 12},${eyeY} q12,8 24,0`} stroke={OUT} strokeWidth={5} fill="none" /></>
            : [-ex, ex].map((cx, i) => <g key={i}><ellipse cx={cx + 4} cy={eyeY} rx={12} ry={mood === "shock" ? 17 : 15} fill="#fff" stroke={OUT} strokeWidth={4} />
              <circle cx={cx + 8} cy={eyeY + 2} r={7} fill={OUT} /><circle cx={cx + 10} cy={eyeY - 1} r={2.5} fill="#fff" /></g>)}
          {mood === "angry" && <path d={`M${-ex - 14},${eyeY - 24} L${-ex + 12},${eyeY - 16} M${ex - 8},${eyeY - 16} L${ex + 18},${eyeY - 24}`} stroke={OUT} strokeWidth={6} />}
          {mood === "sad" && <path d={`M${-ex - 12},${eyeY - 18} L${-ex + 12},${eyeY - 24} M${ex - 8},${eyeY - 24} L${ex + 16},${eyeY - 18}`} stroke={OUT} strokeWidth={5} />}
          {mood === "happy" && <><ellipse cx={-ex - 12} cy={headY + 22} rx={12} ry={7} fill="#ff8f8f" opacity={0.55} /><ellipse cx={ex + 18} cy={headY + 22} rx={12} ry={7} fill="#ff8f8f" opacity={0.55} /></>}
          {talking || mood === "shock" ? <ellipse cx={4} cy={headY + 32} rx={10} ry={6 + mo * 10 + (mood === "shock" ? 8 : 0)} fill="#7a2b2b" stroke={OUT} strokeWidth={4} />
            : <path d={mouth} stroke={OUT} strokeWidth={5} fill="none" transform="translate(4,0)" />}
        </g>
      </svg>
    );
  };

/** anime close-up face (bust) centred at x,y px, size = face height px. expression: calm | determined | smile | shock |
 *  sad | tears | angry | closed. hair spikes sway (wind). Use for dramatic reaction shots. */
export const AnimeFace: React.FC<{ x: number; y: number; size?: number; hair?: string; eyes?: string; skin?: string; expression?: string;
  wind?: number; shirt?: string }> =
  ({ x, y, size = 700, hair = "#2a2238", eyes = "#4aa3ff", skin = "#ffe0c8", expression = "calm", wind = 1, shirt = "#1f2a44" }) => {
    const t = useT();
    const s = size / 700, sway = (k: number) => Math.sin(t * 2.2 + k) * 8 * wind;
    const closed = expression === "closed" || (t % 4.1) < 0.1;
    const eyeH = expression === "shock" ? 95 : expression === "determined" || expression === "angry" ? 62 : 82;
    const brow = expression === "angry" || expression === "determined" ? 18 : expression === "sad" || expression === "tears" ? -14 : 0;
    return (
      <svg style={{ position: "absolute", left: x - 400 * s, top: y - 420 * s, overflow: "visible" }} width={800 * s} height={900 * s} viewBox="-400 -420 800 900">
        <path d="M-300,480 Q-280,300 -120,260 L120,260 Q280,300 300,480 Z" fill={shirt} />
        <path d="M-70,180 L-70,280 Q0,320 70,280 L70,180 Z" fill={skin} stroke={OUT} strokeWidth={5} />
        <path d={`M${-210 + sway(1)},-120 Q-240,-330 0,-350 Q240,-330 ${210 + sway(2)},-120 L${230 + sway(3)},40 L150,-60 L80,-150 L0,-90 L-80,-150 L-150,-60 L${-230 + sway(4)},40 Z`} fill={hair} />
        <path d="M-180,-130 Q-190,130 0,220 Q190,130 180,-130 Q0,-200 -180,-130 Z" fill={skin} stroke={OUT} strokeWidth={6} />
        {[-1, 1].map(sd => <g key={sd} transform={`translate(${sd * 82},10)`}>
          <path d={`M${-55},${-62 - brow * sd * 0} L55,${-62 + brow}`} transform={sd < 0 ? "scale(-1,1)" : ""} stroke={OUT} strokeWidth={9} strokeLinecap="round" />
          {closed ? <path d="M-48,0 Q0,24 48,0" stroke={OUT} strokeWidth={9} fill="none" /> : <>
            <ellipse cx={0} cy={0} rx={46} ry={eyeH / 2 + 6} fill="#fff" stroke={OUT} strokeWidth={6} />
            <ellipse cx={0} cy={6} rx={30} ry={eyeH / 2 - 4} fill={eyes} />
            <ellipse cx={0} cy={12} rx={15} ry={eyeH / 4} fill="#0b1020" />
            <circle cx={-12} cy={-12} r={11} fill="#fff" /><circle cx={12} cy={20} r={5} fill="#fff" opacity={0.8} />
            <path d="M-50,-34 Q0,-62 50,-34" stroke={OUT} strokeWidth={10} fill="none" strokeLinecap="round" /></>}
        </g>)}
        {expression === "tears" && [-1, 1].map(sd => <path key={sd} d={`M${sd * 90},60 q${sd * 6},${40 + (t * 80) % 60} 0,${60 + (t * 80) % 60}`} stroke="#8fd3ff" strokeWidth={10} fill="none" strokeLinecap="round" />)}
        <path d="M-6,70 L4,100 L-8,104" stroke={OUT} strokeWidth={4} fill="none" />
        {expression === "shock" ? <ellipse cx={0} cy={150} rx={22} ry={30} fill="#5a1f2a" stroke={OUT} strokeWidth={5} />
          : expression === "smile" ? <path d="M-40,140 Q0,175 40,140" stroke={OUT} strokeWidth={7} fill="none" strokeLinecap="round" />
          : expression === "sad" || expression === "tears" ? <path d="M-30,160 Q0,140 30,160" stroke={OUT} strokeWidth={7} fill="none" strokeLinecap="round" />
          : <path d="M-26,150 L26,150" stroke={OUT} strokeWidth={7} strokeLinecap="round" />}
        {(expression === "smile" || expression === "shock") && <><ellipse cx={-120} cy={95} rx={30} ry={14} fill="#ff8fa3" opacity={0.45} /><ellipse cx={120} cy={95} rx={30} ry={14} fill="#ff8fa3" opacity={0.45} /></>}
        <path d={`M-200,-140 Q-120,-260 -40,-200 L-60,-110 Q-20,-190 40,-210 L20,-100 Q80,-200 150,-190 L120,-100 Q170,-160 ${210 + sway(5)},-120 Q160,-320 0,-320 Q-170,-320 -200,-140 Z`} fill={hair} />
        {Array.from({ length: 3 }, (_, i) => <path key={i} d={`M${-90 + i * 70},-300 q20,-${40 + random("h" + i) * 30} ${50 + sway(i)},-${60 + random("h" + i) * 40}`} stroke={hair} strokeWidth={30} strokeLinecap="round" fill="none" />)}
      </svg>
    );
  };
