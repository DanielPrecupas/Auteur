"""Pixel Art Tools: pixel-art rendering, palette material, live crisp/dithered preview
window, pixel-FPS time remapping, sprite/background export.

Part of Auteur. Packaged as a Blender extension (see blender_manifest.toml).
"""
import bpy
import os
from bpy.props import (
    StringProperty, IntProperty, FloatProperty, FloatVectorProperty,
    EnumProperty, BoolProperty, PointerProperty
)
from bpy.types import PropertyGroup


# ---------------------------------------------------------------------------
# Scene Properties
# ---------------------------------------------------------------------------

class PixelArtProperties(PropertyGroup):

    resolution_preset: EnumProperty(
        name="Resolution Preset",
        items=[
            ('CUSTOM',   "Custom",        "Set width/height manually"),
            ('16x16',    "16 × 16",       "Tiny sprites"),
            ('32x32',    "32 × 32",       "Standard sprites"),
            ('64x64',    "64 × 64",       "Large sprites / icons"),
            ('128x72',   "128 × 72",      "Small background"),
            ('200x150',  "200 × 150",     "Classic chunky background"),
            ('320x180',  "320 × 180",     "HD-ready background"),
        ],
        default='200x150',
        update=lambda s, c: apply_resolution_preset(s, c),
    )

    res_x: IntProperty(name="Width",  default=200, min=1, max=4096)
    res_y: IntProperty(name="Height", default=150, min=1, max=4096)

    anim_fps: IntProperty(
        name="Pixel FPS",
        description="Frames per second actually rendered (pixel-art choppiness). "
                    "Time is remapped so the animation keeps its speed",
        default=12, min=1, max=60,
    )
    base_fps: IntProperty(
        name="Animated at",
        description="FPS the animation was made at (Blender default 24)",
        default=24, min=1, max=240,
    )

    color_shadow: FloatVectorProperty(
        name="Shadow",    subtype='COLOR', size=4,
        min=0.0, max=1.0, default=(0.02, 0.02, 0.02, 1.0),
    )
    color_midtone: FloatVectorProperty(
        name="Midtone",   subtype='COLOR', size=4,
        min=0.0, max=1.0, default=(0.45, 0.45, 0.45, 1.0),
    )
    color_highlight: FloatVectorProperty(
        name="Highlight", subtype='COLOR', size=4,
        min=0.0, max=1.0, default=(0.95, 0.95, 0.95, 1.0),
    )

    export_base_path: StringProperty(
        name="Export Base Path",
        description="Root folder — point this at your Godot res:// directory",
        default="//exports/",
        subtype='DIR_PATH',
    )
    export_subfolder: StringProperty(
        name="Subfolder",
        description="e.g. 'sprites/player/run' or 'backgrounds/cave'",
        default="sprites/player/idle",
    )
    export_type: EnumProperty(
        name="Type",
        items=[
            ('SPRITE',     "Sprite",     "Transparent background, RGBA PNG"),
            ('BACKGROUND', "Background", "Opaque background, RGB PNG"),
            ('LAYER',      "BG Layer",   "Parallax layer, transparent RGBA PNG"),
            ('ANIMATION',  "Animation",  "Image sequence at chosen FPS"),
        ],
        default='SPRITE',
    )
    live_pixel_size: IntProperty(
        name="Live Pixel Size",
        description="Screen pixels per art pixel in the live preview window",
        default=6, min=1, max=64,
        update=lambda s, c: _sync_live(s),
    )
    live_colors: IntProperty(
        name="Colors per Channel",
        description="Colour levels per channel in the live preview (lower = chunkier)",
        default=5, min=2, max=32,
        update=lambda s, c: _sync_live(s),
    )
    live_dither: FloatProperty(
        name="Dither",
        description="Ordered (Bayer) dither strength in the live preview",
        default=1.0, min=0.0, max=1.0,
        update=lambda s, c: _sync_live(s),
    )
    flip_horizontal: BoolProperty(
        name="Also export flipped",
        description="Second render pass mirrored on X for left/right sprites",
        default=False,
    )


