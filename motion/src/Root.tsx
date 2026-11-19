import { CalculateMetadataFunction, Composition } from "remotion";
import { EndCard } from "./EndCard";
import { LowerThird } from "./LowerThird";
import { NumberReveal } from "./NumberReveal";
import { TitleReveal } from "./TitleReveal";

// Everything renders as a transparent overlay (ProRes 4444 with alpha) that ffmpeg puts on top of the footage.
const alpha: CalculateMetadataFunction<Record<string, unknown>> = async ({ props }) => ({
  defaultCodec: "prores",
  defaultVideoImageFormat: "png",
  defaultPixelFormat: "yuva444p10le",
  defaultProResProfile: "4444",
  durationInFrames: Math.round(((props.seconds as number) ?? 4) * 30),
});

export const RemotionRoot: React.FC = () => (
  <>
    <Composition id="LowerThird" component={LowerThird as React.FC<Record<string, unknown>>} durationInFrames={120} fps={30}
      width={1920} height={1080} calculateMetadata={alpha}
      defaultProps={{ who: "xQc", text: "He tried to outrun the one cop who never quits", channel: "Virtual Replay", seconds: 4 }} />
    <Composition id="NumberReveal" component={NumberReveal as React.FC<Record<string, unknown>>} durationInFrames={90} fps={30}
      width={1920} height={1080} calculateMetadata={alpha}
      defaultProps={{ number: "7", title: "The NPC who fights back", channel: "Virtual Replay", seconds: 3 }} />
    <Composition id="TitleReveal" component={TitleReveal as React.FC<Record<string, unknown>>} durationInFrames={105} fps={30}
      width={1920} height={1080} calculateMetadata={alpha}
      defaultProps={{ title: "GTA 6 NPCs Remember Everything You Do", channel: "GTA6 Moments", seconds: 3.5 }} />
    <Composition id="EndCard" component={EndCard as React.FC<Record<string, unknown>>} durationInFrames={180} fps={30}
      width={1920} height={1080} calculateMetadata={alpha}
      defaultProps={{ line: "New GTA 6 videos every day", channelName: "Call Of Gamerz", channel: "Call Of Gamerz", seconds: 6 }} />
  </>
);
