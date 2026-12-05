"""Hand Tone: a shader for the hand-made look the dither wants.

A physically based shader gives smooth gradients and every pore; dithered, that reads as a 3D
render. Hand Tone measures the light on a plain white surface and cuts it into four flat bands
(Deep / Shadow / Mid / Light), so the dither lays one pattern per zone like screentone. Mostly
smooth normals (clean shadow shapes), occlusion in the sockets, ink at the silhouette, a drawn
highlight, flat paint. EEVEE only (Shader to RGB).

"Hand Tone Selected" swaps each material for a "(Hand)" copy with the group wired in; the
originals stay (Restore Materials swaps them back). Texture logic and drivers are kept.
"""
import bpy

GROUP = "Auteur Hand Tone"
GROUP_VERSION = 1
SUFFIX = " (Hand)"
ORIGINAL = "auteur_hand_of"
SKIN = (0.62, 0.48, 0.42, 1)


def build_group():
    ng = bpy.data.node_groups.get(GROUP)
    if ng is not None and ng.get("auteur_version", GROUP_VERSION) == GROUP_VERSION and len(ng.nodes):
        ng["auteur_version"] = GROUP_VERSION
        return ng  # materials link to its sockets: never rebuild one that's in use
    if ng is None:
        ng = bpy.data.node_groups.new(GROUP, "ShaderNodeTree")
    ng.nodes.clear()
    ng.interface.clear()
    ng["auteur_version"] = GROUP_VERSION
    io = ng.interface

    def inp(name, kind, default=None, lo=None, hi=None, desc=""):
        s = io.new_socket(name, in_out="INPUT", socket_type=kind)
        if default is not None:
            s.default_value = default
        if lo is not None:
            s.min_value, s.max_value = lo, hi
        s.description = desc
        return s

    inp("Albedo", "NodeSocketColor", (0.6, 0.45, 0.38, 1))
    inp("Normal", "NodeSocketVector")
    inp("Skin", "NodeSocketColor", SKIN, desc="Flat color the drawing is painted in (white: keep the texture)")
    inp("Albedo Detail", "NodeSocketFloat", 0.35, 0, 1, "How much of the texture (brows, lips) shows over the flat skin")
    inp("Wrinkle Detail", "NodeSocketFloat", 0.2, 0, 1, "How much the wrinkle/pore normals shape the light")
    inp("Light Scale", "NodeSocketFloat", 1.0, 0, 50, "Brightness of the light before it's cut into bands")
    inp("Shadow At", "NodeSocketFloat", 0.12, 0, 10)
    inp("Mid At", "NodeSocketFloat", 0.5, 0, 10)
    inp("Light At", "NodeSocketFloat", 1.15, 0, 10)
    inp("Softness", "NodeSocketFloat", 0.02, 0, 1, "Width of the dithered edge between bands")
    inp("Deep", "NodeSocketFloat", 0.03, 0, 1)
    inp("Shadow", "NodeSocketFloat", 0.18, 0, 1)
    inp("Mid", "NodeSocketFloat", 0.42, 0, 1)
    inp("Light", "NodeSocketFloat", 0.85, 0, 1)
    inp("Socket Depth", "NodeSocketFloat", 0.6, 0, 1, "Ambient occlusion darkening eye sockets, nostrils, lips")
    inp("Ink", "NodeSocketFloat", 0.12, 0, 1, "Width of the dark contour at the silhouette")
    inp("Highlight", "NodeSocketFloat", 0.6, 0, 1, "Size of the drawn specular highlight (0 = none)")
    io.new_socket("Shader", in_out="OUTPUT", socket_type="NodeSocketShader")

    n, L = ng.nodes, ng.links.new
    gi, go = n.new("NodeGroupInput"), n.new("NodeGroupOutput")
    g = gi.outputs
    x = [0]

    def node(kind, **props):
        nd = n.new(kind)
        x[0] += 1
        nd.location = (x[0] * 160, 0)
        for k, v in props.items():
            setattr(nd, k, v)
        return nd

    def math(op, a, b=None, clamp=False):
        m = node("ShaderNodeMath", operation=op, use_clamp=clamp)
        for sock, v in zip(m.inputs, (a, b)):
            if v is None:
                continue
            L(v, sock) if hasattr(v, "is_output") else setattr(sock, "default_value", v)
        return m.outputs[0]

    def step(val, at, soft):
        mr = node("ShaderNodeMapRange", interpolation_type="SMOOTHSTEP", clamp=True)
        L(val, mr.inputs["Value"])
        L(math("SUBTRACT", at, soft), mr.inputs["From Min"])
        L(math("ADD", at, math("MAXIMUM", soft, 0.001)), mr.inputs["From Max"])
        return mr.outputs["Result"]

    # Normal: mostly the smooth surface (clean shadow shapes), a little of the wrinkle map.
    geo = node("ShaderNodeNewGeometry")
    nmix = node("ShaderNodeMix", data_type="VECTOR")
    L(g["Wrinkle Detail"], nmix.inputs[0])
    L(geo.outputs["Normal"], nmix.inputs[4])
    L(g["Normal"], nmix.inputs[5])
    nrm = node("ShaderNodeVectorMath", operation="NORMALIZE")
    L(nmix.outputs[1], nrm.inputs[0])
    normal = nrm.outputs["Vector"]

    # How much light arrives (white diffuse), with occlusion deepening the sockets.
    dif = node("ShaderNodeBsdfDiffuse")
    dif.inputs["Color"].default_value = (1, 1, 1, 1)
    L(normal, dif.inputs["Normal"])
    s2r = node("ShaderNodeShaderToRGB")
    L(dif.outputs[0], s2r.inputs[0])
    bw = node("ShaderNodeRGBToBW")
    L(s2r.outputs["Color"], bw.inputs[0])
    ao = node("ShaderNodeAmbientOcclusion", samples=8)
    ao.inputs["Distance"].default_value = 0.04
    L(geo.outputs["Normal"], ao.inputs["Normal"])
    occl = math("ADD", math("MULTIPLY", math("SUBTRACT", ao.outputs["AO"], 1.0), g["Socket Depth"]), 1.0)
    light = math("MULTIPLY", math("MULTIPLY", bw.outputs[0], g["Light Scale"]), occl)

    # Flat bands: Deep -> Shadow -> Mid -> Light.
    tone = g["Deep"]
    for at, lo, hi in (("Shadow At", "Deep", "Shadow"), ("Mid At", "Shadow", "Mid"), ("Light At", "Mid", "Light")):
        tone = math("ADD", tone, math("MULTIPLY", step(light, g[at], g["Softness"]), math("SUBTRACT", g[hi], g[lo])))

    # Drawn highlight: a hard white shape where the key light glints.
    glo = node("ShaderNodeBsdfGlossy")
    glo.inputs["Roughness"].default_value = 0.25
    L(normal, glo.inputs["Normal"])
    s2r_g = node("ShaderNodeShaderToRGB")
    L(glo.outputs[0], s2r_g.inputs[0])
    bw_g = node("ShaderNodeRGBToBW")
    L(s2r_g.outputs["Color"], bw_g.inputs[0])
    hl_at = math("MULTIPLY", math("SUBTRACT", 1.05, g["Highlight"]), 20.0)
    hl = math("MULTIPLY", math("GREATER_THAN", math("MULTIPLY", bw_g.outputs[0], g["Light Scale"]), hl_at),
              math("GREATER_THAN", g["Highlight"], 0.0))
    tone = math("ADD", tone, math("MULTIPLY", hl, math("SUBTRACT", 1.0, tone)))

    # Ink: the contour where the surface turns away.
    lw = node("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.5
    ink = math("GREATER_THAN", lw.outputs["Facing"], math("SUBTRACT", 1.0, g["Ink"]))
    tone = math("MULTIPLY", tone, math("SUBTRACT", 1.0, ink))

    # Paint: flat skin with a little of the texture's features.
    amix = node("ShaderNodeMix", data_type="RGBA")
    L(g["Albedo Detail"], amix.inputs[0])
    L(g["Skin"], amix.inputs[6])
    L(g["Albedo"], amix.inputs[7])
    paint = node("ShaderNodeMix", data_type="RGBA", blend_type="MULTIPLY")
    paint.inputs[0].default_value = 1.0
    L(amix.outputs[2], paint.inputs[6])
    tone_rgb = node("ShaderNodeCombineColor")
    for k in ("Red", "Green", "Blue"):
        L(tone, tone_rgb.inputs[k])
    L(tone_rgb.outputs[0], paint.inputs[7])
    # Brighten the paint back so the Light band reads as lit skin, not dim skin.
    norm = node("ShaderNodeMix", data_type="RGBA", blend_type="DIVIDE")
    norm.inputs[0].default_value = 1.0
    L(paint.outputs[2], norm.inputs[6])
    L(g["Skin"], norm.inputs[7])
    em = node("ShaderNodeEmission")
    L(norm.outputs[2], em.inputs["Color"])
    L(em.outputs[0], go.inputs["Shader"])
    gi.location, go.location = (-200, 0), ((x[0] + 1) * 160, 0)
    return ng


def _usable(mat):
    """Opaque Principled materials only: glass, eye shells and saliva keep their own look."""
    if mat is None or not mat.use_nodes or mat.get(ORIGINAL):
        return None
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None) or \
        next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if bsdf is None or out is None:
        return None
    alpha, trans = bsdf.inputs["Alpha"], bsdf.inputs["Transmission Weight"]
    if alpha.is_linked or alpha.default_value < 0.99 or trans.is_linked or trans.default_value > 0.01:
        return None
    return bsdf, out


