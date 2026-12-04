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


def test_bad_csv_is_rejected():
    path = os.path.join(tempfile.mkdtemp(), "bad.csv")
    with open(path, "w") as f:
        f.write("a,b\n1,2\n")
    try:
        face.read_llf_csv(path)
        raise AssertionError("bad CSV accepted")
    except RuntimeError as e:
        assert "Live Link Face" in str(e)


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
