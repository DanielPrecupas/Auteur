"""Run inside Blender:
    blender --background --factory-startup --python-exit-code 1 --python tests/test_in_blender.py
"""
import math
import os
import random
import sys
import tempfile
import time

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
    s = obj.auteur_perf
    s.smooth, s.exaggerate, s.pose_to_pose, s.step = 0.0, 1.0, False, 1
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_raw_untouched_and_reapply_idempotent():
    obj = make_rig()
    raw = obj.animation_data.action
    before = curve(obj, LOC, 0)
    settings(obj, smooth=2.0, exaggerate=1.3, step=2)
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


def test_step_uses_stepped_modifier():
    obj = make_rig()
    settings(obj, step=3)
    performance.stylize(obj)
    fcs = list(performance.action_fcurves(obj, obj.animation_data.action))
    assert fcs and all(any(m.type == "STEPPED" and m.frame_step == 3 for m in fc.modifiers) for fc in fcs)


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
    settings(obj, step=2)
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
    group = style.group_node(scene)
    assert group is not None
    img = bpy.data.images[style.BAYER_NAME]
    assert tuple(img.size) == (64, 48)
    path = os.path.join(tempfile.mkdtemp(), "out.png")
    scene.render.filepath = path
    scene.render.image_settings.file_format = "PNG"
    bpy.ops.render.render(write_still=True)
    out = bpy.data.images.load(path)
    px = np.array(out.pixels[:]).reshape(48, 64, 4)[..., :3]
    for c in range(3):
        assert len(np.unique(np.round(px[..., c], 3))) <= st.levels + 1, np.unique(px[..., c])
    assert px.mean() > 0.1, f"style crushed image to black: mean {px.mean()}"
    block = px[0:4, 0:4]
    assert np.allclose(block, block[0, 0], atol=1e-3)
    # resolution change must rebuild the dither image (was a crash in render_pre)
    scene.render.resolution_x, scene.render.resolution_y = 32, 24
    style.sync(scene)
    assert tuple(bpy.data.images[style.BAYER_NAME].size) == (32, 24)
    assert style.group_node(scene).node_tree.nodes["Bayer"].image == bpy.data.images[style.BAYER_NAME]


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


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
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
