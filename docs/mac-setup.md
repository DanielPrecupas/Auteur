# Setting up Auteur on a Mac

Works on Apple Silicon (M1 and later) with Blender 5.2. Everything Auteur makes is in this
repo; a few third-party add-ons and your MetaHuman files are not (see step 4 and 5).

## 1. Blender

Download **Blender 5.2 for macOS (Apple Silicon)** from blender.org and drag it to Applications.

## 2. Get this repo

Either GitHub's **Code > Download ZIP** (then unzip), or:

```sh
git clone https://github.com/DanielPrecupas/Auteur.git
```

## 3. Install the Auteur add-ons

The ready-to-install zips are in `dist/`:

| Zip | Sidebar tab | What it is |
|---|---|---|
| `dist/auteur-*.zip` | **Auteur** | Performance stylizer, live iPhone face/head capture (Live Link Face), takes, style stack |
| `dist/pixel_art-*.zip` | **Pixel Art** | Pixel-art render setup, palette material, live crisp/dithered preview window, Pixel FPS |

In Blender: **Edit > Preferences > Get Extensions**, click the **v** menu (top right) >
**Install from Disk...**, pick a zip. Repeat for the other one. Both are enabled on install.

**Dev alternative (picks up `git pull` without reinstalling):** Preferences > Get Extensions >
**Repositories** > **+** > **Add Local Repository**, point it at the repo's `extensions/`
folder, then enable *Auteur* and *Pixel Art Tools* in the Add-ons list. This is how the PC is set up.
Use one way or the other, not both.

## 4. Third-party add-ons (free, not in this repo)

| Add-on | Needed for | Where |
|---|---|---|
| **Character DNA** (Poly Hammer) | MetaHuman faces (Ada) driven live | Poly Hammer's site / extension repository (free account) |
| **MPFB 2** | Open-source rigged bodies | Preferences > Get Extensions, search "MPFB" (extensions.blender.org) |
| MCP for Blender | Letting Claude drive Blender (optional) | Same source as on the PC |

PoseCap is skipped on the Mac: its good backend needs an NVIDIA GPU.

## 5. Your MetaHuman files (copy by hand)

`Ada.dna` and the Ada `.blend` files are under Epic's MetaHuman licence and must never be
committed. Copy the PC's `D:\MetaHuman\Ada\` folder to the Mac (AirDrop, USB, cloud drive), e.g.
to `~/MetaHuman/Ada/`. After opening the `.blend`, point Character DNA at the new location:
**Character DNA** tab > the Ada rig > **Head DNA file** > `~/MetaHuman/Ada/Ada.dna`.

## 6. iPhone face capture (Live Link Face)

1. Mac and iPhone on the same Wi-Fi.
2. Live Link Face app > Settings > **Live Link** > add a target: the Mac's IP address
   (System Settings > Wi-Fi > Details), port **11111**. Use the **MetaHuman Animator** mode.
3. Blender: **Auteur** tab > **Face** > pick the face board > **Start Live**.
4. The first time, macOS asks whether Blender may accept incoming connections: **Allow**.
   If you missed it: System Settings > Network > Firewall > Options > Blender > Allow.

Tips: Grease Pencil **Line Art** is paused in the viewport while live (it costs ~0.3 s per
frame) and comes back on Stop Live; renders always include it. Move Ada by her
`Ada_head_rig`, never by her meshes.

## 7. Pixel art look

**Pixel Art** tab > **Render Setup**: pick a resolution preset, set **Animated at** (24) and
**Pixel FPS** (12 = on twos, 8 = choppier), **Apply Render Settings**. **Open Live Pixel
Window** shows the camera live with crisp pixels and Bayer dither; tune *Live Pixel Size*,
*Colors per Channel*, *Dither*.

## Updating

Pull or re-download the repo and reinstall the zips from `dist/` (or nothing to do with the
local-repository setup). To rebuild the zips after changing code:

```sh
python3 scripts/build_extensions.py            # finds /Applications/Blender.app
python3 scripts/build_extensions.py /path/to/Blender
```
