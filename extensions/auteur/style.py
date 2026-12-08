"""Auteur Style: Ditherling, live in Blender's compositor.

Ported from Ditherling (github.com/DanielPrecupas/Ditherling): pixelate -> tone curve
(brightness, contrast, gamma, invert) -> ordered dither (Bayer, halftone, lines, blue/white
noise) -> either a tone ramp onto a palette (darkest to lightest) or per-channel RGB levels.

Colors come out exact: the image is tone-mapped (AgX or plain sRGB) *before* quantizing, and the
scene's view transform is set to Standard so nothing re-grades the palette afterwards.
Error diffusion (Floyd-Steinberg, Atkinson...) is sequential per pixel, so it can't run in the
live compositor; for that look, export frames and run them through Ditherling itself.
"""
import bpy
import numpy as np
from bpy.app.handlers import persistent

GROUP_NAME = "Auteur Style"
GROUP_VERSION = 6
THRESHOLD_NAME = "Auteur Threshold"
NODE_NAME = "Auteur Style"

# Blender 5.0 reworked the compositor: the scene tree became a node group with a Group Output.
NEW_COMPOSITOR = "compositing_node_group" in bpy.types.Scene.bl_rna.properties

# ---------------------------------------------------------------------------
# Ditherling data
# ---------------------------------------------------------------------------
# id, name, description (Ditherling's ordered + noise family; all stable frame to frame)
ALGOS = (
    ("bayer2", "Bayer 2×2", "Five tones between each palette step. Coarse and very retro"),
    ("bayer4", "Bayer 4×4", "The crosshatch look of early computer graphics"),
    ("bayer8", "Bayer 8×8", "Finer crosshatch. Stable frame to frame, suits animation"),
    ("bayer16", "Bayer 16×16", "Almost smooth, still patterned up close"),
    ("dot8", "Halftone dots 8×8", "Clustered dots on a 45° screen, like newspaper print"),
    ("dot16", "Halftone dots 16×16", "Big pop-art dots on a 45° screen"),
    ("lines", "Line screen", "Horizontal lines that thicken in the shadows, like an engraving"),
    ("diag", "Diagonal lines", "Lines at 45° that thicken with darkness"),
    ("hatch", "Cross-hatch", "Pen hatching: diagonal strokes, crossed by a second set in the shadows"),
    ("sketch", "Sketch lines", "Uneven, wobbly pencil strokes that cross in the darks. Hand-drawn"),
    ("blue", "Blue noise", "No visible pattern and no crawl between frames. Best for animation"),
    ("white", "White noise", "Random thresholds. Grainy, analog, a bit dirty"),
    ("threshold", "Threshold", "No dithering. Each pixel snaps to the nearest tone"),
)

# id, name, colors (sRGB hex, any order: the ramp sorts them darkest to lightest) or RGB levels
PRESETS = (
    ("riso", "Riso blue on paper", ("#1d2f8f", "#f1ece2")),
    ("riso3", "Riso blue + pink", ("#1d2f8f", "#ff4fa3", "#f1ece2")),
    ("mono", "1-bit black & white", ("#000000", "#ffffff")),
    ("g4", "Grays · 4", ("#000000", "#555555", "#aaaaaa", "#ffffff")),
    ("g8", "Grays · 8", tuple("#" + f"{round(i * 255 / 7):02x}" * 3 for i in range(8))),
    ("lcd", "Pea-green LCD", ("#0f380f", "#306230", "#8bac0f", "#9bbc0f")),
    ("amber", "Amber CRT", ("#140b00", "#ffb000")),
    ("phos", "Green phosphor", ("#03140a", "#3dff7a")),
    ("news", "Newsprint", ("#26241f", "#e9e3d3")),
    ("print", "Blueprint", ("#0b3d91", "#e8f0ff")),
    ("sepia", "Sepia · 4", ("#2b1d0e", "#6b4a2b", "#b08a5a", "#efe0c4")),
    ("sunset", "Sunset · 5", ("#2d1b4e", "#7b2d6b", "#e0565b", "#f6a65a", "#ffe8a3")),
    ("blood", "Blood red", ("#0a0000", "#5c0a08", "#c8231b", "#ff6a4d")),
    ("rgb8", "RGB · 8 (3-bit)", 2),
    ("rgb27", "RGB · 27", 3),
    ("web", "Web-safe · 216", 6),
)
PRESET = {p[0]: p for p in PRESETS}


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_linear(h):
    h = h.lstrip("#")
    return tuple(srgb_to_linear(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))


def _luma_linear(c):
    """Ditherling's luma, measured on sRGB values."""
    s = [(1.055 * v ** (1 / 2.4) - 0.055) if v > 0.0031308 else v * 12.92 for v in c[:3]]
    return 0.299 * s[0] + 0.587 * s[1] + 0.114 * s[2]


# ---------------------------------------------------------------------------
# Threshold maps (values 0..1), same constructions as Ditherling
# ---------------------------------------------------------------------------
def bayer(n):
    m = np.zeros((1, 1), dtype=np.int64)
    while m.shape[0] < n:
        m = np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])
    return (m + 0.5) / (n * n)


