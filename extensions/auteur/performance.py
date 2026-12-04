"""Performance stylizer: raw mocap -> deliberate, animated-looking acting.

The raw action is never edited. ``stylize`` rebuilds ``<raw>.auteur`` from the raw
action every time, so every setting stays editable.
"""
import bpy
import numpy as np
from bpy_extras import anim_utils

SUFFIX = ".auteur"
RAW_KEY = "auteur_raw"


# --- Blender action helpers -------------------------------------------------

def action_fcurves(obj, action):
    """F-curves of ``action`` for ``obj`` (slotted actions in 4.4+, legacy fallback)."""
    ad = obj.animation_data
    slot = getattr(ad, "action_slot", None) if ad and ad.action == action else None
    if slot is None and getattr(action, "slots", None):
        slot = action.slots[0]
    if slot is not None:
        bag = anim_utils.action_get_channelbag_for_slot(action, slot)
        if bag is not None:
            return bag.fcurves
    return getattr(action, "fcurves", ())  # Blender 5.x: empty slotless action has no curves


def raw_action(obj):
    action = obj.animation_data.action if obj.animation_data else None
    if action is None:
        return None
    raw_name = action.get(RAW_KEY)
    return bpy.data.actions.get(raw_name, action) if raw_name else action


def _assign(obj, action):
    ad = obj.animation_data
    ad.action = action
    if hasattr(ad, "action_slot") and ad.action_slot is None and action.slots:
        ad.action_slot = action.slots[0]


# --- pure numpy passes ------------------------------------------------------

def gaussian_smooth(values, sigma):
    if sigma <= 0 or len(values) < 3:
        return values
    r = max(1, int(3 * sigma))
    x = np.arange(-r, r + 1)
    k = np.exp(-(x ** 2) / (2 * sigma ** 2))
    k /= k.sum()
    padded = np.pad(values, r, mode="edge")
    return np.convolve(padded, k, mode="valid")


def exaggerate(values, amount):
    if amount == 1.0:
        return values
    mean = values.mean()
    return mean + (values - mean) * amount


