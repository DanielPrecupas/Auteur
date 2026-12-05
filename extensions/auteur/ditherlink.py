"""Ditherling link: Blender feeds Ditherling (github.com/DanielPrecupas/Ditherling), Ditherling does the look.

Live: whenever the scene changes (posing, live face, shot cuts, lights), the 3D view is captured
with Viewport Render and written to ``<file>.live.png``. In Ditherling (offline copy, Chrome or
Edge) click **Live link** and pick that PNG: it re-dithers every time the file changes (it checks
every 0.4 s), with every algorithm, Atkinson and Floyd-Steinberg included.

Final: **Render for Ditherling** renders the animation as a clean H.264 clip (Auteur Style off),
ready to drop into Ditherling and export as video.
"""
import os
import tempfile
import time

import bpy
from bpy.app.handlers import persistent

from . import style

DEFAULT_INTERVAL = 0.4  # Ditherling polls its live file every 400 ms
MAX_SHARE = 0.25  # a capture freezes Blender (a viewport render): spend at most this share of the time on it


class _Live:
    active = False
    dirty = True
    busy = False
    path = ""
    writes = 0
    last_write = 0.0
    error = ""
    style_was = None  # Auteur Style enabled before linking (it's muted while linked)
    shot = None  # (camera, frame) of the last capture
    capture_ms = 0.0
    paused = ""  # why captures are on hold (shown in the panel)


live = _Live()


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
def _temp_dir():
    prefs = bpy.context.preferences.filepaths
    d = bpy.path.abspath(prefs.temporary_directory) if prefs.temporary_directory else ""
    return d if d and os.path.isdir(d) else tempfile.gettempdir()


def live_path(scene):
    """``<blend>.live.png`` next to the .blend (Ditherling's ditherlink.sh naming), or in temp."""
    custom = scene.auteur_link.live_path.strip()
    if custom:
        path = bpy.path.abspath(custom)
        if path.endswith(("/", "\\")) or os.path.isdir(path):
            return os.path.join(path, "auteur.live.png")
        return path if path.lower().endswith(".png") else path + ".png"  # Ditherling's picker lists images
    return default_live_path()


def default_live_path():
    if bpy.data.filepath:
        return os.path.splitext(bpy.data.filepath)[0] + ".live.png"
    return os.path.join(_temp_dir(), "auteur.live.png")


def writable(path):
    """Can Blender create files there? (Windows folder protection makes Documents fail.)"""
    probe = path + ".probe"
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(probe, "wb") as f:
            f.write(b"ok")
        os.remove(probe)
        return True
    except OSError:
        return False


def clip_path(scene):
    """Output prefix for the Ditherling clip (Blender appends the frame range and .mp4)."""
    if bpy.data.filepath:
        return os.path.splitext(bpy.data.filepath)[0] + "_for_ditherling_"
    return os.path.join(_temp_dir(), "auteur_for_ditherling_")


# ---------------------------------------------------------------------------
# Settings swaps (always restored)
# ---------------------------------------------------------------------------
IMAGE_KEYS = ("media_type", "file_format", "color_mode", "color_depth", "compression")
FFMPEG_KEYS = ("format", "codec", "constant_rate_factor", "ffmpeg_preset", "audio_codec")


def snapshot(scene):
    im, ff = scene.render.image_settings, scene.render.ffmpeg
    return {"image": {k: getattr(im, k) for k in IMAGE_KEYS if hasattr(im, k)},
            "ffmpeg": {k: getattr(ff, k) for k in FFMPEG_KEYS},
            "filepath": scene.render.filepath}


def restore(scene, snap):
    im, ff = scene.render.image_settings, scene.render.ffmpeg
    for k, v in snap["image"].items():  # media_type first: it decides which formats are valid
        try:
            setattr(im, k, v)
        except (TypeError, AttributeError):
            pass
    for k, v in snap["ffmpeg"].items():
        try:
            setattr(ff, k, v)
        except TypeError:
            pass
    scene.render.filepath = snap["filepath"]


