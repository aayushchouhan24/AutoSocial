import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { BOLD, HEAVY, brandFor } from "./brand";

export type EndCardProps = { line: string; channelName: string; channel?: string };

// Last seconds: the outro line, an animated subscribe button that gets "clicked", and a frame on the right
// where YouTube's end-screen video element goes (set it in Studio: the API can't).
export const EndCard: React.FC<EndCardProps> = ({ line, channelName, channel }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const b = brandFor(channel);
  const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
  const ease = Easing.bezier(0.16, 1, 0.3, 1);
  const click = 1.6 * fps;
  const subscribed = frame >= click;

  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 110, top: 300, width: 820 }}>
        <div
          style={{
            fontFamily: HEAVY,
            fontSize: 74,
            lineHeight: 1.05,
            color: "white",
            textShadow: "0 6px 24px rgba(0,0,0,0.6)",
            opacity: interpolate(frame, [0, 0.4 * fps], [0, 1], clamp),
            translate: interpolate(frame, [0, 0.5 * fps], ["0px 40px", "0px 0px"], { ...clamp, easing: ease }),
          }}
        >
          {line}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 24, marginTop: 46 }}>
          <div
            style={{
              fontFamily: HEAVY,
              fontSize: 40,
              letterSpacing: 2,
              padding: "18px 40px",
              borderRadius: 14,
              background: subscribed ? "#2b2b2b" : "#FF0033",
              color: "white",
              scale: interpolate(frame, [0.5 * fps, 0.8 * fps, click - 2, click + 3, click + 8], [0, 1, 1, 0.88, 1], {
                ...clamp,
                easing: Easing.bezier(0.34, 1.56, 0.64, 1),
              }),
            }}
          >
            {subscribed ? "SUBSCRIBED" : "SUBSCRIBE"}
          </div>
          <div
            style={{
              fontFamily: BOLD,
              fontSize: 34,
              color: b.accent,
              opacity: interpolate(frame, [0.9 * fps, 1.2 * fps], [0, 1], clamp),
            }}
          >
            {channelName}
          </div>
        </div>
      </div>
      <div
        style={{
          position: "absolute",
          right: 110,
          top: 300,
          width: 760,
          height: 428,
          border: `8px solid ${b.accent}`,
          borderRadius: 18,
          background: "rgba(0,0,0,0.35)",
          scale: interpolate(frame, [0.3 * fps, 0.8 * fps], [0.85, 1], { ...clamp, easing: ease, output: "perceptual-scale" }),
          opacity: interpolate(frame, [0.3 * fps, 0.7 * fps], [0, 1], clamp),
          display: "flex",
          alignItems: "flex-end",
          justifyContent: "center",
          paddingBottom: 18,
          fontFamily: BOLD,
          fontSize: 30,
          color: "white",
        }}
      >
        WATCH NEXT
      </div>
    </AbsoluteFill>
  );
};
