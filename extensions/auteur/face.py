"""Face capture: Live Link Face (iPhone, ARKit 52) -> MetaHuman face board.

Two ways in: a recorded CSV, or the app's live UDP stream (preview + record).
The take lands as keys on the face-board GUI controls (CTRL_*), the same controls an
animator would key, so Character DNA's RigLogic drives the face and every Auteur
performance pass (smooth, exaggerate, step, pose-to-pose) works on the face too.

Directions were measured on Epic's Ada rig (character faces -Y, its left is +X).
"""
import csv
import re
import socket
import struct
import time

import bpy
import numpy as np

from . import performance
from .mh_controls import MH_STREAM_ORDER

# Live Link Face (MetaHuman mode) sends these pinned at 1.0 on every frame: a permanent sneer.
MH_STREAM_IGNORE = {"noseWrinkleUpperL", "noseWrinkleUpperR"}

# Value order of the live stream and of the CSV columns after Timecode,BlendShapeCount.
LLF_ORDER = (
    "EyeBlinkLeft EyeLookDownLeft EyeLookInLeft EyeLookOutLeft EyeLookUpLeft EyeSquintLeft EyeWideLeft "
    "EyeBlinkRight EyeLookDownRight EyeLookInRight EyeLookOutRight EyeLookUpRight EyeSquintRight EyeWideRight "
    "JawForward JawRight JawLeft JawOpen MouthClose MouthFunnel MouthPucker MouthRight MouthLeft "
    "MouthSmileLeft MouthSmileRight MouthFrownLeft MouthFrownRight MouthDimpleLeft MouthDimpleRight "
    "MouthStretchLeft MouthStretchRight MouthRollLower MouthRollUpper MouthShrugLower MouthShrugUpper "
    "MouthPressLeft MouthPressRight MouthLowerDownLeft MouthLowerDownRight MouthUpperUpLeft MouthUpperUpRight "
    "BrowDownLeft BrowDownRight BrowInnerUp BrowOuterUpLeft BrowOuterUpRight CheekPuff CheekSquintLeft "
    "CheekSquintRight NoseSneerLeft NoseSneerRight TongueOut HeadYaw HeadPitch HeadRoll "
    "LeftEyeYaw LeftEyePitch LeftEyeRoll RightEyeYaw RightEyePitch RightEyeRoll").split()
DEFAULT_PORT = 11111  # Live Link Face default

# ARKit curve -> [(face-board control, axis, weight)]. Contributions to one control add up.
ARKIT_TO_BOARD = {
    "EyeBlinkLeft": [("L_eye_blink", "y", 1.0)],
    "EyeBlinkRight": [("R_eye_blink", "y", 1.0)],
    "EyeWideLeft": [("L_eye_blink", "y", -1.0)],
    "EyeWideRight": [("R_eye_blink", "y", -1.0)],
    "EyeSquintLeft": [("L_eye_squintInner", "y", 1.0)],
    "EyeSquintRight": [("R_eye_squintInner", "y", 1.0)],
    "EyeLookUpLeft": [("L_eye", "y", 1.0)],
    "EyeLookUpRight": [("R_eye", "y", 1.0)],
    "EyeLookDownLeft": [("L_eye", "y", -1.0)],
    "EyeLookDownRight": [("R_eye", "y", -1.0)],
    # Board x=+1 turns both eyes toward the character's left (+X).
    "EyeLookOutLeft": [("L_eye", "x", 1.0)],
    "EyeLookInLeft": [("L_eye", "x", -1.0)],
    "EyeLookInRight": [("R_eye", "x", 1.0)],
    "EyeLookOutRight": [("R_eye", "x", -1.0)],
    "CheekSquintLeft": [("L_eye_cheekRaise", "y", 1.0)],
    "CheekSquintRight": [("R_eye_cheekRaise", "y", 1.0)],
    "BrowDownLeft": [("L_brow_down", "y", 1.0), ("L_brow_lateral", "y", 1.0)],
    "BrowDownRight": [("R_brow_down", "y", 1.0), ("R_brow_lateral", "y", 1.0)],
    "BrowInnerUp": [("L_brow_raiseIn", "y", 1.0), ("R_brow_raiseIn", "y", 1.0)],
    "BrowOuterUpLeft": [("L_brow_raiseOut", "y", 1.0)],
    "BrowOuterUpRight": [("R_brow_raiseOut", "y", 1.0)],
    "NoseSneerLeft": [("L_nose", "y", 1.0)],
    "NoseSneerRight": [("R_nose", "y", 1.0)],
    "JawOpen": [("C_jaw", "y", 1.0)],
    # Board jaw x=+1 moves the jaw to the character's right; mouth x=+1 to its left.
    "JawLeft": [("C_jaw", "x", -1.0)],
    "JawRight": [("C_jaw", "x", 1.0)],
    "JawForward": [("C_jaw_fwdBack", "y", -1.0)],
    "MouthLeft": [("C_mouth", "x", 1.0)],
    "MouthRight": [("C_mouth", "x", -1.0)],
    "MouthClose": [(f"{s}_mouth_lipsTogether{u}", "y", 1.0) for s in "LR" for u in "UD"],
    "MouthFunnel": [(f"{s}_mouth_funnel{u}", "y", 1.0) for s in "LR" for u in "UD"],
    "MouthPucker": [(f"{s}_mouth_purse{u}", "y", 1.0) for s in "LR" for u in "UD"]
                   + [(f"{s}_mouth_towards{u}", "y", 0.5) for s in "LR" for u in "UD"],
    "MouthSmileLeft": [("L_mouth_cornerPull", "y", 1.0)],
    "MouthSmileRight": [("R_mouth_cornerPull", "y", 1.0)],
    "MouthFrownLeft": [("L_mouth_cornerDepress", "y", 1.0)],
    "MouthFrownRight": [("R_mouth_cornerDepress", "y", 1.0)],
    "MouthDimpleLeft": [("L_mouth_dimple", "y", 1.0)],
    "MouthDimpleRight": [("R_mouth_dimple", "y", 1.0)],
    "MouthStretchLeft": [("L_mouth_stretch", "y", 1.0)],
    "MouthStretchRight": [("R_mouth_stretch", "y", 1.0)],
    "MouthRollLower": [("L_mouth_lipsRollD", "y", 1.0), ("R_mouth_lipsRollD", "y", 1.0)],
    "MouthRollUpper": [("L_mouth_lipsRollU", "y", 1.0), ("R_mouth_lipsRollU", "y", 1.0)],
    "MouthShrugLower": [("L_jaw_ChinRaiseD", "y", 1.0), ("R_jaw_ChinRaiseD", "y", 1.0)],
    "MouthShrugUpper": [("L_jaw_ChinRaiseU", "y", 1.0), ("R_jaw_ChinRaiseU", "y", 1.0)],
    "MouthPressLeft": [("L_mouth_lipsPressU", "y", 1.0), ("L_mouth_lipsPressD", "y", 1.0)],
    "MouthPressRight": [("R_mouth_lipsPressU", "y", 1.0), ("R_mouth_lipsPressD", "y", 1.0)],
    "MouthLowerDownLeft": [("L_mouth_lowerLipDepress", "y", 1.0)],
    "MouthLowerDownRight": [("R_mouth_lowerLipDepress", "y", 1.0)],
    "MouthUpperUpLeft": [("L_mouth_upperLipRaise", "y", 1.0)],
    "MouthUpperUpRight": [("R_mouth_upperLipRaise", "y", 1.0)],
    "CheekPuff": [("L_mouth_suckBlow", "y", 1.0), ("R_mouth_suckBlow", "y", 1.0)],
    "TongueOut": [("C_tongue_inOut", "y", -1.0)],
}
AXES = "xyz"
_TC = re.compile(r"^(\d+):(\d+):(\d+)[:;](\d+)(?:\.(\d+))?$")