def apply_resolution_preset(props, context):
    mapping = {
        '16x16':   (16,  16),
        '32x32':   (32,  32),
        '64x64':   (64,  64),
        '128x72':  (128, 72),
        '200x150': (200, 150),
        '320x180': (320, 180),
    }
    if props.resolution_preset in mapping:
        x, y = mapping[props.resolution_preset]
        props.res_x = x
        props.res_y = y
        context.scene.render.resolution_x = x
        context.scene.render.resolution_y = y


# ---------------------------------------------------------------------------
# Node helpers
# ---------------------------------------------------------------------------

def mix_rgb(tree, blend_type, fac, location):
    """
    Create a color mix node for Blender 4.x.
    ShaderNodeMixRGB was replaced by ShaderNodeMix (data_type='RGBA').
    Indices: inputs[0]=Factor, inputs[6]=A, inputs[7]=B  |  outputs[2]=Result
    """
    n = tree.nodes.new("ShaderNodeMix")
    n.data_type  = 'RGBA'
    n.blend_type = blend_type
    n.location   = location
    n.inputs[0].default_value = fac
    return n


def get_or_create_bayer():
    """
    2×2 Bayer dither matrix packed into the .blend file.
    Uses the same per-channel pixel assignment as the original working addon
    to avoid RGBA flat-array indexing pitfalls.
    """
    img = bpy.data.images.get("_PixelArt_BayerMatrix")
    if img is not None:
        bpy.data.images.remove(img)

    img = bpy.data.images.new("_PixelArt_BayerMatrix", 2, 2)
    img.use_fake_user = True

    # Pixel layout (Blender bottom→top, left→right):
    #   index 0  = bottom-left  → 0.75294  (brightest)
    #   index 4  = bottom-right → 0.25098  (darkest)
    #   index 8  = top-left     → 0.0      (black — unused quadrant)
    #   index 12 = top-right    → 0.50196  (mid)
    # Each pixel is 4 floats (RGBA); R=G=B for greyscale, A=1.
    img.pixels[0]  = 0.75294   # BL R
    img.pixels[1]  = 0.75294   # BL G
    img.pixels[2]  = 0.75294   # BL B
    img.pixels[3]  = 1.0       # BL A

    img.pixels[4]  = 0.25098   # BR R
    img.pixels[5]  = 0.25098   # BR G
    img.pixels[6]  = 0.25098   # BR B
    img.pixels[7]  = 1.0       # BR A

    img.pixels[8]  = 0.0       # TL R
    img.pixels[9]  = 0.0       # TL G
    img.pixels[10] = 0.0       # TL B
    img.pixels[11] = 1.0       # TL A

    img.pixels[12] = 0.50196   # TR R
    img.pixels[13] = 0.50196   # TR G
    img.pixels[14] = 0.50196   # TR B
    img.pixels[15] = 1.0       # TR A

    img.pack()
    return img


def make_dither_group(bayer_img, scene=None):
    """
    Build (or rebuild) the 'PixelArt_Dithering' node group.
    Scales Window UV coords by (resX/2, resY/2, 0) then samples the Bayer
    matrix with Closest interpolation — identical to the original addon.
    """
    for g in bpy.data.node_groups:
        if g.name == 'PixelArt_Dithering':
            bpy.data.node_groups.remove(g)

    group = bpy.data.node_groups.new('PixelArt_Dithering', 'ShaderNodeTree')
    group.interface.new_socket("Color", in_out='OUTPUT', socket_type="NodeSocketColor")

    nodes = group.nodes
    links = group.links

    out_node = nodes.new("NodeGroupOutput")
    out_node.location = (200, 0)

    tex = nodes.new("ShaderNodeTexImage")
    tex.location     = (-100, 0)
    tex.image        = bayer_img
    tex.interpolation = 'Closest'
    links.new(tex.outputs[0], out_node.inputs[0])

    mul = nodes.new("ShaderNodeVectorMath")
    mul.operation = 'MULTIPLY'
    mul.location  = (-350, -100)
    links.new(mul.outputs[0], tex.inputs[0])

    coord = nodes.new("ShaderNodeTexCoord")
    coord.location = (-550, -50)
    links.new(coord.outputs['Window'], mul.inputs[0])

    combine = nodes.new("ShaderNodeCombineXYZ")
    combine.location = (-550, -300)
    links.new(combine.outputs[0], mul.inputs[1])

    res_x = nodes.new("ShaderNodeValue")
    res_x.label    = "ResolutionX / 2"
    res_x.location = (-750, -250)
    links.new(res_x.outputs[0], combine.inputs[0])
    drv   = res_x.outputs['Value'].driver_add("default_value")
    v     = drv.driver.variables.new()
    v.name = "resolutionX"
    v.targets[0].id_type   = 'SCENE'
    v.targets[0].id        = scene or bpy.context.scene
    v.targets[0].data_path = "render.resolution_x"
    drv.driver.expression  = "resolutionX / 2"

    res_y = nodes.new("ShaderNodeValue")
    res_y.label    = "ResolutionY / 2"
    res_y.location = (-750, -380)
    links.new(res_y.outputs[0], combine.inputs[1])
    drv2  = res_y.outputs['Value'].driver_add("default_value")
    v2    = drv2.driver.variables.new()
    v2.name = "resolutionY"
    v2.targets[0].id_type   = 'SCENE'
    v2.targets[0].id        = scene or bpy.context.scene
    v2.targets[0].data_path = "render.resolution_y"
    drv2.driver.expression  = "resolutionY / 2"

    return group


