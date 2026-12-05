"""Animate on 1s, 2s, 3s, 4s: hold every pose for N frames, the hand-drawn / stop-motion cadence.

Done with Blender's own Stepped F-Modifier on every animated channel of the scene's characters,
so it's real time in the viewport, exact when scrubbing, and the same at render. Nothing is
baked: set it back to 1s and the full motion is there. Live mocap holds its poses the same way.
Camera moves stay smooth unless you ask (that's how anime does it: characters on 2s, camera on 1s).
"""
import time

import bpy
from bpy.app.handlers import persistent
from bpy_extras import anim_utils

MOD_NAME = "Auteur Step"
CADENCES = [("1", "1s", "Full motion, every frame"), ("2", "2s", "Each pose held 2 frames (classic animation)"),
            ("3", "3s", "Each pose held 3 frames (snappy, stop-motion feel)"),
            ("4", "4s", "Each pose held 4 frames (very choppy, limited animation)")]


def step(scene):
    s = getattr(scene, "auteur_step", None)
    return int(s.on) if s is not None else 1


def _skip(obj, scene):
    if obj.type == "CAMERA":
        return not scene.auteur_step.cameras
    if obj.type == "LIGHT":
        return True  # light flicker is its own animation
    return obj.name.startswith("Auteur ")  # shot target, rig lights


def _animated_ids(scene):
    seen = set()
    for obj in scene.objects:
        if _skip(obj, scene):
            continue
        for idb in (obj, obj.data, getattr(obj.data, "shape_keys", None)):
            if idb is not None and idb not in seen and getattr(idb, "animation_data", None):
                seen.add(idb)
                yield idb


def _fcurves(idb):
    ad = idb.animation_data
    if ad is None or ad.action is None:
        return []
    bag = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
    return list(bag.fcurves) if bag else []


def _set(fc, n, offset):
    mods = [m for m in fc.modifiers if m.type == "STEPPED" and m.name == MOD_NAME]
    if n <= 1:
        for m in mods:
            fc.modifiers.remove(m)
        return
    m = mods[0] if mods else fc.modifiers.new("STEPPED")
    m.name, m.frame_step, m.frame_offset = MOD_NAME, n, offset


def apply(scene):
    """Put every animated character channel on the scene's cadence. Returns how many curves."""
    n, count = step(scene), 0
    done = set()
    for idb in _animated_ids(scene):
        for fc in _fcurves(idb):
            if fc.as_pointer() in done:
                continue  # an action shared by two objects
            done.add(fc.as_pointer())
            _set(fc, n, scene.frame_start)
            count += 1
    if not scene.auteur_step.cameras:  # cameras switched back to smooth
        for obj in scene.objects:
            if obj.type == "CAMERA":
                for fc in _fcurves(obj):
                    _set(fc, 1, 0)
    return count


def hold_live(scene):
    """For the live stream: True when this moment is inside a held pose (don't update yet)."""
    n = step(scene)
    if n <= 1:
        return False
    fps = scene.render.fps / scene.render.fps_base
    slot = int(time.perf_counter() * fps / n)
    if slot == _live.slot:
        return True
    _live.slot = slot
    return False


class _Live:
    slot = -1


_live = _Live()


def _update(self, context):
    apply(context.scene)


class AuteurStepSettings(bpy.types.PropertyGroup):
    on: bpy.props.EnumProperty(
        name="Animate On", items=CADENCES, default="1", update=_update,
        description="Hold every pose for this many frames: viewport, live mocap and render")
    cameras: bpy.props.BoolProperty(
        name="Step Cameras Too", default=False, update=_update,
        description="Also hold camera moves (off: characters step, the camera glides, like anime)")


@persistent
def _refresh(scene, *_):
    # New takes, freshly loaded takes, newly animated objects: catch them before playing / rendering.
    if step(scene) > 1:
        apply(scene)


HANDLERS = (("animation_playback_pre", _refresh), ("render_init", _refresh))
classes = (AuteurStepSettings,)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.auteur_step = bpy.props.PointerProperty(type=AuteurStepSettings)
    for name, fn in HANDLERS:
        handlers = getattr(bpy.app.handlers, name)
        if fn not in handlers:
            handlers.append(fn)


def unregister():
    for name, fn in HANDLERS:
        handlers = getattr(bpy.app.handlers, name)
        if fn in handlers:
            handlers.remove(fn)
    del bpy.types.Scene.auteur_step
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
