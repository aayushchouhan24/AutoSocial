import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { HEAVY, brandFor } from "./brand";

export type TitleRevealProps = { title: string; channel?: string };

// End of the cold open: the video's title rises in word by word over a soft dark band, then clears.
export const TitleReveal: React.FC<TitleRevealProps> = ({ title, channel }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const b = brandFor(channel);
  const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
  const words = title.toUpperCase().split(/\s+/);
  const out = durationInFrames - 0.4 * fps;

  return (
    <AbsoluteFill style={{ opacity: interpolate(frame, [out, durationInFrames], [1, 0], clamp) }}>
      <AbsoluteFill
        style={{
          background: "linear-gradient(0deg, rgba(0,0,0,0.75) 0%, rgba(0,0,0,0) 55%)",
          opacity: interpolate(frame, [0, 0.3 * fps], [0, 1], clamp),
        }}
      />
      <div style={{ position: "absolute", left: 90, right: 90, bottom: 110 }}>
        <div
          style={{
            width: interpolate(frame, [0, 0.4 * fps], [0, 180], { ...clamp, easing: Easing.bezier(0.16, 1, 0.3, 1) }),
            height: 10,
            background: b.accent,
            marginBottom: 22,
          }}
        />
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0 22px" }}>
          {words.map((w, i) => {
            const s = 0.15 * fps + i * 0.07 * fps;
            return (
              <span
                key={i}
                style={{
                  fontFamily: HEAVY,
                  fontSize: 92,
                  lineHeight: 1.05,
                  color: i % 3 === 2 ? b.accent : "white",
                  textShadow: "0 6px 24px rgba(0,0,0,0.6)",
                  opacity: interpolate(frame, [s, s + 0.2 * fps], [0, 1], clamp),
                  translate: interpolate(frame, [s, s + 0.35 * fps], ["0px 60px", "0px 0px"], {
                    ...clamp,
                    easing: Easing.bezier(0.16, 1, 0.3, 1),
                  }),
                }}
              >
                {w}
              </span>
            );
          })}
        </div>
      </div>
    </AbsoluteFill>
  );
};
