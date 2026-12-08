"""Run inside Blender:
    blender --background --factory-startup --python-exit-code 1 --python tests/test_in_blender.py
"""
import math
import os
import random
import sys
import tempfile
import time

import json
import bpy
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "extensions"))
import auteur  # noqa: E402
from auteur import face, performance, style  # noqa: E402

FRAMES = 96


def make_rig():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, FRAMES
    arm = bpy.data.armatures.new("Rig")
    obj = bpy.data.objects.new("Rig", arm)
    scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    for name, head in (("hips", (0, 0, 1)), ("arm", (0, 0, 1.5))):
        b = arm.edit_bones.new(name)
        b.head, b.tail = head, (head[0], head[1], head[2] + 0.3)
    bpy.ops.object.mode_set(mode="POSE")
    rnd = random.Random(1)
    for f in range(1, FRAMES + 1):
        t = f / FRAMES * 2 * math.pi
        for pb in obj.pose.bones:
            pb.location = (math.sin(t) + rnd.uniform(-0.05, 0.05), 0, 0)
            ang = 0.6 * math.sin(2 * t) + rnd.uniform(-0.05, 0.05)
            pb.rotation_quaternion = (math.cos(ang / 2), math.sin(ang / 2), 0, 0)
            pb.keyframe_insert("location", frame=f)
            pb.keyframe_insert("rotation_quaternion", frame=f)
    bpy.ops.object.mode_set(mode="OBJECT")
    return obj


def curve(obj, path, idx):
    for fc in performance.action_fcurves(obj, obj.animation_data.action):
        if fc.data_path == path and fc.array_index == idx:
            return np.array([fc.evaluate(f) for f in range(1, FRAMES + 1)])
    raise KeyError(path)


LOC = 'pose.bones["arm"].location'
QUAT = 'pose.bones["arm"].rotation_quaternion'


def settings(obj, **kw):
    s = bpy.context.scene.auteur_acting
    s.smooth, s.exaggerate, s.pose_to_pose = 0.0, 1.0, False
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_raw_untouched_and_reapply_idempotent():
    obj = make_rig()
    raw = obj.animation_data.action
    before = curve(obj, LOC, 0)
    settings(obj, smooth=2.0, exaggerate=1.3)
    performance.stylize(obj)
    first = curve(obj, LOC, 0)
    performance.stylize(obj)
    second = curve(obj, LOC, 0)
    assert obj.animation_data.action != raw
    assert raw.use_fake_user
    assert np.allclose(first, second)
    assert sum(a.name.endswith(".auteur") for a in bpy.data.actions) == 1
    performance.show_raw(obj)
    assert obj.animation_data.action == raw
    assert np.allclose(curve(obj, LOC, 0), before)


def test_smoothing_reduces_jitter():
    obj = make_rig()
    rough = np.abs(np.diff(curve(obj, LOC, 0), 2)).sum()
    settings(obj, smooth=2.0)
    performance.stylize(obj)
    smooth = np.abs(np.diff(curve(obj, LOC, 0), 2)).sum()
    assert smooth < rough * 0.5, (smooth, rough)


def test_exaggerate_scales_motion_and_keeps_quats_unit():
    obj = make_rig()
    std0 = curve(obj, LOC, 0).std()
    settings(obj, exaggerate=1.5)
    performance.stylize(obj)
    assert abs(curve(obj, LOC, 0).std() / std0 - 1.5) < 0.05
    q = np.stack([curve(obj, QUAT, i) for i in range(4)], 1)
    assert np.allclose(np.linalg.norm(q, axis=1), 1.0, atol=1e-4)


def test_animate_on_twos_holds_poses_everywhere_and_comes_back():
    from auteur import stepping
    obj = make_rig()
    scene = bpy.context.scene
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    scene.collection.objects.link(cam)
    cam.keyframe_insert("location", frame=1)
    cam.location.x = 5
    cam.keyframe_insert("location", frame=FRAMES)
    full = curve(obj, LOC, 0)
    scene.auteur_step.on = "3"
    fcs = list(performance.action_fcurves(obj, obj.animation_data.action))
    assert fcs and all(sum(m.name == stepping.MOD_NAME and m.frame_step == 3 for m in fc.modifiers) == 1
                       for fc in fcs)
    held = curve(obj, LOC, 0)
    assert np.allclose(held[0:3], held[0]) and np.allclose(held[3:6], held[3])  # each pose held 3 frames
    assert np.allclose(held[::3], full[::3])  # ...and they are the real poses
    scene.frame_set(1)
    x1 = cam.matrix_world.translation.x
    scene.frame_set(2)
    assert cam.matrix_world.translation.x > x1  # the camera still glides
    scene.auteur_step.cameras = True
    scene.frame_set(1)
    scene.frame_set(2)
    assert cam.matrix_world.translation.x == x1  # unless asked
    stepping.apply(scene)  # idempotent: still one modifier per curve
    assert all(sum(m.type == "STEPPED" for m in fc.modifiers) == 1 for fc in fcs)
    performance.stylize(obj)  # a stylized take picks up the cadence too
    styl = list(performance.action_fcurves(obj, obj.animation_data.action))
    assert all(any(m.name == stepping.MOD_NAME and m.frame_step == 3 for m in fc.modifiers) for fc in styl)
    scene.auteur_step.on = "1"
    assert np.allclose(curve(obj, LOC, 0), curve(obj, LOC, 0)) and not any(
        m.type == "STEPPED" for fc in styl for m in fc.modifiers)

    # Live mocap: on 2s, a pose shows only when a new 2-frame slot starts.
    scene.auteur_step.on = "2"
    stepping._live.slot = -1
    assert stepping.hold_live(scene) is False and stepping.hold_live(scene) is True


def test_pose_to_pose_reduces_keys_and_holds():
    obj = make_rig()
    settings(obj, smooth=2.0, pose_to_pose=True, pose_spacing=8, hold=3)
    performance.stylize(obj)
    fc = next(f for f in performance.action_fcurves(obj, obj.animation_data.action) if f.data_path == LOC)
    n = len(fc.keyframe_points)
    assert 2 < n < FRAMES / 3, n
    frames = [kp.co.x for kp in fc.keyframe_points]
    assert frames[0] == 1 and frames[-1] == FRAMES


def test_new_take_gives_fresh_protected_action():
    obj = make_rig()
    settings(obj)
    performance.stylize(obj)
    assert performance.is_stylized(obj.animation_data.action)
    take = performance.new_take(obj)
    assert obj.animation_data.action == take and take.use_fake_user
    assert not performance.is_stylized(take)
    try:
        performance.stylize(obj)
        raise AssertionError("stylizing an empty take should fail")
    except RuntimeError as e:
        assert "empty" in str(e)
    obj.pose.bones["arm"].keyframe_insert("location", frame=1)
    obj.pose.bones["arm"].location.x = 1.0
    obj.pose.bones["arm"].keyframe_insert("location", frame=10)
    performance.stylize(obj)
    assert obj.animation_data.action.name == take.name + performance.SUFFIX
    assert bpy.data.actions.get("Rig_Take_01") is take


