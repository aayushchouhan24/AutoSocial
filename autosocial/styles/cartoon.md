# Flat cartoon

A colourful 2D kids'-show look: rounded characters with big eyes and thick dark outlines, bright flat backgrounds,
squash-and-stretch energy.

## Look
- Characters: `<Kid>` (full-body cartoon kid that acts out beats like Stickman: walk, run, wave, cheer, think, fall...;
  `mood` happy/sad/angry/shock; `hair` messy/spiky/ponytail/bob/cap/curly; `prop` map/torch/phone; `eyesClosed`).
  Give each character a fixed hair + colours and keep them in every scene. Default scale 1.6 = 600 px tall on 9:16.
- Sets: `<Sky>` (sun, clouds, stars, moon) + `<Hills>` + `<House2D>` rows + `<Shop2D>` facade + `<Skyline>` for towns.
  Night: dark blue Sky with stars and moon, lit windows (`lit`). Fog: `<Fog2D keys={[[0, 0], [2, 0.9]]}/>`.
- Effects: `<Flame2D>` fire, `<Glow>` magic, `<Particles>` (confetti for celebrations), `<Flash>`, `<Shake>`.
- Palette: saturated but harmonious (sky blue, grass green, warm skin, one accent per character).

## Camera
- Close-ups: put one Kid big (scale 2.5-3.5, feet below the frame so the face is in the upper half) for reactions.
- Wide: kids at scale 1-1.4 in the town. `<Push>` or `<Camera>` for gentle moves. Cut often (2-4 s per shot).

## Text
- Captions are added automatically over the finished video, timed to the voice: never draw captions or the
  narration in a scene. Only show words that are part of the picture (a sign, a calendar, a title card, a label).

## Recipe: close-up of the hero deciding
```tsx
<Sky top="#7cc2ff" bottom="#e2f3ff" clouds={2}>
  <Kid beats={[{ t: 0, x: 540, y: 2350, pose: "think", mood: "neutral" }, { t: 1.8, x: 540, y: 2350, pose: "point", mood: "happy" }]} scale={3} hair="messy" shirt="#2f2f2f" talkFrom={1.8} talkTo={3} />
</Sky>
```
## Never
- No stick figures, no 3D, no photographic textures. Never place a kid so the head is cut off by the top edge.
