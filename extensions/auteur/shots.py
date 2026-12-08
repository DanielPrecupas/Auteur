"""Shot Board: cut between film-grammar camera setups and light setups live, while performing.

Build once for a subject (a rig's head, or any object). Every camera and light hangs off one
target empty that follows the head's *position* only, so framing holds while the actor moves
but cameras don't swing when the head turns.

Cuts made while recording (face take recording, or the timeline playing) are timeline markers:
camera cuts bound to a camera (Blender switches those itself, at render too), light cuts named
"Light: <rig>" (see lights.py for the rigs).

Your own angles ("Add Camera Angle") sit next to the built-in shots on keys Q-P. They live in
the .blend, not in the add-on.
"""
import json
import math
import time

import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector

from . import face, lights, moves

CAM_COLLECTION = "Auteur Shots"
TARGET_NAME = lights.TARGET_NAME
CUSTOM_KEYS = "QWERTYUIOP"  # your own angles, after the built-in 1-0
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
    """Create (or refit) the shot cameras around ``subject`` and relight it. Returns the cameras."""
    target = ensure_target(scene, subject)
    target["auteur_front"] = front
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
        cam.pop(moves.BASE, None)  # refit from scratch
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
    _style_frame(scene)
    lights.ensure_bank(scene)
    rig = scene.auteur_shots.light_rig
    if rig:
        lights.apply(scene, rig)  # the rig follows the new target
    return cams


def _style_frame(scene):
    from . import style
    st = getattr(scene, "auteur_style", None)
    if st is not None and st.enabled and style.group_node(scene) is not None:
        style.frame_only(scene, True)  # new cameras black out the outside too


def shot_cameras(scene):
    coll = bpy.data.collections.get(CAM_COLLECTION)
    if coll is None:
        return []
    order = {k: i for i, k in enumerate([s[0] for s in SHOTS] + list(CUSTOM_KEYS))}
    cams = [o for o in coll.objects if o.type == "CAMERA" and o.get("auteur_shot") in order]
    return sorted(cams, key=lambda o: order[o["auteur_shot"]])


def custom_cameras(scene):
    return [c for c in shot_cameras(scene) if c["auteur_shot"] in CUSTOM_KEYS]


def shot_label(cam):
    return cam.get("auteur_label") or cam.name.split(" ", 2)[-1]


# ---------------------------------------------------------------------------
# Cutting: the edit
# ---------------------------------------------------------------------------
# An edit is timeline markers: camera cuts (markers bound to a shot camera, which Blender
# switches on by itself, at render too) and light cuts ("Light: Noir" markers, applied by a
# frame-change handler). Each take keeps its own edit in a custom property; the timeline shows
# the edit of the take that's loaded.
LIGHT_PREFIX = "Light: "
EDIT_KEY = "auteur_edit"
ACTIVE_TAKE = "auteur_take"


def _kind(marker, cams):
    if marker.camera is not None and marker.camera in cams:
        return "cam"
    if marker.name.startswith(LIGHT_PREFIX):
        return "light"
    if marker.name.startswith(moves.PREFIX):
        return "move"
    return None


def edit_markers(scene, kind=None):
    cams = set(shot_cameras(scene))
    return [m for m in scene.timeline_markers if _kind(m, cams) and (kind is None or _kind(m, cams) == kind)]


def save_edit(scene, action):
    action[EDIT_KEY] = json.dumps(sorted([m.frame, m.name, m.camera.name if m.camera else ""]
                                         for m in edit_markers(scene)))


def load_edit(scene, action):
    for m in edit_markers(scene):
        scene.timeline_markers.remove(m)
    for frame, name, cam in json.loads(action.get(EDIT_KEY, "[]")) if action is not None else ():
        obj = bpy.data.objects.get(cam) if cam else None
        if cam and obj is None:
            continue  # a camera angle that was deleted since
        m = scene.timeline_markers.new(name, frame=frame)
        m.camera = obj
    _lights_at(scene, scene.frame_current)


def active_take(scene):
    return bpy.data.actions.get(scene.get(ACTIVE_TAKE, ""))


