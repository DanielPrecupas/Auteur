# Auteur

**A director-first creative pipeline for motion capture, 3D animation, virtual cinematography and stylized asset generation.**

> Act. Stage. Shoot. Stylize. Create.

**Status:** Concept / proposed architecture. The capabilities described below are design goals, not a claim that an integrated application already exists.

## What works today

Two Blender 5.x extensions, ready to install from `dist/`:

- **Auteur** (`extensions/auteur`): performance stylizer (smooth, exaggerate, on-twos, pose-to-pose), live iPhone face and head capture through Live Link Face onto MetaHuman (Character DNA) or ARKit face boards, Mirror Me, recorded takes, style stack.
- **Pixel Art Tools** (`extensions/pixel_art`): pixel-art render setup, palette material, a live preview window with crisp pixels and Bayer dither, Pixel FPS time remapping, sprite/background export.

Install: Blender > Edit > Preferences > Get Extensions > v menu > Install from Disk, pick a zip from `dist/`. Full setup on a new machine (Mac included): [docs/mac-setup.md](docs/mac-setup.md). Rebuild the zips with `python scripts/build_extensions.py`; run the tests with `blender --background --factory-startup --python-exit-code 1 --python tests/test_in_blender.py`.

## Overview

Auteur is a proposed personal virtual production studio that makes creating animated films, cinematic sequences, 3D scenes and game assets as intuitive as directing actors on a film set.

Instead of requiring users to manually animate skeletons, build every asset, configure complex rendering pipelines or repeatedly export between disconnected applications, Auteur brings existing creative technologies together into a unified, performance-driven workflow.

A creator can perform a scene in front of a webcam, extract motion from existing video, transfer that motion onto a digital character, populate a virtual set, direct cameras and lighting, and apply a visual aesthetic such as pixel art, dithering, low-poly retro graphics or cinematic monochrome. The same underlying scene can produce a short film, a looping animation, a game-ready character animation, a sprite sheet or a standalone visual asset.

The project is not intended to replace Blender, game engines or professional animation software. It is an orchestration layer that makes their capabilities accessible through a smaller, director-oriented interface.

## Motivation

The main bottleneck in independent animation is often not imagination but the cost of translating an idea into a finished scene. Acting out a gesture takes seconds; reproducing it by hand can take hours. A change in visual style may require an entirely different rendering workflow. Asset creation, retargeting and export can interrupt the creative process before the scene is even shot.

Auteur aims to remove that friction. Technical operations should become reusable presets, automated pipelines and optional advanced controls rather than mandatory steps.

The creator should spend most of their time performing, blocking scenes, composing shots, directing emotions and experimenting with atmosphere.

## Design principles

- **Performance over keyframes:** recording or importing motion is the default; manual animation remains available for corrections.
- **Directing over configuring:** expose actors, sets, shots, lighting and takes rather than implementation details.
- **Non-destructive creation:** motion, geometry, cameras, lighting and visual styles remain independently editable.
- **Reuse before reinvention:** integrate proven tools, libraries and open-source projects before building new systems.
- **Local-first and modular:** prefer local processing where practical, with optional external services and replaceable backends.
- **Immediate feedback:** preview changes interactively whenever hardware permits; reserve expensive processing for optional offline passes.
- **Creative freedom:** the same scene should support multiple visual styles and output formats without requiring a new performance.

## The creative workflow

```text
 Webcam / camera / imported video / existing motion clips
                         |
                         v
       Motion extraction and performance recording
                         |
                         v
       Motion cleanup, normalization and retargeting
                         |
                         v
          Characters + props + virtual environment
                         |
                         v
           Scene direction, cameras and lighting
                         |
                         v
                Real-time 3D rendering
                         |
                         v
        Non-destructive visual stylization pipeline
                         |
                         v
       Films / animations / stills / sprites / 3D assets
```

### 1. Cast

Import or select rigged characters, props and environments from an asset library. Support common formats such as GLB/glTF and FBX where the selected backend supports them. Provide reusable character profiles with rig mappings, proportions, optional facial blendshapes and material settings.

Possible asset sources include Mixamo, Quaternius, Kenney, Poly Haven, Poly Pizza, and optional generative 3D services such as Meshy. Asset provenance and license metadata should be retained. Automatic rigging is an optional integration, not a requirement for every imported asset.

### 2. Perform

Capture body movement from a live webcam or extract it from a prerecorded video. Record timestamped takes, preview the target character moving, and store the original motion separately from the character-specific animation.

The capture layer should eventually support body pose, hands, facial expressions, head orientation and synchronized audio. For offline footage, higher-quality motion reconstruction can be selected when available. Calibration, confidence scores, smoothing, root motion and foot-contact correction should be handled by the pipeline rather than the creator wherever possible.

A recording should be reusable across different compatible characters. Users should be able to trim, loop, blend, slow down, exaggerate or correct a performance without recapturing it.

### 3. Stage

Build virtual sets by placing characters, furniture, buildings, objects, lights and atmospheric effects into a scene. Provide basic transform controls, snapping, grouping and an asset search interface. Save reusable locations such as an apartment, bedroom, empty theater or rainy street.