def test_style_stack_posterizes_and_pixelates():
    bpy.ops.wm.read_factory_settings(use_empty=False)
    auteur.register()
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 64, 48, 100
    scene.view_settings.view_transform = "Standard"
    st = scene.auteur_style
    st.pixel_size, st.levels, st.dither, st.mono = 4, 2, 1.0, False
    style.setup(scene)
    assert scene.view_settings.view_transform == "Standard"  # nothing re-grades the palette
    group = style.group_node(scene)
    assert group is not None
    img = bpy.data.images[style.THRESHOLD_NAME]
    n = style.threshold_map(st.algo).shape[0]
    assert tuple(img.size) == (n, n)  # one tile, repeated by the group at any size
    path = os.path.join(tempfile.mkdtemp(), "out.png")
    scene.render.filepath = path
    scene.render.image_settings.file_format = "PNG"

    def render():
        bpy.ops.render.render(write_still=True)
        out = bpy.data.images.load(path, check_existing=False)
        px = np.array(out.pixels[:]).reshape(48, 64, 4)[..., :3]
        bpy.data.images.remove(out)
        return px

    px = render()  # RGB levels: 2 levels per channel -> pure 0 or 1
    for c in range(3):
        assert set(np.unique(np.round(px[..., c], 3))) <= {0.0, 1.0}, np.unique(px[..., c])
    lit = px[px.sum(-1) > 0]  # background is solid black now; the cube must still come through
    assert len(lit) > 50 and lit.mean() > 0.3, f"style crushed image to black: {len(lit)} lit, mean {lit.mean()}"
    block = px[0:4, 0:4]
    assert np.allclose(block, block[0, 0], atol=1e-3)

    # Tone ramp: every output pixel is exactly one of the palette's colors (Ditherling's lcd preset).
    st.preset = "lcd"
    assert st.mono
    px = render()
    want = np.array([[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in style.PRESET["lcd"][2]])
    got = np.unique(np.round(px.reshape(-1, 3) * 255).astype(int), axis=0)
    for c in got:
        assert np.abs(want - c).max(axis=1).min() <= 1, (c, want)
    assert len(got) >= 2, got
    corner = np.round(px[0, 0] * 255)  # Solid Background: the world is the darkest palette color, flat
    assert np.abs(corner - [0x0f, 0x38, 0x0f]).max() <= 1, corner
    assert np.allclose(px[:6, :6], px[0, 0], atol=1e-3)

    # Pattern maps match Ditherling: every threshold used once, values in (0, 1).
    for algo in ("bayer8", "dot8", "lines", "blue"):
        m = style.threshold_map(algo)
        n = m.shape[0]
        assert np.allclose(np.sort(m.ravel()), (np.arange(n * n) + 0.5) / (n * n)), algo
    st.algo = "dot8"
    assert bpy.data.images[style.THRESHOLD_NAME]["auteur_algo"] == "dot8"

    assert style.group_node(scene).node_tree.nodes["Threshold"].image == bpy.data.images[style.THRESHOLD_NAME]

    # The pattern covers every pixel, exactly Ditherling's rule: 2 levels -> on where v + t >= 1.
    st.algo, st.preset, st.mono, st.levels, st.pixel_size = "bayer4", "CUSTOM", False, 2, 1
    st.tonemap, st.brightness, st.contrast, st.gamma, st.dither, st.solid_bg = "SRGB", 0.0, 0.0, 1.0, 1.0, False
    scene.render.film_transparent = False
    st.enabled = False
    src = render()
    st.enabled = True
    out = render()
    m = style.threshold_map("bayer4")
    ys, xs = np.mgrid[0:48, 0:64]
    t = m[ys % 4, xs % 4][..., None]
    want = (src + t >= 1.0).astype(float)
    wrong = np.abs(out - want) > 0.5
    assert wrong.mean() < 0.02, f"{wrong.mean():.3f} of pixels off the pattern"
    assert wrong[:, :8].mean() < 0.02 and wrong[:, -8:].mean() < 0.02  # edges too, not just the middle

    # Composited bigger than the render (the viewport: screen pixels), blocks stay render pixels:
    # twice the size here means 2x2 blocks, so the viewport shows what the render will.
    scene.render.resolution_x, scene.render.resolution_y = 128, 96
    style.sync(scene)
    group = style.group_node(scene)
    group.inputs["Render Width"].default_value = 64  # as if this were a 2x viewport of a 64 px render
    bpy.app.handlers.render_pre.remove(style._refresh_before_render)  # it would put 128 back
    try:
        bpy.ops.render.render(write_still=True)
    finally:
        bpy.app.handlers.render_pre.append(style._refresh_before_render)
    out = bpy.data.images.load(path, check_existing=False)
    big = np.array(out.pixels[:]).reshape(96, 128, 4)[..., :3]
    bpy.data.images.remove(out)
    blocks = big.reshape(48, 2, 64, 2, 3)
    assert np.allclose(blocks, blocks[:, :1, :, :1], atol=1e-3), "viewport blocks should be 2x2"
    style.sync(scene)
    assert group.inputs["Render Width"].default_value == 128


LLF_HEADER = ("Timecode,BlendShapeCount,EyeBlinkLeft,EyeLookDownLeft,EyeLookInLeft,EyeLookOutLeft,EyeLookUpLeft,"
              "EyeSquintLeft,EyeWideLeft,EyeBlinkRight,EyeLookDownRight,EyeLookInRight,EyeLookOutRight,"
              "EyeLookUpRight,EyeSquintRight,EyeWideRight,JawForward,JawRight,JawLeft,JawOpen,MouthClose,"
              "MouthFunnel,MouthPucker,MouthRight,MouthLeft,MouthSmileLeft,MouthSmileRight,MouthFrownLeft,"
              "MouthFrownRight,MouthDimpleLeft,MouthDimpleRight,MouthStretchLeft,MouthStretchRight,MouthRollLower,"
              "MouthRollUpper,MouthShrugLower,MouthShrugUpper,MouthPressLeft,MouthPressRight,MouthLowerDownLeft,"
              "MouthLowerDownRight,MouthUpperUpLeft,MouthUpperUpRight,BrowDownLeft,BrowDownRight,BrowInnerUp,"
              "BrowOuterUpLeft,BrowOuterUpRight,CheekPuff,CheekSquintLeft,CheekSquintRight,NoseSneerLeft,"
              "NoseSneerRight,TongueOut,HeadYaw,HeadPitch,HeadRoll,LeftEyeYaw,LeftEyePitch,LeftEyeRoll,"
              "RightEyeYaw,RightEyePitch,RightEyeRoll").split(",")


def write_llf_csv(rows=120):
    """2 s at 60 fps: jaw ramps open, left eye wide then blinks, eyes look out-left, mouth shifts left."""
    path = os.path.join(tempfile.mkdtemp(), "take.csv")
    with open(path, "w", newline="") as f:
        f.write(",".join(LLF_HEADER) + "\n")
        for i in range(rows):
            v = dict.fromkeys(LLF_HEADER[2:], 0.0)
            v["JawOpen"] = i / (rows - 1)
            v["EyeWideLeft"] = 0.3
            v["EyeBlinkLeft"] = 1.0 if i >= rows // 2 else 0.0
            v["EyeLookOutLeft"] = 0.5
            v["MouthLeft"] = 0.4
            v["MouthSmileLeft"] = 1.5  # out of range: must clamp
            s, ff = divmod(i, 60)
            f.write(f"10:00:{s:02d}:{ff:02d}.000,52," + ",".join(f"{v[k]:.4f}" for k in LLF_HEADER[2:]) + "\n")
    return path


def make_face_board():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    scene.render.fps, scene.render.fps_base, scene.frame_start = 24, 1.0, 1
    arm = bpy.data.armatures.new("Board")
    obj = bpy.data.objects.new("Board", arm)
    scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    for i, n in enumerate(("C_jaw", "L_eye_blink", "L_eye", "R_eye", "C_mouth", "L_mouth_cornerPull")):
        b = arm.edit_bones.new("CTRL_" + n)
        b.head, b.tail = (i, 0, 0), (i, 0, 0.1)
    bpy.ops.object.mode_set(mode="OBJECT")
    for n in ("C_jaw", "L_mouth_cornerPull"):
        c = obj.pose.bones["CTRL_" + n].constraints.new("LIMIT_LOCATION")
        c.use_min_y = c.use_max_y = True
        c.min_y, c.max_y = 0.0, 1.0
    return obj


def board_value(obj, ctrl, axis, frame):
    path = f'pose.bones["CTRL_{ctrl}"].location'
    idx = "xyz".index(axis)
    fc = next(f for f in performance.action_fcurves(obj, obj.animation_data.action)
              if f.data_path == path and f.array_index == idx)
    return fc.evaluate(frame)


def test_live_link_face_csv_drives_face_board():
    obj = make_face_board()
    path = write_llf_csv()
    take, n, keyed = face.import_take(obj, path)
    assert n == 48, n  # 119/60 s at 24 fps
    assert "FaceTake" in take.name and take.use_fake_user
    take2, _, _ = face.import_take(obj, path)
    assert take2.name == "Board_FaceTake_02", take2.name  # numbered, no .001
    assert [a.name for a in face.face_takes(obj)] == ["Board_FaceTake_01", "Board_FaceTake_02"]
    face.use_take(obj, take)
    assert obj.animation_data.action == take and bpy.context.scene.frame_end == 48
    obj.animation_data.action = take
    assert obj.animation_data.action == take
    assert "CTRL_R_mouth_cornerPull" not in keyed  # missing controls are skipped
    assert abs(board_value(obj, "C_jaw", "y", 1)) < 1e-4
    assert abs(board_value(obj, "C_jaw", "y", 25) - 1.0 / (119 / 60)) < 0.01  # t = 1 s
    assert abs(board_value(obj, "L_eye_blink", "y", 1) + 0.3) < 1e-4  # wide only
    assert abs(board_value(obj, "L_eye_blink", "y", 40) - 0.7) < 1e-4  # blink - wide
    assert abs(board_value(obj, "L_eye", "x", 10) - 0.5) < 1e-4  # look out = +x on left eye
    assert abs(board_value(obj, "C_mouth", "x", 10) - 0.4) < 1e-4
    assert abs(board_value(obj, "L_mouth_cornerPull", "y", 10) - 1.0) < 1e-4  # clamped
    assert bpy.context.scene.frame_end >= 48
    performance.stylize(obj)  # face takes go through the same stylizer
    assert performance.is_stylized(obj.animation_data.action)


def test_acting_stylizes_loaded_take_face_and_head_and_turns_off():
    obj = make_face_board()
    take, _n, _k = face.import_take(obj, write_llf_csv())
    scene = bpy.context.scene
    ac = scene.auteur_acting
    ac.smooth, ac.exaggerate = 2.0, 1.4
    face.use_take(obj, take)
    assert obj.animation_data.action == take  # Acting off: raw
    ac.on = True
    from auteur import performance as perf
    assert bpy.app.timers.is_registered(perf._restyle)  # debounced re-stylize is queued
    assert face.apply_acting(scene) == 1
    styl = obj.animation_data.action
    assert perf.is_stylized(styl) and styl.name == take.name + perf.SUFFIX
    face.use_take(obj, take)  # loading a take with Acting on plays it stylized
    assert perf.is_stylized(obj.animation_data.action)
    assert len(face.face_takes(obj)) == 1  # the stylized copy is not a take of its own
    ac.on = False
    face.apply_acting(scene)
    assert obj.animation_data.action == take
    bpy.app.timers.unregister(perf._restyle)


def test_live_link_face_mirror_swaps_sides():
    obj = make_face_board()
    face.import_take(obj, write_llf_csv(), mirror=True)
    assert abs(board_value(obj, "C_mouth", "x", 10) + 0.4) < 1e-4
    assert abs(board_value(obj, "R_eye", "x", 10) + 0.5) < 1e-4  # out on right eye = -x


def llf_packet(values, frame=0, fps=60):
    """Live Link Face UDP packet (same layout the app sends)."""
    import struct
    name = b"iPhone"
    v = [values.get(n, 0.0) for n in face.LLF_ORDER]
    return (struct.pack("<I", 6) + b"$" + b"0" * 36 + struct.pack("!i", len(name)) + name
            + struct.pack("!if2i", frame, 0.0, fps, 1) + struct.pack("!B", 61) + struct.pack("!61f", *v))


def test_live_packet_parses():
    t, vals = face.parse_llf_packet(llf_packet({"JawOpen": 0.5, "RightEyeRoll": 0.25}, frame=90))
    assert abs(t - 1.5) < 1e-6
    assert abs(vals[face.LLF_ORDER.index("JawOpen")] - 0.5) < 1e-6 and abs(vals[-1] - 0.25) < 1e-6
    assert face.parse_llf_packet(b"\x06\x00\x00\x00$abc") is None  # header-only packet


def test_live_stream_poses_and_records_take():
    import socket
    obj = make_face_board()
    face.start_live(obj, port=0)
    try:
        port = face.live.sock.getsockname()[1]
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx.sendto(llf_packet({"JawOpen": 0.5, "MouthLeft": 0.4}), ("127.0.0.1", port))
        time.sleep(0.05)
        face.tick()
        assert face.receiving() and face.live.packets == 1
        assert abs(obj.pose.bones["CTRL_C_jaw"].location.y - 0.5) < 1e-6
        assert abs(obj.pose.bones["CTRL_C_mouth"].location.x - 0.4) < 1e-6
        face.start_record()
        for i in range(60):  # 1 s at 60 fps, jaw ramps open
            tx.sendto(llf_packet({"JawOpen": i / 59}, frame=1000 + i), ("127.0.0.1", port))
        time.sleep(0.05)
        face.tick()
        take, n, keyed = face.stop_record()
        assert n == 24, n  # 59/60 s at 24 fps
        assert "CTRL_C_jaw" in keyed and take.use_fake_user
        obj.animation_data.action = take
        assert abs(board_value(obj, "C_jaw", "y", 1)) < 1e-4
        assert abs(board_value(obj, "C_jaw", "y", 24) - (23 / 24) / (59 / 60)) < 0.01
        tx.close()
    finally:
        face.stop_live()
    assert not face.is_live()
    assert obj.animation_data.action.name == take.name  # take restored after live


def mh_packet(raw, frame=0, fps=60, head=(0.0, 0.0, 0.0)):
    """Live Link Face MetaHuman-mode packet (layout captured from the iPhone app).

    ``head`` = stream (yaw, roll, pitch) degrees (looking up = negative pitch), followed by a dummy head position.
    """
    import struct
    vals = [int(round(min(1, max(0, raw.get(n, 0.0))) * 65535)) for n in face.MH_STREAM_ORDER]
    dev = b"88294BA2-4383-49B2-B881-F32EEF0752E1"
    return (struct.pack("<HH", 1, len(dev)) + dev + struct.pack("<ifii", frame, 0.5, fps, 1)
            + struct.pack("<H", len(vals)) + struct.pack(f"<{len(vals)}H", *vals)
            + struct.pack("<6f", *head, -20.0, -70.0, 5.0))


class FakeRigLogic:
    """Stands in for Character DNA's RigLogic: a few raw controls map 1:1 to GUI controls."""
    GUI = ["CTRL_C_jaw.ty", "CTRL_L_eye_blink.ty", "CTRL_L_mouth_cornerPull.ty"]
    RAW_TO_GUI = {"jawOpen": 0, "eyeBlinkL": 1, "noseWrinkleUpperL": 2}

    def __init__(self, board):
        self.face_board, self.head_initialized = board, True
        self.raw_names = ["CTRL_expressions." + n for n in face.MH_STREAM_ORDER] + ["CTRL_expressions.tongueThin"]
        self.raw, self.gui = [0.0] * len(self.raw_names), [0.0] * len(self.GUI)
        self.head_instance = self.head_manager = self.head_dna_reader = self

    # reader
    def getRawControlCount(self): return len(self.raw_names)
    def getRawControlName(self, i): return self.raw_names[i]
    def getGUIControlCount(self): return len(self.GUI)
    def getGUIControlName(self, i): return self.GUI[i]
    # instance / manager
    def setRawControl(self, i, v): self.raw[i] = v
    def getGUIControlValues(self): return list(self.gui)

    def mapRawToGUIControls(self, _inst):
        for name, g in self.RAW_TO_GUI.items():
            self.gui[g] = self.raw[self.raw_names.index("CTRL_expressions." + name)]
    # No apply_gui_controls_to_face_board: Auteur must pose the board itself (the real one
    # re-syncs the instance from the board first and writes the old pose back).


def test_mh_packet_parses():
    kind, t, raw, head = face.parse_packet(mh_packet({"jawOpen": 0.5, "eyeBlinkR": 1.0}, frame=120,
                                                     head=(10.0, -5.0, 2.5)))
    assert kind == "mh" and abs(t - (120.5 / 60)) < 1e-6
    assert list(head) == [10.0, -5.0, 2.5], head
    assert abs(raw[face.MH_STREAM_ORDER.index("jawOpen")] - 0.5) < 1e-4
    assert raw[face.MH_STREAM_ORDER.index("eyeBlinkR")] == 1.0
    assert face.parse_packet(llf_packet({"JawOpen": 0.2}))[0] == "arkit"  # classic stream still works


def test_mh_stream_drives_rig_and_records_take():
    import socket
    obj = make_face_board()
    fake = FakeRigLogic(obj)
    original = face.cdna_instance
    face.cdna_instance = lambda gui: fake if gui == obj else None
    face.start_live(obj, port=0)
    try:
        port = face.live.sock.getsockname()[1]
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx.sendto(mh_packet({"jawOpen": 0.6, "noseWrinkleUpperL": 1.0}), ("127.0.0.1", port))
        time.sleep(0.05)
        face.tick()
        assert face.live.mode == "mh" and not face.live.error, face.live.error
        assert abs(obj.pose.bones["CTRL_C_jaw"].location.y - 0.6) < 1e-3
        assert obj.pose.bones["CTRL_L_mouth_cornerPull"].location.y == 0.0  # pinned channel ignored
        face.start_record()
        for i in range(60):
            tx.sendto(mh_packet({"jawOpen": i / 59, "eyeBlinkL": 1.0 if i > 30 else 0.0}, frame=2000 + i),
                      ("127.0.0.1", port))
        time.sleep(0.05)
        face.tick()
        take, n, keyed = face.stop_record()
        tx.close()
        assert n == 24 and "CTRL_C_jaw" in keyed and "CTRL_L_eye_blink" in keyed, (n, keyed)
        obj.animation_data.action = take
        assert abs(board_value(obj, "C_jaw", "y", 1)) < 1e-3
        assert abs(board_value(obj, "C_jaw", "y", 24) - (23 / 24) / (59 / 60)) < 0.01
        assert board_value(obj, "L_eye_blink", "y", 2) < 0.01 and board_value(obj, "L_eye_blink", "y", 22) > 0.99
    finally:
        face.stop_live()
        face.cdna_instance = original


def test_mirror_me_swaps_face_and_head():
    import socket
    assert all(face.mh_mirror_name(face.mh_mirror_name(n)) == n and face.mh_mirror_name(n) in face.MH_STREAM_ORDER
               for n in face.MH_STREAM_ORDER)
    assert face.mh_mirror_name("eyeLookLeftL") == "eyeLookRightR"
    assert face.mh_mirror_name("mouthLipsStickyLPh2") == "mouthLipsStickyRPh2"
    obj = make_face_board()
    rig = make_neck_rig()
    fake = FakeRigLogic(obj)
    fake.head_rig = rig
    original = face.cdna_instance
    face.cdna_instance = lambda gui: fake if gui == obj else None
    face.start_live(obj, port=0, mirror=True)
    try:
        port = face.live.sock.getsockname()[1]
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx.sendto(mh_packet({}), ("127.0.0.1", port))
        time.sleep(0.05)
        face.tick()
        tx.sendto(mh_packet({"eyeBlinkR": 1.0}, head=(-30.0, 0.0, 0.0)), ("127.0.0.1", port))  # you: right blink, turn right
        time.sleep(0.05)
        face.tick()
        tx.close()
        assert not face.live.error, face.live.error
        assert obj.pose.bones["CTRL_L_eye_blink"].location.y > 0.99  # mirror: she blinks her left
        assert head_forward(rig).x > 0.45  # and turns to her left (+X)
    finally:
        face.stop_live()
        face.cdna_instance = original


def make_neck_rig():
    """Neck/head chain like a MetaHuman's (character faces -Y), with a tilted rest roll."""
    import math
    arm = bpy.data.armatures.new("HeadRig")
    obj = bpy.data.objects.new("HeadRig", arm)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    parent = None
    for name, z0, z1 in (("neck_01", 1.33, 1.38), ("neck_02", 1.38, 1.43), ("head", 1.43, 1.6)):
        b = arm.edit_bones.new(name)
        b.head, b.tail, b.roll, b.parent = (0, 0, z0), (0, 0, z1), math.radians(37), parent
        parent = b
    bpy.ops.object.mode_set(mode="OBJECT")
    return obj


def head_forward(rig):
    """Where the head's rest-forward (-Y) points after posing, in armature space."""
    from mathutils import Vector
    bpy.context.view_layer.update()
    pb = rig.pose.bones["head"]
    turn = pb.matrix.to_3x3() @ pb.bone.matrix_local.to_3x3().inverted()
    return turn @ Vector((0, -1, 0))


def test_head_rotation_live_and_recorded():
    import socket
    obj = make_face_board()
    rig = make_neck_rig()
    fake = FakeRigLogic(obj)
    fake.head_rig = rig
    original = face.cdna_instance
    face.cdna_instance = lambda gui: fake if gui == obj else None
    bpy.context.scene.auteur_face.head = True
    face.start_live(obj, port=0)
    try:
        port = face.live.sock.getsockname()[1]
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rest = (5.0, -1.0, -21.0)  # phone below/aside: not zero when looking ahead
        tx.sendto(mh_packet({}, head=rest), ("127.0.0.1", port))
        time.sleep(0.05)
        face.tick()  # first pose = straight ahead
        assert head_forward(rig).y < -0.999, head_forward(rig)
        tx.sendto(mh_packet({}, head=(rest[0], rest[1], rest[2] - 30)), ("127.0.0.1", port))  # look up
        time.sleep(0.05)
        face.tick()
        f = head_forward(rig)
        assert f.z > 0.45 and abs(f.x) < 1e-3, f
        tx.sendto(mh_packet({}, head=(rest[0] - 30, rest[1], rest[2])), ("127.0.0.1", port))  # turn right (yaw: left is +)
        time.sleep(0.05)
        face.tick()
        f = head_forward(rig)
        assert f.x < -0.45 and abs(f.z) < 1e-3, f  # character's right is -X
        face.start_record()
        for i in range(60):
            tx.sendto(mh_packet({"jawOpen": 0.5}, frame=3000 + i, head=(rest[0], rest[1], rest[2] - 30 * i / 59)),
                      ("127.0.0.1", port))
        time.sleep(0.05)
        face.tick()
        take, n, keyed = face.stop_record()
        tx.close()
        head_take = bpy.data.actions.get(take.get(face.HEAD_TAKE_KEY, ""))
        assert head_take is not None and head_take.use_fake_user, take.keys()
    finally:
        face.stop_live()
        face.cdna_instance = original
    face.cdna_instance = lambda gui: fake if gui == obj else None
    try:
        face.use_take(obj, take)
        assert rig.animation_data.action == head_take
        bpy.context.scene.frame_set(int(take.frame_range[0]))
        assert head_forward(rig).y < -0.99  # starts looking ahead
        bpy.context.scene.frame_set(int(take.frame_range[1]))
        assert head_forward(rig).z > 0.45  # ends looking up
    finally:
        face.cdna_instance = original


def test_bad_csv_is_rejected():
    path = os.path.join(tempfile.mkdtemp(), "bad.csv")
    with open(path, "w") as f:
        f.write("a,b\n1,2\n")
    try:
        face.read_llf_csv(path)
        raise AssertionError("bad CSV accepted")
    except RuntimeError as e:
        assert "Live Link Face" in str(e)


def _chain_armature(name, bones):
    """bones: [(name, head, tail, parent)] -> armature object linked to the scene."""
    arm = bpy.data.armatures.new(name)
    obj = bpy.data.objects.new(name, arm)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    for bname, head, tail, parent in bones:
        b = arm.edit_bones.new(bname)
        b.head, b.tail = head, tail
        if parent:
            b.parent = arm.edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    return obj


def test_props_stick_to_head_or_chest():
    from auteur import body
    from mathutils import Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    rig = _chain_armature("Ada_head_rig", [
        ("spine_05", (0, 0, 1.2), (0, 0, 1.4), None),
        ("neck_01", (0, 0, 1.4), (0, 0, 1.5), "spine_05"),
        ("head", (0, 0, 1.5), (0, 0, 1.75), "neck_01"),
    ])
    assert body.prop_bone(rig, "HEAD").name == "head" and body.prop_bone(rig, "CHEST").name == "spine_05"
    hat = bpy.data.objects.new("Hat", None)
    poncho = bpy.data.objects.new("Poncho", None)
    for o, z in ((hat, 1.8), (poncho, 1.3)):
        bpy.context.scene.collection.objects.link(o)
        o.location = (0, 0, z)
    bpy.context.view_layer.update()
    body.stick_to(hat, rig, body.prop_bone(rig, "HEAD"))
    body.stick_to(poncho, rig, body.prop_bone(rig, "CHEST"))
    bpy.context.view_layer.update()
    assert (hat.matrix_world.translation - Vector((0, 0, 1.8))).length < 1e-5  # didn't jump
    assert (poncho.matrix_world.translation - Vector((0, 0, 1.3))).length < 1e-5
    rig.pose.bones["neck_01"].rotation_mode = "XYZ"
    rig.pose.bones["neck_01"].rotation_euler = (0.5, 0, 0)  # nod
    rig.location = (1, 0, 0)  # step aside
    bpy.context.view_layer.update()
    assert hat.matrix_world.translation.x > 0.99 and abs(hat.matrix_world.translation.y) > 0.1  # rides the head
    assert (poncho.matrix_world.translation - Vector((1, 0, 1.3))).length < 1e-5  # body only



def test_attach_head_rides_chest_and_hides_body_head():
    from auteur import body
    from mathutils import Euler, Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    rig = _chain_armature("Body", [
        ("pelvis", (0, 0, 1.0), (0, 0, 1.2), None),
        ("spine2", (0, 0, 1.2), (0, 0, 1.4), "pelvis"),
        ("neck", (0, 0, 1.4), (0, 0, 1.5), "spine2"),
        ("head", (0, 0, 1.5), (0, 0, 1.7), "neck"),
    ])
    # one vertex per bone, fully weighted to it
    me = bpy.data.meshes.new("BodyMesh")
    me.from_pydata([(0, 0, 1.1), (0, 0, 1.3), (0, 0, 1.45), (0, 0, 1.6)], [], [])
    mesh = bpy.data.objects.new("BodyMesh", me)
    bpy.context.scene.collection.objects.link(mesh)
    for i, bname in enumerate(("pelvis", "spine2", "neck", "head")):
        mesh.vertex_groups.new(name=bname).add([i], 1.0, "REPLACE")
    mod = mesh.modifiers.new("Armature", "ARMATURE")
    mod.object = rig

    head_rig = _chain_armature("Ada_head_rig", [
        ("spine_05", (0, 0, 2.9), (0, 0, 3.0), None),
        ("neck_01", (0, 0, 3.0), (0, 0, 3.1), "spine_05"),
        ("head", (0, 0, 3.1), (0, 0, 3.3), "neck_01"),
    ])
    for pb in head_rig.pose.bones:
        pb.rotation_mode = "QUATERNION"

    chest, hidden = body.attach_head(head_rig, rig)
    assert chest == "spine2" and hidden == 2, (chest, hidden)
    dg = bpy.context.evaluated_depsgraph_get()
    assert len(mesh.evaluated_get(dg).data.vertices) == 2  # body neck + head masked away

    def neck_base():
        bpy.context.view_layer.update()
        return head_rig.matrix_world @ head_rig.pose.bones["neck_01"].head

    assert (neck_base() - Vector((0, 0, 1.4))).length < 1e-4  # snapped onto the body's neck
    offset = rig.pose.bones["spine2"].matrix.inverted() @ (rig.matrix_world.inverted() @ neck_base())
    rig.pose.bones["pelvis"].rotation_mode = rig.pose.bones["spine2"].rotation_mode = "XYZ"
    for pel, sp in (((0.7, 0, 0), (0.6, 0.3, 0)), ((-0.4, 0.2, 1.0), (0.9, -0.5, 0.4))):
        rig.pose.bones["pelvis"].rotation_euler = pel
        rig.pose.bones["spine2"].rotation_euler = sp
        bpy.context.view_layer.update()
        want = rig.matrix_world @ (rig.pose.bones["spine2"].matrix @ offset)
        assert (neck_base() - want).length < 1e-4, (neck_base(), want)  # rigid, no compounding
    # the head's own bones stay free for the iPhone
    head_rig.pose.bones["head"].rotation_quaternion = Euler((0, 0, 0.5)).to_quaternion()
    bpy.context.view_layer.update()
    assert all(not pb.constraints for pb in head_rig.pose.bones)
    body.detach_head(head_rig, rig)
    assert head_rig.parent is None and not mesh.modifiers.get(body.MASK_NAME)


def test_body_mirror_payload_reflects_and_swaps_sides():
    import dataclasses
    from auteur import body
    from mathutils import Matrix, Vector

    @dataclasses.dataclass(frozen=True)
    class Pose:  # same fields as PoseCap's PosePayload
        global_orient: list
        body_pose: list
        left_hand_pose: list
        right_hand_pose: list
        jaw_pose: list
        betas: list
        expression: list
        transl: list

    rnd = random.Random(3)
    aa = lambda: [rnd.uniform(-1, 1) for _ in range(3)]  # noqa: E731
    pose = Pose(aa(), [aa() for _ in range(21)], [aa() for _ in range(15)], [aa() for _ in range(15)],
                aa(), [0.0] * 10, [0.0] * 10, [0.3, 0.1, 2.0])
    m = body.mirror_payload(pose)
    names = body.SMPLX_BODY
    li, ri = names.index("left_elbow"), names.index("right_elbow")

    def rot(v):
        v = Vector(v)
        return Matrix.Rotation(v.length, 3, v.normalized()) if v.length else Matrix.Identity(3)

    M = Matrix.Diagonal((-1, 1, 1))
    want = M @ rot(pose.body_pose[ri]) @ M  # her left elbow = your right elbow, reflected
    got = rot(m.body_pose[li])
    assert all(abs(want[i][j] - got[i][j]) < 1e-6 for i in range(3) for j in range(3))
    assert m.body_pose[names.index("spine2")] == body._reflect(pose.body_pose[names.index("spine2")])
    assert m.left_hand_pose[0] == body._reflect(pose.right_hand_pose[0])
    assert m.transl == [-0.3, 0.1, 2.0]
    assert body.mirror_payload(m) == pose  # mirroring twice gives you back


def test_pixel_art_render_remap_and_live_group():
    import pixel_art
    bpy.ops.wm.read_factory_settings(use_empty=True)
    pixel_art.register()
    try:
        scene = bpy.context.scene
        scene.frame_start, scene.frame_end = 1, 120
        p = scene.pixelart_props
        p.resolution_preset, p.base_fps, p.anim_fps = '320x180', 24, 8
        assert bpy.ops.pixelart.apply_render_settings() == {'FINISHED'}
        r = scene.render
        assert r.engine == 'BLENDER_EEVEE' and r.filter_size == 0.0
        assert (r.resolution_x, r.resolution_y, r.fps) == (320, 180, 8)
        assert (r.frame_map_old, r.frame_map_new) == (24, 8)
        assert (scene.frame_start, scene.frame_end) == (0, 40)
        bpy.ops.pixelart.apply_render_settings()  # re-apply must not shrink again
        assert scene.frame_end == 40
        p.anim_fps = 24
        bpy.ops.pixelart.apply_render_settings()
        assert (scene.frame_start, scene.frame_end) == (1, 120)

        assert bpy.ops.pixelart.create_material() == {'FINISHED'}
        drv = bpy.data.node_groups['PixelArt_Dithering'].animation_data.drivers[0]
        assert drv.driver.variables[0].targets[0].id == scene

        g = pixel_art._live_group(scene, p)
        p.live_pixel_size, p.live_colors, p.live_dither = 4, 3, 0.5
        vals = {n: g.nodes[n].outputs[0].default_value for n in ("PA_Size", "PA_Steps", "PA_Dither")}
        assert vals == {"PA_Size": 4.0, "PA_Steps": 3.0, "PA_Dither": 0.5}, vals
    finally:
        pixel_art.unregister()


def test_style_blacks_out_outside_the_camera_frame():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    scene.collection.objects.link(cam)
    cam.data.passepartout_alpha = 0.5
    style.setup(scene)
    assert cam.data.show_passepartout and cam.data.passepartout_alpha == 1.0
    scene.auteur_style.enabled = False
    assert abs(cam.data.passepartout_alpha - 0.5) < 1e-6  # yours again when the style is off
    scene.auteur_style.enabled = True
    assert cam.data.passepartout_alpha == 1.0


def test_hand_tone_flat_bands_and_restore():
    from auteur import handtone
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x, scene.render.resolution_y = 96, 96
    scene.eevee.taa_render_samples = 4
    scene.view_settings.view_transform = "Standard"
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1)
    ball = bpy.context.active_object
    bpy.ops.object.shade_smooth()
    face_mat = bpy.data.materials.new("Ada_head_shader")
    face_mat.use_nodes = True
    ball.data.materials.append(face_mat)
    glass = bpy.data.materials.new("Glass")
    glass.use_nodes = True
    next(n for n in glass.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Alpha"].default_value = 0.3
    ball.data.materials.append(glass)
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = 4.0
    sun.rotation_euler = (0.9, 0.0, 0.9)
    scene.collection.objects.link(sun)
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    cam.location, cam.rotation_euler = (0, -5, 0), (math.pi / 2, 0, 0)
    scene.collection.objects.link(cam)
    scene.camera = cam

    path = os.path.join(tempfile.mkdtemp(), "hand.png")
    scene.render.filepath = path

    def flatness():
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(path, check_existing=False)
        px = np.array(img.pixels[:]).reshape(96, 96, 4)[..., :3].mean(-1)
        bpy.data.images.remove(img)
        _vals, counts = np.unique(np.round(px[px > 0.005], 2), return_counts=True)
        return np.sort(counts)[::-1][:5].sum() / counts.sum()  # share of the 5 most common tones

    smooth = flatness()
    assert handtone.apply([ball]) == 1  # glass keeps its own look
    hand = ball.material_slots[0].material
    assert hand.name == "Ada_head_shader (Hand)" and hand[handtone.ORIGINAL] == "Ada_head_shader"
    assert ball.material_slots[1].material == glass and face_mat.use_fake_user
    assert any(n.type == "GROUP" and n.node_tree.name == handtone.GROUP for n in hand.node_tree.nodes)
    assert handtone.apply([ball]) == 0  # already hand-toned

    banded = flatness()
    assert banded > 0.6 and banded > 2.5 * smooth, (banded, smooth)  # flat zones, not a gradient

    assert handtone.restore([ball]) == 1 and ball.material_slots[0].material == face_mat


def _toon_ball_scene(name):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x, scene.render.resolution_y = 96, 96
    scene.eevee.taa_render_samples = 4
    scene.view_settings.view_transform = "Standard"
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1)
    ball = bpy.context.active_object
    bpy.ops.object.shade_smooth()
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    ball.data.materials.append(mat)
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = 4.0
    sun.rotation_euler = (0.9, 0.0, 0.9)
    scene.collection.objects.link(sun)
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    cam.location, cam.rotation_euler = (0, -5, 0), (math.pi / 2, 0, 0)
    scene.collection.objects.link(cam)
    scene.camera = cam
    scene.render.filepath = os.path.join(tempfile.mkdtemp(), "ball.png")
    return scene, ball, mat