def find_key_poses(channels, spacing):
    """Frame indices where the whole pose is momentarily still (speed minima)."""
    n = channels.shape[1]
    if n < 3:
        return list(range(n))
    std = channels.std(axis=1, keepdims=True)
    std[std < 1e-9] = 1.0
    speed = np.abs(np.diff(channels / std, axis=1)).sum(axis=0)
    speed = np.append(speed, speed[-1])
    keys = [0]
    w = max(1, spacing // 2)
    for i in range(1, n - 1):
        lo, hi = max(0, i - w), min(n, i + w + 1)
        if speed[i] == speed[lo:hi].min() and i - keys[-1] >= spacing:
            keys.append(i)
    if n - 1 - keys[-1] < spacing // 2 and len(keys) > 1:
        keys.pop()
    keys.append(n - 1)
    return keys


def _normalize_quats(curves):
    """curves: {(data_path, idx): values}. Renormalize every rotation_quaternion group."""
    paths = {p for p, i in curves if p.endswith("rotation_quaternion")}
    for p in paths:
        if all((p, i) in curves for i in range(4)):
            q = np.stack([curves[(p, i)] for i in range(4)])
            q /= np.maximum(np.linalg.norm(q, axis=0), 1e-9)
            for i in range(4):
                curves[(p, i)] = q[i]


# --- main entry points ------------------------------------------------------

def stylize(obj):
    s = obj.auteur_perf
    raw = raw_action(obj)
    if raw is None:
        raise RuntimeError("Active object has no action to stylize")
    raw.use_fake_user = True

    old = bpy.data.actions.get(raw.name + SUFFIX)
    _assign(obj, raw)
    if old is not None:
        bpy.data.actions.remove(old)

    if not list(action_fcurves(obj, raw)):
        raise RuntimeError(f"Take '{raw.name}' is empty — record something first")
    start, end = (int(round(v)) for v in raw.frame_range)
    frames = np.arange(start, end + 1, dtype=float)

    new = raw.copy()
    new.name = raw.name + SUFFIX
    new[RAW_KEY] = raw.name
    new.use_fake_user = False
    _assign(obj, new)
    fcurves = list(action_fcurves(obj, new))

    curves = {}
    for fc in fcurves:
        v = np.array([fc.evaluate(f) for f in frames])
        v = gaussian_smooth(v, s.smooth)
        v = exaggerate(v, s.exaggerate)
        curves[(fc.data_path, fc.array_index)] = v
    _normalize_quats(curves)

    if s.pose_to_pose and curves:
        keys = find_key_poses(np.stack(list(curves.values())), s.pose_spacing)
        idx = []
        for a, b in zip(keys, keys[1:] + [None]):
            idx.append((a, a))
            if s.hold > 0 and b is not None and a + s.hold < b:
                idx.append((a + s.hold, a))  # hold: same pose, later frame
    else:
        idx = [(i, i) for i in range(len(frames))]

    for fc in fcurves:
        v = curves[(fc.data_path, fc.array_index)]
        co = np.empty(2 * len(idx))
        co[0::2] = [frames[t] for t, _ in idx]
        co[1::2] = [v[src] for _, src in idx]
        fc.keyframe_points.clear()
        fc.keyframe_points.add(len(idx))
        fc.keyframe_points.foreach_set("co", co)
        for kp in fc.keyframe_points:
            kp.interpolation = "BEZIER"
            kp.handle_left_type = kp.handle_right_type = "AUTO_CLAMPED"
        for m in [m for m in fc.modifiers if m.type == "STEPPED"]:
            fc.modifiers.remove(m)
        if s.step > 1:
            m = fc.modifiers.new("STEPPED")
            m.frame_step = s.step
            m.frame_offset = start
        fc.update()
    return new


def is_stylized(action):
    return action is not None and action.get(RAW_KEY) is not None


def new_take(obj, label="Take"):
    """Assign a fresh, empty, protected action so the next recording lands in its own take."""
    n = 1
    while bpy.data.actions.get(f"{obj.name}_{label}_{n:02d}"):
        n += 1
    act = bpy.data.actions.new(f"{obj.name}_{label}_{n:02d}")
    act.use_fake_user = True
    if obj.animation_data is None:
        obj.animation_data_create()
    obj.animation_data.action = act
    return act


def show_raw(obj):
    raw = raw_action(obj)
    if raw is not None:
        _assign(obj, raw)


def show_stylized(obj):
    raw = raw_action(obj)
    styl = bpy.data.actions.get(raw.name + SUFFIX) if raw else None
    if styl is not None:
        _assign(obj, styl)
    return styl


# --- Blender glue -----------------------------------------------------------

class AuteurPerfSettings(bpy.types.PropertyGroup):
    smooth: bpy.props.FloatProperty(
        name="Smooth", description="Remove capture jitter (Gaussian sigma in frames)",
        default=1.5, min=0.0, soft_max=6.0)
    exaggerate: bpy.props.FloatProperty(
        name="Exaggerate", description="Push poses further from the clip average",
        default=1.0, min=0.0, soft_min=0.5, soft_max=2.0)
    pose_to_pose: bpy.props.BoolProperty(
        name="Pose to Pose", description="Keep only key poses (where the body settles) and ease between them",
        default=False)
    pose_spacing: bpy.props.IntProperty(
        name="Pose Spacing", description="Minimum frames between key poses", default=8, min=2, soft_max=30)
    hold: bpy.props.IntProperty(
        name="Hold", description="Frames to hold each key pose before moving on", default=2, min=0, soft_max=12)
    step: bpy.props.IntProperty(
        name="On", description="Animate on 1s, 2s, 3s... (Stepped F-Modifier)", default=2, min=1, max=6)


def _anim_obj(context):
    obj = context.active_object
    return obj if obj and obj.animation_data and obj.animation_data.action else None


class AUTEUR_OT_stylize(bpy.types.Operator):
    bl_idname = "auteur.stylize"
    bl_label = "Stylize Performance"
    bl_description = "Rebuild the stylized take from the raw capture with the current settings"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _anim_obj(context) is not None

    def execute(self, context):
        try:
            new = stylize(context.active_object)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Stylized → {new.name}")
        return {"FINISHED"}


class AUTEUR_OT_new_take(bpy.types.Operator):
    bl_idname = "auteur.new_take"
    bl_label = "New Take"
    bl_description = "Start a fresh, protected action for the next recording (never record into a stylized take)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == "ARMATURE"

    def execute(self, context):
        act = new_take(context.active_object)
        self.report({"INFO"}, f"Recording goes to {act.name}")
        return {"FINISHED"}


class AUTEUR_OT_show_raw(bpy.types.Operator):
    bl_idname = "auteur.show_raw"
    bl_label = "Raw"
    bl_description = "Play the untouched capture"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _anim_obj(context) is not None

    def execute(self, context):
        show_raw(context.active_object)
        return {"FINISHED"}


class AUTEUR_OT_show_stylized(bpy.types.Operator):
    bl_idname = "auteur.show_stylized"
    bl_label = "Stylized"
    bl_description = "Play the stylized take"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _anim_obj(context) is not None

    def execute(self, context):
        if show_stylized(context.active_object) is None:
            self.report({"WARNING"}, "No stylized take yet")
            return {"CANCELLED"}
        return {"FINISHED"}


classes = (AuteurPerfSettings, AUTEUR_OT_new_take, AUTEUR_OT_stylize, AUTEUR_OT_show_raw, AUTEUR_OT_show_stylized)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.auteur_perf = bpy.props.PointerProperty(type=AuteurPerfSettings)


def unregister():
    del bpy.types.Object.auteur_perf
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