def is_face_board(obj):
    return obj is not None and obj.type == "ARMATURE" and "CTRL_C_jaw" in obj.pose.bones


def _mirror_name(name):
    if name.endswith("Left"):
        return name[:-4] + "Right"
    if name.endswith("Right"):
        return name[:-5] + "Left"
    return name


def read_llf_csv(path):
    """Returns (seconds from first row, {curve: values}). Timecode is HH:MM:SS:FF.sub."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    header, rows = [h.strip() for h in rows[0]], [r for r in rows[1:] if r and r[0].strip()]
    if not rows:
        raise RuntimeError("CSV has no frames")
    tcs = []
    for r in rows:
        m = _TC.match(r[0].strip())
        if not m:
            raise RuntimeError(f"Not a Live Link Face CSV (bad timecode {r[0]!r})")
        hh, mm, ss, ff = (int(g) for g in m.groups()[:4])
        sub = float("0." + m.group(5)) if m.group(5) else 0.0
        tcs.append((hh * 3600 + mm * 60 + ss, ff + sub))
    max_ff = max(int(ff) for _, ff in tcs)
    tc_fps = 60 if max_ff >= 30 else 30  # Live Link Face timecode runs at 30 or 60
    t = np.array([s + ff / tc_fps for s, ff in tcs])
    t -= t[0]
    curves = {}
    for i, name in enumerate(header):
        if name in ARKIT_TO_BOARD:
            curves[name] = np.array([float(r[i]) for r in rows])
    if not curves:
        raise RuntimeError("No ARKit blendshape columns found")
    return t, curves


def board_targets(curves, mirror=False):
    """{(control, axis): values} summed from ARKit curves."""
    out = {}
    for name, values in curves.items():
        for ctrl, axis, w in ARKIT_TO_BOARD[_mirror_name(name) if mirror else name]:
            key = (ctrl, axis)
            out[key] = out.get(key, 0.0) + w * values
    return out


def _limits(pb, axis):
    lim = next((c for c in pb.constraints if c.type == "LIMIT_LOCATION"), None)
    if lim is None:
        return -1.0, 1.0
    return getattr(lim, "min_" + axis), getattr(lim, "max_" + axis)


def import_take(gui, path, start_frame=None, mirror=False):
    """Bake a Live Link Face CSV onto the face board as a new protected take."""
    t, curves = read_llf_csv(path)
    return bake_take(gui, t, curves, start_frame, mirror)


def _frame_times(t):
    scene = bpy.context.scene
    fps = scene.render.fps / scene.render.fps_base
    n = int(np.floor(t[-1] * fps)) + 1
    return n, np.arange(n) / fps


def bake_take(gui, t, curves, start_frame=None, mirror=False):
    """t: seconds from 0 (increasing); curves: {ARKit name: values}. Returns (take, frames, keyed)."""
    n, frames_t = _frame_times(t)
    targets = board_targets({k: np.interp(frames_t, t, v) for k, v in curves.items()}, mirror)
    return bake_board(gui, targets, n, start_frame)


def bake_board(gui, targets, n, start_frame=None):
    """targets: {(control, axis): n per-frame values} -> new protected face take."""
    scene = bpy.context.scene
    start = scene.frame_start if start_frame is None else start_frame
    take = performance.new_take(gui, "FaceTake")
    keyed = []
    for (ctrl, axis), values in targets.items():
        pb = gui.pose.bones.get("CTRL_" + ctrl)
        if pb is None:
            continue
        lo, hi = _limits(pb, axis)
        values = np.clip(values, lo, hi)
        idx = AXES.index(axis)
        _key_curve(gui, take, pb, "location", idx, start, values)
        keyed.append(pb.name)
    if scene.frame_end < start + n - 1:
        scene.frame_end = start + n - 1
    return take, n, sorted(set(keyed))


def _key_curve(obj, take, pb, prop, idx, start, values):
    """Replace the take's curve for ``pb.prop[idx]`` with one linear key per frame."""
    n = len(values)
    pb.keyframe_insert(prop, index=idx, frame=start)
    path_ = pb.path_from_id(prop)
    fc = next(f for f in performance.action_fcurves(obj, take)
              if f.data_path == path_ and f.array_index == idx)
    co = np.empty(2 * n)
    co[0::2] = start + np.arange(n)
    co[1::2] = values
    fc.keyframe_points.clear()
    fc.keyframe_points.add(n)
    fc.keyframe_points.foreach_set("co", co)
    fc.keyframe_points.foreach_set("interpolation", [bpy.types.Keyframe.bl_rna.properties["interpolation"]
                                                     .enum_items["LINEAR"].value] * n)
    fc.update()