def _render(scene, size=96, alpha=False):
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(scene.render.filepath, check_existing=False)
    px = np.array(img.pixels[:]).reshape(size, size, 4)
    bpy.data.images.remove(img)
    return px if alpha else px[..., :3]


def test_comic_tone_is_two_tone_print_and_switches_looks():
    from auteur import handtone
    scene, ball, mat = _toon_ball_scene("Cloak")
    bpy.data.objects["Sun"].rotation_euler = (0, math.radians(80), 0)  # side light: half paint, half ink
    scene.render.film_transparent = True  # alpha tells the ball from the background (both may be black)
    assert handtone.apply([ball], "COMIC") == 1
    comic = ball.material_slots[0].material
    assert comic.name == "Cloak (Comic)" and comic["auteur_look"] == "COMIC"
    assert any(n.type == "GROUP" and n.node_tree.name == handtone.COMIC_GROUP for n in comic.node_tree.nodes)
    assert handtone.apply([ball], "COMIC") == 0

    px = _render(scene, alpha=True)
    on = px[..., 3] > 0.99
    px = px[..., :3]
    red = on & (px[..., 0] > 0.3) & (px[..., 1] < 0.1)  # paint, mottled but red
    ink = on & (px.max(-1) < 0.06)
    lit_or_ink = (red | ink)[on]
    assert red.sum() > 300 and ink.sum() > 200, (red.sum(), ink.sum())  # both sides of the cut
    assert lit_or_ink.mean() > 0.97, lit_or_ink.mean()  # nothing in between: a print, not a gradient

    # Hatching draws ink strokes into the lit side near the cut.
    grp = next(n for n in comic.node_tree.nodes if n.type == "GROUP")
    grp.inputs["Hatch"].default_value = 0.6
    grp.inputs["Hatch Density"].default_value = 15.0  # strokes a few pixels apart at this tiny size
    hatched = _render(scene, alpha=True)[..., :3]
    ink_h = (hatched.max(-1) < 0.06) & on
    assert ink_h.sum() > ink.sum() + 40, (ink_h.sum(), ink.sum())

    assert handtone.apply([ball], "HAND") == 1  # switch looks from the original
    assert ball.material_slots[0].material.name == "Cloak (Hand)"
    assert handtone.restore([ball]) == 1 and ball.material_slots[0].material == mat