def build_ramp(ramp_node, stops):
    """
    Populate a ColorRamp (CONSTANT interpolation) from a list of
    (position, [R,G,B,A]) tuples.
    """
    cr = ramp_node.color_ramp
    cr.interpolation = 'CONSTANT'
    while len(cr.elements) > 1:
        cr.elements.remove(cr.elements[-1])
    cr.elements[0].position = stops[0][0]
    cr.elements[0].color    = stops[0][1]
    for pos, col in stops[1:]:
        e = cr.elements.new(pos)
        e.color = col


def to_rgba(c):
    c = list(c)
    return (c + [1.0])[:4]


def _remap_time(scene, base_fps, pixel_fps):
    """Render only `pixel_fps` frames per second without slowing the animation:
    Time Remapping squeezes `base_fps` keyed frames into `pixel_fps` frames and the
    frame range shrinks to match. Re-applying is idempotent (original range kept)."""
    render = scene.render
    if render.frame_map_old == render.frame_map_new or "pa_base_range" not in scene:
        scene["pa_base_range"] = (scene.frame_start, scene.frame_end)
    start, end = scene["pa_base_range"]
    render.fps, render.fps_base = pixel_fps, 1.0
    render.frame_map_old, render.frame_map_new = base_fps, pixel_fps
    scene.frame_start = round(start * pixel_fps / base_fps)
    scene.frame_end = max(scene.frame_start, round(end * pixel_fps / base_fps))


# ---------------------------------------------------------------------------
# Operator: Apply Render Settings
# ---------------------------------------------------------------------------

class PIXELART_OT_apply_render_settings(bpy.types.Operator):
    """Configure Eevee Next for pixel art — filter=0, TAA=1, Freestyle outlines, transparent PNG"""
    bl_idname = "pixelart.apply_render_settings"
    bl_label  = "Apply Render Settings"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props  = context.scene.pixelart_props
        scene  = context.scene
        render = scene.render

        # Blender 4.2-4.x calls EEVEE 'BLENDER_EEVEE_NEXT'; 5.x renamed it back.
        for engine in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'):
            try:
                render.engine = engine
                break
            except TypeError:
                pass

        # FIX: filter_size = 0 is THE critical setting for sharp pixel art.
        # Without this, the render will be anti-aliased and blurry.
        render.filter_size = 0.0

        render.resolution_x = props.res_x
        render.resolution_y = props.res_y
        _remap_time(scene, props.base_fps, props.anim_fps)

        # Eevee TAA — 1 sample = no temporal AA blur
        eevee = scene.eevee
        for attr, val in [
            ('taa_render_samples',   1),
            ('taa_samples',          1),
            ('use_taa_reprojection', False),  # FIX: was missing, causes ghosting
        ]:
            if hasattr(eevee, attr):
                setattr(eevee, attr, val)

        # Freestyle outlines
        render.use_freestyle  = True
        render.line_thickness = 0.3
        if bpy.data.linestyles:
            ls = bpy.data.linestyles[0]
            if not any(m.type == 'MATERIAL' for m in ls.color_modifiers):
                ls.color_modifiers.new(name="Material", type='MATERIAL')
            ls.thickness_position = 'INSIDE'

        # Transparent PNG output
        render.film_transparent               = True
        render.image_settings.file_format     = 'PNG'
        render.image_settings.color_mode      = 'RGBA'
        render.image_settings.color_depth     = '8'

        self.report({'INFO'}, f"Pixel art render: {props.res_x}×{props.res_y}, {props.anim_fps} of every {props.base_fps} frames per second")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Operator: Create / Reset Material