def set_active_take(scene, action, load=True):
    """Store the current edit on the take it belongs to, then show ``action``'s edit (None: empty)."""
    old = active_take(scene)
    if old is not None and old != action:
        save_edit(scene, old)
    if load:
        load_edit(scene, action)
    elif action is not None:
        save_edit(scene, action)  # the markers on screen *are* this take's edit (fresh recording)
    scene[ACTIVE_TAKE] = action.name if action is not None else ""


class _Pass:
    """Punch-in recording: while cuts are recorded during playback, each new cut replaces the
    old cuts between the previous one and it; stopping replaces up to where you stopped."""
    active = False
    prev = {}
    cut = set()
    last_frame = None


rec_pass = _Pass()


def begin_pass(frame):
    rec_pass.active, rec_pass.prev, rec_pass.cut, rec_pass.last_frame = True, {
        "cam": frame - 1, "light": frame - 1, "move": frame - 1}, set(), frame


def end_pass(scene, frame):
    if rec_pass.active:
        for kind in rec_pass.cut:
            for m in edit_markers(scene, kind):
                if rec_pass.prev[kind] < m.frame <= frame:
                    scene.timeline_markers.remove(m)
    rec_pass.active = False


def _place(scene, frame, kind, name, cam=None):
    lo = rec_pass.prev[kind] if rec_pass.active else frame - 1
    for m in edit_markers(scene, kind):
        if lo < m.frame <= frame:
            scene.timeline_markers.remove(m)
    if rec_pass.active:
        rec_pass.prev[kind] = frame
        rec_pass.cut.add(kind)
    marker = scene.timeline_markers.new(name, frame=frame)
    marker.camera = cam
    return marker


def record_frame(scene, context=None):
    """Frame a cut is saved at, or None when not recording (then a cut only previews)."""
    if not scene.auteur_shots.record_cuts:
        return None
    screen = (context or bpy.context).screen
    if screen is not None and screen.is_animation_playing:
        return scene.frame_current
    if face.live.recording and getattr(face.live, "rec_start_time", None) is not None:
        fps = scene.render.fps / scene.render.fps_base  # recording without a running playhead
        return round(face.live.rec_start_frame + (time.perf_counter() - face.live.rec_start_time) * fps)
    return None


def cut_to(scene, key, frame=None):
    """Make shot ``key`` the active camera; with ``frame``, save the cut in the edit."""
    cam = next((c for c in shot_cameras(scene) if c["auteur_shot"] == key), None)
    if cam is None:
        return None
    if moves.live.cam is not None and moves.live.cam != cam:
        moves.stop_preview(scene)  # a previewed move ends at the cut
    scene.camera = cam
    if frame is not None:
        _place(scene, frame, "cam", cam.name, cam)
    return cam


def _rig_at(scene, frame):
    marks = [m for m in edit_markers(scene, "light") if m.frame <= frame]
    return max(marks, key=lambda m: m.frame).name[len(LIGHT_PREFIX):] if marks else None


def cut_at(scene, frame):
    """The camera or light cut exactly at ``frame``, or None."""
    cams = set(shot_cameras(scene))
    return next((m for m in edit_markers(scene) if m.frame == frame and _kind(m, cams) in ("cam", "light")), None)


def _save(scene):
    take = active_take(scene)
    if take is not None:
        save_edit(scene, take)


def make_cut(scene, frame=None):
    """Commit what the view shows now as a cut at ``frame`` (default: the playhead): the previewed
    camera angle, plus the previewed light rig if it differs from the edit's. No playback needed:
    scrub anywhere, try angles, then cut. Returns the camera, or None if it isn't a shot angle."""
    frame = scene.frame_current if frame is None else frame
    cam = scene.camera
    if cam is None or cam not in shot_cameras(scene):
        return None
    _place(scene, frame, "cam", cam.name, cam)
    rig = scene.auteur_shots.light_rig
    if rig != (_rig_at(scene, frame) or lights.OFF):
        _place(scene, frame, "light", LIGHT_PREFIX + rig)
    _save(scene)
    return cam


def shot_span(scene, frame=None):
    """(start, end) of the camera shot at ``frame``: its cut up to the next cut (end None: to the end)."""
    frame = scene.frame_current if frame is None else frame
    cuts = sorted(m.frame for m in edit_markers(scene, "cam"))
    start = max((f for f in cuts if f <= frame), default=scene.frame_start)
    end = min((f for f in cuts if f > frame), default=None)
    return start, end