def test_style_ink_lines_and_hatch_patterns():
    for algo, n in (("hatch", 16), ("sketch", 32)):
        m = style.threshold_map(algo)
        assert m.shape == (n, n) and len(np.unique(m)) == n * n and 0 < m.min() < m.max() < 1, algo

    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = scene.render.resolution_y = 96
    scene.render.resolution_percentage = 100
    scene.eevee.taa_render_samples = 1
    white = bpy.data.materials.new("white")
    white.use_nodes = True
    bsdf = next(n for n in white.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Emission Color"].default_value = (1, 1, 1, 1)
    bsdf.inputs["Emission Strength"].default_value = 3.0
    bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 4, 0), rotation=(math.pi / 2, 0, 0))
    bpy.context.object.data.materials.append(white)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1)
    bpy.ops.object.shade_smooth()
    bpy.context.object.data.materials.append(white)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    scene.collection.objects.link(cam)
    cam.location, cam.rotation_euler = (0, -6, 0), (math.pi / 2, 0, 0)
    scene.camera = cam
    scene.render.filepath = os.path.join(tempfile.mkdtemp(), "lines.png")
    style.setup(scene)
    st = scene.auteur_style
    st.preset = "mono"
    st.algo = "threshold"
    st.pixel_size = 1
    plain = _render(scene)
    assert (plain.mean(-1) < 0.5).sum() < 5, (plain.mean(-1) < 0.5).sum()  # white on white: nothing drawn

    st.lines = True
    assert scene.view_layers[0].use_pass_z and style.group_node(scene).inputs["Depth"].is_linked
    inked = _render(scene)
    dark = inked.mean(-1) < 0.5
    ys, xs = np.nonzero(dark)
    assert len(ys) > 60, len(ys)
    # The sphere's outline: dark pixels sit on a ring, not over its face or the wall.
    r = np.hypot(xs - 47.5, ys - 47.5)
    assert r.std() < 3 and 8 < r.mean() < 40, (r.mean(), r.std())


