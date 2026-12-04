"""Shot Board: cut between film-grammar camera setups and light setups live, while performing.

Build once for a subject (a rig's head, or any object). Every camera and light hangs off one
target empty that follows the head's *position* only, so framing holds while the actor moves
but cameras don't swing when the head turns.

Cuts made while recording (face take recording, or the timeline playing) are saved the way
Blender already understands: camera cuts as timeline markers bound to a camera, light cuts as
constant keyframes on the lights. Nothing custom has to run at render time.
"""
import math
import time

import bpy
from mathutils import Matrix, Vector

from . import face

CAM_COLLECTION = "Auteur Shots"
LIGHT_COLLECTION = "Auteur Lights"
TARGET_NAME = "Auteur Shot Target"
HEAD = 0.24  # metres, chin to crown of an adult head: the unit every shot is framed in

# key, name, frame height (in heads), yaw (deg, 0 = in front), pitch (deg, + = from above), roll, lens mm
SHOTS = (
    ("1", "Extreme Close-Up", 0.55, 0, 0, 0, 85),
    ("2", "Close-Up", 1.3, 0, 0, 0, 85),
    ("3", "Medium Close-Up", 2.2, 15, 0, 0, 50),
    ("4", "Medium Shot", 4.0, 0, 0, 0, 35),
    ("5", "Three-Quarter", 1.6, 40, 5, 0, 50),
    ("6", "Profile", 1.4, 90, 0, 0, 85),
    ("7", "Low Angle", 2.2, 10, -30, 0, 24),
    ("8", "High Angle", 2.2, -10, 35, 0, 35),
    ("9", "Dutch Tilt", 1.6, 25, 0, 20, 35),
    ("0", "Wide", 8.0, 0, 5, 0, 24),
)

# Light setups. Each light: (yaw, pitch, distance m, watts, color, size m). Missing light = off.
LIGHTS = ("Key", "Fill", "Rim", "Under")
WARM, COOL, WHITE = (1.0, 0.92, 0.8), (0.8, 0.88, 1.0), (1.0, 1.0, 1.0)
LIGHT_SETUPS = (
    ("Scene Lights", {}),
    ("Rembrandt", {"Key": (45, 40, 1.2, 80, WARM, 0.5), "Fill": (-50, 10, 1.5, 10, COOL, 1.0),
                   "Rim": (160, 30, 1.2, 40, WHITE, 0.5)}),
    ("Split", {"Key": (90, 5, 1.0, 80, WHITE, 0.3)}),
    ("Rim Only", {"Rim": (150, 25, 1.0, 120, WHITE, 0.4), "Fill": (-150, 25, 1.0, 120, WHITE, 0.4)}),
    ("Horror", {"Under": (0, -55, 0.8, 60, (0.7, 1.0, 0.7), 0.2)}),
    ("Noir", {"Key": (60, 55, 1.2, 150, COOL, 0.05), "Rim": (-150, 20, 1.2, 20, COOL, 0.1)}),
    ("Red Alarm", {"Key": (30, 30, 1.2, 120, (1.0, 0.08, 0.05), 0.3),
                   "Rim": (170, 20, 1.2, 150, (1.0, 0.05, 0.03), 0.3)}),
    ("Beauty", {"Key": (0, 30, 1.2, 60, WARM, 1.5), "Fill": (0, -30, 1.2, 15, WHITE, 1.5),
                "Rim": (180, 40, 1.2, 30, WHITE, 0.5)}),
)
FRONTS = {"-Y": (0, -1, 0), "+Y": (0, 1, 0), "-X": (-1, 0, 0), "+X": (1, 0, 0)}


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------
def _collection(scene, name):
    coll = bpy.data.collections.get(name)
    if coll is None:
        coll = bpy.data.collections.new(name)
    if coll.name not in scene.collection.children:
        scene.collection.children.link(coll)
    return coll


def _link_only(obj, coll):
    for c in list(obj.users_collection):
        if c != coll:
            c.objects.unlink(obj)
    if obj.name not in coll.objects:
        coll.objects.link(obj)


def _depth(bone):
    d = 0
    while bone.parent is not None:
        bone, d = bone.parent, d + 1
    return d


def head_bone(rig):
    bones = rig.data.bones
    exact = next((b for b in bones if b.name.lower() == "head"), None)
    if exact is not None:
        return exact
    heads = [b for b in bones if "head" in b.name.lower()]
    return min(heads, key=_depth) if heads else None