def relight(scene, rig, scope="SHOT", frame=None):
    """Re-light the edit after the fact with rig ``rig``, paused, no playback.
    CUT: a light cut at the playhead. SHOT: the whole camera shot under the playhead (the light
    after it is kept). TAKE: the whole take, replacing every light cut."""
    frame = scene.frame_current if frame is None else frame
    marks = edit_markers(scene, "light")
    if scope == "CUT":
        _place(scene, frame, "light", LIGHT_PREFIX + rig)
    elif scope == "SHOT":
        start, end = shot_span(scene, frame)
        after = (_rig_at(scene, end) or lights.OFF) if end is not None else None
        for m in marks:
            if m.frame >= start and (end is None or m.frame < end):
                scene.timeline_markers.remove(m)
        scene.timeline_markers.new(LIGHT_PREFIX + rig, frame=start)
        if after is not None and after != rig and not any(m.frame == end for m in edit_markers(scene, "light")):
            scene.timeline_markers.new(LIGHT_PREFIX + after, frame=end)
    else:
        for m in marks:
            scene.timeline_markers.remove(m)
        scene.timeline_markers.new(LIGHT_PREFIX + rig, frame=scene.frame_start)
    _save(scene)
    lights.apply(scene, rig)
    return rig


def edit_rig(scene, frame=None):
    """Light rig the edit plays at ``frame`` (None: no light cuts yet, the lights stay as set)."""
    return _rig_at(scene, scene.frame_current if frame is None else frame)


def remove_cut(scene, frame=None):
    """Delete the camera / light cut at ``frame``; the cut before it carries on. Returns how many went."""
    frame = scene.frame_current if frame is None else frame
    cams = set(shot_cameras(scene))
    gone = [m for m in edit_markers(scene) if m.frame == frame and _kind(m, cams) in ("cam", "light")]
    for m in gone:
        scene.timeline_markers.remove(m)
    if gone:
        _save(scene)
        scene.frame_set(frame)  # the camera / lights of the cut before take over
    return len(gone)


def light_to(scene, name, frame=None):
    """Switch the lights to rig ``name`` (lights.OFF: the scene's own lights); with ``frame``, save the cut."""
    if not lights.apply(scene, name):
        return None
    if frame is not None:
        _place(scene, frame, "light", LIGHT_PREFIX + name)
    return name


def bank_key(scene, index):
    """Rig on Shift+``index`` (1-9; 0 = scene lights), or None."""
    if index == 0:
        return lights.OFF
    rigs = lights.bank(scene)
    return rigs[index - 1][0] if index <= len(rigs) else None


def _lights_at(scene, frame):
    marks = [m for m in edit_markers(scene, "light") if m.frame <= frame]
    if not marks:
        return
    name = max(marks, key=lambda m: m.frame).name[len(LIGHT_PREFIX):]
    if name != scene.auteur_shots.light_rig:
        lights.apply(scene, name)


def clear_cuts(scene):
    for m in edit_markers(scene):
        scene.timeline_markers.remove(m)
    take = active_take(scene)
    if take is not None:
        save_edit(scene, take)


@persistent
def _on_frame_pre(scene, *_):
    _lights_at(scene, scene.frame_current)  # light cuts, during playback and at render
    moves.apply(scene)  # camera moves, likewise


@persistent
def _on_frame_post(scene, *_):
    # The playhead looped back to the start: the pass ended at the last frame; a new one begins.
    if rec_pass.active and rec_pass.last_frame is not None and scene.frame_current < rec_pass.last_frame:
        end_pass(scene, scene.frame_end)
        begin_pass(scene.frame_current)
    rec_pass.last_frame = scene.frame_current


@persistent
def _on_play_start(scene, *_):
    begin_pass(scene.frame_current)


@persistent
def _on_play_stop(scene, *_):
    end_pass(scene, scene.frame_current)


@persistent
def _on_save(*_):
    for scene in bpy.data.scenes:
        take = active_take(scene)
        if take is not None:
            save_edit(scene, take)


