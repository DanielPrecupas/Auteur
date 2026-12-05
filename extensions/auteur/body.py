"""Put a MetaHuman head on any rigged body.

The body keeps its whole skeleton (so body capture such as PoseCap still finds its neck
and head), its own head and neck are hidden with a Mask modifier, and the MetaHuman head
rig is bone-parented to the body's chest as one rigid piece. The head rig's own bones stay
free for the iPhone (face + head turns); nothing is chained, so nothing compounds.
"""
import re

import bpy
from mathutils.bvhtree import BVHTree

from . import face

HIDE_GROUP = "auteur_hidden_head"
MASK_NAME = "Auteur: hide body head"
NECK_RE = re.compile(r"neck", re.IGNORECASE)
HEAD_NECK_BONE = "neck_01"  # MetaHuman head rig: where the head meets the body


def _depth(bone):
    d = 0
    while bone.parent is not None:
        bone, d = bone.parent, d + 1
    return d


def find_neck(body):
    """The body's lowest neck bone (Mixamo, UE, MPFB, Rigify, SMPL-X names all contain 'neck')."""
    necks = [b for b in body.data.bones if NECK_RE.search(b.name)]
    return min(necks, key=_depth) if necks else None


def head_bones(neck):
    return [neck] + list(neck.children_recursive)


def body_meshes(body):
    return [o for o in bpy.data.objects if o.type == "MESH"
            and any(m.type == "ARMATURE" and m.object == body for m in o.modifiers)]


def _cover_tree(head_rig):
    """BVH of the MetaHuman head mesh (biggest mesh on the head rig), in world space."""
    meshes = [o for o in head_rig.children if o.type == "MESH"]
    if not meshes:
        return None
    head = max(meshes, key=lambda o: len(o.data.vertices))
    dg = bpy.context.evaluated_depsgraph_get()
    ev = head.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        verts = [head.matrix_world @ v.co for v in me.vertices]
        polys = [tuple(p.vertices) for p in me.polygons]
    finally:
        ev.to_mesh_clear()
    return BVHTree.FromPolygons(verts, polys)


def hide_body_head(body, neck, threshold=0.5, head_rig=None, cover=0.02):
    """Mask out every body vertex that mostly follows the neck/head bones, plus (with
    ``head_rig``) body skin lying within ``cover`` metres of the MetaHuman bust, so the two
    surfaces don't fight where they overlap."""
    names = {b.name for b in head_bones(neck)}
    tree = _cover_tree(head_rig) if head_rig is not None and cover > 0 else None
    hidden_total = 0
    for mesh in body_meshes(body):
        groups = {g.index for g in mesh.vertex_groups if g.name in names}
        hide = [v.index for v in mesh.data.vertices
                if sum(g.weight for g in v.groups if g.group in groups) >= threshold
                or (tree is not None and tree.find_nearest(mesh.matrix_world @ v.co, cover)[0] is not None)]
        vg = mesh.vertex_groups.get(HIDE_GROUP) or mesh.vertex_groups.new(name=HIDE_GROUP)
        vg.remove(list(range(len(mesh.data.vertices))))
        vg.add(hide, 1.0, "REPLACE")
        mask = mesh.modifiers.get(MASK_NAME) or mesh.modifiers.new(MASK_NAME, "MASK")
        mask.vertex_group, mask.invert_vertex_group = HIDE_GROUP, True
        mesh.modifiers.move(mesh.modifiers.find(MASK_NAME), 0)  # cut by rest weights, before deforming
        hidden_total += len(hide)
    return hidden_total


def _clear_old_follow(head_rig):
    """Remove the earlier per-bone Child Of chain (it compounded and broke the head)."""
    for pb in head_rig.pose.bones:
        for c in [c for c in pb.constraints if c.name.startswith("Auteur: follow body")]:
            pb.constraints.remove(c)


def attach_head(head_rig, body, align=True):
    """Parent the MetaHuman head rig to the body's chest (the neck's parent bone).

    ``align`` first moves the head so its neck base sits on the body's neck base.
    Returns (chest bone name, number of hidden body vertices).
    """
    neck = find_neck(body)
    if neck is None:
        raise RuntimeError(f"No neck bone found in {body.name}")
    chest = neck.parent or neck
    _clear_old_follow(head_rig)

    head_rig.parent = None
    bpy.context.view_layer.update()
    if align:
        base = head_rig.data.bones.get(HEAD_NECK_BONE)
        if base is not None:
            target = body.matrix_world @ body.pose.bones[neck.name].head
            current = head_rig.matrix_world @ base.head_local
            head_rig.location += target - current
            bpy.context.view_layer.update()

    world = head_rig.matrix_world.copy()
    head_rig.parent, head_rig.parent_type, head_rig.parent_bone = body, "BONE", chest.name
    head_rig.matrix_parent_inverse.identity()
    bpy.context.view_layer.update()
    head_rig.matrix_world = world
    bpy.context.view_layer.update()
    return chest.name, hide_body_head(body, neck, head_rig=head_rig)


