import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { BOLD, HEAVY, brandFor } from "./brand";

export type LowerThirdProps = { who: string; text: string; channel?: string };

// Top-left: accent bar wipes in, the streamer tag pops, the moment's line slides out after it, all leave together.
export const LowerThird: React.FC<LowerThirdProps> = ({ who, text, channel }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const b = brandFor(channel);
  const out = durationInFrames - 0.45 * fps;
  const ease = Easing.bezier(0.16, 1, 0.3, 1);
  const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

  return (
    <AbsoluteFill>
      <div
        style={{
          position: "absolute",
          left: 56,
          top: 52,
          display: "flex",
          flexDirection: "column",
          alignItems: "flex-start",
          gap: 10,
          opacity: interpolate(frame, [out, durationInFrames], [1, 0], clamp),
          translate: interpolate(frame, [out, durationInFrames], ["0px 0px", "-60px 0px"], { ...clamp, easing: Easing.in(Easing.cubic) }),
        }}
      >
        {who ? <div style={{ display: "flex", alignItems: "stretch" }}>
          <div
            style={{
              width: 10,
              background: b.accent,
              scale: interpolate(frame, [0, 0.25 * fps], ["1 0", "1 1"], { ...clamp, easing: ease }),
            }}
          />
          <div
            style={{
              background: b.accent,
              color: b.ink,
              fontFamily: HEAVY,
              fontSize: 30,
              letterSpacing: 2,
              padding: "6px 16px",
              clipPath: `inset(0 ${interpolate(frame, [0.12 * fps, 0.42 * fps], [100, 0], { ...clamp, easing: ease })}% 0 0)`,
            }}
          >
            {who.toUpperCase()}
          </div>
        </div> : null}
        <div
          style={{
            background: b.panel,
            color: "white",
            fontFamily: BOLD,
            fontSize: 46,
            lineHeight: 1.15,
            padding: "12px 22px",
            maxWidth: 1100,
            borderLeft: `10px solid ${b.accent}`,
            opacity: interpolate(frame, [0.3 * fps, 0.55 * fps], [0, 1], clamp),
            translate: interpolate(frame, [0.3 * fps, 0.7 * fps], ["-40px 0px", "0px 0px"], { ...clamp, easing: ease }),
          }}
        >
          {text}
        </div>
      </div>
    </AbsoluteFill>
  );
};