def is_face(mat):
    return "head" in mat.name.lower() or "skin" in mat.name.lower()


def hand_copy(mat):
    """The "(Hand)" copy of ``mat`` with the Hand Tone group wired in (made once, then reused)."""
    found = _usable(mat)
    if found is None:
        return None
    existing = bpy.data.materials.get(mat.name + SUFFIX)
    if existing is not None and existing.get(ORIGINAL) == mat.name:
        return existing
    copy = mat.copy()  # keeps texture logic and its drivers (MetaHuman wrinkle maps)
    copy.name = mat.name + SUFFIX
    copy[ORIGINAL] = mat.name
    nt = copy.node_tree
    bsdf, out = _usable_nodes(copy)
    grp = nt.nodes.new("ShaderNodeGroup")
    grp.node_tree = build_group()
    grp.name = grp.label = "Hand Tone"
    grp.location = (bsdf.location.x, bsdf.location.y - 700)
    base, normal = bsdf.inputs["Base Color"], bsdf.inputs["Normal"]
    if base.is_linked:
        nt.links.new(base.links[0].from_socket, grp.inputs["Albedo"])
    else:
        grp.inputs["Albedo"].default_value = base.default_value
    if normal.is_linked:
        nt.links.new(normal.links[0].from_socket, grp.inputs["Normal"])
    else:
        grp.inputs["Wrinkle Detail"].default_value = 0.0  # nothing to mix in
    if not is_face(mat):  # props and clothes: keep their own colors and patterns
        grp.inputs["Skin"].default_value = (1, 1, 1, 1)
        grp.inputs["Albedo Detail"].default_value = 1.0
    nt.links.new(grp.outputs["Shader"], out.inputs["Surface"])
    return copy