def rank_map(n, f):
    u = (np.arange(n) + 0.5) / n
    uu, vv = np.meshgrid(u, u)  # uu varies along x, vv along y
    v = f(uu, vv) + bayer(n) * 1e-6
    rank = np.empty(n * n)
    rank[np.argsort(v.ravel(), kind="stable")] = np.arange(n * n)
    return ((rank + 0.5) / (n * n)).reshape(n, n)


def white_noise(n):
    s, out = 0x9E3779B9, np.empty(n * n)
    for i in range(n * n):
        s ^= (s << 13) & 0xFFFFFFFF
        s ^= s >> 17
        s ^= (s << 5) & 0xFFFFFFFF
        out[i] = s / 4294967296
    return out.reshape(n, n)


def blue_noise(n=64):
    """Void-and-cluster (Ulichney 1993) with a toroidal gaussian energy, as in Ditherling."""
    nn, sig = n * n, 1.9
    d = np.minimum(np.arange(n), n - np.arange(n))
    kernel = np.exp(-(d[:, None] ** 2 + d[None, :] ** 2) / (2 * sig * sig))
    energy = np.zeros((n, n))
    on = np.zeros((n, n), dtype=bool)

    def add(p, s):
        energy[...] += s * np.roll(kernel, divmod(p, n), axis=(0, 1))

    def tight():
        return int(np.argmax(np.where(on, energy, -np.inf)))

    def voidest():
        return int(np.argmin(np.where(on, np.inf, energy)))

    seed, ones = 12345, 0
    while ones < nn * 0.1:
        seed = (seed * 1103515245 + 12345) & 0xFFFFFFFF
        p = int(seed / 4294967296 * nn)
        if not on.flat[p]:
            on.flat[p] = True
            add(p, 1)
            ones += 1
    for _ in range(nn):
        c = tight()
        on.flat[c] = False
        add(c, -1)
        v = voidest()
        if v == c:
            on.flat[c] = True
            add(c, 1)
            break
        on.flat[v] = True
        add(v, 1)
    rank = np.zeros(nn)
    proto_on, proto_e = on.copy(), energy.copy()
    for r in range(ones - 1, -1, -1):
        c = tight()
        on.flat[c] = False
        add(c, -1)
        rank[c] = r
    on[...], energy[...] = proto_on, proto_e
    for r in range(ones, nn):
        v = voidest()
        on.flat[v] = True
        add(v, 1)
        rank[v] = r
    return ((rank + 0.5) / nn).reshape(n, n)


_MAPS = {
    "bayer2": lambda: bayer(2), "bayer4": lambda: bayer(4), "bayer8": lambda: bayer(8),
    "bayer16": lambda: bayer(16),
    "dot8": lambda: rank_map(8, lambda u, v: np.cos(2 * np.pi * u) * np.cos(2 * np.pi * v)),
    "dot16": lambda: rank_map(16, lambda u, v: np.cos(2 * np.pi * u) * np.cos(2 * np.pi * v)),
    "lines": lambda: rank_map(8, lambda u, v: np.abs(v - 0.5)),
    "diag": lambda: rank_map(8, lambda u, v: np.abs(((u + v) % 1) - 0.5)),
    "hatch": lambda: rank_map(16, lambda u, v: _crossed((u + v) * 2, (u - v) * 2)),
    "sketch": lambda: rank_map(32, lambda u, v: _crossed(
        2 * u + 3 * v + 0.09 * np.sin(2 * np.pi * (3 * u - 2 * v)) + 0.05 * np.sin(2 * np.pi * (6 * u - 4 * v)),
        3 * u - 2 * v + 0.11 * np.sin(2 * np.pi * (2 * u + 3 * v)))),
    "blue": lambda: blue_noise(64),
    "white": lambda: white_noise(256),
    "threshold": lambda: np.full((1, 1), 0.5),
}
_map_cache = {}


def _crossed(a, b, start=0.22):
    """Rank key for hatching: strokes along ``a`` darken first, strokes along ``b`` join in the darks."""
    da, db = np.abs((a % 1) - 0.5), np.abs((b % 1) - 0.5)
    return np.minimum(da, db + start)


def threshold_map(algo):
    if algo not in _map_cache:
        _map_cache[algo] = _MAPS[algo]()
    return _map_cache[algo]


# ---------------------------------------------------------------------------
# Compositor plumbing
# ---------------------------------------------------------------------------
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


def render_size(scene):
    r = scene.render
    pct = r.resolution_percentage / 100.0
    return max(1, int(r.resolution_x * pct)), max(1, int(r.resolution_y * pct))


