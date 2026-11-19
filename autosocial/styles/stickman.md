# Stickman story

Classic stick-figure animation: black line characters on a clean light background, funny expressive acting, simple props
drawn in the same line style. Readable at a glance on a phone.

## Look
- Background: one flat light colour per scene (cream "#fdf6e3", white "#ffffff", pale blue "#e8f4ff", pale pink), or a
  very simple `<Sky>` + `<Hills>` in pastel. Ground: `<Ground y>` line.
- Characters: `<Stickman>` black lines; each named character gets ONE accent (a cap, a tie, a cape, glasses, or a head
  colour via `head`) and keeps it in every scene. The narrator/hero is always the same.
- Props and places: draw them as simple SVG line art in the same black stroke (width 8): doors, desks, signs, maps
  (`<MapRoute>` works), a calendar (`<Calendar>`), trees, buildings as rectangles. Fire/magic: `<Flame2D>`, `<Glow>`.
- Humour from acting: big poses, quick pose changes (every 0.5-1.5 s), `mood` faces, `<Bubble>` speech bubbles,
  `<Shake>` on impacts, a `<Flash>` for surprises.

## Camera
- 2D: frame the action big. On 9:16 place characters around y 1500-1700 with scale 1.6-2.2 (scale 1 = 300 px tall).
- `<Camera zoom={[1, 1.1]}>` for a slow push; cut to a close shot by scaling a character up (scale 3-4) for reactions.

## Text
- Captions are added automatically over the finished video, timed to the voice: never draw captions or the
  narration in a scene. Only show words that are part of the picture (a sign, a calendar, a title card, a label).

## Recipe: crowd laughs at the hero
```tsx
<AbsoluteFill style={{ background: "#fdf6e3" }}>
  <Ground y={1650} />
  <Stickman beats={[{ t: 0, x: 540, y: 1650, pose: "stand", mood: "neutral" }, { t: 1.5, x: 540, y: 1650, pose: "shrug", mood: "sad" }]} scale={2} accessory="cap" />
  {[180, 330, 750, 900].map((x, i) => <Stickman key={i} beats={[{ t: 0, x, y: 1650, pose: "stand", face: x < 540 ? 1 : -1 },
    { t: 1, x, y: 1650, pose: "cheer", mood: "happy", face: x < 540 ? 1 : -1 }]} scale={1.3} />)}
  <Bubble text="HAHAHA" x={260} y={1120} at={1} />
</AbsoluteFill>
```
## Never
- No 3D, no realistic shading, no gradients on characters. Don't leave a character in one pose for the whole scene.