def _usable_nodes(mat):
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None) or \
        next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    return bsdf, out


def apply(objects):
    """Swap every usable material on ``objects`` for its Hand Tone copy. Returns how many slots."""
    count = 0
    for obj in objects:
        for slot in getattr(obj, "material_slots", ()):
            mat = slot.material
            if mat is None or mat.get(ORIGINAL):
                continue
            copy = hand_copy(mat)
            if copy is not None:
                mat.use_fake_user = True  # the original waits to be swapped back
                slot.material = copy
                count += 1
    return count


def restore(objects):
    count = 0
    for obj in objects:
        for slot in getattr(obj, "material_slots", ()):
            mat = slot.material
            orig = bpy.data.materials.get(mat.get(ORIGINAL, "")) if mat is not None else None
            if orig is not None:
                slot.material = orig
                count += 1
    return count


def _targets(context):
    objs = [o for o in context.selected_objects if o.type in {"MESH", "CURVE", "SURFACE", "META", "FONT"}]
    for o in list(context.selected_objects):  # a selected empty (e.g. an imported prop) means its meshes
        objs += [c for c in o.children_recursive if c.type == "MESH" and c not in objs]
    return objs


class AUTEUR_OT_hand_tone(bpy.types.Operator):
    bl_idname = "auteur.hand_tone"
    bl_label = "Hand Tone Selected"
    bl_description = ("Give the selected objects the hand-made shader: light cut into flat bands, ink, drawn "
                      "highlight. Faces (head/skin materials) get flat paint; props keep their colors. EEVEE")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        n = apply(_targets(context))
        if not n:
            self.report({"WARNING"}, "No opaque Principled materials on the selection")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Hand Tone on {n} material slot(s). Tune it on the Hand Tone node")
        return {"FINISHED"}


class AUTEUR_OT_hand_restore(bpy.types.Operator):
    bl_idname = "auteur.hand_restore"
    bl_label = "Restore Materials"
    bl_description = "Put the original materials back on the selected objects"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        n = restore(_targets(context))
        self.report({"INFO"}, f"Restored {n} material slot(s)")
        return {"FINISHED"} if n else {"CANCELLED"}


classes = (AUTEUR_OT_hand_tone, AUTEUR_OT_hand_restore)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