def test_make_cut_commits_previewed_angle_without_playback():
    from auteur import lights, shots
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    rig = _chain_armature("Actor", [
        ("spine", (0, 0, 1.0), (0, 0, 1.4), None),
        ("head", (0, 0, 1.5), (0, 0, 1.75), "spine"),
    ])
    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.auteur.shots_build()
    take = bpy.data.actions.new("Actor_FaceTake_01")
    shots.set_active_take(scene, take, load=False)
    cam = {c["auteur_shot"]: c for c in shots.shot_cameras(scene)}
    shots.cut_to(scene, "1", frame=1)

    # Paused at 46: previewing angles saves nothing; Make Cut keeps the last one tried.
    scene.frame_set(46)
    for key in ("3", "5", "2"):
        assert bpy.ops.auteur.shot_cut(key=key) == {"FINISHED"}
    assert [m.frame for m in shots.edit_markers(scene)] == [1]
    assert bpy.ops.auteur.make_cut() == {"FINISHED"}
    marks = {m.frame: m.camera for m in shots.edit_markers(scene, "cam")}
    assert marks == {1: cam["1"], 46: cam["2"]}, marks
    assert json.loads(take[shots.EDIT_KEY])[-1] == [46, cam["2"].name, cam["2"].name]  # saved in the take

    # Changing your mind at the same frame replaces the cut, never stacks it.
    shots.cut_to(scene, "4")
    shots.make_cut(scene)
    assert [(m.frame, m.camera) for m in shots.edit_markers(scene, "cam")] == [(1, cam["1"]), (46, cam["4"])]
    scene.frame_set(60)
    assert scene.camera == cam["4"]

    # A previewed light rig is cut with it; an unchanged one isn't.
    rig_name = lights.bank(scene)[0][0]
    assert shots.light_to(scene, rig_name)
    shots.make_cut(scene, 60)
    assert [m.name for m in shots.edit_markers(scene, "light")] == [shots.LIGHT_PREFIX + rig_name]
    shots.make_cut(scene, 70)
    assert len(shots.edit_markers(scene, "light")) == 1

    # Re-light after the fact, paused: the shot under the playhead, then the whole take.
    for m in shots.edit_markers(scene, "light"):
        scene.timeline_markers.remove(m)
    bank = [n for n, _s, _a in lights.bank(scene)]
    shots.relight(scene, bank[0], "TAKE")
    shots.cut_to(scene, "6", frame=80)
    scene.frame_set(50)
    start, end = shots.shot_span(scene)
    assert start == 46 and end == 60  # cuts at 1, 46, 60, 70, 80
    shots.light_to(scene, bank[1])  # preview only
    assert shots.edit_rig(scene) == bank[0]
    shots.relight(scene, bank[1], "SHOT")
    lit = {m.frame: m.name[len(shots.LIGHT_PREFIX):] for m in shots.edit_markers(scene, "light")}
    assert lit == {1: bank[0], 46: bank[1], 60: bank[0]}, lit
    for f, want in ((10, bank[0]), (55, bank[1]), (90, bank[0])):
        scene.frame_set(f)
        assert scene.auteur_shots.light_rig == want, (f, scene.auteur_shots.light_rig)
    shots.relight(scene, bank[2], "TAKE")
    assert [m.name for m in shots.edit_markers(scene, "light")] == [shots.LIGHT_PREFIX + bank[2]]
    scene.frame_set(90)
    assert scene.auteur_shots.light_rig == bank[2]
    assert bank[2] in json.loads(take[shots.EDIT_KEY])[0][1]

    # Remove Cut at the playhead: the shot before carries on.
    scene.frame_set(46)
    assert shots.cut_at(scene, 46) is not None
    assert bpy.ops.auteur.remove_cut() == {"FINISHED"}
    assert shots.cut_at(scene, 46) is None and scene.camera == cam["1"]


