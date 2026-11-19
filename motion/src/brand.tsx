import { loadFont } from "@remotion/fonts";
import { staticFile } from "remotion";

// Fonts ship in public/ (copied from assets/fonts). loadFont blocks rendering until they're ready.
loadFont({ family: "Montserrat Black", url: staticFile("Montserrat-Black.ttf"), weight: "900" });
loadFont({ family: "Montserrat ExtraBold", url: staticFile("Montserrat-ExtraBold.ttf"), weight: "800" });

export type Brand = { accent: string; ink: string; panel: string };

// One look per channel: same motion, different colour, so each channel feels like its own show.
export const BRANDS: Record<string, Brand> = {
  default: { accent: "#FFE600", ink: "#0B0B0B", panel: "rgba(10,10,12,0.82)" },
  "Virtual Replay": { accent: "#00E5FF", ink: "#06141A", panel: "rgba(6,16,22,0.84)" },
  "GTA6 Moments": { accent: "#FF3B6B", ink: "#1A0610", panel: "rgba(20,6,12,0.84)" },
  "Call Of Gamerz": { accent: "#FFE600", ink: "#0B0B0B", panel: "rgba(10,10,12,0.84)" },
};

export const brandFor = (channel?: string): Brand => BRANDS[channel ?? ""] ?? BRANDS.default;

export const HEAVY = "Montserrat Black";
export const BOLD = "Montserrat ExtraBold";
