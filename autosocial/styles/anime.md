# Anime trailer

Drawn anime look: dramatic close-ups of faces with big expressive eyes, speed lines, impact frames, glowing powers,
sunset or night skies, emotional beats that hit hard.

## Look
- Faces: `<AnimeFace>` close-ups (size 800-1100 on 9:16) with `expression` calm / determined / smile / shock / sad /
  tears / angry / closed. Give each character fixed `hair` and `eyes` colours and keep them. Use 2-3 different people
  for a story by changing hair/eyes/shirt colours.
- Backgrounds: rich gradients (sunset orange-magenta-violet, night indigo with stars via `<Sky>`), `<Skyline>`
  silhouettes, `<LightRays>`. Wide shots: silhouetted figures (`<Kid>` with dark colours or `<Stickman color>`) against
  a big sky, `<Fog2D>` for mist.
- Impact: `<SpeedLines>` behind faces on intense beats, `<ImpactFrame at>` on the hit, `<Flash>`, `<Shake>`,
  `<Flame2D>`/`<Glow>` for powers, sakura or sparkle `<Particles kind="dust">`.

## Camera
- Mostly extreme close-ups and slow pushes (`<Push from={1} to={1.12}>`). Quick cuts with `<Sequence>` between two
  faces for confrontations. Hold the emotional beat (tears, smile) 2-3 s.

## Text
- Captions are added automatically over the finished video, timed to the voice: never draw captions or the
  narration in a scene. Only show words that are part of the picture (a sign, a calendar, a title card, a label).

## Recipe: determined close-up with a power
```tsx
<AbsoluteFill style={{ background: "linear-gradient(160deg,#ff9a3c,#c2185b 60%,#311b92)" }}>
  <SpeedLines count={60} />
  <Push from={1} to={1.1}><AnimeFace x={540} y={960} size={1000} hair="#2b1d3a" eyes="#ff7a2a" expression="determined" /></Push>
  <Flame2D x={850} y={1550} size={420} from={1} /><ImpactFrame at={1} />
</AbsoluteFill>
```
## Never
- No 3D voxel worlds, no stick figures as main characters, no flat pastel kids'-show look.