def test_camera_moves_play_in_their_cut_and_never_leak():
    from auteur import moves, shots
    from mathutils import Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    scene.render.fps = 24
    rig = _chain_armature("Actor", [
        ("spine", (0, 0, 1.0), (0, 0, 1.4), None),
        ("head", (0, 0, 1.5), (0, 0, 1.75), "spine"),
    ])
    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.auteur.shots_build()
    cam2 = next(c for c in shots.shot_cameras(scene) if c["auteur_shot"] == "2")
    shots.cut_to(scene, "2", frame=10)
    shots.cut_to(scene, "4", frame=100)
    shots.cut_to(scene, "2", frame=200)
    home, lens = cam2.location.copy(), cam2.data.lens

    assert moves.parse(moves.label("Push In", 20, 1.5)) == ("Push In", 20, 1.5)
    assert moves.parse("Move: Handheld x2") == ("Handheld", 0, 2.0) and moves.parse("Move: Nope") is None

    scene.frame_set(10)
    scene.auteur_shots.move_frames = 20
    assert bpy.ops.auteur.camera_move(move="Push In") == {"FINISHED"}
    scene.frame_set(40)
    scene.auteur_shots.move_frames = 0
    bpy.ops.auteur.camera_move(move="Zoom In")
    assert [m.name for m in moves.move_markers(scene)] == ["Move: Push In 20f x1", "Move: Zoom In 36f x1"]

    scene.frame_set(10)
    assert (cam2.location - home).length < 1e-5 and abs(cam2.data.lens - lens) < 1e-5  # starts on its framing
    scene.frame_set(20)
    half = home.length - cam2.location.length
    scene.frame_set(35)
    assert abs(home.length - cam2.location.length - 0.35 * home.length) < 1e-4  # a third of the way in, held
    assert 0 < half < 0.35 * home.length
    assert abs(cam2.data.lens - lens) < 1e-5
    scene.frame_set(90)
    assert abs(cam2.data.lens - lens * 1.6) < 1e-3, cam2.data.lens

    # The next cut uses another camera; back on shot 2 later, it starts clean (no keyframes, no leak).
    scene.frame_set(150)
    assert moves.BASE not in cam2 and (cam2.location - home).length < 1e-5 and abs(cam2.data.lens - lens) < 1e-5
    scene.frame_set(210)
    assert (cam2.location - home).length < 1e-5 and cam2.animation_data is None

    # Dolly zoom: the subject keeps its size (lens / distance constant) while the camera moves.
    scene.frame_set(200)
    bpy.ops.auteur.camera_move(move="Dolly Zoom")
    scene.frame_set(230)
    assert cam2.location.length < home.length * 0.9
    assert abs(cam2.data.lens / cam2.location.length - lens / home.length) < 1e-3 * lens / home.length
    # Pan turns the view on the spot.
    bpy.ops.auteur.moves_clear()
    assert not moves.current(scene, 230)[1] and (cam2.location - home).length < 1e-5
    bpy.ops.auteur.camera_move(move="Pan Left")
    scene.frame_set(300)
    fwd = cam2.matrix_basis.to_3x3() @ Vector((0, 0, -1))
    assert (cam2.location - home).length < 1e-5 and math.degrees(fwd.angle(-home.normalized())) > 20

    # Moves are part of the take's edit.
    take = bpy.data.actions.new("Actor_FaceTake_01")
    shots.save_edit(scene, take)
    shots.clear_cuts(scene)
    assert not moves.move_markers(scene)
    shots.load_edit(scene, take)
    assert len(moves.move_markers(scene)) == 3

    # On 2s with "Step Cameras Too", moves hold on the cadence.
    scene.auteur_step.cameras = True
    scene.auteur_step.on = "2"
    scene.frame_set(203)
    a = cam2.matrix_basis.copy()
    scene.frame_set(202)
    assert (cam2.matrix_basis.translation - a.translation).length < 1e-6


