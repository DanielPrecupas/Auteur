"""Camera moves: push in, pull out, pan, tilt, truck, pedestal, zoom, crash zoom, dolly zoom,
orbit, crane, whip pan, dutch roll, handheld.

A move is a timeline marker ("Move: Push In 48f x1"), part of the take's edit like the cuts.
It plays on the camera that's cut in, from the marker for its length, then holds; the next
camera cut starts clean from that camera's own framing. Nothing is keyframed, so a camera used
in several cuts never carries a move from one into the next, and render, scrubbing and playback
all agree. Moves in one cut stack (pan, then push in). Rename a marker to retime it ("... 24f")
or scale it ("... x2"). Sizes follow the shot: a push in covers a third of the distance to the
subject whether it's an extreme close-up or a wide.
"""
import math
import re
import time

import bpy
from mathutils import Matrix, Vector

PREFIX = "Move: "
BASE = "auteur_base"  # the camera's own framing while a move borrows it

# name: (frames at 24 fps, easing, description)
MOVES = {
    "Push In": (48, "smooth", "Dolly toward the subject: intimacy, a realization"),
    "Pull Out": (48, "smooth", "Dolly away: isolation, reveal the space"),
    "Pan Left": (36, "smooth", "Turn the camera left on the spot"),
    "Pan Right": (36, "smooth", "Turn the camera right on the spot"),
    "Tilt Up": (36, "smooth", "Tip the camera up on the spot"),
    "Tilt Down": (36, "smooth", "Tip the camera down on the spot"),
    "Truck Left": (48, "smooth", "Slide the camera sideways, left"),
    "Truck Right": (48, "smooth", "Slide the camera sideways, right"),
    "Pedestal Up": (48, "smooth", "Raise the camera straight up"),
    "Pedestal Down": (48, "smooth", "Lower the camera straight down"),
    "Zoom In": (36, "smooth", "Longer lens: flatter, closer, the camera stays put"),
    "Zoom Out": (36, "smooth", "Wider lens, the camera stays put"),
    "Crash Zoom": (6, "out", "A sudden punch-in: shock, comedy"),
    "Dolly Zoom": (60, "smooth", "Vertigo: dolly in while zooming out. The face holds, the world stretches"),
    "Orbit Left": (72, "smooth", "Arc around the subject, to the camera's left"),
    "Orbit Right": (72, "smooth", "Arc around the subject, to the camera's right"),
    "Crane Up": (60, "smooth", "Rise while keeping the subject in frame"),
    "Crane Down": (60, "smooth", "Sink while keeping the subject in frame"),
    "Whip Pan Left": (8, "whip", "A blurring snap pan left: energy, a transition"),
    "Whip Pan Right": (8, "whip", "A blurring snap pan right"),
    "Dutch Roll": (36, "smooth", "Roll into a canted angle: unease"),
    "Handheld": (0, "none", "Camera shake from here to the next cut: documentary, tension"),
}

_NAME = re.compile(r"^" + re.escape(PREFIX) + r"(.+?)(?:\s+(\d+)f)?(?:\s+x([0-9.]+))?\s*$")


def label(name, frames=None, amount=1.0):
    frames = MOVES[name][0] if frames is None else frames
    return PREFIX + name + (f" {frames}f" if frames else "") + f" x{amount:g}"


def parse(marker_name):
    """'Move: Push In 48f x1.5' -> ('Push In', 48, 1.5), or None."""
    m = _NAME.match(marker_name)
    if m is None or m.group(1) not in MOVES:
        return None
    name = m.group(1)
    frames = int(m.group(2)) if m.group(2) else MOVES[name][0]
    try:
        amount = float(m.group(3)) if m.group(3) else 1.0
    except ValueError:
        amount = 1.0
    return name, frames, amount


def _ease(kind, p):
    p = min(max(p, 0.0), 1.0)
    if kind == "out":
        return 1 - (1 - p) ** 3
    s = p * p * p * (p * (p * 6 - 15) + 10)  # smootherstep
    return s * s * (3 - 2 * s) if kind == "whip" else s


