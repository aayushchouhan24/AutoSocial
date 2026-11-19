# Kinetic typography

The words ARE the visuals: big bold type animating to the voice, shapes and colour fields sweeping, strong rhythm.

## Look
- One message per shot, 1-6 words on screen, set huge (`<Title size>` 110-200 on 9:16) in Montserrat 900.
- Colour blocks: full-frame flat backgrounds that change per shot (2-3 brand colours + black/white), hard cuts.
- Motion: words pop/slam in (`<Title>` already springs word by word), scale punches with `usePop`, lines and shapes
  wiping across (divs with `prog`), occasional `<Icon>` for a key idea, `<Shake>`/`<Flash>` on the punchline.
- Emphasis: the key word in the accent colour (Title colours the last word; build custom spans for others).

## Camera
- Flat 2D; energy comes from timing. Change something every 0.5-1 s. Cut on the beat of the narration.

## Text
- The big type is the caption: no separate karaoke line when the words are already on screen.

## Recipe: punch line
```tsx
<AbsoluteFill style={{ background: "#111" }}>
  <Shake a={1.2} b={1.5}><Title text="NOBODY LAUGHED" at={0.2} size={150} accent="#ffd400" /></Shake>
  <Flash at={1.2} color="#ffd400" />
</AbsoluteFill>
```
## Never
- No characters or scenery competing with the type. Never more than ~8 words on screen at once.