def test_pixel_glass_is_clean_see_through_at_one_sample():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    bpy.ops.mesh.primitive_plane_add(size=6, location=(0, 3, 0), rotation=(math.pi / 2, 0, 0))
    wall = bpy.context.object
    red = bpy.data.materials.new("red")
    red.diffuse_color = (1, 0, 0, 1)
    bsdf = next(n for n in red.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Emission Color"].default_value = (1, 0, 0, 1)
    bsdf.inputs["Emission Strength"].default_value = 1.0
    wall.data.materials.append(red)
    bpy.ops.mesh.primitive_cylinder_add(radius=1, depth=1, location=(0, 0, 0))
    vat = bpy.context.object
    vat.scale = (1, 1, 2)
    bpy.ops.object.select_all(action="DESELECT")
    vat.select_set(True)
    bpy.context.view_layer.objects.active = vat

    assert bpy.ops.auteur.pixel_glass() == {"FINISHED"}
    mat = vat.active_material
    assert mat.name == style.GLASS_NAME and mat.surface_render_method == "BLENDED"
    assert mat.use_backface_culling and not mat.use_transparency_overlap
    assert tuple(vat.scale) == (1, 1, 1) and abs(vat.dimensions.z - 2.0) < 1e-4, (vat.scale, vat.dimensions)

    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    scene.collection.objects.link(cam)
    cam.location, cam.rotation_euler = (0, -6, 0), (math.pi / 2, 0, 0)
    scene.camera = cam
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = 1
    scene.render.resolution_x = scene.render.resolution_y = 96
    scene.render.resolution_percentage = 100
    scene.render.use_compositing = False
    path = os.path.join(tempfile.gettempdir(), "auteur_glass.png")
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path)
    px = np.array(img.pixels[:]).reshape(96, 96, 4)
    bpy.data.images.remove(img)
    middle = px[40:56, 40:56, :3]  # glass middle, red wall behind it
    assert middle[..., 0].mean() > 0.2 and middle[..., 0].mean() > middle[..., 2].mean(), middle.mean((0, 1))
    assert middle.std((0, 1)).max() < 0.02, middle.std((0, 1))  # flat, no transparency speckle


def test_shot_board_frames_follows_and_records_cuts():
    from auteur import shots
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    rig = _chain_armature("Actor", [
        ("spine", (0, 0, 1.0), (0, 0, 1.4), None),
        ("head", (0, 0, 1.5), (0, 0, 1.75), "spine"),
        ("eye_L", (0.03, -0.09, 1.62), (0.03, -0.11, 1.62), "head"),
        ("eye_R", (-0.03, -0.09, 1.62), (-0.03, -0.11, 1.62), "head"),
    ])
    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    assert bpy.ops.auteur.shots_build() == {"FINISHED"}
    cams = shots.shot_cameras(scene)
    assert [c["auteur_shot"] for c in cams] == [s[0] for s in shots.SHOTS]
    eyes = Vector((0, -0.09, 1.62))

    def where(key):
        bpy.context.view_layer.update()
        cam = next(c for c in cams if c["auteur_shot"] == key)
        return cam, world_to_camera_view(scene, cam, eyes)

    cam, p = where("1")  # extreme close-up: eyes dead centre, camera in front (-Y)
    assert abs(p.x - 0.5) < 0.02 and abs(p.y - 0.5) < 0.02 and p.z > 0, p
    assert cam.matrix_world.translation.y < -0.2
    _, p = where("4")  # medium shot: eyes on the upper third
    assert abs(p.x - 0.5) < 0.02 and abs(p.y - 2 / 3) < 0.03, p
    cam, p = where("6")  # profile: from the side
    assert abs(cam.matrix_world.translation.x) > 5 * abs(cam.matrix_world.translation.y - eyes.y), cam.matrix_world
    assert 0 < p.x < 1 and 0 < p.y < 1

    # Follows the actor walking, not the head turning.
    before = cam.matrix_world.copy()
    rig.location = (1.0, 0, 0)
    bpy.context.view_layer.update()
    assert (cam.matrix_world.translation - before.translation - Vector((1, 0, 0))).length < 1e-4
    rig.pose.bones["head"].rotation_mode = "XYZ"
    rig.pose.bones["head"].rotation_euler = (0, 0, 0.6)
    bpy.context.view_layer.update()
    turned = cam.matrix_world.to_quaternion().rotation_difference(before.to_quaternion()).angle
    assert turned < 1e-4, turned
    rig.location = (0, 0, 0)
    rig.pose.bones["head"].rotation_euler = (0, 0, 0)

    # Cuts become markers: cameras bound to shots, lights as "Light: ..." markers.
    assert shots.cut_to(scene, "2", frame=10).name.startswith("Shot 2")
    shots.cut_to(scene, "6", frame=30)
    shots.light_to(scene, "Rembrandt", frame=10)
    shots.light_to(scene, "Red Alarm", frame=30)
    marks = sorted((m.frame, m.camera["auteur_shot"]) for m in scene.timeline_markers if m.camera)
    assert marks == [(10, "2"), (30, "6")], marks
    assert sorted(m.name for m in shots.edit_markers(scene, "light")) == ["Light: Red Alarm", "Light: Rembrandt"]
    key = bpy.data.objects["Auteur Key"]
    scene.frame_set(20)
    assert scene.camera["auteur_shot"] == "2"
    assert abs(key.data.energy - 80) < 1e-4 and key.data.color[1] > 0.8, (key.data.energy, key.data.color[:])
    scene.frame_set(29)
    assert abs(key.data.energy - 80) < 1e-4  # a cut, not a fade into the next setup
    scene.frame_set(31)
    assert scene.camera["auteur_shot"] == "6" and key.data.color[1] < 0.1, key.data.color[:]
    assert bpy.data.objects["Auteur Fill"].hide_render  # Red Alarm has no fill

    shots.clear_cuts(scene)
    assert not scene.timeline_markers


