# Roblox-style 3D story

The look of popular Roblox story shorts ("In this town, every kid..."): smooth plastic R6 avatars with drawn faces in a
toy city, a narrator telling a story, the camera cutting between faces and places like a TV show.

## Look
- Characters: `<Avatar>` only (not Blocky). Give every recurring character a fixed identity and keep it in every scene:
  skin (yellow "#f5cd30" classic, or a skin tone), hair + hairColor, shirt/pants colours, accessory. The narrator/hero
  must look the same in every scene (decide it from the story and repeat it exactly).
- Faces carry the emotion: change `face` (or `faceAt`) on every beat: shock when surprised, laugh when mocking, worried in
  danger, grin when proud. Reactions are the point of these videos.
- Sets: `<City>` toy town (roads, sidewalks, coloured buildings, a yellow shop near (7, -7)), `<Flat>` grass fields,
  `<Room>` interiors, `<Moon>` at night. Bright saturated daylight by default; `fogDensity`/`fogKeys` for fog/mystery.
- Powers and effects: `<Fire p size from>` for fire hands, `action="fly"` to fly, `action="lift"` for strength (put a big
  `<mesh>` box over the head), `action="crash"` for falls, `<Glow>`/`<Flash>` overlays for magic.

## Camera (this is what makes it look made, not generated)
- ALWAYS frame with the shot templates: `<World {...shot("close", {at: [x, z], face: 0}, seconds)} ...>`. Stand the
  subject at `at` facing the camera (Avatar `look` = the same `face`). Use close for reactions, crowd for groups,
  over for one character talking to/laughing at another, low for the hero's big moment, aerial for the town, follow
  for walking. Change the shot kind every scene.
- Mostly CLOSE: the face and shoulders fill the frame. A close-up = camera 4-6 units from the face at head height
  (y 2.2-2.6), `look` at the head (y about 2.3), fov 35-45. Medium = 8-12 units away. Wide/aerial only for "the town" beats.
- Every shot moves a little: slow push-in (cam keyframes 1-2 units closer over the shot) or a slow orbit.
- Vertical 9:16: frame people tall and centred; keep the face in the upper-middle third, never at the bottom (captions).
- One idea per shot. A scene of 4-6 s can hold 2 quick cuts using `<Sequence from={...}>` with different `<World>`s.

## Text
- Captions are added automatically over the finished video, timed to the voice: never draw captions or the
  narration in a scene. Only show words that are part of the picture (a sign, a calendar, a title card, a label).

## Pacing
- Shorts: 2-5 s per shot, cut on every sentence. Start the first second already on a face or an action.

## Recipe: close-up reaction
```tsx
<World cam={[[0, 0, 2.4, 5.5], [4, 0, 2.4, 4.5]]} look={[0, 2.3, 0]} time="day" fov={38}>
  <City seed="town" />
  <Avatar path={[[0, 0, 0]]} hair="messy" hairColor="#3b2a1a" shirt="#2f2f2f" faceAt={[[0, "smile"], [1.5, "shock"]]} />
</World>
```
## Recipe: crowd laughing at the hero (over-the-shoulder)
```tsx
<World cam={[[0, 1.5, 2.6, 6], [4, 1, 2.5, 5]]} look={[-1, 2.1, -2]} fov={42}>
  <City seed="town" />
  <Avatar path={[[0, 1.2, 1.5]]} look={Math.PI} shirt="#2f2f2f" />            {/* hero's back, foreground */}
  {[-3, -1.5, 0, 1.5].map((x, i) => <Avatar key={i} path={[[0, x, -3]]} action="laugh" shirt={["#c43b4a", "#3a7bd5", "#5c8a3a", "#8e44ad"][i]} hair={["spiky", "long", "cap", "messy"][i]} />)}
</World>
```
## Never
- Never use Blocky/Terrain/Village here (that's the Minecraft style). Never leave the camera far away for a whole scene.
- Never let characters stand inside buildings: City streets are along x = 0 and z = 0; stand people on a road or sidewalk.