def subject_point(obj):
    """(bone name or "", world point to frame on): the eyes if the rig has eye bones, else the head."""
    if obj.type != "ARMATURE":
        return "", obj.matrix_world.translation.copy()
    bone = head_bone(obj)
    if bone is None:
        return "", obj.matrix_world.translation.copy()
    pose = obj.pose.bones
    eyes = [pose[b.name].head for b in obj.data.bones if "eye" in b.name.lower() and b.name in pose]
    local = sum(eyes, Vector()) / len(eyes) if eyes else (pose[bone.name].head + pose[bone.name].tail) / 2
    return bone.name, obj.matrix_world @ local


def ensure_target(scene, subject):
    """Empty at the subject's eyes that follows the head bone's position (not its rotation)."""
    coll = _collection(scene, CAM_COLLECTION)
    target = bpy.data.objects.get(TARGET_NAME)
    if target is None:
        target = bpy.data.objects.new(TARGET_NAME, None)
        target.empty_display_type, target.empty_display_size = "SPHERE", 0.03
    _link_only(target, coll)
    for c in list(target.constraints):
        target.constraints.remove(c)
    bone, eyes = subject_point(subject)
    target.parent = None
    if bone:
        base = subject.matrix_world @ subject.pose.bones[bone].head
        target.location = eyes - base
        con = target.constraints.new("COPY_LOCATION")
        con.name, con.target, con.subtarget, con.use_offset = "Auteur: follow head", subject, bone, True
    else:
        target.location = eyes - subject.matrix_world.translation
        con = target.constraints.new("COPY_LOCATION")
        con.name, con.target, con.use_offset = "Auteur: follow subject", subject, True
    target["auteur_subject"] = subject.name
    return target


def _direction(front, yaw, pitch):
    f = Vector(front).normalized()
    d = f * math.cos(math.radians(pitch)) + Vector((0, 0, 1)) * math.sin(math.radians(pitch))
    return Matrix.Rotation(math.radians(yaw), 3, "Z") @ d


def _frame_distance(cam_data, frame_h, aspect):
    sensor = cam_data.sensor_width
    sensor_h = sensor / aspect if aspect >= 1 else sensor
    return (frame_h / 2) / (sensor_h / 2 / cam_data.lens)


def build(scene, subject, front="-Y", ortho=False):
    """Create (or refit) the shot cameras and light rig around ``subject``. Returns the cameras."""
    target = ensure_target(scene, subject)
    coll = _collection(scene, CAM_COLLECTION)
    aspect = (scene.render.resolution_x * scene.render.pixel_aspect_x) / max(
        1, scene.render.resolution_y * scene.render.pixel_aspect_y)
    cams = []
    for key, name, heads, yaw, pitch, roll, lens in SHOTS:
        label = f"Shot {key} {name}"
        cam = next((o for o in coll.objects if o.get("auteur_shot") == key), None)
        if cam is None:
            cam = bpy.data.objects.new(label, bpy.data.cameras.new(label))
        cam.name = label
        _link_only(cam, coll)
        cam["auteur_shot"] = key
        data = cam.data
        data.lens, data.clip_start, data.clip_end = lens, 0.01, 200.0
        data.sensor_fit = "AUTO"
        frame_h = heads * HEAD
        data.type = "ORTHO" if ortho else "PERSP"
        data.ortho_scale = frame_h * max(aspect, 1.0)
        dist = _frame_distance(data, frame_h, aspect) if not ortho else max(1.0, frame_h * 2)
        headroom = frame_h / 6 if heads > 1.5 else 0.0  # eyes on the upper third once the face is small
        aim = Vector((0, 0, -headroom))
        pos = aim + _direction(FRONTS[front], yaw, pitch) * dist
        rot = (aim - pos).to_track_quat("-Z", "Y") @ Matrix.Rotation(math.radians(roll), 4, "Z").to_quaternion()
        cam.parent = target
        cam.matrix_parent_inverse = Matrix.Identity(4)
        cam.location = pos
        cam.rotation_mode = "QUATERNION"
        cam.rotation_quaternion = rot
        cams.append(cam)
    build_lights(scene, target, front)
    return cams


def build_lights(scene, target, front="-Y"):
    coll = _collection(scene, LIGHT_COLLECTION)
    for name in LIGHTS:
        label = f"Auteur {name}"
        obj = bpy.data.objects.get(label)
        if obj is None or obj.type != "LIGHT":
            obj = bpy.data.objects.new(label, bpy.data.lights.new(label, "AREA"))
            obj.data.energy = 0.0
        _link_only(obj, coll)
        obj.parent = target
        obj.matrix_parent_inverse = Matrix.Identity(4)
        obj.rotation_mode = "QUATERNION"
        obj["auteur_front"] = front