def use_png(scene):
    im = scene.render.image_settings
    if hasattr(im, "media_type"):
        im.media_type = "IMAGE"
    im.file_format, im.color_mode, im.color_depth, im.compression = "PNG", "RGB", "8", 15


def use_clip(scene, path):
    im, ff = scene.render.image_settings, scene.render.ffmpeg
    if hasattr(im, "media_type"):
        im.media_type = "VIDEO"
    im.file_format = "FFMPEG"
    im.color_mode = "RGB"
    # H.264 in an .mp4: what Chrome/Edge (and so Ditherling) decode. High quality, 4:2:0.
    ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset = "MPEG4", "H264", "HIGH", "GOOD"
    ff.audio_codec = "NONE"
    scene.render.filepath = path


def mute_style(scene):
    """Ditherling does the look: feed it the clean picture. Returns the previous enabled state."""
    st = getattr(scene, "auteur_style", None)
    if st is None or style.group_node(scene) is None:
        return None
    was = st.enabled
    st.enabled = False
    return was


def unmute_style(scene, was):
    if was is not None and getattr(scene, "auteur_style", None) is not None:
        scene.auteur_style.enabled = was


# ---------------------------------------------------------------------------
# Live capture
# ---------------------------------------------------------------------------
def find_view(wm):
    """The biggest 3D view on screen: (window, area, region) or None."""
    best = None
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type != "VIEW_3D":
                continue
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            if region is not None and (best is None or area.width * area.height > best[1].width * best[1].height):
                best = (win, area, region)
    return best


def write_atomic(src_writer, path):
    """Write via a temp file and rename, so Ditherling never reads half a PNG."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp.png"
    src_writer(tmp)
    os.replace(tmp, path)


def capture(wm, scene, path):
    """Viewport-render what the biggest 3D view shows (camera view = the shot) into ``path``."""
    view = find_view(wm)
    if view is None:
        raise RuntimeError("No 3D view open to capture")
    win, area, region = view
    with bpy.context.temp_override(window=win, area=area, region=region, scene=scene):
        bpy.ops.render.opengl(write_still=False)
    result = next(i for i in bpy.data.images if i.type == "RENDER_RESULT")
    snap = snapshot(scene)
    try:
        use_png(scene)
        write_atomic(lambda tmp: result.save_render(tmp, scene=scene), path)
    finally:
        restore(scene, snap)


def _scene():
    win = bpy.context.window or (bpy.context.window_manager.windows[0] if bpy.context.window_manager.windows else None)
    return win.scene if win else bpy.context.scene


def _tick():
    if not live.active:
        return None
    scene = _scene()
    interval = scene.auteur_link.interval if scene else DEFAULT_INTERVAL
    from . import face
    live.paused = "while a take records" if face.live.recording else ""
    if live.paused:
        return interval  # never steal frames from a recording; catches up after
    if live.dirty and not live.busy and scene is not None:
        live.dirty, live.busy = False, True
        started = time.perf_counter()
        try:
            capture(bpy.context.window_manager, scene, live.path)
            live.shot = _shot(scene)
            live.writes += 1
            live.last_write, live.error = time.time(), ""
        except Exception as e:  # noqa: BLE001 - keep the link alive, show why it skipped
            live.error = str(e)
            print("Auteur Ditherling link:", e)
        finally:
            live.busy = False
            spent = time.perf_counter() - started
            live.capture_ms = spent * 1000
            # Live mocap changes the scene every frame: without a cap, Blender would do nothing but capture.
            return max(interval, spent * (1 - MAX_SHARE) / MAX_SHARE)
    return interval


def _shot(scene):
    return (scene.camera.name if scene.camera else "", scene.frame_current)


@persistent
def _on_change(scene, depsgraph):
    if not live.active or live.busy:
        return
    ids = [u.id for u in depsgraph.updates]
    # Saving the PNG swaps output settings: a bare Scene update. Only count those when the shot
    # itself changed (a camera cut); any other datablock (pose, objects, lights, world) is new.
    if any(not isinstance(i, (bpy.types.Image, bpy.types.Scene)) for i in ids) or _shot(scene) != live.shot:
        live.dirty = True


@persistent
def _on_frame(scene, *_):
    if live.active and not live.busy:
        live.dirty = True


def start(context):
    scene = context.scene
    live.path, note = live_path(scene), ""
    if not writable(live.path):
        note = f"Can't write in {os.path.dirname(live.path)}: using {default_live_path()}"
        live.path = default_live_path()
    live.style_was = mute_style(scene) if scene.auteur_link.mute_style else None
    live.active, live.dirty, live.writes, live.error, live.shot = True, True, 0, note, None
    for handlers, fn in ((bpy.app.handlers.depsgraph_update_post, _on_change),
                         (bpy.app.handlers.frame_change_post, _on_frame)):
        if fn not in handlers:
            handlers.append(fn)
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.05)
    context.window_manager.clipboard = live.path  # paste it into Ditherling's file picker
    return live.path


def stop(scene=None):
    live.active = False
    for handlers, fn in ((bpy.app.handlers.depsgraph_update_post, _on_change),
                         (bpy.app.handlers.frame_change_post, _on_frame)):
        if fn in handlers:
            handlers.remove(fn)
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    if scene is not None:
        unmute_style(scene, live.style_was)
    live.style_was = None


# ---------------------------------------------------------------------------
# Final clip
# ---------------------------------------------------------------------------
class _Clip:
    snap = None
    style_was = None
    scene = ""


clip = _Clip()


@persistent
def _clip_done(scene, *_):
    """Put the user's output settings back after the clip finishes or is cancelled."""
    target = bpy.data.scenes.get(clip.scene)
    if clip.snap is not None and target is not None:
        restore(target, clip.snap)
        unmute_style(target, clip.style_was)
    clip.snap = clip.style_was = None
    for handlers in (bpy.app.handlers.render_complete, bpy.app.handlers.render_cancel):
        if _clip_done in handlers:
            handlers.remove(_clip_done)