# ---------------------------------------------------------------------------

class PIXELART_OT_create_material(bpy.types.Operator):
    """Create or reset PixelArt_Main — assigns to selected object automatically"""
    bl_idname = "pixelart.create_material"
    bl_label  = "Create / Reset Material"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props  = context.scene.pixelart_props
        bayer  = get_or_create_bayer()
        dgroup = make_dither_group(bayer, context.scene)

        # Remember which objects used the old material so we can reassign
        objects_using = []
        old = bpy.data.materials.get("PixelArt_Main")
        if old:
            for obj in bpy.data.objects:
                if obj.type == 'MESH':
                    for i, slot in enumerate(obj.material_slots):
                        if slot.material == old:
                            objects_using.append((obj, i))
            bpy.data.materials.remove(old)

        mat = bpy.data.materials.new("PixelArt_Main")
        if bpy.app.version < (5, 0, 0):
            mat.use_nodes = True  # always on (and deprecated) in 5.x
        mat.use_fake_user = True
        # FIX: Do NOT set blend_method='CLIP' here — it breaks opaque objects.
        # Transparency is handled at render level (film_transparent) for sprites.

        tree  = mat.node_tree
        nodes = tree.nodes
        links = tree.links

        for n in list(nodes):
            nodes.remove(n)

        # --- Material Output ---
        out = nodes.new("ShaderNodeOutputMaterial")
        out.location = (500, 300)

        # --- Emission (flat shading — palette drives color, no PBR lighting leak) ---
        emission = nodes.new("ShaderNodeEmission")
        emission.location = (300, 300)
        links.new(emission.outputs[0], out.inputs[0])

        # --- Color Ramp: maps 0–1 light value to Shadow/Midtone/Highlight ---
        ramp = nodes.new("ShaderNodeValToRGB")
        ramp.name     = "PixelArt_PaletteRamp"
        ramp.label    = "Palette (Shadow / Mid / Highlight)"
        ramp.location = (50, 300)
        build_ramp(ramp, [
            (0.00, to_rgba(props.color_shadow)),
            (0.33, to_rgba(props.color_midtone)),
            (0.66, to_rgba(props.color_highlight)),
        ])
        links.new(ramp.outputs[0], emission.inputs[0])

        # --- Soft Light mix: blends ShaderToRGB value with Bayer dither ---
        # A (input 6) = lighting value from ShaderToRGB
        # B (input 7) = Bayer matrix texture
        # Result (output 2) → Color Ramp factor input
        soft = mix_rgb(tree, 'SOFT_LIGHT', 0.2, (-200, 300))
        links.new(soft.outputs[2], ramp.inputs[0])

        # --- Shader to RGB: bakes Eevee lighting into a colour value ---
        # FIX: This MUST be connected to soft.inputs[6] (A).
        # The original roguelike code had this connection correct but the
        # blend_method and Bayer matrix bugs masked it not working.
        s2rgb = nodes.new("ShaderNodeShaderToRGB")
        s2rgb.location = (-450, 400)
        links.new(s2rgb.outputs[0], soft.inputs[6])  # lighting → A

        # --- Principled BSDF → feeds the ShaderToRGB node ---
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (-750, 500)
        links.new(bsdf.outputs[0], s2rgb.inputs[0])

        # --- Dither group instance → Bayer pattern fed into soft light B ---
        dnode = nodes.new("ShaderNodeGroup")
        dnode.node_tree = dgroup
        dnode.location  = (-450, 150)
        links.new(dnode.outputs[0], soft.inputs[7])  # Bayer → B

        # Reassign to objects that previously used PixelArt_Main
        for obj, slot_idx in objects_using:
            obj.material_slots[slot_idx].material = mat

        # Auto-assign to active object if it has no material yet
        active = context.active_object
        if active and active.type == 'MESH':
            if len(active.material_slots) == 0:
                active.data.materials.append(mat)
            elif active.material_slots[0].material is None:
                active.material_slots[0].material = mat

        self.report({'INFO'}, f"PixelArt_Main created, reassigned to {len(objects_using)} object(s).")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Operator: Swap Palette
