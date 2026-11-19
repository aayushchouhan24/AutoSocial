# Infographic explainer

Clean data storytelling: icons, numbers, charts and simple diagrams that build up on the narration.

## Look
- Background: one calm colour per video (navy "#0f172a", or light "#f5f7fb"), white cards with rounded corners.
- Building blocks: `<Icon>` (in rounded tiles with `bg`), `<CountUp>`, `<Bars>`, `<Donut>`, `<Timeline>`, `<MapRoute>`,
  `<Calendar>`; small `<Kid>`/`<Stickman>` figures to stand for people (crowds = rows of small figures).
- Layout: a clear grid; on 9:16 stack 2-3 elements vertically with generous spacing; never crowd the frame.
- Motion: items appear in order on the narration's words (spring pops, bars growing, numbers counting).

## Text
- Captions are added automatically over the finished video, timed to the voice: never draw captions or the
  narration in a scene. Only show words that are part of the picture (a sign, a calendar, a title card, a label).

## Recipe: three powers vs one
```tsx
<AbsoluteFill style={{ background: "#0f172a" }}>
  {[["fire", "#ff7a2a"], ["muscle", "#f4d423"], ["wing", "#7fd4ff"]].map(([n, c], i) => <Icon key={n} name={n} x={220 + i * 320} y={700} size={220} color={c} bg="#1e293b" at={0.3 + i * 0.4} />)}
  <Icon name="map" x={540} y={1250} size={300} color="#34d399" bg="#1e293b" at={1.8} />
</AbsoluteFill>
```
## Never
- No dark moody grading, no fast shaking; keep it clear.