# --- head rotation (Live Link Face MetaHuman mode) ---------------------------------
# The stream's trailing floats: head yaw, roll, pitch in degrees (see head_euler),
# then head position (unused). Spread over the neck
# so it bends instead of hinging at the skull.
HEAD_CHAIN = (("neck_01", 0.25), ("neck_02", 0.25), ("head", 0.5))
HEAD_TAKE_KEY = "auteur_head_take"


def head_euler(pyr, zero, mirror=False):
    """Stream head (yaw, roll, pitch) degrees relative to ``zero`` -> armature-space XYZ radians.

    Order measured live (turn / tilt / nod, one at a time): channel 0 follows a head turn,
    channel 1 a tilt, channel 2 a nod (it rests ~-15..-20 with the phone below the face,
    so looking up reads negative). Yaw: turning left reads positive; roll: right ear down
    is positive (both checked live).
    The rig faces -Y with Z up: looking up is -X, turning left is +Z, right ear down is -Y.
    """
    y, r, p = np.radians(np.asarray(pyr, dtype=float) - np.asarray(zero, dtype=float))
    if mirror:
        y, r = -y, -r
    return p, -r, y


def head_quats(rig, euler):
    """[(pose bone, local quaternion)] that together turn the head by ``euler``."""
    from mathutils import Euler
    out = []
    for name, w in HEAD_CHAIN:
        pb = rig.pose.bones.get(name)
        if pb is not None:
            rest = pb.bone.matrix_local.to_quaternion()
            out.append((pb, rest.inverted() @ Euler([w * a for a in euler]).to_quaternion() @ rest))
    return out


def apply_head(rig, euler):
    for pb, q in head_quats(rig, euler):
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = q


def bake_head(rig, t, pyr, zero, mirror=False, start_frame=None):
    """Bake (n, 3) head pitch/yaw/roll samples at times ``t`` into a new head take."""
    n, frames_t = _frame_times(t)
    start = bpy.context.scene.frame_start if start_frame is None else start_frame
    per = np.stack([np.interp(frames_t, t, pyr[:, i]) for i in range(3)], axis=1)
    frames = [head_quats(rig, head_euler(p, zero, mirror)) for p in per]
    take = performance.new_take(rig, "HeadTake")
    for k, (pb, _) in enumerate(frames[0]):
        q = np.array([tuple(f[k][1]) for f in frames])  # head turns stay < 180°, so w > 0: no flips
        for idx in range(4):
            _key_curve(rig, take, pb, "rotation_quaternion", idx, start, q[:, idx])
    return take


def head_rig(gui):
    inst = cdna_instance(gui)
    return getattr(inst, "head_rig", None) if inst is not None else None


def _attach_head(gui):
    """Find the head rig for live head turns. Retried while live: Character DNA may be
    enabled (or its rig set up) after Start Live."""
    rig = head_rig(gui)
    if rig is None:
        return None
    live.rig = rig.name
    if rig.animation_data and rig.animation_data.action:
        live.rig_saved_action = rig.animation_data.action.name
        rig.animation_data.action = None  # a head take would fight the live turns
    return rig


