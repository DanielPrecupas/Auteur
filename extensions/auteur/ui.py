import bpy

from . import body, ditherlink, face, performance, shots, style


class AUTEUR_PT_main(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Auteur"

    def draw(self, context):
        self.layout.label(text="Act. Stage. Shoot. Stylize.", icon="SEQUENCE")


class AUTEUR_PT_performance(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Performance"
    bl_parent_id = "AUTEUR_PT_main"

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if obj is None or not hasattr(obj, "auteur_perf"):
            layout.label(text="Select a captured character")
            return
        s = obj.auteur_perf
        action = obj.animation_data.action if obj.animation_data else None
        layout.operator("auteur.new_take", icon="ADD")
        if performance.is_stylized(action):
            warn = layout.box()
            warn.alert = True
            warn.label(text="Stylized copy playing", icon="ERROR")
            warn.label(text="Click New Take before recording")
        col = layout.column(align=True)
        col.prop(s, "smooth")
        col.prop(s, "exaggerate")
        col.prop(s, "step")
        box = layout.box()
        box.prop(s, "pose_to_pose")
        sub = box.column(align=True)
        sub.active = s.pose_to_pose
        sub.prop(s, "pose_spacing")
        sub.prop(s, "hold")
        layout.operator("auteur.stylize", icon="ARMATURE_DATA")
        row = layout.row(align=True)
        row.operator("auteur.show_raw", icon="REC")
        row.operator("auteur.show_stylized", icon="SHADERFX")
        action = obj.animation_data.action if obj.animation_data else None
        if action is not None:
            layout.label(text=f"Playing: {action.name}", icon="ACTION")


class AUTEUR_PT_face(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Face"
    bl_parent_id = "AUTEUR_PT_main"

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
        if takes:
            box.label(text="Stylize the playing take under Performance")


class AUTEUR_PT_body(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Body"
    bl_parent_id = "AUTEUR_PT_main"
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


class AUTEUR_PT_shots(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Shots & Lights"
    bl_parent_id = "AUTEUR_PT_main"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        s = scene.auteur_shots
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
        row.operator("auteur.shots_live", text="Stop Live Cuts (Esc)" if live else "Live Cuts (keys 1-0)",
                     icon="PAUSE" if live else "REC", depress=live)
        layout.prop(s, "record_cuts")

        grid = layout.grid_flow(columns=2, even_columns=True, align=True)
        for cam in cams:
            key = cam["auteur_shot"]
            op = grid.operator("auteur.shot_cut", text=f"{key}  {cam.name.split(' ', 2)[2]}",
                               depress=scene.camera == cam)
            op.key = key

        layout.label(text="Lights (Shift + number)", icon="LIGHT")
        grid = layout.grid_flow(columns=2, even_columns=True, align=True)
        for i, (name, _setup) in enumerate(shots.LIGHT_SETUPS):
            grid.operator("auteur.shot_light", text=f"{i}  {name}", depress=s.light == i).index = i
        layout.operator("auteur.shots_clear", icon="TRASH")


class AUTEUR_PT_ditherling(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Ditherling Link"
    bl_parent_id = "AUTEUR_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.auteur_link
        on = ditherlink.live.active
        row = layout.row(align=True)
        row.scale_y = 1.4
        row.operator("auteur.ditherling_live", text="Stop Live Link" if on else "Live Link to Ditherling",
                     icon="PAUSE" if on else "LINKED", depress=on)
        row.operator("auteur.open_ditherling", text="", icon="URL")
        if on:
            box = layout.box()
            box.label(text=f"Writing {bpy.path.basename(ditherlink.live.path)}  ({ditherlink.live.writes} updates)",
                      icon="IMAGE_DATA")
            box.label(text="In Ditherling: Live link > pick it (path copied)", icon="INFO")
            if ditherlink.live.error:
                box.label(text=ditherlink.live.error, icon="ERROR")
        col = layout.column(align=True)
        col.prop(s, "live_path", text="")
        col.prop(s, "interval")
        col.prop(s, "mute_style")
        layout.operator("auteur.render_for_ditherling", icon="RENDER_ANIMATION")


class AUTEUR_PT_style(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Auteur"
    bl_label = "Style"
    bl_parent_id = "AUTEUR_PT_main"

    def draw_header(self, context):
        self.layout.prop(context.scene.auteur_style, "enabled", text="")

    def draw(self, context):
        layout = self.layout
        st = context.scene.auteur_style
        node = style.group_node(context.scene)
        layout.operator("auteur.style_setup", icon="NODE_COMPOSITING")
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


classes = (AUTEUR_PT_main, AUTEUR_PT_performance, AUTEUR_PT_face, AUTEUR_PT_body, AUTEUR_PT_shots,
           AUTEUR_PT_style, AUTEUR_PT_ditherling)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