def detach_head(head_rig, body=None):
    world = head_rig.matrix_world.copy()
    head_rig.parent = None
    head_rig.matrix_world = world
    for mesh in body_meshes(body) if body else ():
        mask = mesh.modifiers.get(MASK_NAME)
        if mask:
            mesh.modifiers.remove(mask)


def scene_head_rigs():
    props = getattr(bpy.context.scene, "character_dna", None)
    return [i.head_rig for i in getattr(props, "rig_instance_list", ()) if getattr(i, "head_rig", None)]


def pick_body(context):
    obj = context.active_object
    if obj is not None and obj.type == "MESH":
        obj = next((m.object for m in obj.modifiers if m.type == "ARMATURE" and m.object), None)
    if obj is None or obj.type != "ARMATURE" or face.is_face_board(obj) or obj in scene_head_rigs():
        return None
    return obj


class AUTEUR_OT_attach_head(bpy.types.Operator):
    """Put the MetaHuman head on the selected body: hide the body's head, parent the head to its chest"""
    bl_idname = "auteur.attach_head"
    bl_label = "Attach MetaHuman Head"
    bl_options = {"REGISTER", "UNDO"}

    align: bpy.props.BoolProperty(name="Snap to Neck", default=True,
                                  description="Move the head so its neck base sits on the body's neck")

    @classmethod
    def poll(cls, context):
        return pick_body(context) is not None and bool(scene_head_rigs())

    def execute(self, context):
        body = pick_body(context)
        head_rig = scene_head_rigs()[0]
        try:
            chest, hidden = attach_head(head_rig, body, self.align)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"{head_rig.name} rides on {body.name}:{chest}; hid {hidden} body vertices")
        return {"FINISHED"}


class AUTEUR_OT_detach_head(bpy.types.Operator):
    """Take the MetaHuman head off the body and show the body's own head again"""
    bl_idname = "auteur.detach_head"
    bl_label = "Detach Head"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        for rig in scene_head_rigs():
            if rig.parent is not None:
                detach_head(rig, rig.parent)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Mirror Me for PoseCap body capture
# ---------------------------------------------------------------------------
# SMPL-X body joints in PoseCap's order (posecap_core.BODY_JOINT_NAMES); kept here so the
# mirror works without importing PoseCap.
SMPLX_BODY = ('left_hip', 'right_hip', 'spine1', 'left_knee', 'right_knee', 'spine2',
              'left_ankle', 'right_ankle', 'spine3', 'left_foot', 'right_foot', 'neck',
              'left_collar', 'right_collar', 'head', 'left_shoulder', 'right_shoulder',
              'left_elbow', 'right_elbow', 'left_wrist', 'right_wrist')


def _side_swap(names):
    index = {n: i for i, n in enumerate(names)}
    swap = lambda n: n.replace("left_", "\0").replace("right_", "left_").replace("\0", "right_")  # noqa: E731
    return [index.get(swap(n), i) for i, n in enumerate(names)]


BODY_SWAP = _side_swap(SMPLX_BODY)


def _reflect(aa):
    """Mirror an axis-angle rotation across the left/right (YZ) plane: M R M, M = diag(-1,1,1)."""
    x, y, z = aa
    return [x, -y, -z]


def mirror_payload(pose):
    """Left/right mirror of a PoseCap SMPL-X pose: you raise your right arm, she raises her left
    (like a mirror). Joints swap sides, rotations reflect, sideways travel flips."""
    import dataclasses
    body = list(pose.body_pose)
    if len(body) == len(BODY_SWAP):
        body = [_reflect(body[j]) for j in BODY_SWAP]
    else:
        body = [_reflect(r) for r in body]
    tx, ty, tz = pose.transl
    return dataclasses.replace(
        pose,
        global_orient=_reflect(pose.global_orient),
        body_pose=body,
        left_hand_pose=[_reflect(r) for r in pose.right_hand_pose],
        right_hand_pose=[_reflect(r) for r in pose.left_hand_pose],
        jaw_pose=_reflect(pose.jaw_pose),
        transl=[-tx, ty, tz],
    )