def prepare_clip(scene):
    """Switch output to a clean H.264 clip; returns the output prefix. Undo with _clip_done."""
    clip.snap, clip.scene = snapshot(scene), scene.name
    clip.style_was = mute_style(scene)
    path = clip_path(scene)
    use_clip(scene, path)
    for handlers in (bpy.app.handlers.render_complete, bpy.app.handlers.render_cancel):
        if _clip_done not in handlers:
            handlers.append(_clip_done)
    return path


# ---------------------------------------------------------------------------
# UI glue
# ---------------------------------------------------------------------------
def find_ditherling():
    """Ditherling.html from the add-on preferences, or a few likely places."""
    prefs = bpy.context.preferences.addons.get(__package__)
    path = bpy.path.abspath(prefs.preferences.ditherling_html) if prefs and prefs.preferences.ditherling_html else ""
    if path and os.path.isfile(path):
        return path
    home = os.path.expanduser("~")
    for p in (os.path.join(home, "Ditherling", "Ditherling.html"),
              os.path.join(home, "Documents", "Ditherling", "Ditherling.html"),
              os.path.join(home, "Desktop", "Ditherling", "Ditherling.html"),
              r"D:\Tools\refs\Ditherling\Ditherling.html"):
        if os.path.isfile(p):
            return p
    return ""


class AuteurLinkSettings(bpy.types.PropertyGroup):
    live_path: bpy.props.StringProperty(
        name="Live PNG", subtype="FILE_PATH",
        description="Where the live picture is written (empty: <blend name>.live.png next to the .blend)")
    interval: bpy.props.FloatProperty(
        name="Every", description="Seconds between captures while something changes", default=DEFAULT_INTERVAL,
        min=0.05, soft_max=2.0, unit="TIME_ABSOLUTE")
    mute_style: bpy.props.BoolProperty(
        name="Turn Off Auteur Style", default=True,
        description="Send Ditherling the clean picture (Auteur's own dither would be dithered twice)")


class AuteurPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    ditherling_html: bpy.props.StringProperty(
        name="Ditherling.html", subtype="FILE_PATH",
        description="Your offline copy of Ditherling (github.com/DanielPrecupas/Ditherling)")

    def draw(self, context):
        self.layout.prop(self, "ditherling_html")


class AUTEUR_OT_ditherling_live(bpy.types.Operator):
    bl_idname = "auteur.ditherling_live"
    bl_label = "Live Link to Ditherling"
    bl_description = ("Keep <file>.live.png updated with the 3D view. In Ditherling click Live link and pick it "
                      "(the path is copied to the clipboard). Click again to stop")

    def execute(self, context):
        if live.active:
            stop(context.scene)
            self.report({"INFO"}, "Ditherling link stopped")
            return {"FINISHED"}
        path = start(context)
        self.report({"INFO"}, f"Writing {path} (path copied). In Ditherling: Live link, pick it")
        return {"FINISHED"}


def chromium():
    """Chrome or Edge: Ditherling's Live link needs their file-watching API (Brave, Firefox and
    Safari don't offer it, so the button stays hidden there)."""
    import shutil
    import sys
    if sys.platform == "win32":
        pf, pf86, local = (os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"))
        candidates = [os.path.join(b, "Google", "Chrome", "Application", "chrome.exe") for b in (pf, pf86, local)]
        candidates += [os.path.join(b, "Microsoft", "Edge", "Application", "msedge.exe") for b in (pf86, pf)]
    elif sys.platform == "darwin":
        candidates = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                      "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    else:
        candidates = [shutil.which(n) or "" for n in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge")]
    return next((c for c in candidates if c and os.path.isfile(c)), "")


class AUTEUR_OT_open_ditherling(bpy.types.Operator):
    bl_idname = "auteur.open_ditherling"
    bl_label = "Open Ditherling"
    bl_description = "Open your offline Ditherling in Chrome or Edge (Live link only exists there)"

    def execute(self, context):
        import subprocess
        path = find_ditherling()
        if not path:
            self.report({"ERROR"}, "Set Ditherling.html in Auteur's add-on preferences")
            return {"CANCELLED"}
        url = "file:///" + path.replace("\\", "/")
        browser = chromium()
        if browser:
            subprocess.Popen([browser, url])
        else:
            bpy.ops.wm.url_open(url=url)
            self.report({"WARNING"}, "Chrome/Edge not found: Ditherling's Live link button only shows there")
        return {"FINISHED"}


class AUTEUR_OT_render_for_ditherling(bpy.types.Operator):
    bl_idname = "auteur.render_for_ditherling"
    bl_label = "Render for Ditherling"
    bl_description = ("Render the animation as a clean H.264 .mp4 (Auteur Style off) next to the .blend, "
                      "to drop into Ditherling and export. Your output settings come back afterwards")

    def execute(self, context):
        if live.active:
            stop(context.scene)
        path = prepare_clip(context.scene)
        result = bpy.ops.render.render("INVOKE_DEFAULT", animation=True)
        if "CANCELLED" in result:
            _clip_done(context.scene)
            return {"CANCELLED"}
        self.report({"INFO"}, f"Rendering {path}####-####.mp4")
        return {"FINISHED"}


classes = (AuteurLinkSettings, AuteurPreferences, AUTEUR_OT_ditherling_live, AUTEUR_OT_open_ditherling,
           AUTEUR_OT_render_for_ditherling)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.auteur_link = bpy.props.PointerProperty(type=AuteurLinkSettings)


def unregister():
    stop()
    _clip_done(None)
    del bpy.types.Scene.auteur_link
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
