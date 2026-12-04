# Phase 0 — capture feasibility checklist

Goal: prove that real input reaches Blender 4.4 on this machine (GTX 1650 Super, iPhone)
before building the take/shoot loop on top of it. About 30–60 minutes. Note results inline.

## 1. iPhone as webcam — Iriun Webcam (free)
- Install the iPhone app and the Windows client from https://iriun.com
- Pass: the phone shows up as a webcam on Windows (try the Windows Camera app).
- Result: ______

## 2. Body — PoseCap v1.0.8-win.2
- Release: https://github.com/CorridorTech/PoseCap/releases/tag/v1.0.8-win.2
- The installer is unsigned (SmartScreen will warn). Ask Claude to check the `.sha256` before running it.
- In Blender: N-panel → PoseCap → follow its Getting Started checklist.
- Try backend **MediaPipe Lite** (CPU) first, then **PEAR** (GPU; the 1650 Super is untested).
- Bind a Mixamo character, stand in frame, record 10 s to keyframes.
- Pass: character follows you live, recorded take plays back, ≥ ~15 fps.
- Note the SMPL-X licence prompt if it appears (non-commercial unless licensed).
- Result (MediaPipe Lite fps / PEAR runs?): ______

## 3. Face — Live Link Face + Blender receiver
- iPhone: Live Link Face (free, App Store).
- Blender: LiveLinkFace ARKit receiver add-on —
  https://blenderartists.org/t/livelinkface-arkit-receiver-for-blender-real-time-facial-capture-from-iphone/1616345
- Needs a character with ARKit-named shape keys (`jawOpen`, `eyeBlinkLeft`, …):
  either one that ships with them, or generate them with Faceit (paid).
- Pass: blinks, jaw, brows move the face live.
- Result: ______

## 4. Virtual camera — Phone Cam Controller (free, open source)
- https://www.blendernation.com/2026/11/09/phone-cam-controller-a-free-phone-virtual-camera-for-blender/
- Pass: moving the phone moves the active camera; a camera take records to keyframes.
- If rotation-only and you want to walk the camera around: PocketCam (paid, 6DoF).
- Result: ______

## 5. Stylize it
- Open `examples/auteur_demo.blend` for reference settings, or use any captured take:
  N-panel → Auteur → Performance → Stylize; Style → Add / Refresh Style.
- Result: ______

When 2–4 pass, Auteur's take/shoot loop can wire them together.