HANDLERS = (("frame_change_pre", _on_frame_pre), ("frame_change_post", _on_frame_post),
            ("animation_playback_pre", _on_play_start), ("animation_playback_post", _on_play_stop),
            ("save_pre", _on_save))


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
        description="Save cuts as timeline markers while a face take records or the timeline plays")
    light_rig: bpy.props.StringProperty(name="Light Rig", default=lights.OFF)
    rigs: bpy.props.CollectionProperty(type=lights.AuteurLightRig)
    rig_index: bpy.props.IntProperty()
    light_gain: bpy.props.FloatProperty(
        name="Intensity", default=1.0, min=0.0, soft_max=4.0, update=lights._gain_update,
        description="Brightness of every rig light (your scene's scale may need more or less)")
    solo: bpy.props.BoolProperty(
        name="Rig Only", default=True, update=lights._solo_update,
        description="While a rig is on, turn off the scene's own lights and dim the world to the rig's "
                    "ambient, so the rig is the whole look")
    sharp_shadows: bpy.props.BoolProperty(
        name="Sharp Shadows", default=True, update=lights._gain_update,
        description="Pin-point rig lights with unfiltered shadows: blinds, windows and hats cut hard, "
                    "ink-like shadows (off: each rig's own soft size)")
    framing: bpy.props.StringProperty(description="Camera angle being framed")
    move_frames: bpy.props.IntProperty(
        name="Length", default=0, min=0, soft_max=240, subtype="TIME",
        description="Frames a new camera move takes (0: each move's natural length)")
    move_strength: bpy.props.FloatProperty(
        name="Strength", default=1.0, min=0.1, soft_max=3.0,
        description="Size of new camera moves (1: a classic amount, scaled to the shot)")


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
    bl_description = ("Look through this camera. While a take records or the timeline plays (Record Cuts on) it's saved as a cut; paused, it only previews: press Make Cut to keep it")
    bl_options = {"REGISTER", "UNDO"}

    key: bpy.props.StringProperty()

    def execute(self, context):
        cam = cut_to(context.scene, self.key, record_frame(context.scene, context))
        return {"FINISHED"} if cam else {"CANCELLED"}


class AUTEUR_OT_shot_light(bpy.types.Operator):
    bl_idname = "auteur.shot_light"
    bl_label = "Light Rig"
    bl_description = ("Switch to this light rig. Saved as a cut while recording; paused, it previews: keep it for the shot, the take or from here with the buttons below")
    bl_options = {"REGISTER", "UNDO"}

    rig: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return lights.target() is not None

    def execute(self, context):
        return {"FINISHED"} if light_to(context.scene, self.rig, record_frame(context.scene, context)) else {"CANCELLED"}


class AUTEUR_OT_shots_clear(bpy.types.Operator):
    bl_idname = "auteur.shots_clear"
    bl_label = "Clear Cuts"
    bl_description = "Remove every camera and light cut from the loaded take's edit"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        clear_cuts(context.scene)
        return {"FINISHED"}


class AUTEUR_OT_make_cut(bpy.types.Operator):
    bl_idname = "auteur.make_cut"
    bl_label = "Make Cut"
    bl_description = ("Cut to the angle you're previewing, at the playhead (plus its light rig, if you changed it). "
                      "Pause anywhere, try angles, then cut: no playback needed")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        scene = context.scene
        return scene.camera is not None and scene.camera in shot_cameras(scene)

    def execute(self, context):
        cam = make_cut(context.scene)
        if cam is None:
            return {"CANCELLED"}
        self.report({"INFO"}, f"Cut to {shot_label(cam)} at frame {context.scene.frame_current}")
        return {"FINISHED"}


class AUTEUR_OT_relight(bpy.types.Operator):
    bl_idname = "auteur.relight"
    bl_label = "Keep Light"
    bl_description = "Keep the light rig you're previewing"
    bl_options = {"REGISTER", "UNDO"}

    scope: bpy.props.EnumProperty(items=[
        ("CUT", "Cut Here", "Switch to this rig at the playhead"),
        ("SHOT", "This Shot", "Light the whole camera shot under the playhead with this rig"),
        ("TAKE", "Whole Take", "Light the whole take with this rig, replacing every light cut"),
    ], default="SHOT")

    @classmethod
    def description(cls, context, props):
        return {"CUT": "Switch to the previewed rig at the playhead",
                "SHOT": "Light the whole camera shot under the playhead with the previewed rig",
                "TAKE": "Light the whole take with the previewed rig, replacing every light cut"}[props.scope]

    def execute(self, context):
        relight(context.scene, context.scene.auteur_shots.light_rig, self.scope)
        return {"FINISHED"}