def _rot_about(point, angle, axis):
    return Matrix.Translation(point) @ Matrix.Rotation(angle, 4, axis) @ Matrix.Translation(-point)


def _frame(cam, base):
    """(pivot, up) in the camera's parent space: the subject point and world up."""
    from . import lights
    target = lights.target()
    if target is not None and cam.parent == target and cam.matrix_parent_inverse == Matrix.Identity(4):
        return Vector(), Vector((0, 0, 1))
    parent = cam.matrix_world @ cam.matrix_basis.inverted()
    to_basis = parent.inverted()
    if target is not None:
        pivot = to_basis @ target.matrix_world.translation
    else:
        pivot = base @ Vector((0, 0, -3))  # three metres ahead
    return pivot, (to_basis.to_3x3() @ Vector((0, 0, 1))).normalized()


def pose(cam, moves, frame, fps=24.0):
    """Camera matrix_basis and lens factor after ``moves`` [(start, name, frames, amount)] at ``frame``,
    starting from the stored base framing."""
    base = list(cam[BASE])
    m = Matrix([base[i:i + 4] for i in range(0, 16, 4)])
    pivot, up = _frame(cam, m)
    zoom = 1.0
    for start, name, frames, amt in moves:
        t = frame - start
        if t < 0:
            continue
        p = _ease(MOVES[name][1], t / frames if frames else 1.0)
        pos = m.translation.copy()
        axes = m.to_3x3()
        right, cam_up, fwd = axes @ Vector((1, 0, 0)), axes @ Vector((0, 1, 0)), axes @ Vector((0, 0, -1))
        dist = max((pivot - pos).length, 0.05)
        if name in ("Push In", "Pull Out"):
            d = (0.35 if name == "Push In" else -0.5) * dist * amt * p
            m = Matrix.Translation(fwd * d) @ m
        elif name in ("Pan Left", "Pan Right", "Whip Pan Left", "Whip Pan Right"):
            deg = 80 if name.startswith("Whip") else 25
            sign = 1 if name.endswith("Left") else -1
            m = _rot_about(pos, math.radians(deg * amt * p) * sign, up) @ m
        elif name in ("Tilt Up", "Tilt Down"):
            m = _rot_about(pos, math.radians(15 * amt * p) * (1 if name == "Tilt Up" else -1), right) @ m
        elif name in ("Truck Left", "Truck Right"):
            m = Matrix.Translation(right * (0.3 * dist * amt * p) * (-1 if name == "Truck Left" else 1)) @ m
        elif name in ("Pedestal Up", "Pedestal Down"):
            m = Matrix.Translation(up * (0.2 * dist * amt * p) * (1 if name == "Pedestal Up" else -1)) @ m
        elif name in ("Zoom In", "Zoom Out"):
            zoom *= 1.6 ** (amt * p * (1 if name == "Zoom In" else -1))
        elif name == "Crash Zoom":
            zoom *= 2.5 ** (amt * p)
        elif name == "Dolly Zoom":
            d = min(0.45 * amt * p, 0.9) * dist
            m = Matrix.Translation(fwd * d) @ m
            zoom *= (dist - d) / dist  # subject keeps its size, the background stretches
        elif name in ("Orbit Left", "Orbit Right"):
            m = _rot_about(pivot, math.radians(35 * amt * p) * (-1 if name == "Orbit Left" else 1), up) @ m
        elif name in ("Crane Up", "Crane Down"):
            new = pos + up * (0.4 * dist * amt * p) * (1 if name == "Crane Up" else -1)
            turn = (pivot - pos).rotation_difference(pivot - new).to_matrix().to_4x4()
            m = Matrix.Translation(new) @ turn @ Matrix.Translation(-pos) @ m
        elif name == "Dutch Roll":
            m = _rot_about(pos, math.radians(15 * amt * p), fwd) @ m
        elif name == "Handheld":
            s = t / fps  # seconds: several slow incommensurate wobbles, like a breathing operator
            yaw = 0.6 * math.sin(s * 1.3) + 0.35 * math.sin(s * 3.7 + 1.0) + 0.12 * math.sin(s * 9.1)
            pitch = 0.5 * math.sin(s * 1.7 + 2.0) + 0.3 * math.sin(s * 4.3) + 0.1 * math.sin(s * 11.3 + 0.5)
            roll = 0.3 * math.sin(s * 1.1 + 0.7) + 0.12 * math.sin(s * 5.3)
            shake = (_rot_about(pos, math.radians(yaw * amt), up) @ _rot_about(pos, math.radians(pitch * amt), right)
                     @ _rot_about(pos, math.radians(roll * amt), fwd))
            drift = (right * math.sin(s * 0.9) + cam_up * math.sin(s * 1.4 + 1.3)) * (0.006 * dist * amt)
            m = Matrix.Translation(drift) @ shake @ m
    return m, zoom


