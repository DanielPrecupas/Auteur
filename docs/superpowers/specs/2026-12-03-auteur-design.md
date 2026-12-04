# Auteur — prototype design (2026-12-03)

## Intent
A solo "mini James Cameron" loop inside Blender: perform (body + face), turn the raw
capture into a *stylized, animated-looking* performance, shoot it handheld with an
iPhone virtual camera, cut, and render in a pixel/dither look. Short film is always
the first output. The creator is fluent in Blender, so Auteur lives in the N-panel.

## Goals
- Reuse existing tools for capture and camera; build only the missing pieces.
- Novel piece: **performance stylizer** — raw mocap → deliberate, animated acting
  (smoothing, exaggeration, pose-to-pose holds, stepping on 2s/3s), non-destructive.
- **Auteur Style** compositor stack (pixelate → Bayer dither → posterize → palette),
  live in the viewport compositor.
- Later: one-button take loop (record body+face+audio, then shoot handheld passes).

## Non-goals / anti-goals
- No new capture models, no custom viewport, no standalone app.
- Anti-goal: anything that adds cleanup time instead of removing it.
- Root motion / walking through the set: out of scope (creator places the character).

## Approaches considered
- **A. One "Auteur" Blender extension that drives existing tools + adds the new pieces** — chosen.
- B. Stylizer-only add-on — smallest, but loses the director loop. A ships B first anyway.
- C. Separate director app — rebuilds Blender; rejected.

## Stack (reused)
| Need | Tool |
|---|---|
| Body (live) | PoseCap (MediaPipe Lite CPU; PEAR untested on GTX 1650S) via iPhone-as-webcam (Iriun) |
| Body (offline, optional) | Move One / any BVH/FBX — stylizer works on any action |
| Face | Live Link Face (iPhone) + LiveLinkFace receiver add-on; needs ARKit shape keys (Faceit or a character that has them) |
| Virtual camera | Phone Cam Controller (free, OSS) or PocketCam (paid, 6DoF) |
| Stepping | Blender's built-in Stepped F-Modifier |
| Automation | MCP for Blender (`mcp-for-blender`, telemetry disabled) |

## Build order
1. Feasibility: PoseCap on GTX 1650S, face receiver, phone camera (creator installs).
2. Performance stylizer v0. **(this prototype)**
3. Auteur Style node group v0. **(this prototype)**
4. Take/shoot loop glue.
5. First short.

## Stylizer v0 — decisions (builder's calls)
- Raw action is never edited. "Stylize" copies raw → `<raw>.auteur` and regenerates it
  from scratch on every apply, so every setting stays editable. "Show Raw" swaps back.
- Passes, in order: Gaussian smooth → exaggerate (scale deviation from the clip mean)
  → quaternion renormalize → optional pose-to-pose (keep key poses at local minima of
  pose speed, add holds, eased Bézier) → Stepped F-Modifier (on Ns).
- Foot lock deferred: pelvis-locked sitting/standing scenes slide little; revisit with
  Foot Flow or own pass if takes need it.

## Style v0 — decisions
- Compositor group "Auteur Style": Pixelate (size via panel) → add block-aligned Bayer
  4×4 threshold image × strength/levels → Posterize(levels) → optional mono palette
  (editable color ramp) → output.
- Bayer image generated in Python at render resolution so dither cells match pixel blocks;
  regenerated when pixel size or resolution changes.

## Left to the builder
Exact UI layout, defaults, test fixtures.
