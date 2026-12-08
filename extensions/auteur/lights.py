"""Light rigs: film lighting setups the Shot Board cuts between.

A rig is a list of lights placed around the subject (the Shot Board target, at the eyes), each
one aimed at the face and following the actor around. The library holds classic setups from
film; the scene's bank holds the rigs this film uses: copies of library rigs, or your own,
saved from lights you placed and tuned in the viewport. The bank lives in the .blend.

Light spec (a dict, stored as JSON in the bank):
  role      light name in the rig ("Key", "Fill", ...); one Blender light object per role
  type      AREA / SPOT / POINT / SUN
  yaw, pitch, dist   where it sits (deg around the face, 0 = in front; deg up; metres)...
  loc       ...or a position in the subject's frame (subject looking down -Y), for saved rigs
  power     watts (sun: strength)
  k         colour temperature in kelvin (optional), tinted by
  color     linear RGB
  size      area/point/spot: emitter size m; sun: angle in degrees
  size_y    area only: makes it a rectangle (strip lights, windows)
  spot, blend   spot cone (deg) and softness
  flicker   0..1: fire, candles, screens, sirens (an F-curve noise, so it renders too)
"""
import json
import math

import bpy
from bpy_extras import anim_utils
from mathutils import Matrix, Vector

LIGHT_COLLECTION = "Auteur Lights"
TARGET_NAME = "Auteur Shot Target"
PREFIX = "Auteur "
OFF = "Scene Lights"
ROLE = "auteur_role"
SOLO = "auteur_solo_hidden"
FRONT_ANGLE = {"-Y": 0.0, "+Y": 180.0, "-X": -90.0, "+X": 90.0}  # turn from facing -Y


def A(role, yaw, pitch, dist, power, color, size, **kw):
    return dict(role=role, type="AREA", yaw=yaw, pitch=pitch, dist=dist, power=power, size=size,
                **_color(color), **kw)


def S(role, yaw, pitch, dist, power, color, spot, blend=0.15, size=0.05, **kw):
    return dict(role=role, type="SPOT", yaw=yaw, pitch=pitch, dist=dist, power=power, size=size,
                spot=spot, blend=blend, **_color(color), **kw)


def P(role, yaw, pitch, dist, power, color, size=0.05, **kw):
    return dict(role=role, type="POINT", yaw=yaw, pitch=pitch, dist=dist, power=power, size=size,
                **_color(color), **kw)


def SUN(role, yaw, pitch, strength, color, angle=1.0, **kw):
    return dict(role=role, type="SUN", yaw=yaw, pitch=pitch, dist=3.0, power=strength, size=angle,
                **_color(color), **kw)


def _color(c):
    return {"k": c} if isinstance(c, (int, float)) else {"color": list(c)}