def reset_head(rig):
    for name, _ in HEAD_CHAIN:
        pb = rig.pose.bones.get(name)
        if pb is not None:
            pb.rotation_quaternion = (1, 0, 0, 0)


# --- live stream --------------------------------------------------------------

def parse_llf_packet(data):
    """Live Link Face UDP packet -> (seconds or None, 61 values) or None.

    Layout: version, device id, subject name, frame time (!if2i: frame, subframe,
    rate numerator, denominator), count byte (61), 61 big-endian floats. Parsed from the
    end, so the variable-length header doesn't matter.
    """
    n = len(LLF_ORDER)
    tail = 16 + 1 + 4 * n
    if len(data) < tail + 4 or data[-(4 * n + 1)] != n:
        return None
    values = struct.unpack(f"!{n}f", data[-4 * n:])
    frame, sub, num, den = struct.unpack("!if2i", data[-tail:-(4 * n + 1)])
    t = (frame + sub) * den / num if num > 0 and den > 0 else None
    return t, values


def parse_mh_packet(data):
    """Live Link Face MetaHuman-mode packet -> (seconds or None, 251 raw values 0..1, head) or None.

    Layout (little-endian, reverse-engineered from the app): u16 version, u16 id length,
    device id, frame time (<ifii: frame, subframe, rate num, den), u16 count, count x u16
    (value * 65535), then 6 floats: head pitch, yaw, roll (degrees), head position.
    ``head`` is the (pitch, yaw, roll) array, or None if the packet has no trailer.
    """
    if len(data) < 4:
        return None
    id_len = struct.unpack_from("<H", data, 2)[0]
    off = 4 + id_len
    if len(data) < off + 18:
        return None
    frame, sub, num, den = struct.unpack_from("<ifii", data, off)
    count = struct.unpack_from("<H", data, off + 16)[0]
    if count != len(MH_STREAM_ORDER) or len(data) < off + 18 + 2 * count:
        return None
    raw = np.frombuffer(data, dtype="<u2", count=count, offset=off + 18) / 65535.0
    t = (frame + sub) * den / num if num > 0 and den > 0 else None
    tail = off + 18 + 2 * count
    head = np.array(struct.unpack_from("<3f", data, tail)) if len(data) >= tail + 12 else None
    return t, raw, head


def parse_packet(data):
    """-> ("mh" | "arkit", seconds or None, values, head pitch/yaw/roll or None) or None."""
    p = parse_mh_packet(data)
    if p is not None:
        return ("mh",) + p
    p = parse_llf_packet(data)
    return None if p is None else ("arkit",) + p + (None,)


# --- MetaHuman raw stream via Character DNA's RigLogic -------------------------------

def cdna_instance(gui):
    """Character DNA rig instance whose face board is ``gui`` (None if not available)."""
    props = getattr(bpy.context.scene, "character_dna", None)
    for inst in getattr(props, "rig_instance_list", ()):
        if inst.face_board == gui:
            return inst
    return None


def mh_mirror_name(name):
    """Left/right counterpart of a MetaHuman raw control (eyeLookLeftL <-> eyeLookRightR)."""
    name = re.sub("Left|Right", lambda m: "Right" if m.group() == "Left" else "Left", name)
    return re.sub(r"([LR])((?:Ph\d)?)$", lambda m: ("R" if m.group(1) == "L" else "L") + m.group(2), name)


class MHSolver:
    """Raw MetaHuman controls -> face-board GUI values with the character's own RigLogic.

    ``mirror``: the character acts as your mirror image (your left smile is her right).
    """

    def __init__(self, inst, mirror=False):
        if not inst.head_initialized:
            inst.head_initialize()
        self.inst, self.mirror = inst, mirror
        self.hi, self.hm, reader = inst.head_instance, inst.head_manager, inst.head_dna_reader
        if self.hi is None or self.hm is None or reader is None:
            raise RuntimeError("Character DNA head rig isn't initialized")
        index = {reader.getRawControlName(i).split(".", 1)[-1]: i for i in range(reader.getRawControlCount())}
        target = mh_mirror_name if mirror else (lambda n: n)
        self.pairs = [(s, index[target(n)]) for s, n in enumerate(MH_STREAM_ORDER)
                      if target(n) in index and n not in MH_STREAM_IGNORE]
        self.gui_names = [reader.getGUIControlName(i) for i in range(reader.getGUIControlCount())]

    def solve(self, raw):
        # Character DNA swaps its RigLogic instance at runtime (re-sync, undo, append):
        # fetch it fresh every frame instead of holding a wrapper that may be destroyed.
        self.hi, self.hm = self.inst.head_instance, self.inst.head_manager
        if self.hi is None or getattr(self.hi, "_instance", True) is None or self.hm is None:
            raise RuntimeError("Character DNA head rig isn't initialized")
        for s, r in self.pairs:
            self.hi.setRawControl(r, float(raw[s]))
        self.hm.mapRawToGUIControls(self.hi)
        return self.hi.getGUIControlValues()

    def apply(self, gui, raw):
        """Live: pose the face board; Character DNA re-evaluates the head on depsgraph update.

        Writes the solved values straight onto the bones. (Character DNA's
        apply_gui_controls_to_face_board re-reads ``head_instance``, which re-syncs the
        instance *from* the board first, so it would just write the old pose back.)
        """
        vals = self.solve(raw)
        if getattr(self, "_plan_for", None) != gui.name:
            plan = []
            for i, name in enumerate(self.gui_names):
                bone, _, attr = name.partition(".")
                pb = gui.pose.bones.get(bone)
                if pb is not None and attr in ("tx", "ty", "tz"):
                    plan.append((i, pb, AXES.index(attr[1]), *_limits(pb, attr[1])))
            self._plan, self._plan_for = plan, gui.name
        for i, pb, idx, lo, hi in self._plan:
            v = min(hi, max(lo, vals[i]))
            if pb.location[idx] != v:
                pb.location[idx] = v

    def targets(self, raw_frames):
        """(n, 251) raw per frame -> {(control, axis): n values} for bake_board."""
        vals = np.array([self.solve(r) for r in raw_frames])
        out = {}
        for i, name in enumerate(self.gui_names):
            bone, _, attr = name.partition(".")
            if bone.startswith("CTRL_") and attr in ("tx", "ty", "tz"):
                out[(bone[5:], attr[1])] = vals[:, i]
        return out


