# Product launch

A premium launch film: dark backgrounds, glowing gradients, confident type, a product (or idea) revealed in steps.

## Look
- Background: near-black "#07070c" with soft coloured `<Glow>`s (one or two brand colours) and slow `<Particles>`.
- Hero object: a `<Phone>` with UI drawn inside, an `<Icon>` blown up huge with a glow, or the product name as giant type.
- Features: cards sliding in one by one (rounded, glassy: rgba white 0.06 with a 1px border), each with an icon + 3 words.
- Motion: slow push-ins, smooth springs, light sweeps across type (a moving gradient mask), a final logo/line hold.

## Camera
- Slow and smooth, 3-5 s per shot; one confident move per shot. End on the name + one line, held 2 s.

## Text
- Captions are added automatically over the finished video, timed to the voice: never draw captions or the
  narration in a scene. Only show words that are part of the picture (a sign, a calendar, a title card, a label).

## Recipe: the reveal
```tsx
<AbsoluteFill style={{ background: "#07070c" }}>
  <Glow x={540} y={900} r={520} color="#6d5dfc" /><Particles kind="dust" count={60} />
  <Push from={1} to={1.08}><Phone x={540} y={900} h={1000} tilt={-8}><Title text="Never lost" size={90} /></Phone></Push>
</AbsoluteFill>
```
## Never
- No cartoon characters, no busy backgrounds, no karaoke captions.