class AUTEUR_OT_remove_cut(bpy.types.Operator):
    bl_idname = "auteur.remove_cut"
    bl_label = "Remove Cut"
    bl_description = "Delete the cut at the playhead: the shot before it carries on"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        return {"FINISHED"} if remove_cut(context.scene) else {"CANCELLED"}


NUMBER_KEYS = {"ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5",
               "SIX": "6", "SEVEN": "7", "EIGHT": "8", "NINE": "9", "ZERO": "0"}
HINT = ("SHOT BOARD  1-9,0 shots  |  Q-P angles  |  Shift+1-9 lights  |  ←→ pan ↑↓ tilt (Shift: truck/pedestal)  "
        "Z/X push/pull  C/V zoom  B crash  N vertigo  ,/. orbit  G crane (Shift down)  J/L whip  K dutch  "
        "H handheld  |  Enter cut here  |  Esc stop")
MOVE_KEYS = {  # (key, shift) -> move
    ("LEFT_ARROW", False): "Pan Left", ("RIGHT_ARROW", False): "Pan Right",
    ("UP_ARROW", False): "Tilt Up", ("DOWN_ARROW", False): "Tilt Down",
    ("LEFT_ARROW", True): "Truck Left", ("RIGHT_ARROW", True): "Truck Right",
    ("UP_ARROW", True): "Pedestal Up", ("DOWN_ARROW", True): "Pedestal Down",
    ("Z", False): "Push In", ("X", False): "Pull Out", ("C", False): "Zoom In", ("V", False): "Zoom Out",
    ("B", False): "Crash Zoom", ("N", False): "Dolly Zoom", ("COMMA", False): "Orbit Left",
    ("PERIOD", False): "Orbit Right", ("G", False): "Crane Up", ("G", True): "Crane Down",
    ("J", False): "Whip Pan Left", ("L", False): "Whip Pan Right", ("K", False): "Dutch Roll",
    ("H", False): "Handheld",
}


def hint(scene, context):
    rec = record_frame(scene, context) is not None
    return ("● RECORDING CUTS   " if rec else "PREVIEW (cuts not saved)   ") + HINT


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
        context.area.header_text_set(hint(context.scene, context))
        self._timer = context.window_manager.event_timer_add(0.25, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _finish(self, context):
        AUTEUR_OT_shots_live.running = False
        context.window_manager.event_timer_remove(self._timer)
        if context.screen is not None and context.screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)  # Esc ends the take pass too
        try:
            self._area.header_text_set(None)
        except ReferenceError:
            pass
        return {"CANCELLED"}

    def modal(self, context, event):
        if not AUTEUR_OT_shots_live.running or (event.type == "ESC" and event.value == "PRESS"):
            return self._finish(context)
        if event.type == "TIMER":
            try:
                self._area.header_text_set(hint(context.scene, context))
            except ReferenceError:
                pass
            return {"PASS_THROUGH"}
        if event.value != "PRESS" or event.ctrl or event.alt:
            return {"PASS_THROUGH"}
        scene = context.scene
        if event.type in NUMBER_KEYS:
            key = NUMBER_KEYS[event.type]
            if event.shift:
                name = bank_key(scene, int(key))
                if name is not None:
                    light_to(scene, name, record_frame(scene, context))
            else:
                cut_to(scene, key, record_frame(scene, context))
        elif event.type in CUSTOM_KEYS and not event.shift and any(
                c["auteur_shot"] == event.type for c in custom_cameras(scene)):
            cut_to(scene, event.type, record_frame(scene, context))
        elif event.type in {"RET", "NUMPAD_ENTER"} and not event.shift:
            make_cut(scene)  # paused: commit the previewed angle at the playhead
        elif (event.type, event.shift) in MOVE_KEYS:
            moves.trigger(scene, MOVE_KEYS[(event.type, event.shift)], context)
        else:
            return {"PASS_THROUGH"}
        for area in context.screen.areas:
            area.tag_redraw()
        return {"RUNNING_MODAL"}


