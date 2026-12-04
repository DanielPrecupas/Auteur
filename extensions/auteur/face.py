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


def bake_take(gui, t, curves, start_frame=None, mirror=False):
    """t: seconds from 0 (increasing); curves: {ARKit name: values}. Returns (take, frames, keyed)."""
    scene = bpy.context.scene
    fps = scene.render.fps / scene.render.fps_base
    start = scene.frame_start if start_frame is None else start_frame
    n = int(np.floor(t[-1] * fps)) + 1
    frames_t = np.arange(n) / fps
    targets = board_targets({k: np.interp(frames_t, t, v) for k, v in curves.items()}, mirror)

    take = performance.new_take(gui)
    take.name = take.name.replace("_Take_", "_FaceTake_")
    keyed = []
    for (ctrl, axis), values in targets.items():
        pb = gui.pose.bones.get("CTRL_" + ctrl)
        if pb is None:
            continue
        lo, hi = _limits(pb, axis)
        values = np.clip(values, lo, hi)
        idx = AXES.index(axis)
        pb.keyframe_insert("location", index=idx, frame=start)
        path_ = pb.path_from_id("location")
        fc = next(f for f in performance.action_fcurves(gui, take)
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
        keyed.append(pb.name)
    if scene.frame_end < start + n - 1:
        scene.frame_end = start + n - 1
    return take, n, sorted(set(keyed))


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


live = _Live()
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
    ad = gui.animation_data
    live.saved_action = ad.action.name if ad and ad.action else None
    if ad:
        ad.action = None  # a playing take would fight the live pose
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
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)


def start_record():
    live.recording, live.samples = True, []
    live.rec_start_frame = bpy.context.scene.frame_current


def stop_record():
    """Bake what was recorded into a new face take. Returns (take, frames, keyed) or None."""
    live.recording = False
    samples, live.samples = live.samples, []
    gui = bpy.data.objects.get(live.gui)
    if gui is None or len(samples) < 2:
        return None
    stamps = np.array([s[0] for s in samples])
    arrival = np.array([s[1] for s in samples])
    t = stamps if np.all(np.isfinite(stamps)) and np.all(np.diff(stamps) > 0) else arrival
    t = t - t[0]
    vals = np.array([s[2] for s in samples])
    curves = {name: vals[:, i] for i, name in enumerate(LLF_ORDER) if name in ARKIT_TO_BOARD}
    result = bake_take(gui, t, curves, live.rec_start_frame, live.mirror)
    live.saved_action = result[0].name
    gui.animation_data.action = None  # keep previewing live; the take is saved
    return result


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
        p = parse_llf_packet(data)
        if p is None:
            continue
        now = time.perf_counter()
        latest, live.last_packet = p, now
        live.packets += 1
        if live.recording:
            live.samples.append((p[0] if p[0] is not None else float("nan"), now, p[1]))
    gui = bpy.data.objects.get(live.gui)
    if gui is None:
        stop_live()
        return None
    if latest is not None:
        apply_values(gui, latest[1], live.mirror)
    if live.packets % 15 == 0:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == "VIEW_3D":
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
        result = stop_record()
        if result is None:
            self.report({"WARNING"}, "Nothing recorded — is the iPhone streaming?")
            return {"CANCELLED"}
        take, n, keyed = result
        self.report({"INFO"}, f"{take.name}: {n} frames on {len(keyed)} face controls")
        return {"FINISHED"}


class AuteurFaceSettings(bpy.types.PropertyGroup):
    port: bpy.props.IntProperty(name="Port", default=DEFAULT_PORT, min=1024, max=65535,
                                description="UDP port set as the target in Live Link Face")
    mirror: bpy.props.BoolProperty(name="Mirror", default=False,
                                   description="Swap left and right (if the face comes out mirrored)")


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


classes = (AuteurFaceSettings, AUTEUR_OT_import_face, AUTEUR_OT_face_live, AUTEUR_OT_face_record)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.auteur_face = bpy.props.PointerProperty(type=AuteurFaceSettings)


def unregister():
    stop_live()
    del bpy.types.Scene.auteur_face
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