Multi-character scenes should support sequential performance recording: record actor A, rewind, then perform actor B while actor A's take plays back. This allows a single creator to direct and perform entire conversations.

### 4. Shoot

Treat cameras as first-class creative objects. Support shot presets such as wide shots, close-ups, over-the-shoulder shots, tracking shots, dolly movements and handheld-style motion. Expose focal length, depth of field, camera transforms and shot duration through simple controls.

A scene may contain multiple cameras and takes. A shot timeline should allow camera cuts, performance playback and synchronized audio. Lighting presets should provide starting points for intimate, oppressive, romantic, clinical, dreamlike or melancholic scenes, with fully editable underlying settings.

### 5. Style

Apply aesthetics to the live camera preview and final render without destroying the original scene. Start with GPU-friendly post-processing effects, then add geometry- and material-level stylization where necessary.

Candidate effects include:

- Pixelation, virtual resolution, nearest-neighbor upscaling and reduced animation frame rates.
- Ordered/Bayer dithering, palette quantization, monochrome and adjustable color depth.
- Optional offline error-diffusion dithering and alternative dithering algorithms.
- Retro PS1-inspired rendering, including optional vertex snapping, affine texture effects and reduced geometry detail.
- Outlines, cel shading, halftones, CRT effects, film grain, motion trails and color grading.

Users should be able to change resolution, palette, contrast, dither strength and effect order; save style presets; compare looks; and bypass the entire effect stack. Not every look can be produced by post-processing alone: material, geometry and lighting changes may be necessary for a convincing retro or illustrative style.

### 6. Export

Export according to the intended creative medium: rendered video, PNG stills or transparent image sequences, GIFs, sprite sheets, and supported 3D assets with baked animation. Game asset mode should render a performance from multiple directions, with configurable frame rate, canvas size, camera projection and consistent framing. Screen-space effects are baked into rendered outputs, not automatically embedded in exported 3D models.

## Proposed architecture

Auteur should have a thin orchestration layer, a replaceable capture backend, a scene/render backend, a style engine and an export system. The first implementation should use Blender rather than develop a custom 3D editor or renderer.

| Layer | Candidate technology | Responsibility |
| --- | --- | --- |
| Director interface | Blender Python add-on / custom workspace | Actors, takes, shot controls, presets, asset selection |
| Live capture | PoseCap or MediaPipe + OpenCV | Webcam frames, pose inference, timestamps |
| Offline capture | GVHMR / Motion2MixamoRig or equivalent | Video-to-motion reconstruction |
| Motion processing | Python, NumPy, rig adapters, IK | Smoothing, coordinate conversion, retargeting and contact correction |
| Scene and rendering | Blender Python API, EEVEE | Geometry, animation, lighting, cameras and rendering |
| Visual effects | Blender compositor, GPU shaders, optional external preview | Pixelation, dithering, grading and stylization |
| Project storage | JSON metadata, native scene files, local asset cache | Reproducible project state and references |
| Export | Blender render/export APIs, FFmpeg | Video, image sequences, sprite atlases, supported animated models |

Godot or Three.js may become useful for a standalone interface later. They are alternatives or future backends, not additional dependencies required for the initial prototype.

### Integration strategy

Use existing applications as working backends; adapt open-source modules where licenses permit; write custom code primarily for the gaps between them. A tool such as Craft Anything may help study existing workflows and recreate useful interaction patterns, but implementations should respect licenses, intellectual property and applicable terms. Prefer documented APIs, public interfaces and clean-room implementations over depending on fragile internal behavior.

Candidate projects to investigate:

- [Blender](https://www.blender.org/) — scene editing, rendering, animation and scripting.
- [PoseCap](https://github.com/CorridorTech/PoseCap) — candidate live/video capture integration.
- [MediaPipe](https://github.com/google-ai-edge/mediapipe) — custom body, hand and face tracking components.
- [GVHMR](https://github.com/zju3dv/GVHMR) — candidate offline human motion reconstruction.
- [Motion2MixamoRig](https://github.com/MaxLiu22/Motion2MixamoRig) — candidate motion-to-character pipeline.
- [Video-to-Pixel-Art](https://github.com/collidingScopes/video-to-pixel-art) — reference for real-time pixel-art effects.
- [Dither Boy](https://studioaaa.com/) — interaction and aesthetic reference for stylization controls.

These are candidates, not verified compatible dependencies. Their current APIs, operating-system requirements, hardware needs and licenses must be evaluated before adoption.

### Data model

The internal model should distinguish between an original performance, a retargeted animation, a scene and a rendered output. A project may contain:

- **Asset:** geometry, textures, rig profile, source and license metadata.
- **Performance:** source reference, timestamps, body/hand/face channels, optional audio, tracking confidence and calibration metadata.
- **Actor:** asset instance, assigned rig, scene transform and performance references.
- **Scene:** actors, props, environment, lights and cameras.
- **Take:** performance selection, playback range, synchronization and correction settings.
- **Shot:** scene, camera, time range and optional shot-level style overrides.
- **Style:** ordered effects and parameters, including output resolution and palette.
- **Export preset:** target medium, dimensions, frame rate, format and camera directions.

Normalize coordinate conventions, units, timestamps and skeletal mappings at backend boundaries. Preserve raw capture and processed motion separately so changes remain reversible.

### Real-time pipeline

Live capture should run independently of rendering. A capture worker reads frames and produces timestamped motion samples; the scene backend consumes the latest valid pose, while recording stores the complete available stream. Retargeting maps the source skeleton onto the target rig. A preview renderer draws the scene and applies the active style stack.

Avoid blocking the editor on inference. Use bounded queues or a latest-frame buffer for preview, explicit timing for recording, and a separate offline path for higher-quality processing. Preview and export should share style parameters and use equivalent implementations where feasible.

### Possible repository structure

```text
auteur/
  capture/        # Live and offline motion adapters
  motion/         # Normalization, filtering, retargeting, IK
  studio/         # Blender add-on and director workspace
  assets/         # Catalog, character profiles, importers
  styles/         # Effects, palettes and presets
  cinematography/ # Cameras, lighting and shot presets
  projects/       # Schema and project persistence
  export/         # Render jobs, sprite sheets and 3D export
  examples/       # Demo scenes and sample performances
  tests/          # Backend contracts and regression tests
  docs/           # Setup, architecture and contributor guides
```

## Minimum viable product

The MVP should prove a single end-to-end creative loop rather than attempt every feature.

1. Open a preconfigured Blender scene containing one compatible rigged humanoid.
2. Start a webcam-based body capture session and preview the character moving.
3. Record and replay a short performance; allow basic smoothing and trimming.
4. Place the character in a simple set and switch between two or more camera presets.
5. Enable pixelation, a limited palette and ordered dithering in an interactive preview.
6. Export a short stylized clip or image sequence.

The primary acceptance criterion is that a creator can go from opening an already configured project to recording a first cinematic take in under five minutes on supported hardware. Installation, model downloads and initial calibration are separate from that target. The prototype should also preserve the original motion and allow restyling without recapture.

Face and finger capture, generalized retargeting, automatic scene generation, sophisticated collision handling, multi-actor takes, full editing timelines and sprite-sheet automation are deliberately outside the initial critical path.

## Roadmap

| Phase | Deliverable |
| --- | --- |
| 0 — Feasibility | Test capture compatibility, rig mapping and real-time stylization on target hardware. |
| 1 — Proof of concept | One recorded performance, one character, one scene and one stylized export. |
| 2 — Director workspace | Simplified controls, camera and lighting presets, reusable assets and takes. |
| 3 — Expanded capture | Offline video, facial/hand tracking, improved retargeting and sequential multi-actor recording. |
| 4 — Creative outputs | Shot editing, style library, directional sprite rendering and automated export presets. |
| 5 — Standalone studio (optional) | Evaluate a dedicated UI or alternate engine only if Blender becomes a demonstrated bottleneck. |

Development should be driven by actual creative sessions. Each phase should eliminate observable friction rather than merely increase the number of features.

## Example creative sessions

**An intimate short film:** perform both sides of a conversation, place two characters in a dim apartment, switch between close-ups, apply a monochrome dithered style and export the scene.

**A game character:** record a walk, run or idle movement, reuse it across compatible models, render from eight directions with an orthographic camera and export transparent sprite sheets.

**An experimental music video:** extract motion from authorized reference footage, transfer it to a stylized character, animate cameras and lighting to an audio track and experiment with palette and motion-trail effects.

**A reusable asset:** import or generate a prop, inspect and adjust its appearance, then export a native 3D asset and matching stylized stills or sprites.

## Constraints and responsible use

Single-camera motion capture is inherently ambiguous. Occlusion, fast movements, depth errors, foot sliding, hand contact, sitting and interaction with objects may require manual correction or higher-quality capture. Facial animation depends on compatible rigs. Rendering and inference performance vary with hardware; platform support cannot be assumed across Windows, macOS and Linux.

Capture should be opt-in, with a visible recording indicator, local storage by default and explicit controls for external processing. Use footage and assets that the creator has permission to use, especially when recording or reproducing identifiable people's performances. Track the licenses of assets, code, pretrained weights and optional services independently; open-source code does not necessarily mean its models or assets are unrestricted for commercial use.

## Non-goals

Auteur is not initially a replacement for a professional animation suite, a general-purpose 3D modeler, a new motion-capture research model, a physics simulator, or a full video editor. It is also not a prompt-to-video generator that removes creative agency. Its purpose is to give the creator more control with less repetitive technical labor.

## Getting started

There is no packaged release or validated installation procedure yet. The initial development task is to verify the capture-to-Blender-to-stylized-render loop with existing tools before building the integrated interface. Document the tested dependency versions, hardware requirements and example project as soon as the proof of concept works.

## License

Project license: to be determined. Third-party code, model weights, assets and services retain their respective licenses and terms.

## Vision

Auteur should make animation feel less like operating a technical pipeline and more like being on a film set that exists entirely inside a computer. The creator is the actor, director, cinematographer and art director; the software handles the repetitive work between those roles.

**The goal is not to automate creativity. The goal is to automate everything that stands between creativity and its realization.**
