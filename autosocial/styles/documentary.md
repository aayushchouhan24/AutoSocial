# Documentary

Calm, credible explainer: maps, dates, numbers, quotes and simple illustrations, slow camera, clean typography.

## Look
- Visual vocabulary: `<MapRoute>` for places and journeys, `<Calendar>` for dates/days passing, `<Timeline>` for
  sequences, `<CountUp>` for numbers, `<Icon>`s (fire, muscle, wing, eye, cloud, hand, home, person, moon...) for ideas,
  `<LowerThird>` to name people/places, quote cards (big serif text on a dark background).
- Background: deep navy "#14213d" or paper "#f3e6c4", one accent (amber "#e8b04b"). Simple illustrations with `<Kid>`
  or `<Stickman>` in muted colours when a person must be shown.
- `<Vignette>`, subtle `<Particles kind="dust">`, slow `<Camera>` drift. No gimmicks.

## Camera
- Slow drift/push on every shot (3-6 s). Reveal information step by step (items appear on the narration's words).

## Text
- Captions are added automatically over the finished video, timed to the voice: never draw captions or the
  narration in a scene. Only show words that are part of the picture (a sign, a calendar, a title card, a label).

## Recipe: the journey on a map
```tsx
<AbsoluteFill style={{ background: "#14213d" }}>
  <Camera zoom={[1, 1.06]}><MapRoute x={90} y={300} w={900} h={900} at={0.3} dur={3} labels={[{ x: 0.85, y: 0.15, text: "HOME" }]} /></Camera>
  <LowerThird title="Every street, every tunnel" sub="mapped by one kid" at={1} />
</AbsoluteFill>
```
## Never
- No flashy effects, speed lines, shaking or karaoke captions.