def test_light_rigs_library_bank_tweak_and_angles():
    from auteur import lights, shots
    from mathutils import Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    rig = _chain_armature("Actor", [("head", (0, 0, 1.5), (0, 0, 1.75), None)])
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    scene.collection.objects.link(sun)
    shots.build(scene, rig)
    eyes = bpy.data.objects[shots.TARGET_NAME]
    bpy.context.view_layer.update()

    # Shift+1.. = the bank (the default one until you change it), Shift+0 = the scene's lights.
    assert shots.bank_key(scene, 1) == "Three-Point" and shots.bank_key(scene, 0) == lights.OFF
    assert len(lights.LIBRARY) >= 20 and all(len(l) for _c, _n, _a, l in lights.LIBRARY)
    scene.world = bpy.data.worlds.new("Sky")
    scene.world.use_nodes = True
    bg = next(n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Strength"].default_value = 2.0
    assert shots.light_to(scene, "Three-Point") == "Three-Point"
    on = {r for r, o in lights.pool().items() if not o.hide_render}
    assert on == {"Key", "Fill", "Back"}, on
    assert sun.hide_render  # the rig is the whole look...
    bpy.context.view_layer.update()
    key = lights.pool()["Key"]
    to_eyes = (eyes.matrix_world.translation - key.matrix_world.translation).normalized()
    aim = key.matrix_world.to_quaternion() @ Vector((0, 0, -1))
    assert aim.dot(to_eyes) > 0.999, aim.dot(to_eyes)  # aimed at the face
    assert key.matrix_world.translation.y < eyes.matrix_world.translation.y  # in front of it (-Y)
    assert abs(bg.inputs["Strength"].default_value - 2.0 * lights.LIBRARY_AMBIENT["Three-Point"]) < 1e-4
    shots.light_to(scene, "Noir")  # each rig sets its own ambient, from the world's own strength
    assert abs(bg.inputs["Strength"].default_value - 2.0 * lights.LIBRARY_AMBIENT["Noir"]) < 1e-4
    # Sharp Shadows (default): pin-point source, unfiltered shadow map; off: the rig's own soft size.
    noir_key = next(sp for sp in lights.LIBRARY_RIGS["Noir"] if sp["role"] == "Key")
    k = lights.pool()["Key"].data
    assert scene.auteur_shots.sharp_shadows
    assert k.shadow_soft_size <= lights.SHARP_SIZE and k.shadow_filter_radius == 0.0
    assert next(sp for sp in lights.capture(scene) if sp["role"] == "Key")["size"] == round(noir_key["size"], 3)
    scene.auteur_shots.sharp_shadows = False
    assert abs(k.shadow_soft_size - noir_key["size"]) < 1e-6 and k.shadow_filter_radius == 1.0
    scene.auteur_shots.sharp_shadows = True
    assert k.shadow_soft_size <= lights.SHARP_SIZE
    # Area-light rigs stay lit when sharp (EEVEE blacks out area lights under ~7 mm).
    shots.light_to(scene, "Three-Point")
    assert all(o.data.size >= lights.SHARP_AREA - 1e-6 for o in lights.pool().values()
               if not o.hide_render and o.data.type == "AREA")
    head = bpy.data.objects.new("Head", bpy.data.meshes.new("Head"))
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=0.3)
    bm.to_mesh(head.data)
    bm.free()
    head.location = eyes.matrix_world.translation
    scene.collection.objects.link(head)
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    scene.collection.objects.link(cam)
    cam.location = head.location + Vector((0, -2.0, 0))
    cam.rotation_euler = (math.pi / 2, 0, 0)
    scene.camera = cam
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = scene.render.resolution_y = 48
    scene.render.resolution_percentage = 100
    scene.eevee.taa_render_samples = 4
    scene.render.filepath = os.path.join(tempfile.mkdtemp(), "lit.png")
    bright = {}
    for sharp in (False, True):
        scene.auteur_shots.sharp_shadows = sharp
        px = _render(scene, size=48)
        bright[sharp] = float(np.percentile(px[..., :3].mean(-1), 95))
    assert bright[True] > 0.5 * bright[False] > 0.01, bright
    head.hide_render = True
    shots.light_to(scene, lights.OFF)
    assert bg.inputs["Strength"].default_value == 2.0
    assert not sun.hide_render and all(o.hide_render for o in lights.pool().values())  # ...until it's off

    # Flicker renders: the fire's energy moves frame to frame.
    shots.light_to(scene, "Firelight")
    fire = lights.pool()["Fire"]
    values = set()
    for f in range(1, 12):
        scene.frame_set(f)
        values.add(round(fire.data.energy, 2))
    assert len(values) > 5 and min(values) > 0, values
    shots.light_to(scene, "Rembrandt")
    assert lights.pool()["Key"].data.animation_data is None or lights._energy_curve(lights.pool()["Key"].data) is None

    # Tweak in the viewport, save as your own rig; it comes back exactly.
    assert not lights.edited(scene)
    key = lights.pool()["Key"]
    key.location.x += 0.3
    key.data.energy = 123
    assert lights.edited(scene)
    assert bpy.ops.auteur.light_rig_save_new("EXEC_DEFAULT", name="Mine") == {"FINISHED"}
    assert [r.name for r in scene.auteur_shots.rigs][-1] == "Mine" and not lights.edited(scene)
    moved = key.location.copy()
    shots.light_to(scene, "Split")
    shots.light_to(scene, "Mine")
    assert (lights.pool()["Key"].location - moved).length < 1e-3 and abs(lights.pool()["Key"].data.energy - 123) < 0.01

    # Renaming a rig follows it into the cuts, on screen and in every take.
    take = bpy.data.actions.new("Ada_face_gui_FaceTake_01")
    take.use_fake_user = True
    shots.set_active_take(scene, take)
    shots.light_to(scene, "Mine", frame=5)
    shots.set_active_take(scene, take, load=False)
    scene.auteur_shots.rigs["Mine"].name = "Moody"
    assert [m.name for m in shots.edit_markers(scene, "light")] == ["Light: Moody"]
    assert "Light: Moody" in take[shots.EDIT_KEY] and scene.auteur_shots.light_rig == "Moody"
    scene.auteur_shots.rigs["Moody"].name = "Rembrandt"  # taken: refused
    assert "Moody" in scene.auteur_shots.rigs

    # Your own angles sit after the built-in shots, on letter keys, and cut like them.
    cam = bpy.data.objects.new("Angle Q", bpy.data.cameras.new("Angle Q"))
    bpy.data.collections[shots.CAM_COLLECTION].objects.link(cam)
    cam["auteur_shot"], cam["auteur_label"] = "Q", "Over Shoulder"
    assert shots.shot_cameras(scene)[-1] == cam and shots.custom_cameras(scene) == [cam]
    assert shots.cut_to(scene, "Q", frame=20) == cam and shots.shot_label(cam) == "Over Shoulder"
    shots.set_active_take(scene, take, load=False)
    shots.delete_angle(scene, cam)
    shots.load_edit(scene, take)  # its cut is skipped, not left behind as a dead marker
    assert all(m.camera is not None for m in shots.edit_markers(scene, "cam"))
    assert not [m for m in scene.timeline_markers if m.name == "Angle Q"]


def test_shot_edit_per_take_punch_in_and_delete():
    from auteur import shots
    bpy.ops.wm.read_factory_settings(use_empty=True)
    auteur.register()
    scene = bpy.context.scene
    gui = _chain_armature("Ada_face_gui", [("CTRL_C_jaw", (0, 0, 0), (0, 0, 0.1), None)])
    rig = _chain_armature("Actor", [("head", (0, 0, 1.5), (0, 0, 1.75), None)])
    shots.build(scene, rig)
    take1 = bpy.data.actions.new("Ada_face_gui_FaceTake_01")
    take2 = bpy.data.actions.new("Ada_face_gui_FaceTake_02")
    for t in (take1, take2):
        t.use_fake_user = True

    # Each take keeps its own edit; loading a take brings its cuts back.
    shots.set_active_take(scene, take1)
    shots.cut_to(scene, "2", frame=10)
    shots.set_active_take(scene, take2)
    assert not shots.edit_markers(scene)
    shots.cut_to(scene, "6", frame=5)
    shots.set_active_take(scene, take1)
    assert [(m.frame, m.name) for m in shots.edit_markers(scene)] == [(10, "Shot 2 Close-Up")]
    shots.set_active_take(scene, take2)
    assert [(m.frame, m.name) for m in shots.edit_markers(scene)] == [(5, "Shot 6 Profile")]

    # Punch-in: a pass from frame 1 replaces old cuts up to each new cut, and up to where it stops.
    shots.clear_cuts(scene)
    for f, k in ((5, "1"), (20, "3"), (40, "4"), (60, "5")):
        shots.cut_to(scene, k, frame=f)
    shots.begin_pass(1)
    shots.cut_to(scene, "2", frame=10)
    shots.cut_to(scene, "6", frame=30)
    shots.end_pass(scene, 50)
    assert [(m.frame, m.camera["auteur_shot"]) for m in sorted(shots.edit_markers(scene), key=lambda m: m.frame)] ==         [(10, "2"), (30, "6"), (60, "5")]
    # Just watching (a pass with no cuts) erases nothing.
    shots.begin_pass(1)
    shots.end_pass(scene, 100)
    assert len(shots.edit_markers(scene)) == 3

    # Delete: the take, its head turns, its stylized copy and (if loaded) its cuts go.
    from auteur import face as face_mod
    head = bpy.data.actions.new("Actor_HeadTake_02")
    take2[face_mod.HEAD_TAKE_KEY] = head.name
    styl = bpy.data.actions.new(take2.name + ".auteur")
    face_mod.delete_take(gui, take2)
    assert not any(bpy.data.actions.get(n) for n in ("Ada_face_gui_FaceTake_02", "Actor_HeadTake_02",
                                                     "Ada_face_gui_FaceTake_02.auteur"))
    assert not shots.edit_markers(scene) and shots.active_take(scene) is None
    assert bpy.data.actions.get("Ada_face_gui_FaceTake_01") is not None



if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        only = os.environ.get("AUTEUR_TEST", "")  # e.g. AUTEUR_TEST=camera_moves: just the matching tests
        if name.startswith("test_") and callable(fn) and only in name:
            try:
                fn()
                print("PASS", name)
            except Exception as e:  # noqa: BLE001
                failed += 1
                import traceback
                traceback.print_exc()
                print("FAIL", name, repr(e))
    print(f"RESULT {failed} failed")
    if failed:
        raise SystemExit(1)