def body_mirror_enabled():
    s = getattr(bpy.context.scene, "auteur_face", None)
    return bool(s and s.mirror)


def install_posecap_mirror():
    """Wrap PoseCap's frame applier so Mirror Me also mirrors the body. Returns True once hooked.
    A wrapper (not an edit to PoseCap) so PoseCap updates don't wipe it."""
    import sys
    import dataclasses
    mod = next((m for n, m in list(sys.modules.items()) if n.endswith("posecap_addon.apply_timer")), None)
    timer_cls = getattr(mod, "PoseApplyTimer", None)
    if timer_cls is None:
        return False
    if getattr(timer_cls, "_auteur_mirror", False):
        return True
    original = timer_cls._apply_frame

    def _apply_frame(self, frame):
        if frame.pose is not None and body_mirror_enabled():
            try:
                frame = dataclasses.replace(frame, pose=mirror_payload(frame.pose))
            except Exception as e:  # noqa: BLE001 - never break PoseCap's stream
                print("Auteur: body mirror skipped:", e)
        return original(self, frame)

    timer_cls._apply_frame = _apply_frame
    timer_cls._auteur_mirror = True
    timer_cls._auteur_original_apply = original
    return True


def uninstall_posecap_mirror():
    import sys
    for n, m in list(sys.modules.items()):
        cls = getattr(m, "PoseApplyTimer", None) if n.endswith("posecap_addon.apply_timer") else None
        if cls is not None and getattr(cls, "_auteur_mirror", False):
            cls._apply_frame = cls._auteur_original_apply
            cls._auteur_mirror = False


_tries = [0]


def _retry_install():
    _tries[0] += 1  # PoseCap may load after Auteur; give up after ~2 minutes
    return None if install_posecap_mirror() or _tries[0] > 60 else 2.0


def prop_bone(rig, where):
    """Bone a prop rides on: the head itself, or the chest (doesn't turn when the head turns)."""
    head = next((b for b in rig.data.bones if b.name.lower() == "head"), None)
    if head is None:
        return None
    if where == "HEAD":
        return head
    bone = head.parent
    while bone is not None and "spine" not in bone.name.lower():
        bone = bone.parent
    return bone or head.parent or head


def stick_to(obj, rig, bone):
    """Parent ``obj`` to ``bone`` of ``rig`` without moving it."""
    world = obj.matrix_world.copy()
    obj.parent, obj.parent_type, obj.parent_bone = rig, "BONE", bone.name
    obj.matrix_parent_inverse.identity()
    obj.matrix_world = world


class AUTEUR_OT_stick_to(bpy.types.Operator):
    """Make the selected props (hat, glasses, poncho...) move with the performer's head or chest"""

    bl_idname = "auteur.stick_to"
    bl_label = "Stick to Head"
    bl_options = {"REGISTER", "UNDO"}

    where: bpy.props.EnumProperty(items=[("HEAD", "Head", "Turns with the head"),
                                         ("CHEST", "Chest", "Follows the body, not the head turning")])

    def execute(self, context):
        rigs = scene_head_rigs()
        if not rigs:
            self.report({"ERROR"}, "No Character DNA head in this scene")
            return {"CANCELLED"}
        rig = rigs[0]
        bone = prop_bone(rig, self.where)
        skip = set(rigs) | {o for o in bpy.data.objects
                            if any(m.type == "ARMATURE" and m.object in rigs for m in getattr(o, "modifiers", ()))}
        props = [o for o in context.selected_objects if o not in skip and not face.is_face_board(o)]
        if bone is None or not props:
            self.report({"ERROR"}, "Select the props to stick (not the head or its rig)")
            return {"CANCELLED"}
        context.view_layer.update()
        for obj in props:
            stick_to(obj, rig, bone)
        self.report({"INFO"}, f"{len(props)} on {rig.name} : {bone.name}")
        return {"FINISHED"}


classes = (AUTEUR_OT_attach_head, AUTEUR_OT_detach_head, AUTEUR_OT_stick_to)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if not install_posecap_mirror():
        bpy.app.timers.register(_retry_install, first_interval=1.0, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_retry_install):
        bpy.app.timers.unregister(_retry_install)
    uninstall_posecap_mirror()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