def shot_cameras(scene):
    coll = bpy.data.collections.get(CAM_COLLECTION)
    if coll is None:
        return []
    order = {s[0]: i for i, s in enumerate(SHOTS)}
    cams = [o for o in coll.objects if o.type == "CAMERA" and o.get("auteur_shot") in order]
    return sorted(cams, key=lambda o: order[o["auteur_shot"]])


def lights(scene):
    return {n: bpy.data.objects.get(f"Auteur {n}") for n in LIGHTS}


# ---------------------------------------------------------------------------
# Cutting
# ---------------------------------------------------------------------------
def record_frame(scene, context=None):
    """Frame a cut should be saved at, or None when not recording (then a cut only previews)."""
    if not scene.auteur_shots.record_cuts:
        return None
    if face.live.recording and getattr(face.live, "rec_start_time", None) is not None:
        fps = scene.render.fps / scene.render.fps_base
        return round(face.live.rec_start_frame + (time.perf_counter() - face.live.rec_start_time) * fps)
    screen = (context or bpy.context).screen
    if screen is not None and screen.is_animation_playing:
        return scene.frame_current
    return None


def cut_to(scene, key, frame=None):
    """Make shot ``key`` the active camera; with ``frame``, save the cut as a camera marker."""
    cam = next((c for c in shot_cameras(scene) if c["auteur_shot"] == key), None)
    if cam is None:
        return None
    scene.camera = cam
    if frame is not None:
        for m in [m for m in scene.timeline_markers if m.frame == frame]:
            scene.timeline_markers.remove(m)
        marker = scene.timeline_markers.new(cam.name, frame=frame)
        marker.camera = cam
    return cam


def _make_constant(id_data):
    """A light cut is a cut, not a fade: every key on this ID holds until the next one."""
    from bpy_extras import anim_utils
    ad = id_data.animation_data
    if ad is None or ad.action is None:
        return
    bag = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
    for fc in bag.fcurves if bag else ():
        for kp in fc.keyframe_points:
            kp.interpolation = "CONSTANT"


def _key_light(obj, frame):
    obj.keyframe_insert("location", frame=frame)
    obj.keyframe_insert("rotation_quaternion", frame=frame)
    for path in ("energy", "color", "size"):
        obj.data.keyframe_insert(path, frame=frame)
    _make_constant(obj)
    _make_constant(obj.data)


def light_to(scene, index, frame=None):
    """Switch the light rig to setup ``index`` (0 = leave the scene's own lights alone)."""
    name, setup = LIGHT_SETUPS[index]
    for lname, obj in lights(scene).items():
        if obj is None:
            continue
        spec = setup.get(lname)
        if spec is None:
            obj.data.energy = 0.0
        else:
            yaw, pitch, dist, watts, color, size = spec
            pos = _direction(FRONTS.get(obj.get("auteur_front", "-Y"), FRONTS["-Y"]), yaw, pitch) * dist
            obj.location = pos
            obj.rotation_quaternion = (-pos).to_track_quat("-Z", "Y")
            obj.data.energy, obj.data.color, obj.data.size = watts, color, size
        if frame is not None:
            _key_light(obj, frame)
    scene.auteur_shots.light = index
    return name


def clear_cuts(scene):
    cams = set(shot_cameras(scene))
    for m in [m for m in scene.timeline_markers if m.camera in cams]:
        scene.timeline_markers.remove(m)
    for obj in lights(scene).values():
        if obj is not None:
            obj.animation_data_clear()
            obj.data.animation_data_clear()


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------
def pick_subject(context):
    obj = context.active_object
    if obj is not None and obj.type == "MESH":
        obj = next((m.object for m in obj.modifiers if m.type == "ARMATURE" and m.object), obj)
    if obj is not None and obj.type in {"CAMERA", "LIGHT"} or (obj and obj.name == TARGET_NAME):
        obj = None
    if obj is None or face.is_face_board(obj):
        from . import body
        rigs = body.scene_head_rigs()
        obj = rigs[0] if rigs else None
    return obj