def _store(cam):
    if BASE not in cam:
        cam[BASE] = [v for row in cam.matrix_basis for v in row] + [cam.data.lens, cam.data.ortho_scale]


def reset(cam):
    """Put a moved camera back on its own framing."""
    base = cam.get(BASE)
    if base is None:
        return
    base = list(base)
    cam.matrix_basis = Matrix([base[i:i + 4] for i in range(0, 16, 4)])
    cam.data.lens, cam.data.ortho_scale = base[16], base[17]
    del cam[BASE]


def _put(cam, moves, frame, fps):
    _store(cam)
    m, zoom = pose(cam, moves, frame, fps)
    base = cam[BASE]
    cam.matrix_basis = m
    if cam.data.type == "ORTHO":
        cam.data.ortho_scale = base[17] / zoom
    else:
        cam.data.lens = base[16] * zoom


def _fps(scene):
    return scene.render.fps / scene.render.fps_base


def _stepped(scene, frame):
    """With "Step Cameras Too", moves hold on the animation cadence like everything else."""
    s = getattr(scene, "auteur_step", None)
    n = int(s.on) if s is not None else 1
    if n > 1 and s.cameras:
        return scene.frame_start + ((frame - scene.frame_start) // n) * n
    return frame


def current(scene, frame):
    """(camera, [(start, name, frames, amount)]) cut in at ``frame``, from the edit's markers."""
    from . import shots
    cuts = sorted((m.frame, m.camera) for m in shots.edit_markers(scene, "cam"))
    start, cam = -math.inf, scene.camera
    for f, c in cuts:
        if f <= frame:
            start, cam = f, c
    moves = []
    for mk in scene.timeline_markers:
        if mk.name.startswith(PREFIX) and start <= mk.frame <= frame:
            parsed = parse(mk.name)
            if parsed is not None:
                moves.append((mk.frame, *parsed))
    return cam, sorted(moves)


def move_markers(scene):
    return [m for m in scene.timeline_markers if m.name.startswith(PREFIX) and parse(m.name)]


def apply(scene, frame=None):
    """Pose the cut-in camera for ``frame`` (default: the current frame); other cameras rest."""
    frame = _stepped(scene, scene.frame_current if frame is None else frame)
    cam, moves = current(scene, frame)
    framing = scene.auteur_shots.framing if hasattr(scene, "auteur_shots") else ""
    for obj in scene.objects:
        if obj.type == "CAMERA" and BASE in obj and (obj != cam or not moves) and obj.name != framing:
            reset(obj)
    if cam is not None and cam.type == "CAMERA" and moves and cam.name != framing:
        _put(cam, moves, frame, _fps(scene))
    return cam, moves


# ---------------------------------------------------------------------------
# Live: moves played while performing without a running timeline
# ---------------------------------------------------------------------------
class _Live:
    preview = []  # [(start seconds, name, frames, amount)] when cuts aren't being recorded
    cam = None
    running = False


live = _Live()


def trigger(scene, name, context=None):
    """Start move ``name`` now: saved in the edit while recording, otherwise a preview."""
    from . import shots
    st = scene.auteur_shots
    frames = st.move_frames or MOVES[name][0]
    amount = st.move_strength
    frame = shots.record_frame(scene, context)
    if frame is not None:
        shots._place(scene, frame, "move", label(name, frames, amount))
        take = shots.active_take(scene)
        if take is not None:
            shots.save_edit(scene, take)
    else:
        if live.cam is not scene.camera:
            stop_preview(scene)
            live.cam = scene.camera
        live.preview.append((time.perf_counter(), name, frames, amount))
    screen = (context or bpy.context).screen
    if not (screen is not None and screen.is_animation_playing) and not live.running:
        live.running = True
        bpy.app.timers.register(_tick, first_interval=0.0)


def stop_preview(scene):
    if live.cam is not None:
        try:
            reset(live.cam)
        except ReferenceError:
            pass
    live.preview, live.cam = [], None


def _tick():
    from . import face, shots
    scene = bpy.context.scene
    if scene is None:
        live.running = False
        return None
    screen = bpy.context.screen
    playing = screen is not None and screen.is_animation_playing
    rec = shots.record_frame(scene)
    if playing:  # the frame handler takes over
        live.running = False
        return None
    if rec is not None:
        apply(scene, rec)
    elif live.preview and live.cam is not None:
        fps = _fps(scene)
        t0 = live.preview[0][0]
        now = (time.perf_counter() - t0) * fps
        moves = [((s - t0) * fps, n, f, a) for s, n, f, a in live.preview]
        try:
            _put(live.cam, moves, now, fps)
        except ReferenceError:
            stop_preview(scene)
    if not (shots.AUTEUR_OT_shots_live.running or face.live.recording):
        stop_preview(scene)
        live.running = False
        apply(scene)
        return None
    for area in screen.areas if screen is not None else ():
        if area.type == "VIEW_3D":
            area.tag_redraw()
    return 1.0 / max(_fps(scene), 1.0)


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------
class AUTEUR_OT_camera_move(bpy.types.Operator):
    bl_idname = "auteur.camera_move"
    bl_label = "Camera Move"
    bl_options = {"REGISTER", "UNDO"}

    move: bpy.props.StringProperty()

    @classmethod
    def description(cls, context, props):
        info = MOVES.get(props.move)
        return f"{props.move}: {info[2]}. Starts at the playhead, in this cut" if info else "Camera move"

    def execute(self, context):
        from . import shots
        scene = context.scene
        if self.move not in MOVES:
            return {"CANCELLED"}
        st = scene.auteur_shots
        frame = shots.record_frame(scene, context)
        frame = scene.frame_current if frame is None else frame
        shots._place(scene, frame, "move", label(self.move, st.move_frames or MOVES[self.move][0], st.move_strength))
        take = shots.active_take(scene)
        if take is not None:
            shots.save_edit(scene, take)
        apply(scene)
        return {"FINISHED"}


class AUTEUR_OT_moves_clear(bpy.types.Operator):
    bl_idname = "auteur.moves_clear"
    bl_label = "Clear Moves in Cut"
    bl_description = "Remove the camera moves in the cut under the playhead"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import shots
        scene = context.scene
        cuts = [m.frame for m in shots.edit_markers(scene, "cam")]
        f = scene.frame_current
        lo = max([c for c in cuts if c <= f], default=-math.inf)
        hi = min([c for c in cuts if c > f], default=math.inf)
        for m in [m for m in move_markers(scene) if lo <= m.frame < hi]:
            scene.timeline_markers.remove(m)
        take = shots.active_take(scene)
        if take is not None:
            shots.save_edit(scene, take)
        apply(scene)
        return {"FINISHED"}


classes = (AUTEUR_OT_camera_move, AUTEUR_OT_moves_clear)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    live.running = False
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