# ---------------------------------------------------------------------------

class PIXELART_OT_swap_palette(bpy.types.Operator):
    """Push Shadow/Midtone/Highlight colors into PixelArt_Main without rebuilding it"""
    bl_idname = "pixelart.swap_palette"
    bl_label  = "Apply Palette to Material"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props = context.scene.pixelart_props
        mat   = bpy.data.materials.get("PixelArt_Main")
        if mat is None:
            self.report({'WARNING'}, "No PixelArt_Main found — create it first.")
            return {'CANCELLED'}

        ramp = mat.node_tree.nodes.get("PixelArt_PaletteRamp")
        if ramp is None:
            self.report({'WARNING'}, "Palette ramp missing — use Create/Reset Material.")
            return {'CANCELLED'}

        build_ramp(ramp, [
            (0.00, to_rgba(props.color_shadow)),
            (0.33, to_rgba(props.color_midtone)),
            (0.66, to_rgba(props.color_highlight)),
        ])
        self.report({'INFO'}, "Palette applied.")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Operator: Tri-Light Setup
# ---------------------------------------------------------------------------

class PIXELART_OT_setup_lights(bpy.types.Operator):
    """RGB tri-light setup — turns off world light"""
    bl_idname = "pixelart.setup_lights"
    bl_label  = "Tri-Light Setup"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        for obj in list(bpy.data.objects):
            if obj.name.startswith("PixelArt_Light_"):
                bpy.data.objects.remove(obj, do_unlink=True)
        for l in list(bpy.data.lights):
            if l.name.startswith("PixelArt_Light_"):
                bpy.data.lights.remove(l, do_unlink=True)

        def mk(name, color, energy, loc):
            ld        = bpy.data.lights.new(name=name, type='POINT')
            ld.color  = color
            ld.energy = energy
            obj = bpy.data.objects.new(name=name, object_data=ld)
            context.collection.objects.link(obj)
            obj.location = loc

        mk("PixelArt_Light_R", (1, 0, 0), 250, ( 3.46, -0.41, 1.04))
        mk("PixelArt_Light_G", (0, 1, 0), 250, (-2.10,  2.00, 1.37))
        mk("PixelArt_Light_B", (0, 0, 1), 150, (-0.06, -1.46, 2.18))

        world = bpy.data.worlds.get("World")
        if world and world.node_tree:
            bg = world.node_tree.nodes.get("Background")
            if bg:
                bg.inputs[1].default_value = 0.0

        self.report({'INFO'}, "Tri-light setup created.")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Operator: Orthographic Side-Scroll Camera
# ---------------------------------------------------------------------------

class PIXELART_OT_setup_camera(bpy.types.Operator):
    """Orthographic camera pointed along -Y, ready for side-scrolling"""
    bl_idname = "pixelart.setup_camera"
    bl_label  = "Setup Side-Scroll Camera"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        for obj in list(bpy.data.objects):
            if obj.name == "PixelArt_Camera":
                bpy.data.objects.remove(obj, do_unlink=True)
        for cam in list(bpy.data.cameras):
            if cam.name == "PixelArt_Camera":
                bpy.data.cameras.remove(cam)

        cam_data             = bpy.data.cameras.new("PixelArt_Camera")
        cam_data.type        = 'ORTHO'
        cam_data.ortho_scale = 10.0

        cam_obj = bpy.data.objects.new("PixelArt_Camera", cam_data)
        context.collection.objects.link(cam_obj)
        cam_obj.location       = (0.0, -10.0, 0.0)
        cam_obj.rotation_euler = (1.5708, 0.0, 0.0)  # 90° on X → faces +Y
        context.scene.camera   = cam_obj

        self.report({'INFO'}, "Orthographic side-scroll camera set.")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Operator: Export to Godot
# ---------------------------------------------------------------------------

def _resolve_export_dir(props, flipped=False):
    base      = bpy.path.abspath(props.export_base_path)
    sub       = props.export_subfolder.strip("/\\")
    directory = os.path.join(base, sub)
    os.makedirs(directory, exist_ok=True)
    name = sub.replace("/", "_").replace("\\", "_")
    if flipped:
        name += "_flipped"
    return directory, name