def ensure_threshold(scene):
    """One tile of the dither pattern (one pixel per cell). The group repeats it over whatever it
    composites (the render, or the viewport at any zoom) in pixel_size blocks."""
    algo = scene.auteur_style.algo
    m = threshold_map(algo)
    n = m.shape[0]
    img = bpy.data.images.get(THRESHOLD_NAME)
    if img is not None and tuple(img.size) == (n, n) and img.get("auteur_algo") == algo:
        return img
    if img is not None and tuple(img.size) != (n, n):
        bpy.data.images.remove(img)  # packed float images don't resize reliably: rebuild
        img = None
    if img is None:
        img = bpy.data.images.new(THRESHOLD_NAME, n, n, alpha=False, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    rgba = np.empty((n, n, 4), dtype=np.float32)
    rgba[..., :3] = m[..., None]
    rgba[..., 3] = 1.0
    img.pixels.foreach_set(rgba.ravel())
    img.update()
    img.pack()
    img["auteur_algo"] = algo
    return img


def _cs_names():
    probe = bpy.types.CompositorNodeConvertColorSpace.bl_rna.properties["from_color_space"]
    return {i.identifier for i in probe.enum_items}


def _convert(nodes, src, dst):
    node = nodes.new("CompositorNodeConvertColorSpace")
    node.from_color_space, node.to_color_space = src, dst
    return node


def build_group(ng):
    """(Re)build the Auteur Style node group in place, so existing links to it survive."""
    ng.nodes.clear()
    iface = ng.interface
    iface.clear()
    iface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
    params = (("Steps", 1.0), ("Strength", 1.0), ("Bright", 0.0), ("Contrast", 1.0), ("Gamma", 1.0),
              ("Invert", 0.0), ("Palette", 1.0), ("AgX", 1.0), ("Pixel", 1.0), ("Tile", 4.0),
              ("Render Width", 1920.0), ("Lines", 0.0), ("Line Width", 1.0), ("Line Depth", 1.0),
              ("Line Crease", 1.0), ("Depth", 1e4))
    for name, val in params:
        iface.new_socket(name, in_out="INPUT", socket_type="NodeSocketFloat").default_value = val
    iface.new_socket("Background", in_out="INPUT", socket_type="NodeSocketColor").default_value = (0, 0, 0, 1)
    iface.new_socket("Normal", in_out="INPUT", socket_type="NodeSocketVector")
    iface.new_socket("Line Color", in_out="INPUT", socket_type="NodeSocketColor").default_value = (0, 0, 0, 1)
    iface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    ng["auteur_version"] = GROUP_VERSION

    n, link = ng.nodes, ng.links.new
    gin, gout = n.new("NodeGroupInput"), n.new("NodeGroupOutput")
    g = gin.outputs
    col = [0]

    def place(node, row=0):
        node.location = (col[0] * 180, -row * 160)
        col[0] += 1
        return node

    def math(op, a, b=None, c=None, clamp=False):
        m = place(n.new("ShaderNodeMath"))
        m.operation, m.use_clamp = op, clamp
        for sock, v in zip(m.inputs, (a, b, c)):
            if v is None:
                continue
            link(v, sock) if hasattr(v, "is_output") else setattr(sock, "default_value", v)
        return m.outputs[0]

    # Blocks are render pixels, whatever size this runs at: the viewport composites at screen
    # resolution, so without this it showed a finer dither than the render would make.
    info = place(n.new("CompositorNodeImageInfo"), 3)
    link(g["Image"], info.inputs["Image"])
    width = place(n.new("ShaderNodeVectorMath"), 3)
    width.operation = "DOT_PRODUCT"
    link(info.outputs["Dimensions"], width.inputs[0])
    width.inputs[1].default_value = (1.0, 0.0, 0.0)
    scale = math("DIVIDE", width.outputs["Value"], g["Render Width"])
    block = math("MAXIMUM", math("ROUND", math("MULTIPLY", g["Pixel"], scale)), 1.0)

    pix = place(n.new("CompositorNodePixelate"))
    pix.name = "Pixelate"
    link(g["Image"], pix.inputs["Color"])
    link(block, pix.inputs["Size"])

    # Tone-map to display values first (AgX or plain sRGB), so dithering happens on what you see.
    names = _cs_names()
    lin = "Linear Rec.709" if "Linear Rec.709" in names else "Linear"
    srgb = "sRGB" if "sRGB" in names else next(iter(names))
    agx = "AgX Base sRGB" if "AgX Base sRGB" in names else srgb
    to_srgb, to_agx = place(_convert(n, lin, srgb)), place(_convert(n, lin, agx))
    to_srgb.name, to_agx.name = "To sRGB", "To AgX"
    link(pix.outputs["Color"], to_srgb.inputs["Image"])
    link(pix.outputs["Color"], to_agx.inputs["Image"])
    pick = place(n.new("ShaderNodeMix"))
    pick.data_type = "RGBA"
    pa, pb = (next(s for s in pick.inputs if s.name == k and s.type == "RGBA") for k in ("A", "B"))
    link(g["AgX"], pick.inputs[0])
    link(to_srgb.outputs["Image"], pa)
    link(to_agx.outputs["Image"], pb)
    sep = place(n.new("CompositorNodeSeparateColor"))
    link(next(s for s in pick.outputs if s.type == "RGBA"), sep.inputs["Image"])

    # Threshold: the pattern tile repeated over the whole image, one cell per pixel_size block,
    # whatever size it is composited at (a fixed-size map left the rest of a zoomed viewport undithered).
    tile = place(n.new("CompositorNodeImage"), 2)
    tile.name = "Threshold"
    coords = place(n.new("CompositorNodeImageCoordinates"), 2)
    link(pix.outputs["Color"], coords.inputs["Image"])

    def vec(op, a, b=None, scale=None):
        v = place(n.new("ShaderNodeVectorMath"), 2)
        v.operation = op
        link(a, v.inputs[0])
        if b is not None:
            v.inputs[1].default_value = b
        if scale is not None:
            link(scale, v.inputs["Scale"])
        return v.outputs["Vector"]

    cell = vec("FLOOR", vec("SCALE", coords.outputs["Pixel"], scale=math("DIVIDE", 1.0, block)))
    uv = vec("SCALE", vec("ADD", cell, (0.5, 0.5, 0.0)), scale=math("DIVIDE", 1.0, g["Tile"]))
    uv = vec("ADD", uv, (0.0, 0.0, 1.0))  # Map UV masks its output with the UV's 3rd component
    mapuv = place(n.new("CompositorNodeMapUV"), 2)
    mapuv.name = "Tile Map"
    link(tile.outputs["Image"], mapuv.inputs["Image"])
    link(uv, mapuv.inputs["UV"])
    mapuv.inputs["Interpolation"].default_value = "Nearest"
    mapuv.inputs["Extension X"].default_value = "Repeat"
    mapuv.inputs["Extension Y"].default_value = "Repeat"
    # Ditherling: q = round(v*steps + (t-0.5)*strength) = floor(v*steps + 0.5 + (t-0.5)*strength)
    offset = math("MULTIPLY_ADD", math("SUBTRACT", mapuv.outputs["Image"], 0.5), g["Strength"], 0.5)
    inv_a = math("MULTIPLY_ADD", g["Invert"], -2.0, 1.0)  # x*(1-2i) + i

    def tone(x):
        x = math("ADD", x, g["Bright"])
        x = math("MULTIPLY_ADD", math("SUBTRACT", x, 0.5), g["Contrast"], 0.5, clamp=True)
        x = math("POWER", x, g["Gamma"])
        return math("MULTIPLY_ADD", x, inv_a, g["Invert"])

    def quant(x):
        q = math("FLOOR", math("MULTIPLY_ADD", x, g["Steps"], offset))
        return math("MAXIMUM", math("MINIMUM", q, g["Steps"]), 0.0)

    r, gg, b = (tone(sep.outputs[k]) for k in ("Red", "Green", "Blue"))

    # Palette branch: luma -> tone ramp (palette sorted darkest to lightest, evenly spaced).
    luma = math("MULTIPLY_ADD", r, 0.299, math("MULTIPLY_ADD", gg, 0.587, math("MULTIPLY", b, 0.114)))
    fac = math("DIVIDE", math("ADD", quant(luma), 0.5), math("ADD", g["Steps"], 1.0))
    ramp = place(n.new("ShaderNodeValToRGB"))
    ramp.name = "Palette"
    ramp.color_ramp.interpolation = "CONSTANT"
    link(fac, ramp.inputs[0])

    # RGB levels branch: each channel to `Steps`+1 levels, back to linear.
    comb = place(n.new("CompositorNodeCombineColor"))
    for ch, k in ((r, "Red"), (gg, "Green"), (b, "Blue")):
        link(math("DIVIDE", quant(ch), g["Steps"]), comb.inputs[k])
    back = place(_convert(n, srgb, lin))
    link(comb.outputs["Image"], back.inputs["Image"])

    out = place(n.new("ShaderNodeMix"))
    out.data_type = "RGBA"
    oa, ob = (next(s for s in out.inputs if s.name == k and s.type == "RGBA") for k in ("A", "B"))
    link(g["Palette"], out.inputs[0])
    link(back.outputs["Image"], oa)
    link(ramp.outputs["Color"], ob)

    # Where the render is transparent (Solid Background / Film Transparent): one flat palette color,
    # hard-edged so no in-between colors appear.
    alpha = place(n.new("CompositorNodeSeparateColor"), 1)
    link(pix.outputs["Color"], alpha.inputs["Image"])
    solid = place(n.new("ShaderNodeMix"))
    solid.data_type = "RGBA"
    sa, sb = (next(s for s in solid.inputs if s.name == k and s.type == "RGBA") for k in ("A", "B"))
    link(math("GREATER_THAN", alpha.outputs["Alpha"], 0.5), solid.inputs[0])
    link(g["Background"], sa)
    link(next(s for s in out.outputs if s.type == "RGBA"), sb)

    # Ink lines from the Depth and Normal passes: a few GPU filters per frame, so they cost almost
    # nothing next to Line Art (which re-traces every edge of the scene on every change).
    def sobel(x, row):
        f = place(n.new("CompositorNodeFilter"), row)
        f.inputs["Type"].default_value = "Sobel"
        link(x, f.inputs["Image"])
        return f.outputs["Image"]

    z = math("MINIMUM", g["Depth"], 1e4)
    jump = math("DIVIDE", sobel(z, 4), math("MAXIMUM", z, 1e-4))  # depth step, relative to distance
    depth_edge = math("MULTIPLY", jump, math("MULTIPLY", g["Line Depth"], 8.0))
    nlen = place(n.new("ShaderNodeVectorMath"), 5)
    nlen.operation = "LENGTH"
    link(sobel(g["Normal"], 5), nlen.inputs[0])
    crease_edge = math("MULTIPLY", nlen.outputs["Value"], math("MULTIPLY", g["Line Crease"], 0.8))
    edge = math("MULTIPLY", math("GREATER_THAN", math("MAXIMUM", depth_edge, crease_edge), 1.0), g["Lines"])
    # Thick enough to survive pixelation: Line Width art pixels.
    grow = place(n.new("CompositorNodeDilateErode"), 4)
    link(edge, grow.inputs["Mask"])
    link(math("MAXIMUM", math("ROUND", math("DIVIDE", math("SUBTRACT", math("MULTIPLY", g["Line Width"], block), 1.0),
                                                       2.0)), 0.0), grow.inputs["Size"])
    lpix = place(n.new("CompositorNodePixelate"), 4)
    link(grow.outputs["Mask"], lpix.inputs["Color"])
    link(block, lpix.inputs["Size"])
    inked = place(n.new("ShaderNodeMix"))
    inked.name = "Ink Lines"
    inked.data_type = "RGBA"
    ia, ib = (next(s for s in inked.inputs if s.name == k and s.type == "RGBA") for k in ("A", "B"))
    link(math("GREATER_THAN", lpix.outputs["Color"], 0.5), inked.inputs[0])
    link(next(s for s in solid.outputs if s.type == "RGBA"), ia)
    link(g["Line Color"], ib)
    link(next(s for s in inked.outputs if s.type == "RGBA"), gout.inputs["Image"])
    place(gout)
    gin.location = (-220, 0)
    return ng


def ensure_group():
    ng = bpy.data.node_groups.get(GROUP_NAME)
    if ng is not None and ng.get("auteur_version") == GROUP_VERSION:
        return ng
    old = ng.nodes.get("Palette") if ng is not None else None
    keep = [tuple(e.color) for e in old.color_ramp.elements] if old is not None else None
    if ng is None:
        ng = bpy.data.node_groups.new(GROUP_NAME, "CompositorNodeTree")
    build_group(ng)
    set_palette(ng.nodes["Palette"].color_ramp, keep or PRESET["riso"][2])  # an upgrade keeps your palette
    return ng


def set_palette(ramp, colors):
    """Fill a ColorRamp with these colors, darkest first, evenly spaced (one slot per tone)."""
    cols = sorted((hex_to_linear(c) if isinstance(c, str) else tuple(c[:3]) for c in colors), key=_luma_linear)
    els = ramp.elements
    while len(els) > 1:
        els.remove(els[-1])
    els[0].position, els[0].color = 0.0, (*cols[0], 1)
    for i, c in enumerate(cols[1:], 1):
        els.new(i / len(cols)).color = (*c, 1)


def even_out(ramp):
    """Ditherling's ramp ignores positions: keep the user's colors, sort by brightness, space evenly."""
    cols = [tuple(e.color) for e in ramp.elements]
    want = sorted(cols, key=_luma_linear)
    spaced = all(abs(e.position - i / len(cols)) < 1e-4 for i, e in enumerate(ramp.elements))
    if cols != want or not spaced:
        set_palette(ramp, want)
    return len(cols)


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
    if ng.get("auteur_version") != GROUP_VERSION:
        node.node_tree = ng = ensure_group()
        _wire(comp_tree(scene), node)
    pix = ng.nodes["Pixelate"]
    if "Size" in pix.inputs:  # Blender 5.x: settings became sockets
        pix.inputs["Size"].default_value = st.pixel_size
    else:
        pix.pixel_size = st.pixel_size
    tile = ensure_threshold(scene)
    ng.nodes["Threshold"].image = tile
    node.inputs["Pixel"].default_value = st.pixel_size
    node.inputs["Render Width"].default_value = render_size(scene)[0]
    node.inputs["Tile"].default_value = tile.size[0]
    colors = even_out(ng.nodes["Palette"].color_ramp)
    c = st.contrast
    i = node.inputs
    i["Steps"].default_value = (colors - 1) if st.mono else (st.levels - 1)
    i["Strength"].default_value = st.dither
    i["Bright"].default_value = st.brightness / 2
    i["Contrast"].default_value = 1 / (1 - c * 0.98) if c >= 0 else 1 + c
    i["Gamma"].default_value = 1 / st.gamma
    i["Invert"].default_value = 1.0 if st.invert else 0.0
    i["Palette"].default_value = 1.0 if st.mono else 0.0
    i["AgX"].default_value = 1.0 if st.tonemap == "AGX" else 0.0
    ramp = ng.nodes["Palette"].color_ramp
    i["Background"].default_value = tuple(ramp.elements[0].color) if st.mono else (0, 0, 0, 1)
    i["Line Color"].default_value = i["Background"].default_value  # the palette's darkest ink
    i["Lines"].default_value = 1.0 if st.lines else 0.0
    i["Line Width"].default_value = st.line_width
    i["Line Depth"].default_value = st.line_depth
    i["Line Crease"].default_value = st.line_crease
    if st.lines:
        _passes(scene, node)
    if st.solid_bg:
        scene.render.film_transparent = True  # world still lights the scene, just isn't drawn
    node.mute = not st.enabled
    frame_only(scene, st.enabled)


PP_KEY = "auteur_passepartout"


def frame_only(scene, on):
    """In camera view, black out everything outside the frame while the style is on: the viewport
    only stylizes inside the camera border, the rest would show the raw scene."""
    for cam in {o.data for o in scene.objects if o.type == "CAMERA"}:
        if on:
            if PP_KEY not in cam:
                cam[PP_KEY] = [float(cam.show_passepartout), cam.passepartout_alpha]
            cam.show_passepartout, cam.passepartout_alpha = True, 1.0
        elif PP_KEY in cam:
            show, alpha = cam[PP_KEY]
            cam.show_passepartout, cam.passepartout_alpha = bool(show), alpha
            del cam[PP_KEY]


def setup(scene):
    """Insert the Auteur Style group between Render Layers and the compositor output."""
    scene.render.dither_intensity = 0.0  # Blender's output noise would smear crisp pixel art
    scene.view_settings.view_transform = "Standard"  # palette colors come out exactly as picked
    scene.view_settings.look = "None"
    tree = comp_tree(scene, create=True)
    nodes = tree.nodes
    node = nodes.get(NODE_NAME)
    if node is None:
        node = nodes.new("CompositorNodeGroup")
        node.name = node.label = NODE_NAME
        rl = next((x for x in nodes if x.type == "R_LAYERS"), None) or nodes.new("CompositorNodeRLayers")
        node.location = (rl.location.x + 300, rl.location.y)
    node.node_tree = ensure_group()
    _wire(tree, node)
    sync(scene)
    return node


def _passes(scene, node):
    """Depth + Normal passes on, linked into the group (viewport and render)."""
    for vl in scene.view_layers:
        if not (vl.use_pass_z and vl.use_pass_normal):
            vl.use_pass_z = vl.use_pass_normal = True
    tree = comp_tree(scene)
    rl = next((x for x in tree.nodes if x.type == "R_LAYERS"), None)
    if rl is None:
        return
    for src, dst in (("Depth", "Depth"), ("Normal", "Normal")):
        out = rl.outputs.get(src)
        if out is not None and not node.inputs[dst].is_linked:
            tree.links.new(out, node.inputs[dst])


def lineart_modifiers(scene):
    return [(o, m) for o in scene.objects for m in getattr(o, "modifiers", ())
            if m.type in {"LINEART", "GREASE_PENCIL_LINEART"}]


def _wire(tree, node):
    """Render Layers -> Auteur Style -> output; repairs links an in-place group rebuild dropped."""
    nodes = tree.nodes
    out = _output_node(tree)
    if not node.inputs["Image"].is_linked:
        rl = next((x for x in nodes if x.type == "R_LAYERS"), None) or nodes.new("CompositorNodeRLayers")
        dst = out.inputs[0]
        src = dst.links[0].from_socket if dst.is_linked and dst.links[0].from_node != node else rl.outputs["Image"]
        tree.links.new(src, node.inputs["Image"])
    if not node.outputs["Image"].is_linked:
        out.location = (node.location.x + 300, node.location.y)
        tree.links.new(node.outputs["Image"], out.inputs[0])


def apply_preset(scene, preset_id):
    p = PRESET[preset_id]
    st = scene.auteur_style
    if isinstance(p[2], int):
        st["mono"], st["levels"] = False, p[2]
    else:
        st["mono"] = True
        node = group_node(scene)
        if node is not None:
            set_palette(node.node_tree.nodes["Palette"].color_ramp, p[2])
    sync(scene)


@persistent
def _refresh_before_render(scene, *_):
    if group_node(scene) is not None:
        sync(scene)


_bus_owner = object()


def _on_resolution(*_):
    scene = bpy.context.scene
    if scene is not None and group_node(scene) is not None:
        sync(scene)  # the viewport's block size follows the render resolution


@persistent
def _subscribe(*_):
    bpy.msgbus.clear_by_owner(_bus_owner)
    for prop in ("resolution_x", "resolution_percentage"):
        bpy.msgbus.subscribe_rna(key=(bpy.types.RenderSettings, prop), owner=_bus_owner, args=(),
                                 notify=_on_resolution)


def _update(self, context):
    sync(context.scene)


def _solid_update(self, context):
    if not self.solid_bg:
        context.scene.render.film_transparent = False
    sync(context.scene)


def _preset_update(self, context):
    if self.preset != "CUSTOM":
        apply_preset(context.scene, self.preset)


class AuteurStyleSettings(bpy.types.PropertyGroup):
    enabled: bpy.props.BoolProperty(name="Enabled", default=True, update=_update)
    pixel_size: bpy.props.IntProperty(
        name="Pixel Size", description="Size of one art pixel in screen pixels", default=4, min=1, soft_max=16,
        update=_update)
    algo: bpy.props.EnumProperty(
        name="Pattern", items=[(a, n, d) for a, n, d in ALGOS], default="bayer4", update=_update)
    preset: bpy.props.EnumProperty(
        name="Palette", items=[("CUSTOM", "Custom", "Edit the colors below")] + [(p[0], p[1], "") for p in PRESETS],
        default="CUSTOM", update=_preset_update)
    mono: bpy.props.BoolProperty(
        name="Tone Ramp", default=True, update=_update,
        description="Map brightness onto the palette, darkest to lightest (off: RGB levels per channel)")
    levels: bpy.props.IntProperty(
        name="Levels", description="RGB levels per channel (when Tone Ramp is off)", default=4, min=2, max=32,
        update=_update)
    dither: bpy.props.FloatProperty(
        name="Strength", description="How much dither pattern mixes into the tones", default=1.0, min=0.0,
        max=2.0, subtype="FACTOR", update=_update)
    brightness: bpy.props.FloatProperty(name="Brightness", default=0.0, min=-1.0, max=1.0, update=_update)
    contrast: bpy.props.FloatProperty(name="Contrast", default=0.0, min=-1.0, max=1.0, update=_update)
    gamma: bpy.props.FloatProperty(name="Gamma", default=1.0, min=0.2, max=3.0, update=_update)
    invert: bpy.props.BoolProperty(name="Invert", default=False, update=_update)
    solid_bg: bpy.props.BoolProperty(
        name="Solid Background", default=True, update=_solid_update,
        description="Fill the background with the palette's darkest color instead of dithering the sky/world")
    lines: bpy.props.BoolProperty(
        name="Ink Lines", default=False, update=_update,
        description="Outlines and creases drawn by the compositor from the Depth and Normal passes. "
                    "Real time, unlike Line Art")
    line_width: bpy.props.FloatProperty(
        name="Width", default=1.0, min=0.5, soft_max=4.0, update=_update, description="Line width in art pixels")
    line_depth: bpy.props.FloatProperty(
        name="Outlines", default=1.0, min=0.0, soft_max=4.0, update=_update,
        description="How readily depth steps (silhouettes, overlaps) become lines")
    line_crease: bpy.props.FloatProperty(
        name="Creases", default=1.0, min=0.0, soft_max=4.0, update=_update,
        description="How readily sharp folds (lips, eyelids, cloth folds) become lines")
    tonemap: bpy.props.EnumProperty(
        name="Tone Map", update=_update, default="AGX",
        items=[("AGX", "AgX", "Soft highlight roll-off before dithering (Blender's default look)"),
               ("SRGB", "sRGB", "Plain sRGB: punchier, highlights clip")])


class AUTEUR_OT_lineart_viewport(bpy.types.Operator):
    bl_idname = "auteur.lineart_viewport"
    bl_label = "Line Art in Viewport"
    bl_description = ("Show or hide Line Art modifiers in the viewport (render keeps them). Line Art re-traces "
                      "the whole scene on every change; Ink Lines give a real-time outline instead")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        mods = lineart_modifiers(context.scene)
        if not mods:
            return {"CANCELLED"}
        show = not any(m.show_viewport for _o, m in mods)
        for _o, m in mods:
            m.show_viewport = show
        return {"FINISHED"}


class AUTEUR_OT_style_setup(bpy.types.Operator):
    bl_idname = "auteur.style_setup"
    bl_label = "Add / Refresh Style"
    bl_description = "Insert the Auteur Style (Ditherling) stack in the compositor and show it live in the viewport"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        setup(context.scene)
        for area in context.screen.areas if context.screen else ():
            if area.type == "VIEW_3D":
                area.spaces.active.shading.use_compositor = "ALWAYS"
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Pixel Glass: see-through material that survives pixelation and dithering
# ---------------------------------------------------------------------------
# Real glass in EEVEE is stochastic (speckle that needs many samples); after pixelation it
# turns to noise. This fakes glass like pixel artists draw it: a flat tint, a hard rim and two
# hard highlight streaks, all with Blended transparency so it's clean at 1 sample.
GLASS_NAME = "Auteur Pixel Glass"


def _constant_ramp(nodes, stops):
    """ColorRamp (Constant) with (position, value) stops; value 0 = black, 1 = white."""
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    els = ramp.color_ramp.elements
    while len(els) > 1:
        els.remove(els[-1])
    els[0].position, els[0].color = stops[0][0], (stops[0][1],) * 3 + (1,)
    for pos, v in stops[1:]:
        els.new(pos).color = (v, v, v, 1)
    return ramp


def pixel_glass_material(tint=(0.55, 0.95, 0.8), rim=(0.85, 1.0, 0.95), name=GLASS_NAME):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if hasattr(mat, "use_nodes") and not mat.use_nodes:
        mat.use_nodes = True
    mat.surface_render_method = "BLENDED"
    mat.use_backface_culling = True       # only the front wall: no doubled tint
    mat.use_transparency_overlap = False  # no sorting flicker
    if hasattr(mat, "use_transparent_shadow"):
        mat.use_transparent_shadow = True
    mat.diffuse_color = tint + (0.3,)
    nt = mat.node_tree
    nt.nodes.clear()
    n, link = nt.nodes, nt.links.new

    out = n.new("ShaderNodeOutputMaterial")
    glass = n.new("ShaderNodeBsdfTransparent")
    glass.inputs["Color"].default_value = tint + (1,)
    shine = n.new("ShaderNodeEmission")
    shine.inputs["Color"].default_value = rim + (1,)
    mix = n.new("ShaderNodeMixShader")

    # Rim: hard edge where the surface turns away from the camera.
    facing = n.new("ShaderNodeLayerWeight")
    facing.inputs["Blend"].default_value = 0.5
    rim_ramp = _constant_ramp(n, [(0.0, 0.0), (0.6, 1.0)])  # outer ~8% of a cylinder: survives pixelation
    link(facing.outputs["Facing"], rim_ramp.inputs["Fac"])

    # Streaks: two vertical glints at fixed spots relative to the camera, so they never swim.
    geo = n.new("ShaderNodeNewGeometry")
    to_cam = n.new("ShaderNodeVectorTransform")
    to_cam.vector_type, to_cam.convert_from, to_cam.convert_to = "NORMAL", "WORLD", "CAMERA"
    sep = n.new("ShaderNodeSeparateXYZ")
    remap = n.new("ShaderNodeMapRange")  # camera-space normal X: -1..1 -> 0..1
    remap.inputs["From Min"].default_value = -1.0
    streak_ramp = _constant_ramp(n, [(0.0, 0.0), (0.14, 1.0), (0.21, 0.0), (0.27, 1.0), (0.30, 0.0)])
    link(geo.outputs["Normal"], to_cam.inputs["Vector"])
    link(to_cam.outputs["Vector"], sep.inputs["Vector"])
    link(sep.outputs["X"], remap.inputs["Value"])
    link(remap.outputs["Result"], streak_ramp.inputs["Fac"])

    both = n.new("ShaderNodeMath")
    both.operation = "MAXIMUM"
    link(rim_ramp.outputs["Color"], both.inputs[0])
    link(streak_ramp.outputs["Color"], both.inputs[1])
    link(both.outputs["Value"], mix.inputs["Fac"])
    link(glass.outputs["BSDF"], mix.inputs[1])
    link(shine.outputs["Emission"], mix.inputs[2])
    link(mix.outputs["Shader"], out.inputs["Surface"])

    for i, node in enumerate((facing, geo, to_cam, sep, remap, rim_ramp, streak_ramp, both, glass, shine, mix, out)):
        node.location = (-1200 + 200 * (i % 6), 200 - 300 * (i // 6))
    return mat


def _apply_scale(obj):
    """Bake object scale into the mesh so the glints don't stretch (single-user meshes only)."""
    from mathutils import Matrix
    if obj.data.users > 1 or tuple(obj.scale) == (1.0, 1.0, 1.0):
        return
    obj.data.transform(Matrix.Diagonal(tuple(obj.scale) + (1.0,)))
    for child in obj.children:
        child.matrix_parent_inverse = Matrix.Diagonal(tuple(obj.scale) + (1.0,)) @ child.matrix_parent_inverse
    obj.scale = (1.0, 1.0, 1.0)


class AUTEUR_OT_pixel_glass(bpy.types.Operator):
    bl_idname = "auteur.pixel_glass"
    bl_label = "Make Pixel Glass"
    bl_description = ("Turn the selected meshes into see-through glass that stays clean when pixelated: "
                      "flat tint, hard rim, two highlight streaks")
    bl_options = {"REGISTER", "UNDO"}

    tint: bpy.props.FloatVectorProperty(name="Tint", subtype="COLOR", size=3, min=0, max=1,
                                        default=(0.55, 0.95, 0.8))
    rim: bpy.props.FloatVectorProperty(name="Rim / Glint", subtype="COLOR", size=3, min=0, max=1,
                                       default=(0.85, 1.0, 0.95))

    @classmethod
    def poll(cls, context):
        return any(o.type == "MESH" for o in context.selected_objects)

    def execute(self, context):
        mat = pixel_glass_material(tuple(self.tint), tuple(self.rim))
        meshes = [o for o in context.selected_objects if o.type == "MESH"]
        for o in meshes:
            _apply_scale(o)
            o.data.materials.clear()
            o.data.materials.append(mat)
            o.visible_shadow = False  # glass shouldn't darken whatever is inside
        self.report({"INFO"}, f"Pixel Glass on {', '.join(o.name for o in meshes)}")
        return {"FINISHED"}


classes = (AuteurStyleSettings, AUTEUR_OT_style_setup, AUTEUR_OT_lineart_viewport, AUTEUR_OT_pixel_glass)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.auteur_style = bpy.props.PointerProperty(type=AuteurStyleSettings)
    if _refresh_before_render not in bpy.app.handlers.render_pre:
        bpy.app.handlers.render_pre.append(_refresh_before_render)
    _subscribe()
    if _subscribe not in bpy.app.handlers.load_post:  # file loads drop subscriptions
        bpy.app.handlers.load_post.append(_subscribe)


def unregister():
    bpy.msgbus.clear_by_owner(_bus_owner)
    if _subscribe in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_subscribe)
    if _refresh_before_render in bpy.app.handlers.render_pre:
        bpy.app.handlers.render_pre.remove(_refresh_before_render)
    del bpy.types.Scene.auteur_style
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
