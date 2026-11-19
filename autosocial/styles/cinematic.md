# Cinematic (drawn)

A movie-trailer feel without footage: silhouettes against dramatic skies, light rays, fog, slow camera, film grain and
letterbox. Every frame composed like a still from a film.

## Look
- Layers, back to front: `<Sky>` (dramatic gradient: golden hour, blue hour, storm grey, night with moon), distant
  `<Skyline>`/`<Hills>` in muted colours, mid-ground silhouettes, foreground dark shapes; `<LightRays>`, `<Fog2D>`,
  `<Particles kind="dust">`.
- People are silhouettes (`<Kid>` or `<Stickman>` coloured near-black, or `<Avatar>`/`<Blocky>` in a dark 3D World at
  night) with rim light from the sky behind them. Faces are not the point; shapes and light are.
- Finish every scene with `<Film/>` (letterbox + grain), `<Vignette/>` and a `<Grade>` (warm for hope, cold for dread).

## Camera
- Slow, deliberate: `<Push>` 1.0 -> 1.08 over the whole shot, or a slow lateral drift (`<Camera x={[0, -60]}>`).
- Wide establishing shots, then medium silhouettes. Hold shots 3-6 s. Hard cut to black (`<Fade>`) on endings.

## Text
- Captions are added automatically over the finished video, timed to the voice: never draw captions or the
  narration in a scene. Only show words that are part of the picture (a sign, a calendar, a title card, a label).

## Recipe: hero silhouette at dusk
```tsx
<><Sky top="#1d2b53" bottom="#ff8e5c" sun={{ x: 0.5, y: 0.62, r: 0.12, color: "#ffb07a" }}>
  <LightRays x={0.5} y={0.62} /><Skyline top={0.55} color="#151b2e" seed="a" />
  <Kid beats={[{ t: 0, x: 540, y: 1780, pose: "stand" }]} scale={2} skin="#0d0d14" hairColor="#0d0d14" shirt="#0d0d14" pants="#0d0d14" shoes="#0d0d14" />
  <Fog2D density={0.25} />
</Sky><Film /><Vignette /><Grade from="warm" /></>
```
## Never
- No bright flat cartoon colours, no karaoke captions, no fast jittery motion.