class PIXELART_OT_export(bpy.types.Operator):
    """Export current scene as PNG or image sequence to the Godot project path"""
    bl_idname = "pixelart.export"
    bl_label  = "Export"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props      = context.scene.pixelart_props
        render     = context.scene.render
        orig_path  = render.filepath
        orig_trans = render.film_transparent

        render.image_settings.file_format = 'PNG'
        if props.export_type in ('SPRITE', 'LAYER', 'ANIMATION'):
            render.film_transparent              = True
            render.image_settings.color_mode     = 'RGBA'
        else:
            render.film_transparent              = False
            render.image_settings.color_mode     = 'RGB'

        directory, name = _resolve_export_dir(props)

        if props.export_type == 'ANIMATION':
            render.filepath = os.path.join(directory, name + "_")
            bpy.ops.render.render(animation=True)
            if props.flip_horizontal:
                self._render_flipped(context, props, directory, name, animation=True)
        else:
            render.filepath = os.path.join(directory, name + ".png")
            bpy.ops.render.render(write_still=True)
            if props.flip_horizontal:
                self._render_flipped(context, props, directory, name, animation=False)

        render.filepath         = orig_path
        render.film_transparent = orig_trans
        self.report({'INFO'}, f"Exported → {directory}")
        return {'FINISHED'}

    def _render_flipped(self, context, props, directory, name, animation):
        cam = context.scene.camera
        if cam is None:
            self.report({'WARNING'}, "No active camera — skipped flipped export.")
            return
        orig_sx     = cam.scale.x
        cam.scale.x = -orig_sx
        _, fname    = _resolve_export_dir(props, flipped=True)
        render      = context.scene.render
        if animation:
            render.filepath = os.path.join(directory, fname + "_")
            bpy.ops.render.render(animation=True)
        else:
            render.filepath = os.path.join(directory, fname + ".png")
            bpy.ops.render.render(write_still=True)
        cam.scale.x = orig_sx


# ---------------------------------------------------------------------------
# Operator: Live Pixel Preview window (viewport compositor, Blender 4.2+)
# ---------------------------------------------------------------------------

LIVE_GROUP = "PixelArt_Live"
LIVE_VERSION = 2


