"""Auteur Style: pixelate -> ordered (Bayer) dither -> posterize -> optional palette.

One compositor node group, live in the viewport compositor. The Bayer threshold
image is generated at render resolution so dither cells line up with pixel blocks.
"""
import bpy
import numpy as np
from bpy.app.handlers import persistent

GROUP_NAME = "Auteur Style"
BAYER_NAME = "Auteur Bayer"
NODE_NAME = "Auteur Style"

# Blender 5.0 reworked the compositor: the scene tree became a node group with a
# Group Output, and Gamma/Math/Mix/ColorRamp became shared shader nodes.
NEW_COMPOSITOR = "compositing_node_group" in bpy.types.Scene.bl_rna.properties


def _gamma(nodes, value):
    g = nodes.new("ShaderNodeGamma" if NEW_COMPOSITOR else "CompositorNodeGamma")
    g.inputs["Gamma"].default_value = value
    return g


def _mix(nodes, blend):
    """Returns (node, fac, a, b, out) for an RGB mix in either API."""
    if NEW_COMPOSITOR:
        m = nodes.new("ShaderNodeMix")
        m.data_type, m.blend_type = "RGBA", blend
        a, b = (next(s for s in m.inputs if s.name == n and s.type == "RGBA") for n in ("A", "B"))
        out = next(s for s in m.outputs if s.type == "RGBA")
        return m, m.inputs[0], a, b, out
    m = nodes.new("CompositorNodeMixRGB")
    m.blend_type = blend
    return m, m.inputs[0], m.inputs[1], m.inputs[2], m.outputs[0]


def comp_tree(scene, create=False):
    if not NEW_COMPOSITOR:
        if create:
            scene.use_nodes = True
        return scene.node_tree if scene.use_nodes else None
    tree = scene.compositing_node_group
    if tree is None and create:
        tree = bpy.data.node_groups.new("Compositor", "CompositorNodeTree")
        tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        rl, out = tree.nodes.new("CompositorNodeRLayers"), tree.nodes.new("NodeGroupOutput")
        out.location = (600, 0)
        tree.links.new(rl.outputs["Image"], out.inputs[0])
        scene.compositing_node_group = tree
    return tree


def _output_node(tree):
    kind = "GROUP_OUTPUT" if NEW_COMPOSITOR else "COMPOSITE"
    node = next((x for x in tree.nodes if x.type == kind), None)
    if node is None:
        node = tree.nodes.new("NodeGroupOutput" if NEW_COMPOSITOR else "CompositorNodeComposite")
    return node


BAYER4 = np.array([[0, 8, 2, 10],
                   [12, 4, 14, 6],
                   [3, 11, 1, 9],
                   [15, 7, 13, 5]], dtype=np.float32)


def render_size(scene):
    r = scene.render
    pct = r.resolution_percentage / 100.0
    return max(1, int(r.resolution_x * pct)), max(1, int(r.resolution_y * pct))