def bake_mh_take(gui, solver, t, raw, start_frame=None):
    n, frames_t = _frame_times(t)
    frames = np.stack([np.interp(frames_t, t, raw[:, i]) for i in range(raw.shape[1])], axis=1)
    return bake_board(gui, solver.targets(frames), n, start_frame)


class _Live:
    sock = None
    gui = ""
    port = DEFAULT_PORT
    mirror = False
    saved_action = None
    recording = False
    samples = []
    packets = 0
    last_packet = 0.0
    rec_start_frame = None
    mode = None  # "mh" (MetaHuman raw controls) or "arkit" (52 blendshapes)
    solver = None
    error = ""
    preview_fps = 0.0
    fps_count = 0
    fps_t0 = 0.0
    rig = ""  # Character DNA head rig the head rotation goes to ("" if none)
    rig_saved_action = None
    head_zero = None  # (pitch, yaw, roll) treated as "looking straight ahead"
    rec_head_zero = None
    paused_lineart = []  # [(object, modifier)] hidden in the viewport while live


def _pause_lineart():
    """Line Art re-traces the whole scene on every pose change (~0.4 s on a MetaHuman
    head), which drops the live preview to a few fps. Hide it in the viewport while
    live; renders are unaffected (show_render is left alone)."""
    live.paused_lineart = []
    for obj in bpy.context.scene.objects:
        for mod in getattr(obj, "modifiers", ()):
            if mod.type == "LINEART" and mod.show_viewport:
                mod.show_viewport = False
                live.paused_lineart.append((obj.name, mod.name))


def _restore_lineart():
    for obj_name, mod_name in live.paused_lineart:
        obj = bpy.data.objects.get(obj_name)
        mod = obj.modifiers.get(mod_name) if obj else None
        if mod is not None:
            mod.show_viewport = True
    live.paused_lineart = []


live = _Live()


def head_enabled():
    s = getattr(bpy.context.scene, "auteur_face", None)
    return s is None or s.head
_compiled = {}


def _compile(mirror):
    """[(control, axis, [(value index, weight)])] for fast per-packet posing."""
    if mirror in _compiled:
        return _compiled[mirror]
    acc = {}
    for name, targets in ARKIT_TO_BOARD.items():
        src = LLF_ORDER.index(_mirror_name(name) if mirror else name)
        for ctrl, axis, w in targets:
            acc.setdefault((ctrl, axis), []).append((src, w))
    _compiled[mirror] = [(c, a, v) for (c, a), v in acc.items()]
    return _compiled[mirror]


def apply_values(gui, values, mirror=False):
    for ctrl, axis, srcs in _compile(mirror):
        pb = gui.pose.bones.get("CTRL_" + ctrl)
        if pb is None:
            continue
        lo, hi = _limits(pb, axis)
        pb.location[AXES.index(axis)] = min(hi, max(lo, sum(values[i] * w for i, w in srcs)))


def is_live():
    return live.sock is not None


def receiving():
    return is_live() and time.perf_counter() - live.last_packet < 1.0


def start_live(gui, port=DEFAULT_PORT, mirror=False):
    stop_live()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", port))
    sock.setblocking(False)
    live.sock, live.gui, live.port, live.mirror = sock, gui.name, port, mirror
    live.packets, live.last_packet, live.recording, live.samples = 0, 0.0, False, []
    live.mode, live.solver, live.error = None, None, ""
    ad = gui.animation_data
    live.saved_action = ad.action.name if ad and ad.action else None
    if ad:
        ad.action = None  # a playing take would fight the live pose
    live.rig, live.head_zero, live.rig_saved_action = "", None, None
    _attach_head(gui)
    _pause_lineart()
    if not bpy.app.timers.is_registered(tick):
        bpy.app.timers.register(tick, first_interval=0.0)