# (category, name, ambient, lights). Ambient: how much of the world's light stays on (0..1).
# Area lights are as bright on-axis as a point/spot light of ~4x the watts.
LIBRARY = (
    ("Portrait", "Three-Point", 0.1, (A("Key", 35, 30, 1.4, 55, 4800, 0.6), A("Fill", -40, 10, 1.6, 10, 5600, 1.2),
                                 A("Back", 165, 35, 1.3, 45, 6000, 0.4))),
    ("Portrait", "Rembrandt", 0.08, (A("Key", 45, 35, 1.2, 80, 3800, 0.5), A("Fill", -50, 10, 1.5, 8, 6500, 1.0),
                               A("Back", 160, 30, 1.2, 30, 5600, 0.5))),
    ("Portrait", "Loop", 0.1, (A("Key", 30, 30, 1.3, 75, 4500, 0.6), A("Fill", -35, 5, 1.6, 18, 5600, 1.2),
                          A("Back", 165, 30, 1.2, 30, 5600, 0.4))),
    ("Portrait", "Butterfly", 0.1, (A("Key", 0, 35, 1.2, 50, 5200, 0.5), A("Fill", 0, -20, 1.0, 6, 5600, 0.8))),
    ("Portrait", "Split", 0.03, (A("Key", 90, 5, 1.0, 80, 5600, 0.3),)),
    ("Portrait", "Beauty", 0.2, (A("Key", 0, 30, 1.2, 60, 4800, 1.5), A("Fill", 0, -30, 1.2, 15, 5600, 1.5),
                            A("Back", 180, 40, 1.2, 30, 5600, 0.5))),
    ("Mood", "High Key", 0.35, (A("Key", 25, 25, 1.5, 35, 5600, 1.5), A("Fill", -25, 15, 1.5, 22, 5600, 1.5),
                          A("Back", 180, 40, 1.3, 30, 5600, 0.6), A("Front", 0, 0, 2.0, 8, 5600, 2.0))),
    ("Mood", "Low Key", 0.03, (A("Key", 70, 35, 1.2, 90, 4000, 0.3), A("Back", -160, 25, 1.3, 25, 7000, 0.2))),
    ("Mood", "Noir", 0.01, (S("Key", 60, 40, 1.4, 400, 7000, 35, 0.05, 0.02), A("Rim", -150, 20, 1.2, 20, 8000, 0.1))),
    ("Mood", "Chiaroscuro", 0.01, (S("Key", 75, 25, 1.2, 400, 3200, 50, 0.3),)),
    ("Mood", "Rim Only", 0, (A("Back L", 150, 25, 1.0, 120, 6000, 0.4), A("Back R", -150, 25, 1.0, 120, 6000, 0.4))),
    ("Mood", "Cross Light", 0.05, (A("Kicker L", 120, 20, 1.3, 60, 5600, 0.3, size_y=1.0),
                             A("Kicker R", -120, 20, 1.3, 60, 5600, 0.3, size_y=1.0),
                             A("Fill", 0, 0, 2.0, 10, 5600, 1.5))),
    ("Mood", "Horror", 0.01, (A("Under", 0, -55, 0.8, 60, (0.7, 1.0, 0.7), 0.2),)),
    ("Mood", "Interrogation", 0, (S("Top", 0, 80, 1.0, 500, 4200, 45, 0.4),)),
    ("Time & Place", "Golden Hour", 0.1, (SUN("Sun", 70, 8, 14.0, 2600), A("Sky", -40, 20, 1.8, 8, 9000, 2.0))),
    ("Time & Place", "Moonlight", 0.04, (A("Moon", -110, 40, 1.5, 60, (0.55, 0.7, 1.0), 0.3),
                                   A("Fill", 30, 10, 1.6, 5, (0.5, 0.6, 1.0), 1.5))),
    ("Time & Place", "Window Light", 0.1, (A("Window", 75, 10, 1.4, 90, 6500, 1.0, size_y=1.6),
                                      A("Bounce", -60, 0, 1.5, 8, 4500, 1.5))),
    ("Time & Place", "Overcast", 0.4, (A("Sky", 0, 70, 2.0, 120, 7000, 3.0), A("Fill", 0, 5, 2.0, 20, 6500, 2.0))),
    ("Time & Place", "Office", 0.2, (A("Tube", 0, 70, 1.2, 90, (0.92, 1.0, 0.88), 0.25, size_y=1.2),
                                A("Fill", 0, 0, 2.0, 10, 5000, 1.5))),
    ("Practical", "Firelight", 0.02, (P("Fire", 25, -25, 0.9, 60, 1900, 0.15, flicker=0.45),
                                A("Back", -160, 30, 1.3, 12, 8000, 0.4))),
    ("Practical", "Candle", 0, (P("Candle", 15, -10, 0.45, 40, 1800, 0.02, flicker=0.25),)),
    ("Practical", "TV Glow", 0.02, (A("Screen", 0, 5, 1.0, 25, 9500, 0.5, flicker=0.3),)),
    ("Practical", "Stage Spot", 0, (S("Spot", 0, 50, 3.0, 2500, 5000, 18, 0.1),)),
    ("Color", "Neon", 0.02, (A("Magenta", 80, 15, 1.1, 70, (1.0, 0.1, 0.7), 0.4),
                       A("Cyan", -80, 15, 1.1, 70, (0.1, 0.8, 1.0), 0.4))),
    ("Color", "Teal & Orange", 0.06, (A("Key", 35, 25, 1.3, 90, (1.0, 0.42, 0.12), 0.6),
                                A("Rim", -155, 25, 1.2, 130, (0.05, 0.65, 0.8), 0.4))),
    ("Color", "Red Alarm", 0.02, (A("Key", 30, 30, 1.2, 120, (1.0, 0.08, 0.05), 0.3),
                            A("Rim", 170, 20, 1.2, 150, (1.0, 0.05, 0.03), 0.3))),
    ("Color", "Police", 0.02, (P("Red", 70, 20, 1.2, 300, (1.0, 0.03, 0.02), 0.1, flicker=1.0),
                         P("Blue", -70, 20, 1.2, 300, (0.05, 0.15, 1.0), 0.1, flicker=1.0))),
)
LIBRARY_RIGS = {name: lights for _cat, name, _amb, lights in LIBRARY}
LIBRARY_AMBIENT = {name: amb for _cat, name, amb, _l in LIBRARY}
CATEGORIES = tuple(dict.fromkeys(cat for cat, _n, _a, _l in LIBRARY))
DEFAULT_BANK = ("Three-Point", "Rembrandt", "Butterfly", "Split", "Low Key", "Noir", "Rim Only",
                "Neon", "Firelight")