class AUTEUR_OT_direct_take(bpy.types.Operator):
    bl_idname = "auteur.direct_take"
    bl_label = "Direct Take"
    bl_description = ("Replay this take and cut cameras / lights live over it (keys 1-0, Shift+number). "
                      "New cuts replace the old ones from where you start; Esc or Space stops")
    bl_options = {"REGISTER", "UNDO"}

    action: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D" and bool(shot_cameras(context.scene))

    def execute(self, context):
        action = bpy.data.actions.get(self.action)
        gui = bpy.data.objects.get(self.action.split("_FaceTake_")[0]) if action else None
        if gui is None:
            return {"CANCELLED"}
        face.use_take(gui, action, play=False)
        context.scene.auteur_shots.record_cuts = True
        if not AUTEUR_OT_shots_live.running:
            bpy.ops.auteur.shots_live("INVOKE_DEFAULT")
        if not context.screen.is_animation_playing:
            bpy.ops.screen.animation_play()
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Your own camera angles
# ---------------------------------------------------------------------------
def _views(context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                yield area.spaces.active


def framing_camera(scene):
    name = scene.auteur_shots.framing
    return bpy.data.objects.get(name) if name else None


def start_framing(context, cam):
    """Look through ``cam`` with the view locked to it, so orbiting / panning / zooming moves it."""
    scene = context.scene
    moves.reset(cam)  # frame the camera itself, not a moment of a move
    scene.auteur_shots.framing = cam.name
    cam["auteur_backup"] = [v for row in cam.matrix_basis for v in row] + [cam.data.lens, cam.data.ortho_scale]
    space = context.space_data
    # A view-local camera: timeline markers can't swap it away while you frame.
    space.use_local_camera, space.camera = True, cam
    space.region_3d.view_perspective = "CAMERA"
    space.lock_camera = True


def stop_framing(context):
    scene = context.scene
    cam = framing_camera(scene)
    for space in _views(context):
        if space.use_local_camera and space.camera in {cam, None}:
            space.use_local_camera = False
        space.lock_camera = False
    scene.auteur_shots.framing = ""
    if cam is not None:
        cam.pop("auteur_backup", None)
        cam.pop("auteur_new", None)
    return cam


def add_angle(context):
    """A new camera where the view is now (or a copy of the camera you're looking through)."""
    scene = context.scene
    used = {c["auteur_shot"] for c in custom_cameras(scene)}
    key = next((k for k in CUSTOM_KEYS if k not in used), None)
    if key is None:
        return None
    space = context.space_data
    r3d = space.region_3d
    source = space.camera if space.use_local_camera and space.camera else scene.camera
    if r3d.view_perspective == "CAMERA" and source is not None and source.type == "CAMERA":
        matrix, data = source.matrix_world.copy(), source.data.copy()
    else:
        matrix, data = r3d.view_matrix.inverted(), bpy.data.cameras.new("Angle")
        data.lens, data.clip_start, data.clip_end, data.sensor_fit = space.lens, 0.01, 200.0, "AUTO"
        if r3d.view_perspective == "ORTHO":
            data.type, data.ortho_scale = "ORTHO", r3d.view_distance * 2
    label = f"Angle {key}"
    data.name = label
    cam = bpy.data.objects.new(label, data)
    _link_only(cam, _collection(scene, CAM_COLLECTION))
    cam["auteur_shot"], cam["auteur_label"], cam["auteur_new"] = key, label, 1
    cam.rotation_mode = "QUATERNION"
    target = bpy.data.objects.get(TARGET_NAME)
    if target is not None:  # follows the actor like the built-in shots
        cam.parent = target
        cam.matrix_parent_inverse = Matrix.Identity(4)
    cam.matrix_world = matrix
    _style_frame(scene)
    return cam


class AUTEUR_OT_angle_add(bpy.types.Operator):
    bl_idname = "auteur.angle_add"
    bl_label = "Add Camera Angle"
    bl_description = ("New camera from where you're looking. The view locks to it: orbit, pan, zoom to "
                      "frame the shot, then Done. Saved in this .blend, on keys Q-P in Live Cuts")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.space_data is not None and context.space_data.type == "VIEW_3D" \
            and not context.scene.auteur_shots.framing

    def execute(self, context):
        cam = add_angle(context)
        if cam is None:
            self.report({"ERROR"}, f"All {len(CUSTOM_KEYS)} angle slots are used: delete one first")
            return {"CANCELLED"}
        start_framing(context, cam)
        return {"FINISHED"}


class AUTEUR_OT_angle_edit(bpy.types.Operator):
    bl_idname = "auteur.angle_edit"
    bl_label = "Reframe Angle"
    bl_description = "Look through this angle with the view locked to it, to move it again"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return AUTEUR_OT_angle_add.poll(context)

    def execute(self, context):
        cam = bpy.data.objects.get(self.name)
        if cam is None:
            return {"CANCELLED"}
        start_framing(context, cam)
        return {"FINISHED"}


class AUTEUR_OT_angle_done(bpy.types.Operator):
    bl_idname = "auteur.angle_done"
    bl_label = "Done"
    bl_description = "Keep this framing: the angle joins the shot board"
    bl_options = {"REGISTER", "UNDO"}

    cut: bpy.props.BoolProperty(name="Cut Here", description="Also cut to it at the current frame")

    def execute(self, context):
        scene = context.scene
        cam = stop_framing(context)
        if cam is None:
            return {"CANCELLED"}
        if self.cut:
            _place(scene, scene.frame_current, "cam", cam.name, cam)
            take = active_take(scene)
            if take is not None:
                save_edit(scene, take)
        scene.camera = cam
        self.report({"INFO"}, f"{shot_label(cam)}: key {cam['auteur_shot']} in Live Cuts")
        return {"FINISHED"}


class AUTEUR_OT_angle_cancel(bpy.types.Operator):
    bl_idname = "auteur.angle_cancel"
    bl_label = "Cancel"
    bl_description = "Drop this new angle, or put a reframed one back where it was"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        cam = framing_camera(context.scene)
        new = cam is not None and cam.get("auteur_new")
        backup = list(cam.get("auteur_backup", [])) if cam is not None else []
        stop_framing(context)
        if cam is None:
            return {"CANCELLED"}
        if new:
            delete_angle(context.scene, cam)
        elif len(backup) == 18:
            cam.matrix_basis = Matrix([backup[i:i + 4] for i in range(0, 16, 4)])
            cam.data.lens, cam.data.ortho_scale = backup[16], backup[17]
        return {"FINISHED"}


def delete_angle(scene, cam):
    for m in [m for m in scene.timeline_markers if m.camera == cam]:
        scene.timeline_markers.remove(m)
    take = active_take(scene)
    if take is not None:
        save_edit(scene, take)
    data = cam.data
    bpy.data.objects.remove(cam)
    if data.users == 0:
        bpy.data.cameras.remove(data)


class AUTEUR_OT_angle_delete(bpy.types.Operator):
    bl_idname = "auteur.angle_delete"
    bl_label = "Delete Angle"
    bl_description = "Delete this camera angle and its cuts in the loaded take"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty()

    def execute(self, context):
        cam = bpy.data.objects.get(self.name)
        if cam is None:
            return {"CANCELLED"}
        if context.scene.auteur_shots.framing == cam.name:
            stop_framing(context)
        delete_angle(context.scene, cam)
        return {"FINISHED"}


classes = (AuteurShotSettings, AUTEUR_OT_shots_build, AUTEUR_OT_shot_cut, AUTEUR_OT_make_cut, AUTEUR_OT_remove_cut, AUTEUR_OT_relight, AUTEUR_OT_shot_light,
           AUTEUR_OT_shots_clear, AUTEUR_OT_shots_live, AUTEUR_OT_direct_take, AUTEUR_OT_angle_add,
           AUTEUR_OT_angle_edit, AUTEUR_OT_angle_done, AUTEUR_OT_angle_cancel, AUTEUR_OT_angle_delete)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.auteur_shots = bpy.props.PointerProperty(type=AuteurShotSettings)
    for name, fn in HANDLERS:
        handlers = getattr(bpy.app.handlers, name)
        if fn not in handlers:
            handlers.append(fn)


def unregister():
    AUTEUR_OT_shots_live.running = False
    for name, fn in HANDLERS:
        handlers = getattr(bpy.app.handlers, name)
        if fn in handlers:
            handlers.remove(fn)
    del bpy.types.Scene.auteur_shots
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