def stop_live():
    if live.recording:
        stop_record()
    if live.sock is not None:
        live.sock.close()
        live.sock = None
        gui = bpy.data.objects.get(live.gui)
        if gui and live.saved_action and gui.animation_data and gui.animation_data.action is None:
            gui.animation_data.action = bpy.data.actions.get(live.saved_action)
        rig = bpy.data.objects.get(live.rig) if live.rig else None
        if rig is not None and live.rig_saved_action:
            if rig.animation_data is None:
                rig.animation_data_create()
            if rig.animation_data.action is None:
                performance._assign(rig, bpy.data.actions.get(live.rig_saved_action))
        _restore_lineart()
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)


def recenter_head():
    """Treat the next head pose from the iPhone as "looking straight ahead"."""
    live.head_zero = None


def _playback(play):
    """Start/stop timeline playback from code (works from buttons and timers)."""
    wm = bpy.context.window_manager
    win = bpy.context.window or (wm.windows[0] if wm.windows else None)
    if win is None:
        return
    with bpy.context.temp_override(window=win, screen=win.screen):
        playing = bool(bpy.context.screen and bpy.context.screen.is_animation_playing)
        if play and not playing:
            bpy.ops.screen.animation_play()
        elif not play and playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)


def start_record():
    """Record from the playhead, with the timeline running in real time: what you see moving is
    where the take lands, and live shot cuts drop exactly there."""
    from . import shots
    scene = bpy.context.scene
    shots.set_active_take(scene, None)  # keep the loaded take's cuts with it; the new take starts clean
    fps = scene.render.fps / scene.render.fps_base
    live.rec_saved = (scene.frame_end, scene.sync_mode)
    scene.frame_end = max(scene.frame_end, scene.frame_current + int(fps * 600))  # no loop mid-take
    scene.sync_mode = "FRAME_DROP"  # keep the playhead on the clock
    live.recording, live.samples = True, []
    live.rec_start_frame = scene.frame_current
    live.rec_start_time = time.perf_counter()
    live.rec_head_zero = live.head_zero
    _playback(True)


def stop_record():
    """Bake what was recorded into a new face take. Returns (take, frames, keyed) or None."""
    live.recording = False
    _playback(False)
    scene = bpy.context.scene
    saved = getattr(live, "rec_saved", None)
    if saved is not None:
        scene.frame_end, scene.sync_mode = saved
        live.rec_saved = None
    samples, live.samples = live.samples, []
    gui = bpy.data.objects.get(live.gui)
    mode = samples[-1][0] if samples else None
    samples = [s for s in samples if s[0] == mode]
    if gui is None or len(samples) < 2:
        return None
    stamps = np.array([s[1] for s in samples])
    arrival = np.array([s[2] for s in samples])
    t = stamps if np.all(np.isfinite(stamps)) and np.all(np.diff(stamps) > 0) else arrival
    t = t - t[0]
    vals = np.array([s[3] for s in samples])
    if mode == "mh":
        result = bake_mh_take(gui, _solver(gui), t, vals, live.rec_start_frame)
    else:
        curves = {name: vals[:, i] for i, name in enumerate(LLF_ORDER) if name in ARKIT_TO_BOARD}
        result = bake_take(gui, t, curves, live.rec_start_frame, live.mirror)
    live.saved_action = result[0].name
    gui.animation_data.action = None  # keep previewing live; the take is saved
    rig = bpy.data.objects.get(live.rig) if live.rig else None
    heads = [s[4] for s in samples]
    if (rig is not None and head_enabled() and all(h is not None for h in heads)):
        zero = live.rec_head_zero if live.rec_head_zero is not None else heads[0]
        head = bake_head(rig, t, np.array(heads), zero, live.mirror, live.rec_start_frame)
        result[0][HEAD_TAKE_KEY] = head.name
        live.rig_saved_action = head.name
        rig.animation_data.action = None
    from . import shots, stepping
    shots.set_active_take(scene, result[0], load=False)  # the cuts made while recording belong to it
    start, end = (int(round(v)) for v in result[0].frame_range)
    scene.frame_start, scene.frame_end = start, end
    stepping.apply(scene)  # the new take plays on the scene's cadence (on 2s...)
    return result


def _solver(gui):
    inst = cdna_instance(gui)
    if inst is None:
        raise RuntimeError("MetaHuman stream needs a Character DNA rig for this face board")
    s = live.solver
    try:
        same_board = s is not None and s.inst.face_board == gui
    except ReferenceError:
        same_board = False
    if not same_board or s.mirror != live.mirror:
        live.solver = s = MHSolver(inst, live.mirror)
    s.inst = inst  # the RNA handle goes stale across file loads / undo
    return s


