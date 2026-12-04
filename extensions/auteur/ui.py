import bpy

from . import face, performance, style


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
        if node is None:
            return
        col = layout.column(align=True)
        col.active = st.enabled
        col.prop(st, "pixel_size")
        col.prop(st, "levels")
        col.prop(st, "dither")
        col.prop(st, "mono")
        if st.mono:
            layout.template_color_ramp(node.node_tree.nodes["Palette"], "color_ramp", expand=True)


classes = (AUTEUR_PT_main, AUTEUR_PT_performance, AUTEUR_PT_face, AUTEUR_PT_style)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