def _live_group(scene, props):
    """Crisp game-style pixel art for the viewport compositor:
    shrink (nearest) -> ordered 4x4 Bayer dither + colour quantize at art resolution
    -> enlarge (nearest). Every art pixel is one flat colour, no smoothing.
    Viewport-only: final renders are already at the pixel-art resolution."""
    g = bpy.data.node_groups.get(LIVE_GROUP)
    if g is not None and g.get("pa_version") == LIVE_VERSION:
        _sync_live(props)
        return g
    if g is not None:
        bpy.data.node_groups.remove(g)
    g = bpy.data.node_groups.new(LIVE_GROUP, 'CompositorNodeTree')
    g["pa_version"] = LIVE_VERSION
    g.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
    N, L = g.nodes, g.links

    def node(kind, x, y, **inputs):
        n = N.new(kind)
        n.location = (x, y)
        for k, v in inputs.items():
            n.inputs[k].default_value = v
        return n

    def value(name, x, y):
        n = node('ShaderNodeValue', x, y)
        n.name = n.label = name
        return n

    def math(op, a, b=None, x=0, y=0):
        n = node('ShaderNodeMath', x, y)
        n.operation = op
        for i, src in enumerate((a, b)):
            if src is None:
                continue
            if isinstance(src, (int, float)):
                n.inputs[i].default_value = src
            else:
                L.new(src, n.inputs[i])
        return n.outputs[0]

    size = value("PA_Size", -1400, 300)
    steps = value("PA_Steps", -1400, 200)
    strength = value("PA_Dither", -1400, 100)
    inv = math('DIVIDE', 1.0, size.outputs[0], -1200, 300)

    rl = node('CompositorNodeRLayers', -1400, 0)
    down = node('CompositorNodeScale', -1000, 0, Type='Relative', Interpolation='Nearest')
    L.new(rl.outputs['Image'], down.inputs['Image'])
    L.new(inv, down.inputs['X'])
    L.new(inv, down.inputs['Y'])

    # quantize in display-ish space so the steps look even
    enc = node('ShaderNodeGamma', -800, 0, Gamma=1 / 2.2)
    L.new(down.outputs[0], enc.inputs['Color'])

    # Bayer 4x4 threshold from the art-pixel coordinates
    coords = node('CompositorNodeImageCoordinates', -1000, -300)
    L.new(down.outputs[0], coords.inputs['Image'])
    sep = node('ShaderNodeSeparateXYZ', -850, -300)
    L.new(coords.outputs['Pixel'], sep.inputs[0])
    X, Y = sep.outputs[0], sep.outputs[1]

    def bit(v, shift):
        q = math('FLOOR', math('DIVIDE', v, float(2 ** shift))) if shift else v
        return math('FLOORED_MODULO', q, 2.0)

    def m2(a, b):  # 2x2 Bayer [[0,2],[3,1]]
        xor = math('SUBTRACT', math('ADD', a, b), math('MULTIPLY', math('MULTIPLY', a, b), 2.0))
        return math('ADD', math('MULTIPLY', xor, 2.0), b)

    m4 = math('ADD', math('MULTIPLY', m2(bit(X, 0), bit(Y, 0)), 4.0), m2(bit(X, 1), bit(Y, 1)))
    centred = math('SUBTRACT', math('DIVIDE', math('ADD', m4, 0.5), 16.0), 0.5)
    u = math('ADD', math('MULTIPLY', centred, strength.outputs[0]), 0.5)
    offset = math('DIVIDE', u, steps.outputs[0])
    off_rgb = node('CompositorNodeCombineColor', -500, -300, Alpha=0.0)
    for ch in ('Red', 'Green', 'Blue'):
        L.new(offset, off_rgb.inputs[ch])

    add = node('ShaderNodeMix', -400, 0)
    add.data_type, add.blend_type = 'RGBA', 'ADD'
    add.inputs[0].default_value = 1.0
    L.new(enc.outputs[0], add.inputs[6])
    L.new(off_rgb.outputs[0], add.inputs[7])

    post = node('CompositorNodePosterize', -200, 0)
    L.new(add.outputs[2], post.inputs['Image'])
    L.new(steps.outputs[0], post.inputs['Steps'])

    dec = node('ShaderNodeGamma', 0, 0, Gamma=2.2)
    L.new(post.outputs[0], dec.inputs['Color'])

    up = node('CompositorNodeScale', 200, 0, Type='Relative', Interpolation='Nearest')
    L.new(dec.outputs[0], up.inputs['Image'])
    L.new(size.outputs[0], up.inputs['X'])
    L.new(size.outputs[0], up.inputs['Y'])

    out = node('NodeGroupOutput', 400, 0)
    L.new(up.outputs[0], out.inputs[0])
    _sync_live(props)
    return g


def _sync_live(props):
    g = bpy.data.node_groups.get(LIVE_GROUP)
    if g is None:
        return
    for name, val in (("PA_Size", props.live_pixel_size), ("PA_Steps", props.live_colors),
                      ("PA_Dither", props.live_dither)):
        n = g.nodes.get(name)
        if n is not None:
            n.outputs[0].default_value = float(val)


class PIXELART_OT_live_preview(bpy.types.Operator):
    """Open a window that shows the camera live with the pixel-art look"""
    bl_idname = "pixelart.live_preview"
    bl_label  = "Open Live Pixel Window"

    def execute(self, context):
        scene = context.scene
        if not hasattr(scene, "compositing_node_group"):
            self.report({'ERROR'}, "Live preview needs Blender 5.0+")
            return {'CANCELLED'}
        current = scene.compositing_node_group
        if current is not None and current.name != LIVE_GROUP:
            self.report({'WARNING'}, f"Scene already uses compositor '{current.name}'; left as is")
        else:
            scene.compositing_node_group = _live_group(scene, scene.pixelart_props)
            scene.render.use_compositing = False

        wm = context.window_manager
        before = set(wm.windows[:])
        bpy.ops.wm.window_new()
        new = [w for w in wm.windows if w not in before]
        if not new:
            self.report({'ERROR'}, "Couldn't open a window")
            return {'CANCELLED'}
        win = new[0]
        area = max(win.screen.areas, key=lambda a: a.width * a.height)
        area.type = 'VIEW_3D'
        sp = area.spaces.active
        sp.shading.type = 'RENDERED'
        sp.shading.use_compositor = 'ALWAYS'
        sp.overlay.show_overlays = False
        sp.show_gizmo = False
        for attr in ("show_region_toolbar", "show_region_ui", "show_region_header", "show_region_tool_header"):
            setattr(sp, attr, False)
        if scene.camera is not None:
            sp.region_3d.view_perspective = 'CAMERA'
            region = next(r for r in area.regions if r.type == 'WINDOW')
            with context.temp_override(window=win, area=area, region=region):
                bpy.ops.view3d.view_center_camera()
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# UI Panels
# ---------------------------------------------------------------------------