def tick():
    if live.sock is None:
        return None
    latest = None
    while True:
        try:
            data = live.sock.recv(4096)
        except (BlockingIOError, ConnectionResetError):
            break
        except OSError:
            break
        p = parse_packet(data)
        if p is None:
            continue
        now = time.perf_counter()
        latest, live.last_packet, live.mode = p, now, p[0]
        live.packets += 1
        if live.recording:
            live.samples.append((p[0], p[1] if p[1] is not None else float("nan"), now, p[2], p[3]))
    gui = bpy.data.objects.get(live.gui)
    if gui is None:
        stop_live()
        return None
    from . import stepping
    if latest is not None and not stepping.hold_live(bpy.context.scene):  # on 2s: hold the pose
        try:
            if latest[0] == "mh":
                _solver(gui).apply(gui, latest[2])
            else:
                apply_values(gui, latest[2], live.mirror)
            rig = bpy.data.objects.get(live.rig) if live.rig else _attach_head(gui)
            if rig is not None and latest[3] is not None:
                if live.head_zero is None:
                    live.head_zero = np.array(latest[3])
                apply_head(rig, head_euler(latest[3], live.head_zero, live.mirror) if head_enabled()
                           else (0.0, 0.0, 0.0))
            # Evaluate now so Character DNA's handler deforms the head, then redraw:
            # the handler's own edits don't send a redraw, so the viewport froze.
            bpy.context.view_layer.update()
            live.error = ""
        except Exception as e:  # keep the stream alive; show the problem in the panel
            live.error = str(e)
        live.fps_count += 1
    now = time.perf_counter()
    if now - live.fps_t0 >= 1.0:
        live.preview_fps, live.fps_count, live.fps_t0 = live.fps_count / (now - live.fps_t0), 0, now
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type in ("VIEW_3D", "DOPESHEET_EDITOR", "PROPERTIES"):
                area.tag_redraw()
    return 1 / 60


