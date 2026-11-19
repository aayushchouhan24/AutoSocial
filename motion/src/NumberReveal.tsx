import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { BOLD, HEAVY, brandFor } from "./brand";

export type NumberRevealProps = { number: string; title: string; channel?: string };

// Countdown entry: a giant number punches in on the left with a stroke ring, the entry title slides beside it.
export const NumberReveal: React.FC<NumberRevealProps> = ({ number, title, channel }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const b = brandFor(channel);
  const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
  const out = durationInFrames - 0.4 * fps;

  return (
    <AbsoluteFill style={{ opacity: interpolate(frame, [out, durationInFrames], [1, 0], clamp) }}>
      <div style={{ position: "absolute", left: 70, bottom: 120, display: "flex", alignItems: "center", gap: 34 }}>
        <div
          style={{
            width: 210,
            height: 210,
            borderRadius: "50%",
            border: `10px solid ${b.accent}`,
            background: b.panel,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            scale: interpolate(frame, [0, 0.35 * fps], [0.2, 1], {
              ...clamp,
              easing: Easing.spring({ damping: 12 }),
              output: "perceptual-scale",
            }),
            rotate: interpolate(frame, [0, 0.35 * fps], ["-25deg", "0deg"], { ...clamp, easing: Easing.bezier(0.16, 1, 0.3, 1) }),
          }}
        >
          <div style={{ fontFamily: HEAVY, fontSize: 120, color: "white", lineHeight: 1 }}>{number}</div>
        </div>
        <div
          style={{
            fontFamily: BOLD,
            fontSize: 56,
            color: "white",
            maxWidth: 1200,
            lineHeight: 1.1,
            textShadow: "0 4px 18px rgba(0,0,0,0.7)",
            clipPath: `inset(0 ${interpolate(frame, [0.25 * fps, 0.7 * fps], [100, 0], { ...clamp, easing: Easing.bezier(0.16, 1, 0.3, 1) })}% 0 0)`,
          }}
        >
          {title}
        </div>
      </div>
    </AbsoluteFill>
  );
};