class PIXELART_PT_main(bpy.types.Panel):
    bl_label       = "Pixel Art Tools"
    bl_idname      = "PIXELART_PT_main"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = "Pixel Art"
    def draw(self, context): pass


class PIXELART_PT_render(bpy.types.Panel):
    bl_label       = "Render Setup"
    bl_parent_id   = "PIXELART_PT_main"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = "Pixel Art"
    bl_options     = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        props  = context.scene.pixelart_props
        layout.prop(props, "resolution_preset")
        row = layout.row(align=True)
        row.prop(props, "res_x")
        row.prop(props, "res_y")
        row = layout.row(align=True)
        row.prop(props, "base_fps")
        row.prop(props, "anim_fps")
        layout.separator()
        layout.operator("pixelart.apply_render_settings", icon='SCENE')
        layout.operator("pixelart.setup_camera",          icon='CAMERA_DATA')
        layout.separator()
        layout.operator("pixelart.live_preview", icon='WINDOW')
        col = layout.column(align=True)
        col.prop(props, "live_pixel_size")
        col.prop(props, "live_colors")
        col.prop(props, "live_dither", slider=True)


class PIXELART_PT_material(bpy.types.Panel):
    bl_label       = "Material & Palette"
    bl_parent_id   = "PIXELART_PT_main"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = "Pixel Art"
    bl_options     = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        props  = context.scene.pixelart_props
        layout.operator("pixelart.create_material", icon='MATERIAL')
        layout.separator()
        layout.label(text="Palette:")
        col = layout.column(align=True)
        col.prop(props, "color_shadow")
        col.prop(props, "color_midtone")
        col.prop(props, "color_highlight")
        layout.separator()
        layout.operator("pixelart.swap_palette", icon='COLOR')
        layout.separator()
        layout.operator("pixelart.setup_lights", icon='LIGHT_POINT')


class PIXELART_PT_export(bpy.types.Panel):
    bl_label       = "Export to Godot"
    bl_parent_id   = "PIXELART_PT_main"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = "Pixel Art"
    bl_options     = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        props  = context.scene.pixelart_props
        layout.prop(props, "export_base_path")
        layout.prop(props, "export_subfolder")
        layout.prop(props, "export_type")
        layout.prop(props, "flip_horizontal")
        layout.separator()
        if props.export_base_path and props.export_subfolder:
            base    = bpy.path.abspath(props.export_base_path)
            preview = os.path.join(base, props.export_subfolder.strip("/\\"))
            col = layout.column()
            col.scale_y = 0.6
            col.label(text="Output path:")
            col.label(text=preview, icon='FILE_FOLDER')
        layout.separator()
        row = layout.row()
        row.scale_y = 1.8
        row.operator("pixelart.export", icon='RENDER_STILL')


# ---------------------------------------------------------------------------
# Register / Unregister
# ---------------------------------------------------------------------------

classes = (
    PixelArtProperties,
    PIXELART_OT_apply_render_settings,
    PIXELART_OT_create_material,
    PIXELART_OT_swap_palette,
    PIXELART_OT_setup_lights,
    PIXELART_OT_setup_camera,
    PIXELART_OT_export,
    PIXELART_OT_live_preview,
    PIXELART_PT_main,
    PIXELART_PT_render,
    PIXELART_PT_material,
    PIXELART_PT_export,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.pixelart_props = PointerProperty(type=PixelArtProperties)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.pixelart_props


if __name__ == "__main__":
    register()