def local_ip():
    """This PC's LAN address (UDP connect sends nothing)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class AUTEUR_OT_face_live(bpy.types.Operator):
    bl_idname = "auteur.face_live"
    bl_label = "Go Live"
    bl_description = "Receive the iPhone Live Link Face stream and drive the selected face board live"

    @classmethod
    def poll(cls, context):
        return is_live() or is_face_board(context.active_object)

    def execute(self, context):
        if is_live():
            stop_live()
            self.report({"INFO"}, "Face live stopped")
            return {"FINISHED"}
        s = context.scene.auteur_face
        try:
            start_live(context.active_object, s.port, s.mirror)
        except OSError as e:
            self.report({"ERROR"}, f"Can't listen on port {s.port}: {e}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Listening on {local_ip()}:{s.port}")
        return {"FINISHED"}


class AUTEUR_OT_face_record(bpy.types.Operator):
    bl_idname = "auteur.face_record"
    bl_label = "Record Face"
    bl_description = "Record the live face into a new take (click again to stop and save)"

    @classmethod
    def poll(cls, context):
        return is_live()

    def execute(self, context):
        if not live.recording:
            start_record()
            return {"FINISHED"}
        try:
            result = stop_record()
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        if result is None:
            self.report({"WARNING"}, "Nothing recorded — is the iPhone streaming?")
            return {"CANCELLED"}
        take, n, keyed = result
        self.report({"INFO"}, f"{take.name}: {n} frames on {len(keyed)} face controls")
        return {"FINISHED"}


def face_takes(gui):
    """Recorded/imported face takes for this face board, oldest first."""
    prefix = f"{gui.name}_FaceTake_"
    return sorted((a for a in bpy.data.actions if a.name.startswith(prefix) and not performance.is_stylized(a)),
                  key=lambda a: a.name)


def use_take(gui, action, play=False):
    """Put a take on the face board, fit the timeline to it, optionally play."""
    if is_live():
        stop_live()
    if gui.animation_data is None:
        gui.animation_data_create()
    performance._assign(gui, action)
    rig = head_rig(gui)
    if rig is not None:  # the take's head turns ride along (or the head goes neutral)
        head = bpy.data.actions.get(action.get(HEAD_TAKE_KEY, ""))
        if rig.animation_data is None:
            rig.animation_data_create()
        if head is not None:
            performance._assign(rig, head)
        else:
            rig.animation_data.action = None
            reset_head(rig)
    scene = bpy.context.scene
    from . import shots, stepping
    shots.set_active_take(scene, action)  # its own camera/light cuts come with it
    start, end = (int(round(v)) for v in action.frame_range)
    scene.frame_start, scene.frame_end = start, end
    if scene.auteur_acting.on:
        apply_acting(scene)  # the take plays with the film's acting style
    else:
        stepping.apply(scene)
    scene.frame_set(start)
    if play and bpy.context.screen and not bpy.context.screen.is_animation_playing:
        bpy.ops.screen.animation_play()


def apply_acting(scene=None):
    """Stylize (Acting on) or un-stylize the loaded take on every face board: the face and its
    head turns together. Returns how many boards changed."""
    scene = bpy.context.scene if scene is None else scene
    on = scene.auteur_acting.on
    n = 0
    for gui in [o for o in scene.objects if is_face_board(o)]:
        if gui.animation_data is None or gui.animation_data.action is None:
            continue  # live or nothing loaded
        rig = head_rig(gui)
        for obj in [gui] + ([rig] if rig and rig.animation_data and rig.animation_data.action else []):
            try:
                performance.stylize(obj, scene.auteur_acting) if on else performance.show_raw(obj)
            except RuntimeError as e:
                print("Auteur acting:", e)
        n += 1
    from . import stepping
    stepping.apply(scene)
    return n


class AUTEUR_OT_face_take(bpy.types.Operator):
    bl_idname = "auteur.face_take"
    bl_label = "Play Take"
    bl_description = "Put this take on the face board, fit the timeline to it and play"
    bl_options = {"REGISTER", "UNDO"}

    action: bpy.props.StringProperty()
    play: bpy.props.BoolProperty(default=True)

    def execute(self, context):
        gui = bpy.data.objects.get(live.gui) if is_live() else context.active_object
        action = bpy.data.actions.get(self.action)
        if not is_face_board(gui) or action is None:
            return {"CANCELLED"}
        use_take(gui, action, self.play)
        return {"FINISHED"}


def delete_take(gui, action):
    """Remove a take with everything made from it: head turns, stylized version, its cuts."""
    from . import shots
    scene = bpy.context.scene
    if shots.active_take(scene) == action:
        for m in shots.edit_markers(scene):
            scene.timeline_markers.remove(m)
        scene[shots.ACTIVE_TAKE] = ""
    styl = bpy.data.actions.get(action.name + performance.SUFFIX)
    head = bpy.data.actions.get(action.get(HEAD_TAKE_KEY, ""))
    ad = gui.animation_data
    if ad is not None and ad.action in (action, styl):
        ad.action = None
    rig = head_rig(gui)
    if rig is not None and rig.animation_data is not None and head is not None and rig.animation_data.action == head:
        rig.animation_data.action = None
        reset_head(rig)
    for a in (styl, head, action):
        if a is not None:
            bpy.data.actions.remove(a)


class AUTEUR_OT_face_delete_take(bpy.types.Operator):
    bl_idname = "auteur.face_delete_take"
    bl_label = "Delete Take"
    bl_description = "Delete this take, its head turns, its stylized version and its cuts (Ctrl+Z brings it back)"
    bl_options = {"REGISTER", "UNDO"}

    action: bpy.props.StringProperty()

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event, title=f"Delete {self.action}?",
                                                     confirm_text="Delete")

    def execute(self, context):
        action = bpy.data.actions.get(self.action)
        gui = bpy.data.objects.get(self.action.split("_FaceTake_")[0]) if action else None
        if action is None or gui is None:
            return {"CANCELLED"}
        delete_take(gui, action)
        self.report({"INFO"}, f"Deleted {self.action}")
        return {"FINISHED"}


class AuteurFaceSettings(bpy.types.PropertyGroup):
    port: bpy.props.IntProperty(name="Port", default=DEFAULT_PORT, min=1024, max=65535,
                                description="UDP port set as the target in Live Link Face")
    mirror: bpy.props.BoolProperty(
        name="Mirror Me", default=False, update=lambda self, ctx: setattr(live, "mirror", self.mirror),
        description="The character acts as your mirror image: your left smile and head turn come out on "
                    "her right, like looking in a mirror")
    head: bpy.props.BoolProperty(
        name="Head from iPhone", default=True,
        description="Turn the character's neck and head with the iPhone's head tracking. Turn off when "
                    "the phone is head-mounted (it then turns with you) or the body capture drives the head")


class AUTEUR_OT_face_center_head(bpy.types.Operator):
    bl_idname = "auteur.face_center_head"
    bl_label = "Center Head"
    bl_description = "Look straight at your target, then click: that pose becomes the character's straight-ahead"

    @classmethod
    def poll(cls, context):
        return is_live()

    def execute(self, context):
        recenter_head()
        return {"FINISHED"}


class AUTEUR_OT_import_face(bpy.types.Operator):
    bl_idname = "auteur.import_face"
    bl_label = "Import Live Link Face"
    bl_description = "Bake an iPhone Live Link Face CSV onto the selected MetaHuman face board as a new take"
    bl_options = {"REGISTER", "UNDO"}

    filepath: bpy.props.StringProperty(subtype="FILE_PATH")
    filter_glob: bpy.props.StringProperty(default="*.csv", options={"HIDDEN"})
    mirror: bpy.props.BoolProperty(
        name="Mirror", description="Swap left and right (if the face comes out mirrored)", default=False)
    use_current_frame: bpy.props.BoolProperty(
        name="Start at Current Frame", description="Otherwise the take starts at the scene start", default=False)

    @classmethod
    def poll(cls, context):
        return is_face_board(context.active_object)

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        start = context.scene.frame_current if self.use_current_frame else None
        try:
            take, n, keyed = import_take(context.active_object, self.filepath, start, self.mirror)
        except (RuntimeError, OSError, ValueError, IndexError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"{take.name}: {n} frames on {len(keyed)} face controls")
        return {"FINISHED"}


classes = (AuteurFaceSettings, AUTEUR_OT_import_face, AUTEUR_OT_face_live, AUTEUR_OT_face_record,
           AUTEUR_OT_face_take, AUTEUR_OT_face_center_head, AUTEUR_OT_face_delete_take)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.auteur_face = bpy.props.PointerProperty(type=AuteurFaceSettings)


def unregister():
    stop_live()
    del bpy.types.Scene.auteur_face
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