class AuteurShotSettings(bpy.types.PropertyGroup):
    front: bpy.props.EnumProperty(
        name="Faces", description="Which way the subject faces in the world",
        items=[(k, k, f"Subject looks toward {k}") for k in FRONTS], default="-Y")
    ortho: bpy.props.BoolProperty(
        name="Flat (Orthographic)", description="No perspective: the classic sprite / 2D look", default=False)
    record_cuts: bpy.props.BoolProperty(
        name="Record Cuts", default=True,
        description="Save cuts as markers / light keys while a face take records or the timeline plays")
    light: bpy.props.IntProperty(name="Light Setup", default=0, min=0)


class AUTEUR_OT_shots_build(bpy.types.Operator):
    bl_idname = "auteur.shots_build"
    bl_label = "Build Shots"
    bl_description = "Create (or refit) the shot cameras and light rig around the selected character's head"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        subject = pick_subject(context)
        if subject is None:
            self.report({"ERROR"}, "Select the character (rig or mesh) to film")
            return {"CANCELLED"}
        s = context.scene.auteur_shots
        cams = build(context.scene, subject, s.front, s.ortho)
        if context.scene.camera not in cams:
            cut_to(context.scene, SHOTS[1][0])
        self.report({"INFO"}, f"{len(cams)} shots around {subject.name}")
        return {"FINISHED"}


class AUTEUR_OT_shot_cut(bpy.types.Operator):
    bl_idname = "auteur.shot_cut"
    bl_label = "Cut to Shot"
    bl_description = "Cut to this camera (saved as a marker while recording)"
    bl_options = {"REGISTER", "UNDO"}

    key: bpy.props.StringProperty()

    def execute(self, context):
        cam = cut_to(context.scene, self.key, record_frame(context.scene, context))
        return {"FINISHED"} if cam else {"CANCELLED"}


class AUTEUR_OT_shot_light(bpy.types.Operator):
    bl_idname = "auteur.shot_light"
    bl_label = "Light Setup"
    bl_description = "Switch the light setup (keyed while recording)"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        light_to(context.scene, self.index, record_frame(context.scene, context))
        return {"FINISHED"}


class AUTEUR_OT_shots_clear(bpy.types.Operator):
    bl_idname = "auteur.shots_clear"
    bl_label = "Clear Recorded Cuts"
    bl_description = "Remove every recorded camera cut marker and light key"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        clear_cuts(context.scene)
        return {"FINISHED"}


NUMBER_KEYS = {"ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5",
               "SIX": "6", "SEVEN": "7", "EIGHT": "8", "NINE": "9", "ZERO": "0"}
HINT = "SHOT BOARD  1-9,0 cut camera  |  Shift+1-7 lights, Shift+0 scene lights  |  Esc stop"


class AUTEUR_OT_shots_live(bpy.types.Operator):
    bl_idname = "auteur.shots_live"
    bl_label = "Live Cuts"
    bl_description = "Number keys cut cameras, Shift+number switches lights, while you perform. Esc stops"

    running = False

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D" and bool(shot_cameras(context.scene))

    def invoke(self, context, event):
        if AUTEUR_OT_shots_live.running:
            AUTEUR_OT_shots_live.running = False  # pressing the button again stops it
            return {"CANCELLED"}
        AUTEUR_OT_shots_live.running = True
        self._area = context.area
        context.space_data.region_3d.view_perspective = "CAMERA"
        context.area.header_text_set(HINT)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _finish(self):
        AUTEUR_OT_shots_live.running = False
        try:
            self._area.header_text_set(None)
        except ReferenceError:
            pass
        return {"CANCELLED"}

    def modal(self, context, event):
        if not AUTEUR_OT_shots_live.running or (event.type == "ESC" and event.value == "PRESS"):
            return self._finish()
        if event.value != "PRESS" or event.type not in NUMBER_KEYS or event.ctrl or event.alt:
            return {"PASS_THROUGH"}
        key, scene = NUMBER_KEYS[event.type], context.scene
        frame = record_frame(scene, context)
        if event.shift:
            index = int(key)
            if index < len(LIGHT_SETUPS):
                light_to(scene, index, frame)
        else:
            cut_to(scene, key, frame)
        for area in context.screen.areas:
            area.tag_redraw()
        return {"RUNNING_MODAL"}


classes = (AuteurShotSettings, AUTEUR_OT_shots_build, AUTEUR_OT_shot_cut, AUTEUR_OT_shot_light,
           AUTEUR_OT_shots_clear, AUTEUR_OT_shots_live)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.auteur_shots = bpy.props.PointerProperty(type=AuteurShotSettings)


def unregister():
    AUTEUR_OT_shots_live.running = False
    del bpy.types.Scene.auteur_shots
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
