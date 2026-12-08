import json

import bpy

from . import body, face, lights, performance, shots, style


class AUTEUR_PT_main(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Auteur"

    def draw(self, context):
        layout = self.layout
        layout.label(text="Act. Stage. Shoot. Stylize.", icon="SEQUENCE")
        st = context.scene.auteur_step
        row = layout.row(align=True)
        row.label(text="Animate on")
        row.prop(st, "on", expand=True)
        sub = row.row(align=True)
        sub.active = st.on != "1"
        sub.prop(st, "cameras", text="", icon="OUTLINER_OB_CAMERA")


class AUTEUR_PT_face(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Face"

    def draw(self, context):
        layout = self.layout
        s = context.scene.auteur_face
        if face.is_live():
            box = layout.box()
            if face.receiving():
                kind = {"mh": "MetaHuman", "arkit": "ARKit"}.get(face.live.mode, "?")
                box.label(text=f"Receiving iPhone ({kind}) → {face.live.gui}", icon="CHECKMARK")
                box.label(text=f"Live preview {face.live.preview_fps:.0f} fps")
                if face.live.error:
                    err = box.row()
                    err.alert = True
                    err.label(text=face.live.error, icon="ERROR")
            else:
                box.label(text="Waiting for iPhone…", icon="TIME")
                box.label(text=f"Live Link Face target: {face.local_ip()}  port {face.live.port}")
            rec = face.live.recording
            row = box.row()
            row.scale_y = 1.5
            row.alert = rec
            row.operator("auteur.face_record", text="Stop & Save Take" if rec else "Record Face",
                         icon="SNAP_FACE" if rec else "REC")
            if rec:
                box.label(text=f"Recording… {len(face.live.samples) / 60:.1f} s")
            box.prop(s, "mirror", toggle=True, icon="MOD_MIRROR")
            if face.live.rig:
                row = box.row(align=True)
                row.prop(s, "head", toggle=True, icon="USER")
                sub = row.row(align=True)
                sub.active = s.head
                sub.operator("auteur.face_center_head", text="Center", icon="PIVOT_CURSOR")
            box.operator("auteur.face_live", text="Stop Live", icon="CANCEL")
            gui = bpy.data.objects.get(face.live.gui)
            if gui is not None:
                self.draw_takes(layout, gui)
            return
        if not face.is_face_board(context.active_object):
            layout.label(text="Select a MetaHuman face board", icon="INFO")
            layout.label(text="(e.g. Ada_face_gui)")
            return
        row = layout.row(align=True)
        row.prop(s, "port")
        row.prop(s, "mirror", toggle=True, icon="MOD_MIRROR")
        layout.prop(s, "head", icon="USER")
        layout.operator("auteur.face_live", text="Go Live (iPhone)", icon="PLAY")
        layout.operator("auteur.import_face", icon="IMPORT")
        self.draw_takes(layout, context.active_object)

    @staticmethod
    def draw_takes(layout, gui):
        takes = face.face_takes(gui)
        box = layout.box()
        box.label(text=f"Takes ({len(takes)})" if takes else "No takes yet: Record Face", icon="ACTION")
        current = gui.animation_data.action if gui.animation_data else None
        raw_current = performance.raw_action(gui) if current else None
        for take in takes:
            start, end = take.frame_range
            row = box.row(align=True)
            row.alert = take == raw_current
            row.label(text=f"{take.name.rsplit('_', 1)[-1]}   {int(end - start + 1)} fr",
                      icon="PLAY" if take == raw_current else "BLANK1")
            op = row.operator("auteur.face_take", text="", icon="PLAY")
            op.action, op.play = take.name, True
            cuts = len(json.loads(take.get(shots.EDIT_KEY, "[]")))
            sub = row.row(align=True)
            sub.enabled = bool(shots.shot_cameras(bpy.context.scene))
            sub.operator("auteur.direct_take", text=str(cuts) if cuts else "",
                         icon="OUTLINER_OB_CAMERA").action = take.name
            row.operator("auteur.face_delete_take", text="", icon="X").action = take.name
        if takes:
            box.label(text="Camera button: replay the take and cut shots live over it", icon="INFO")
        if takes:
            ac = bpy.context.scene.auteur_acting
            act = layout.box()
            act.prop(ac, "on", text="Acting (stylize the take)", icon="ARMATURE_DATA", toggle=True)
            col = act.column(align=True)
            col.active = ac.on
            col.prop(ac, "smooth")
            col.prop(ac, "exaggerate")
            col.prop(ac, "pose_to_pose")
            sub = col.row(align=True)
            sub.active = ac.on and ac.pose_to_pose
            sub.prop(ac, "pose_spacing", text="Spacing")
            sub.prop(ac, "hold")
            if not ac.on:
                act.label(text="Off: the raw capture plays", icon="INFO")


class AUTEUR_PT_body(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Body"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        layout.prop(context.scene.auteur_face, "mirror", text="Mirror Me (face + body)",
                    toggle=True, icon="MOD_MIRROR")
        rigs = body.scene_head_rigs()
        attached = [r for r in rigs if r.parent is not None]
        for r in attached:
            layout.label(text=f"{r.name} on {r.parent.name} : {r.parent_bone}", icon="LINKED")
        target = body.pick_body(context)
        if not rigs:
            layout.label(text="No Character DNA head in this scene", icon="INFO")
        elif target is None:
            layout.label(text="Select a rigged body (armature or mesh)", icon="INFO")
        else:
            layout.operator("auteur.attach_head", text=f"Put Head on {target.name}", icon="BONE_DATA")
        if attached:
            layout.operator("auteur.detach_head", icon="UNLINKED")
        if rigs:
            layout.label(text="Props (hats, glasses, clothes): select, then", icon="MOD_CLOTH")
            row = layout.row(align=True)
            row.operator("auteur.stick_to", text="Stick to Head", icon="USER").where = "HEAD"
            row.operator("auteur.stick_to", text="Stick to Chest", icon="MOD_ARMATURE").where = "CHEST"


def _make_cut_box(layout, scene, live):
    """Paused anywhere on the timeline: preview angles with the shot buttons, then commit one."""
    if live and bpy.context.screen is not None and bpy.context.screen.is_animation_playing:
        return
    frame = scene.frame_current
    here = shots.cut_at(scene, frame)
    box = layout.box()
    cam = scene.camera
    is_shot = cam is not None and cam in shots.shot_cameras(scene)
    row = box.row(align=True)
    row.scale_y = 1.5
    row.operator("auteur.make_cut", icon="MARKER_HLT",
                 text=f"Make Cut: {shots.shot_label(cam)} at {frame}" if is_shot else "Make Cut")
    if here is not None:
        row.operator("auteur.remove_cut", text="", icon="X")
        box.label(text=f"Cut here already: {here.name if not here.camera else shots.shot_label(here.camera)}",
                  icon="CHECKMARK")
    else:
        box.label(text="Pick angles above to preview, then cut", icon="INFO")


class AUTEUR_PT_shots(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Shots"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        s = scene.auteur_shots
        framing = shots.framing_camera(scene)
        if framing is not None:
            box = layout.box()
            box.alert = True
            box.label(text=f"Framing {shots.shot_label(framing)}", icon="VIEW_CAMERA")
            box.label(text="Orbit / pan / zoom the view: it moves the camera")
            col = box.column(align=True)
            col.prop(framing.data, "lens" if framing.data.type != "ORTHO" else "ortho_scale")
            col.prop(framing, '["auteur_label"]', text="Name")
            row = box.row(align=True)
            row.scale_y = 1.4
            row.operator("auteur.angle_done", text="Done", icon="CHECKMARK").cut = False
            row.operator("auteur.angle_done", text=f"Done + Cut at {scene.frame_current}",
                         icon="MARKER_HLT").cut = True
            box.operator("auteur.angle_cancel", icon="CANCEL")
            return
        row = layout.row(align=True)
        row.prop(s, "front", text="Faces")
        row.prop(s, "ortho", text="Flat", toggle=True)
        cams = shots.shot_cameras(scene)
        layout.operator("auteur.shots_build", text="Refit Shots" if cams else "Build Shots", icon="OUTLINER_OB_CAMERA")
        if not cams:
            return
        live = shots.AUTEUR_OT_shots_live.running
        row = layout.row(align=True)
        row.scale_y = 1.4
        row.operator("auteur.shots_live", text="Stop Live Cuts (Esc)" if live else "Live Cuts (keys 1-0, Q-P, moves)",
                     icon="PAUSE" if live else "REC", depress=live)
        layout.prop(s, "record_cuts")
        take = shots.active_take(scene)
        n = len(shots.edit_markers(scene))
        layout.label(text=f"Cuts of {take.name.rsplit('_', 1)[-1]}: {n}" if take else f"Cuts (no take loaded): {n}",
                     icon="SEQUENCE")

        grid = layout.grid_flow(columns=2, even_columns=True, align=True)
        for cam in cams:
            key = cam["auteur_shot"]
            grid.operator("auteur.shot_cut", text=f"{key}  {shots.shot_label(cam)}",
                          depress=scene.camera == cam).key = key
        _make_cut_box(layout, scene, live)
        layout.operator("auteur.angle_add", icon="ADD")
        customs = shots.custom_cameras(scene)
        if customs:
            col = layout.column(align=True)
            for cam in customs:
                row = col.row(align=True)
                row.label(text=cam["auteur_shot"])
                row.prop(cam, '["auteur_label"]', text="")
                row.operator("auteur.angle_edit", text="", icon="GREASEPENCIL").name = cam.name
                row.operator("auteur.angle_delete", text="", icon="X").name = cam.name
        layout.operator("auteur.shots_clear", icon="TRASH")


class AUTEUR_UL_light_rigs(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_prop, index=0):
        row = layout.row(align=True)
        row.label(text=str(index + 1) if index < 9 else "")
        row.prop(item, "name", text="", emboss=False)
        if item.name == context.scene.auteur_shots.light_rig:
            row.label(text="", icon="LIGHT")


class AUTEUR_MT_light_library(bpy.types.Menu):
    bl_label = "Film Lighting Library"

    def draw(self, context):
        flow = self.layout.column_flow(columns=len(lights.CATEGORIES))
        for cat in lights.CATEGORIES:
            col = flow.column()
            col.label(text=cat)
            for c, name, specs in lights.LIBRARY:
                if c == cat:
                    col.operator("auteur.light_rig_add", text=f"{name}  ({len(specs)})").name = name


class AUTEUR_PT_lights(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Lights"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        s = scene.auteur_shots
        if lights.target() is None:
            layout.label(text="Build Shots first: rigs light the subject", icon="INFO")
            return
        layout.label(text="Cut with Shift+number in Live Cuts", icon="LIGHT")
        grid = layout.grid_flow(columns=2, even_columns=True, align=True)
        grid.operator("auteur.shot_light", text=f"0  {lights.OFF}", depress=s.light_rig == lights.OFF).rig = lights.OFF
        for i, (name, _specs, _amb) in enumerate(lights.bank(scene)):
            grid.operator("auteur.shot_light", text=f"{i + 1}  {name}" if i < 9 else name,
                          depress=s.light_rig == name).rig = name
        playing = context.screen is not None and context.screen.is_animation_playing
        edit = shots.edit_rig(scene)
        if not playing and edit is not None and edit != s.light_rig:
            box = layout.box()
            box.label(text=f"Previewing {s.light_rig} (the edit plays {edit} here)", icon="LIGHT")
            row = box.row(align=True)
            row.scale_y = 1.3
            row.operator("auteur.relight", text="This Shot", icon="SEQUENCE").scope = "SHOT"
            row.operator("auteur.relight", text="Whole Take", icon="FILE_MOVIE").scope = "TAKE"
            row.operator("auteur.relight", text="Cut Here", icon="MARKER_HLT").scope = "CUT"
        col = layout.column(align=True)
        col.prop(s, "light_gain", slider=True)
        rig = lights.bank_rig(scene, s.light_rig)
        if rig is not None:
            sub = col.row(align=True)
            sub.active = s.solo
            sub.prop(rig, "ambient", slider=True)
        row = layout.row(align=True)
        row.prop(s, "solo")
        row.prop(s, "sharp_shadows")


class AUTEUR_PT_light_rigs(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Rig Bank"
    bl_parent_id = "AUTEUR_PT_lights"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        s = scene.auteur_shots
        layout.menu("AUTEUR_MT_light_library", text="Add from Film Library", icon="ADD")
        if not len(s.rigs):
            layout.label(text="Default bank: add, remove or reorder to make it yours", icon="INFO")
            layout.label(text=", ".join(lights.DEFAULT_BANK))
            return
        row = layout.row()
        row.template_list("AUTEUR_UL_light_rigs", "", s, "rigs", s, "rig_index", rows=5)
        col = row.column(align=True)
        col.operator("auteur.light_rig_move", text="", icon="TRIA_UP").step = -1
        col.operator("auteur.light_rig_move", text="", icon="TRIA_DOWN").step = 1
        col.separator()
        col.operator("auteur.light_rig_remove", text="", icon="REMOVE")
        layout.label(text="Order = Shift+number. Saved in this .blend", icon="INFO")


class AUTEUR_PT_light_edit(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Tweak Lights"
    bl_parent_id = "AUTEUR_PT_lights"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return lights.target() is not None

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        s = scene.auteur_shots
        on = [(role, obj) for role, obj in sorted(lights.pool().items()) if not obj.hide_render]
        col = layout.column(align=True)
        for role, obj in on:
            row = col.row(align=True)
            row.operator("auteur.light_select", text=role, depress=obj == context.active_object).role = role
            row.prop(obj.data, "color", text="")
            if obj.data.get("auteur_flicker", 0) > 0:
                row.prop(obj.data, '["auteur_power"]', text="")
            else:
                row.prop(obj.data, "energy", text="")
            row.operator("auteur.light_hide", text="", icon="X").role = role
        obj = context.active_object
        if obj is not None and obj in dict(on).values():
            box = layout.box()
            d = obj.data
            box.prop(d, "type", expand=True)
            box.prop(d, "use_temperature", text="Temperature (K)")
            if d.use_temperature:
                box.prop(d, "temperature", text="")
            if d.type == "AREA":
                row = box.row(align=True)
                row.prop(d, "shape", text="")
                row.prop(d, "size")
                if d.shape in {"RECTANGLE", "ELLIPSE"}:
                    row.prop(d, "size_y", text="Y")
            elif d.type == "SUN":
                box.prop(d, "angle")
            else:
                box.prop(d, "shadow_soft_size", text="Softness")
                if d.type == "SPOT":
                    row = box.row(align=True)
                    row.prop(d, "spot_size", text="Cone")
                    row.prop(d, "spot_blend", text="Blend")
            if "auteur_flicker" in d:
                box.prop(d, '["auteur_flicker"]', text="Flicker", slider=True)
            box.label(text="G to move it: it stays aimed at the face", icon="INFO")
        layout.operator("auteur.light_add", icon="ADD")
        dirty = lights.edited(scene)
        row = layout.row(align=True)
        sub = row.row(align=True)
        sub.alert = dirty
        sub.enabled = s.light_rig not in {"", lights.OFF}
        sub.operator("auteur.light_rig_update", text=f"Save to '{s.light_rig}'" if sub.enabled else "Save to Rig",
                     icon="FILE_TICK")
        row.operator("auteur.light_rig_save_new", text="Save as New", icon="DUPLICATE")
        if dirty:
            layout.label(text="Unsaved: switching rigs drops these changes", icon="ERROR")


class AUTEUR_PT_style(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Style"

    def draw_header(self, context):
        self.layout.prop(context.scene.auteur_style, "enabled", text="")

    def draw(self, context):
        layout = self.layout
        st = context.scene.auteur_style
        node = style.group_node(context.scene)
        layout.operator("auteur.style_setup", icon="NODE_COMPOSITING")
        row = layout.row(align=True)
        row.operator("auteur.hand_tone", text="Hand Tone", icon="BRUSH_DATA").look = "HAND"
        row.operator("auteur.hand_tone", text="Comic Tone", icon="IMAGE_RGB").look = "COMIC"
        row.operator("auteur.hand_restore", text="", icon="LOOP_BACK")
        layout.operator("auteur.pixel_glass", icon="MATSHADERBALL")
        if node is None:
            return
        body = layout.column()
        body.active = st.enabled
        col = body.column(align=True)
        col.prop(st, "algo", text="")
        col.prop(st, "dither")
        col.prop(st, "pixel_size")
        col = body.column(align=True)
        col.prop(st, "preset", text="", icon="COLOR")
        col.prop(st, "mono")
        if st.mono:
            body.template_color_ramp(node.node_tree.nodes["Palette"], "color_ramp", expand=True)
            body.label(text="Any order: darkest to lightest is automatic", icon="INFO")
        else:
            col.prop(st, "levels")
        col = body.column(align=True)
        col.prop(st, "tonemap", expand=True)
        col.prop(st, "brightness", slider=True)
        col.prop(st, "contrast", slider=True)
        col.prop(st, "gamma")
        col.prop(st, "invert", toggle=True)
        body.prop(st, "solid_bg")
        box = body.box()
        box.prop(st, "lines", icon="MOD_LINEART")
        if st.lines:
            col = box.column(align=True)
            col.prop(st, "line_width")
            col.prop(st, "line_depth")
            col.prop(st, "line_crease")
        mods = style.lineart_modifiers(context.scene)
        if mods:
            shown = any(m.show_viewport for _o, m in mods)
            box.operator("auteur.lineart_viewport", depress=shown, icon="HIDE_OFF" if shown else "HIDE_ON",
                         text="Line Art in Viewport (slow)" if shown else "Line Art: render only")


class AUTEUR_PT_moves(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Camera Moves"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.camera is not None or bool(shots.shot_cameras(context.scene))

    def draw(self, context):
        from . import moves
        layout = self.layout
        scene = context.scene
        s = scene.auteur_shots
        row = layout.row(align=True)
        row.prop(s, "move_frames")
        row.prop(s, "move_strength")
        layout.label(text=f"Adds at frame {scene.frame_current}, in this cut. Live Cuts: arrows, Z X C V...",
                     icon="INFO")
        grid = layout.grid_flow(columns=2, even_columns=True, align=True)
        for name in moves.MOVES:
            grid.operator("auteur.camera_move", text=name).move = name
        cam, active = moves.current(scene, scene.frame_current)
        if active:
            col = layout.column(align=True)
            for start, name, frames, amt in active:
                col.label(text=f"{start}: {name}" + (f"  {frames}f" if frames else "") + f"  x{amt:g}",
                          icon="CON_CAMERASOLVER")
            layout.operator("auteur.moves_clear", icon="X")


# Top-level panels, each its own collapsible box in the Auteur tab (registration order = order shown).
classes = (AUTEUR_PT_main, AUTEUR_PT_face, AUTEUR_PT_body, AUTEUR_PT_shots,
           AUTEUR_PT_moves, AUTEUR_UL_light_rigs, AUTEUR_MT_light_library, AUTEUR_PT_lights,
           AUTEUR_PT_light_rigs, AUTEUR_PT_light_edit, AUTEUR_PT_style)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