def ensure_bayer(scene):
    """Signed threshold image (-0.5..0.5) tiled in pixel_size blocks, at render size."""
    w, h = render_size(scene)
    px = scene.auteur_style.pixel_size
    img = bpy.data.images.get(BAYER_NAME)
    if img is not None and tuple(img.size) == (w, h) and img.get("auteur_px") == px:
        return img
    if img is not None and tuple(img.size) != (w, h):
        # Packed float images don't resize reliably with scale(): rebuild instead.
        bpy.data.images.remove(img)
        img = None
    if img is None:
        img = bpy.data.images.new(BAYER_NAME, w, h, alpha=False, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    ys, xs = np.mgrid[0:h, 0:w]
    t = (BAYER4[(ys // px) % 4, (xs // px) % 4] + 0.5) / 16.0 - 0.5
    rgba = np.empty((h, w, 4), dtype=np.float32)
    rgba[..., :3] = t[..., None]
    rgba[..., 3] = 1.0
    img.pixels.foreach_set(rgba.ravel())
    img.update()
    img.pack()
    img["auteur_px"] = px
    return img


def ensure_group():
    ng = bpy.data.node_groups.get(GROUP_NAME)
    if ng is not None:
        return ng
    ng = bpy.data.node_groups.new(GROUP_NAME, "CompositorNodeTree")
    iface = ng.interface
    iface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
    for name, val, lo, hi in (("Levels", 4.0, 2.0, 32.0), ("Dither", 1.0, 0.0, 2.0), ("Mono", 0.0, 0.0, 1.0)):
        s = iface.new_socket(name, in_out="INPUT", socket_type="NodeSocketFloat")
        s.default_value, s.min_value, s.max_value = val, lo, hi
    iface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")

    n, link = ng.nodes, ng.links.new
    gin, gout = n.new("NodeGroupInput"), n.new("NodeGroupOutput")
    pix = n.new("CompositorNodePixelate"); pix.name = "Pixelate"
    # Quantize in perceptual (display-like) space, not linear light.
    to_disp, to_lin = _gamma(n, 1 / 2.2), _gamma(n, 2.2)
    bayer = n.new("CompositorNodeImage"); bayer.name = "Bayer"

    def math(op, a, b):
        m = n.new("ShaderNodeMath" if NEW_COMPOSITOR else "CompositorNodeMath"); m.operation = op
        for sock, v in ((m.inputs[0], a), (m.inputs[1], b)):
            link(v, sock) if hasattr(v, "is_output") else setattr(sock, "default_value", v)
        return m.outputs[0]

    # Blender's Posterize floors: floor(x*S)/S. Round-to-nearest with `Levels` levels
    # = posterize(x + 0.5/S) with S = Levels-1. Dither adds ±0.5 step of Bayer threshold.
    steps = math("SUBTRACT", gin.outputs["Levels"], 1.0)
    amount = math("DIVIDE", gin.outputs["Dither"], steps)
    half = math("DIVIDE", 0.5, steps)
    add, add_fac, add_a, add_b, add_out = _mix(n, "ADD")
    bias, bias_fac, bias_a, bias_b, bias_out = _mix(n, "ADD")
    bias_b.default_value = (1, 1, 1, 1)
    post = n.new("CompositorNodePosterize")
    bw = n.new("CompositorNodeRGBToBW")
    ramp = n.new("ShaderNodeValToRGB" if NEW_COMPOSITOR else "CompositorNodeValToRGB"); ramp.name = "Palette"
    cr = ramp.color_ramp
    cr.interpolation = "CONSTANT"
    palette = ((0.0, (0.02, 0.02, 0.06)), (0.25, (0.12, 0.06, 0.2)), (0.5, (0.55, 0.25, 0.3)), (0.75, (0.95, 0.75, 0.55)))
    cr.elements[0].position, cr.elements[0].color = palette[0][0], (*palette[0][1], 1)
    cr.elements[1].position, cr.elements[1].color = palette[1][0], (*palette[1][1], 1)
    for pos, col in palette[2:]:
        cr.elements.new(pos).color = (*col, 1)
    mono, mono_fac, mono_a, mono_b, mono_out = _mix(n, "MIX")

    link(gin.outputs["Image"], pix.inputs["Color"])
    link(amount, add_fac)
    link(pix.outputs["Color"], to_disp.inputs[0])
    link(to_disp.outputs[0], add_a)
    link(bayer.outputs["Image"], add_b)
    link(half, bias_fac)
    link(add_out, bias_a)
    link(bias_out, post.inputs["Image"])
    link(steps, post.inputs["Steps"])
    link(post.outputs["Image"], bw.inputs["Image"])
    link(bw.outputs["Val"], ramp.inputs[0])
    link(gin.outputs["Mono"], mono_fac)
    link(post.outputs["Image"], mono_a)
    link(ramp.outputs[0], mono_b)
    link(mono_out, to_lin.inputs[0])
    link(to_lin.outputs[0], gout.inputs["Image"])

    for i, node in enumerate((gin, pix, to_disp, add, bias, post, bw, ramp, mono, to_lin, gout)):
        node.location = (i * 220, 0)
    bayer.location = (440, -260)
    for i, sock in enumerate((steps, amount, half)):
        sock.node.location = (440 + i * 180, 260)
    return ng


def group_node(scene):
    tree = comp_tree(scene)
    return tree.nodes.get(NODE_NAME) if tree else None


def sync(scene):
    """Push panel settings into the node group."""
    node = group_node(scene)
    if node is None:
        return
    st = scene.auteur_style
    ng = node.node_tree
    pix = ng.nodes["Pixelate"]
    if "Size" in pix.inputs:  # Blender 5.x: settings became sockets
        pix.inputs["Size"].default_value = st.pixel_size
    else:
        pix.pixel_size = st.pixel_size
    ng.nodes["Bayer"].image = ensure_bayer(scene)
    node.inputs["Levels"].default_value = st.levels
    node.inputs["Dither"].default_value = st.dither
    node.inputs["Mono"].default_value = 1.0 if st.mono else 0.0
    node.mute = not st.enabled


def setup(scene):
    """Insert the Auteur Style group between Render Layers and the compositor output."""
    scene.render.dither_intensity = 0.0  # Blender's output noise would smear crisp pixel art
    tree = comp_tree(scene, create=True)
    nodes = tree.nodes
    node = nodes.get(NODE_NAME)
    if node is None:
        rl = next((x for x in nodes if x.type == "R_LAYERS"), None) or nodes.new("CompositorNodeRLayers")
        out = _output_node(tree)
        node = nodes.new("CompositorNodeGroup")
        node.name = node.label = NODE_NAME
        node.node_tree = ensure_group()
        node.location = (rl.location.x + 300, rl.location.y)
        out.location = (node.location.x + 300, node.location.y)
        dst = out.inputs[0]
        src = dst.links[0].from_socket if dst.is_linked else rl.outputs["Image"]
        tree.links.new(src, node.inputs["Image"])
        tree.links.new(node.outputs["Image"], dst)
    sync(scene)
    return node


@persistent
def _refresh_before_render(scene, *_):
    if group_node(scene) is not None:
        sync(scene)


def _update(self, context):
    sync(context.scene)


class AuteurStyleSettings(bpy.types.PropertyGroup):
    enabled: bpy.props.BoolProperty(name="Enabled", default=True, update=_update)
    pixel_size: bpy.props.IntProperty(
        name="Pixel Size", description="Size of one art pixel in screen pixels", default=4, min=1, soft_max=16,
        update=_update)
    levels: bpy.props.IntProperty(
        name="Levels", description="Color steps per channel", default=4, min=2, max=32, update=_update)
    dither: bpy.props.FloatProperty(
        name="Dither", description="Ordered (Bayer) dither strength", default=1.0, min=0.0, max=2.0,
        update=_update)
    mono: bpy.props.BoolProperty(
        name="Palette", description="Map brightness to the palette ramp (edit colors below)", default=False,
        update=_update)


class AUTEUR_OT_style_setup(bpy.types.Operator):
    bl_idname = "auteur.style_setup"
    bl_label = "Add / Refresh Style"
    bl_description = "Insert the Auteur Style stack in the compositor and show it live in the viewport"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        setup(context.scene)
        for area in context.screen.areas if context.screen else ():
            if area.type == "VIEW_3D":
                area.spaces.active.shading.use_compositor = "ALWAYS"
        return {"FINISHED"}


classes = (AuteurStyleSettings, AUTEUR_OT_style_setup)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.auteur_style = bpy.props.PointerProperty(type=AuteurStyleSettings)
    if _refresh_before_render not in bpy.app.handlers.render_pre:
        bpy.app.handlers.render_pre.append(_refresh_before_render)


def unregister():
    if _refresh_before_render in bpy.app.handlers.render_pre:
        bpy.app.handlers.render_pre.remove(_refresh_before_render)
    del bpy.types.Scene.auteur_style
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