# ---------------------------------------------------------------------------
# Bank
# ---------------------------------------------------------------------------
def bank(scene):
    """[(name, specs, ambient)] in hotkey order. Before you change anything it's the default bank."""
    rigs = scene.auteur_shots.rigs
    if not len(rigs):
        return [(n, list(LIBRARY_RIGS[n]), LIBRARY_AMBIENT[n]) for n in DEFAULT_BANK]
    return [(r.name, json.loads(r.lights or "[]"), r.ambient) for r in rigs]


def ensure_bank(scene):
    rigs = scene.auteur_shots.rigs
    if not len(rigs):
        for name in DEFAULT_BANK:
            add_rig(scene, name, LIBRARY_RIGS[name], LIBRARY_AMBIENT[name])
    return rigs


def add_rig(scene, name, specs, ambient=0.1):
    rigs = scene.auteur_shots.rigs
    taken = {r.name for r in rigs}
    base, n = name, 2
    while name in taken:
        name, n = f"{base} {n}", n + 1
    rig = rigs.add()
    rig.lights, rig.ambient = json.dumps(list(specs)), ambient
    rig.old = rig.name = name
    return rig


def rig_specs(scene, name):
    """Lights of rig ``name``: the bank first, then the library. None if unknown."""
    if name == OFF:
        return []
    for n, specs, _amb in bank(scene):
        if n == name:
            return specs
    return LIBRARY_RIGS.get(name)


def rig_ambient(scene, name):
    for n, _specs, amb in bank(scene):
        if n == name:
            return amb
    return LIBRARY_AMBIENT.get(name, 1.0)


def _rig_renamed(self, context):
    old, new = self.old, self.name
    if not old or old == new:
        self.old = new
        return
    scene = self.id_data
    if not new.strip() or new == OFF or sum(r.name == new for r in scene.auteur_shots.rigs) > 1:
        self.name = old  # names are how the edit finds its rigs: keep them unique
        return
    self.old = new
    from . import shots
    old_m, new_m = shots.LIGHT_PREFIX + old, shots.LIGHT_PREFIX + new
    for m in scene.timeline_markers:
        if m.name == old_m:
            m.name = new_m
    for action in bpy.data.actions:  # the cuts saved on every take
        edit = action.get(shots.EDIT_KEY)
        if edit and old_m in edit:
            action[shots.EDIT_KEY] = json.dumps([[f, new_m if n == old_m else n, c] for f, n, c in json.loads(edit)])
    if scene.auteur_shots.light_rig == old:
        scene.auteur_shots.light_rig = new


def _ambient_update(self, context):
    scene = self.id_data
    if scene.auteur_shots.light_rig == self.name:
        _world(scene, self.ambient if scene.auteur_shots.solo else None)


