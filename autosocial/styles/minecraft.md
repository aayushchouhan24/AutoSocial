# Minecraft-style cinematic

A Minecraft movie, not gameplay: textured voxel worlds, warm villages, cinematic camera, mood through light and time of day.

## Look
- Sets from the voxel kit: `<Village>` (houses with glowing windows, gravel road along x at z = 0, lamp posts, trees),
  `<House>`, `<Flat>`, `<Path>`, `<Terrain>` hills, `<Room>` caves/basements with `<Torch>`es, `<Stairs>`, `<Smoke>`.
- Characters: `<Blocky>` (steve for the player, villager/farmer/smith for townsfolk, shadow for something creepy).
- Light tells the story: `time` golden/sunset (warm, nostalgic), dusk/night (mystery), cave (secrets). Use `timeKeys`
  to move from warm to cold. Always add `<Grade>` and `<Vignette>` after the World.

## Camera
- Character beats: frame with `shot("close" | "medium" | "low" | "over" | "follow", {at: [x, z], face}, seconds)` spread
  into <World>; establishing shots: `orbit()` or shot("aerial", {at, size}).
- Low fov 35-45. Slow `orbit()` around a subject, slow dolly (2-3 keyframes), aerial establishing shots high above
  the village. Characters are small in wide shots; for a character beat go medium (camera 8-12 blocks away, y 3-5).
- KEEP THE CAMERA OUTSIDE BUILDINGS unless the scene is inside a `<Room>` (then put the camera inside the room).
- Night and cave scenes must stay readable: torches, lit windows or a `<pointLight>` near the subject.

## Text
- Captions are added automatically over the finished video, timed to the voice: never draw captions or the
  narration in a scene. Only show words that are part of the picture (a sign, a calendar, a title card, a label).

## Recipe: establishing shot of the town at sunset
```tsx
<><World cam={orbit([0, 0, -3], 32, 16, -30, 10, 0, 5)} look={[0, 2, -3]} timeKeys={[[0, "golden"], [5, "sunset"]]} fov={40}>
  <Village houses={8} seed="town" /><Smoke p={[-13, 9, -8]} />
  <Blocky path={[[0, -10, 1.5], [5, 2, 1.5]]} skin="villager" />
</World><Grade from="warm" /><Vignette /></>
```
## Recipe: underground reveal
```tsx
<><World cam={[[0, 0, 2.2, 7], [5, 0, 3.5, 3]]} look={[0, 1.2, -5]} time="cave" fov={50}>
  <Room p={[0, 0, -3]} w={18} d={18} h={7} />
  {[-6, -2, 2, 6].flatMap(x => [-8, -4].map(z => <ArmorStand key={`${x}${z}`} p={[x, 0.55, z]} />))}
  {[-7, 7].map(x => <Torch key={x} p={[x, 2, -6]} />)}
</World><Grade from="cold" /><Vignette strength={0.6} /></>
```
## Never
- No plain untextured boxes as buildings; use House/Village. No HTML inside World.