class AuteurLightRig(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", update=_rig_renamed)
    lights: bpy.props.StringProperty()
    ambient: bpy.props.FloatProperty(
        name="Ambient", default=0.1, min=0.0, max=1.0, update=_ambient_update,
        description="How much of the world's light stays on under this rig (0 = only the rig, black shadows)")
    old: bpy.props.StringProperty()


# ---------------------------------------------------------------------------
# Placing lights
# ---------------------------------------------------------------------------
def target():
    return bpy.data.objects.get(TARGET_NAME)


def _turn(tgt):
    return Matrix.Rotation(math.radians(FRONT_ANGLE.get(tgt.get("auteur_front", "-Y"), 0.0)), 3, "Z")


def spec_loc(spec):
    """Position in the subject's frame (subject looks down -Y)."""
    if "loc" in spec:
        return Vector(spec["loc"])
    yaw, pitch = math.radians(spec["yaw"]), math.radians(spec["pitch"])
    d = Vector((0, -math.cos(pitch), math.sin(pitch)))
    return (Matrix.Rotation(yaw, 3, "Z") @ d) * spec["dist"]


def pool():
    """{role: light object} for every rig light in the scene."""
    coll = bpy.data.collections.get(LIGHT_COLLECTION)
    if coll is None:
        return {}
    return {o.get(ROLE) or o.name[len(PREFIX):]: o for o in coll.objects if o.type == "LIGHT"}


def _collection(scene):
    coll = bpy.data.collections.get(LIGHT_COLLECTION)
    if coll is None:
        coll = bpy.data.collections.new(LIGHT_COLLECTION)
    if coll.name not in scene.collection.children:
        scene.collection.children.link(coll)
    return coll


def light_object(scene, role, kind="AREA"):
    obj = pool().get(role)
    if obj is None:
        obj = bpy.data.objects.new(PREFIX + role, bpy.data.lights.new(PREFIX + role, kind))
        _collection(scene).objects.link(obj)
    obj[ROLE] = role
    if obj.data.type != kind:
        obj.data.type = kind
    return obj


def _aim(obj, tgt):
    obj.parent = tgt
    obj.matrix_parent_inverse = Matrix.Identity(4)
    obj.rotation_mode = "XYZ"
    obj.rotation_euler = (0, 0, 0)
    con = obj.constraints.get("Auteur: aim")
    if con is None:
        con = obj.constraints.new("DAMPED_TRACK")
        con.name = "Auteur: aim"
    con.target, con.track_axis = tgt, "TRACK_NEGATIVE_Z"


def _energy_curve(light):
    ad = light.animation_data
    if ad is None or ad.action is None:
        return None
    bag = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
    return bag.fcurves.find("energy") if bag else None


def _set_flicker(light, power, amount):
    light["auteur_power"], light["auteur_flicker"] = power, amount
    if amount <= 0:
        if _energy_curve(light) is not None:
            light.animation_data_clear()
        light.energy = power
        return
    fc = _energy_curve(light)
    if fc is None:
        light.energy = power
        light.keyframe_insert("energy", frame=1)
        fc = _energy_curve(light)
    while len(fc.keyframe_points) > 1:
        fc.keyframe_points.remove(fc.keyframe_points[-1])
    fc.keyframe_points[0].co = (1, power)
    noise = next((m for m in fc.modifiers if m.type == "NOISE"), None) or fc.modifiers.new("NOISE")
    noise.scale, noise.strength, noise.depth = 2.0, 2.0 * power * amount, 1
    noise.phase = sum(map(ord, light.name)) % 97
    light.energy = power


def base_power(light):
    return light.get("auteur_power", light.energy) if light.get("auteur_flicker", 0) > 0 else light.energy


SHARP_SIZE = 0.005  # metres / degrees: a pin-point source, so shadows cut like ink
SHARP_AREA = 0.01  # EEVEE drops area lights under ~7 mm to black: the smallest safe panel


def set_light(obj, spec, tgt, gain=1.0, sharp=False):
    """Place, aim and set up one rig light from its spec. ``sharp``: pin-point source and no shadow
    filtering, so blinds, windows and hats throw hard-edged shadows (the comic / noir look); the
    spec's own size is kept on the light for when sharp goes off and for saving the rig."""
    obj.location = _turn(tgt) @ spec_loc(spec)
    _aim(obj, tgt)
    data, kind = obj.data, spec.get("type", "AREA")
    if "k" in spec:
        data.use_temperature, data.temperature = True, spec["k"]
    else:
        data.use_temperature = False
    data.color = spec.get("color", (1.0, 1.0, 1.0))
    size = spec.get("size", 0.5)
    data["auteur_size"] = size
    tiny = SHARP_AREA if kind == "AREA" else SHARP_SIZE
    if sharp:
        size = min(size, tiny)
    data.shadow_filter_radius = 0.0 if sharp else 1.0
    data.shadow_maximum_resolution = 0.0002 if sharp else 0.001
    if kind == "AREA":
        data.shape = "RECTANGLE" if spec.get("size_y") else "SQUARE"
        data.size = size
        if spec.get("size_y"):
            data["auteur_size_y"] = spec["size_y"]
            data.size_y = min(spec["size_y"], tiny) if sharp else spec["size_y"]
    elif kind == "SUN":
        data.angle = math.radians(size)
    else:
        data.shadow_soft_size = size
        if kind == "SPOT":
            data.spot_size, data.spot_blend = math.radians(spec.get("spot", 45)), spec.get("blend", 0.15)
    _set_flicker(data, spec["power"] * gain, spec.get("flicker", 0.0))
    obj.hide_viewport = obj.hide_render = False


def _solo(scene, on):
    """Hide the scene's own lights while a rig is on (and bring them back after)."""
    rig_lights = set(pool().values())
    for obj in scene.objects:
        if obj.type != "LIGHT" or obj in rig_lights:
            continue
        if on and not obj.hide_render:
            obj[SOLO] = 1
            obj.hide_viewport = obj.hide_render = True
        elif not on and obj.get(SOLO):
            del obj[SOLO]
            obj.hide_viewport = obj.hide_render = False


def _backgrounds(world):
    if world is None or world.node_tree is None:
        return []
    return [n for n in world.node_tree.nodes if n.type == "BACKGROUND"]


def _world(scene, ambient):
    """Dim the world's light to ``ambient`` of what it was (None: put it back)."""
    for node in _backgrounds(scene.world):
        strength = node.inputs["Strength"]
        if ambient is None:
            if "auteur_strength" in node:
                strength.default_value = node["auteur_strength"]
                del node["auteur_strength"]
            continue
        if "auteur_strength" not in node:
            node["auteur_strength"] = strength.default_value
        strength.default_value = node["auteur_strength"] * ambient


def apply(scene, name):
    """Light the scene with rig ``name`` (OFF: rig lights off, scene lights back). False if unknown."""
    specs = rig_specs(scene, name)
    tgt = target()
    if specs is None or tgt is None:
        return False
    s = scene.auteur_shots
    used = set()
    for spec in specs:
        obj = light_object(scene, spec["role"], spec.get("type", "AREA"))
        set_light(obj, spec, tgt, s.light_gain, s.sharp_shadows)
        used.add(obj)
    for obj in pool().values():
        if obj not in used:
            obj.hide_viewport = obj.hide_render = True
    _solo(scene, s.solo and bool(specs))
    _world(scene, rig_ambient(scene, name) if s.solo and specs else None)
    s.light_rig = name
    return True


def capture(scene):
    """The specs of the rig lights as they are now (moved, recoloured... in the viewport)."""
    tgt = target()
    if tgt is None:
        return []
    back = _turn(tgt).inverted()
    gain = scene.auteur_shots.light_gain or 1.0
    out = []
    for role, obj in sorted(pool().items()):
        if obj.hide_render:
            continue
        d = obj.data
        spec = {"role": role, "type": d.type, "loc": [round(v, 3) for v in back @ obj.location],
                "power": round(base_power(d) / gain, 2), "color": [round(c, 3) for c in d.color]}
        if d.use_temperature:
            spec["k"] = round(d.temperature)
        sharp = scene.auteur_shots.sharp_shadows and "auteur_size" in d  # pin-pointed: keep the designed size
        if d.type == "AREA":
            spec["size"] = round(d["auteur_size"] if sharp else d.size, 3)
            if d.shape in {"RECTANGLE", "ELLIPSE"}:
                spec["size_y"] = round(d.get("auteur_size_y", d.size_y) if sharp else d.size_y, 3)
        elif d.type == "SUN":
            spec["size"] = round(d["auteur_size"] if sharp else math.degrees(d.angle), 2)
        else:
            spec["size"] = round(d["auteur_size"] if sharp else d.shadow_soft_size, 3)
            if d.type == "SPOT":
                spec["spot"], spec["blend"] = round(math.degrees(d.spot_size), 1), round(d.spot_blend, 3)
        if d.get("auteur_flicker", 0) > 0:
            spec["flicker"] = round(d["auteur_flicker"], 3)
        out.append(spec)
    return out


def normalized(specs):
    """Specs in capture's form, to tell whether the lights still match their rig."""
    out = []
    for spec in sorted(specs, key=lambda s: s["role"]):
        n = {"role": spec["role"], "type": spec.get("type", "AREA"),
             "loc": [round(v, 3) for v in spec_loc(spec)], "power": round(spec["power"], 2),
             "color": [round(c, 3) for c in spec.get("color", (1.0, 1.0, 1.0))]}
        if "k" in spec:
            n["k"] = round(spec["k"])
        kind = n["type"]
        n["size"] = round(spec.get("size", 0.5), 3 if kind != "SUN" else 2)
        if kind == "AREA" and spec.get("size_y"):
            n["size_y"] = round(spec["size_y"], 3)
        if kind == "SPOT":
            n["spot"], n["blend"] = round(spec.get("spot", 45), 1), round(spec.get("blend", 0.15), 3)
        if spec.get("flicker", 0) > 0:
            n["flicker"] = round(spec["flicker"], 3)
        out.append(n)
    return out


def _close(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= 0.0015 + 1e-4 * abs(a)
    return a == b


def edited(scene):
    """True when the lights no longer match the rig they came from."""
    s = scene.auteur_shots
    specs = rig_specs(scene, s.light_rig)
    return bool(specs) and target() is not None and not _close(capture(scene), normalized(specs))


def bank_rig(scene, name):
    return next((r for r in scene.auteur_shots.rigs if r.name == name), None)


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------
class _NeedsTarget:
    @classmethod
    def poll(cls, context):
        return target() is not None


class AUTEUR_OT_light_rig_add(bpy.types.Operator):
    bl_idname = "auteur.light_rig_add"
    bl_label = "Add Light Rig"
    bl_description = "Add this film lighting setup to your rig bank (saved in this .blend)"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty()

    def execute(self, context):
        if self.name not in LIBRARY_RIGS:
            return {"CANCELLED"}
        scene = context.scene
        ensure_bank(scene)
        rig = add_rig(scene, self.name, LIBRARY_RIGS[self.name], LIBRARY_AMBIENT[self.name])
        scene.auteur_shots.rig_index = len(scene.auteur_shots.rigs) - 1
        apply(scene, rig.name)
        return {"FINISHED"}


class AUTEUR_OT_light_rig_save_new(_NeedsTarget, bpy.types.Operator):
    bl_idname = "auteur.light_rig_save_new"
    bl_label = "Save as New Rig"
    bl_description = "Save the lights as they are now (moved, recoloured...) as a new rig in this .blend"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(name="Name", default="My Rig")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        scene = context.scene
        specs = capture(scene)
        if not specs:
            self.report({"ERROR"}, "No rig lights are on")
            return {"CANCELLED"}
        ensure_bank(scene)
        rig = add_rig(scene, self.name.strip() or "My Rig", specs,
                      rig_ambient(scene, scene.auteur_shots.light_rig))
        scene.auteur_shots.rig_index = len(scene.auteur_shots.rigs) - 1
        scene.auteur_shots.light_rig = rig.name
        self.report({"INFO"}, f"Saved '{rig.name}' (Shift+{len(scene.auteur_shots.rigs)} in Live Cuts)"
                    if len(scene.auteur_shots.rigs) <= 9 else f"Saved '{rig.name}'")
        return {"FINISHED"}


class AUTEUR_OT_light_rig_update(_NeedsTarget, bpy.types.Operator):
    bl_idname = "auteur.light_rig_update"
    bl_label = "Save to Rig"
    bl_description = "Store the lights as they are now in the current rig (every cut to it uses them)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        name = scene.auteur_shots.light_rig
        if name == OFF:
            return {"CANCELLED"}
        specs = capture(scene)
        ensure_bank(scene)
        rig = bank_rig(scene, name) or add_rig(scene, name, specs, rig_ambient(scene, name))
        rig.lights = json.dumps(specs)
        return {"FINISHED"}


class AUTEUR_OT_light_rig_remove(bpy.types.Operator):
    bl_idname = "auteur.light_rig_remove"
    bl_label = "Remove Rig"
    bl_description = "Remove the selected rig from the bank (cuts to it fall back to the library rig of that name)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.auteur_shots
        ensure_bank(context.scene)
        if 0 <= s.rig_index < len(s.rigs):
            s.rigs.remove(s.rig_index)
            s.rig_index = min(s.rig_index, len(s.rigs) - 1)
        return {"FINISHED"}


class AUTEUR_OT_light_rig_move(bpy.types.Operator):
    bl_idname = "auteur.light_rig_move"
    bl_label = "Move Rig"
    bl_description = "Move the rig up or down: its place is its Shift+number in Live Cuts"
    bl_options = {"REGISTER", "UNDO"}

    step: bpy.props.IntProperty(default=-1)

    def execute(self, context):
        s = context.scene.auteur_shots
        ensure_bank(context.scene)
        to = s.rig_index + self.step
        if 0 <= s.rig_index < len(s.rigs) and 0 <= to < len(s.rigs):
            s.rigs.move(s.rig_index, to)
            s.rig_index = to
        return {"FINISHED"}


class AUTEUR_OT_light_add(_NeedsTarget, bpy.types.Operator):
    bl_idname = "auteur.light_add"
    bl_label = "Add Light"
    bl_description = "Add a light to the current setup, aimed at the face. Move it with G, then Save to Rig"
    bl_options = {"REGISTER", "UNDO"}

    role: bpy.props.StringProperty(name="Name", default="Kicker")
    kind: bpy.props.EnumProperty(name="Type", items=[("AREA", "Soft (Area)", ""), ("SPOT", "Spot", ""),
                                                     ("POINT", "Bulb (Point)", ""), ("SUN", "Sun", "")])

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        scene = context.scene
        role = self.role.strip() or "Light"
        have, base, n = pool(), role, 2
        while role in have and not have[role].hide_render:
            role, n = f"{base} {n}", n + 1
        spec = {"role": role, "type": self.kind, "yaw": -30, "pitch": 25, "dist": 1.3, "k": 5600,
                "power": {"AREA": 50, "SPOT": 200, "POINT": 200, "SUN": 3}[self.kind], "size": 0.4,
                "spot": 40}
        if self.kind == "SUN":
            spec["size"] = 1.0
        obj = light_object(scene, role, self.kind)
        set_light(obj, spec, target(), scene.auteur_shots.light_gain, scene.auteur_shots.sharp_shadows)
        if scene.auteur_shots.light_rig == OFF:
            scene.auteur_shots.light_rig = ""
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {"FINISHED"}


class AUTEUR_OT_light_hide(bpy.types.Operator):
    bl_idname = "auteur.light_hide"
    bl_label = "Remove Light"
    bl_description = "Take this light out of the current setup (Save to Rig to keep it that way)"
    bl_options = {"REGISTER", "UNDO"}

    role: bpy.props.StringProperty()

    def execute(self, context):
        obj = pool().get(self.role)
        if obj is not None:
            obj.hide_viewport = obj.hide_render = True
        return {"FINISHED"}


class AUTEUR_OT_light_select(bpy.types.Operator):
    bl_idname = "auteur.light_select"
    bl_label = "Select Light"
    bl_description = "Select this light to move (G) or tune it"
    bl_options = {"REGISTER", "UNDO"}

    role: bpy.props.StringProperty()

    def execute(self, context):
        obj = pool().get(self.role)
        if obj is None or obj.hide_viewport:
            return {"CANCELLED"}
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {"FINISHED"}


def _gain_update(self, context):
    if self.light_rig and self.light_rig != OFF:
        apply(context.scene, self.light_rig)


def _solo_update(self, context):
    on = self.solo and self.light_rig not in {"", OFF}
    _solo(context.scene, on)
    _world(context.scene, rig_ambient(context.scene, self.light_rig) if on else None)


classes = (AuteurLightRig, AUTEUR_OT_light_rig_add, AUTEUR_OT_light_rig_save_new, AUTEUR_OT_light_rig_update,
           AUTEUR_OT_light_rig_remove, AUTEUR_OT_light_rig_move, AUTEUR_OT_light_add, AUTEUR_OT_light_hide,
           AUTEUR_OT_light_select)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
