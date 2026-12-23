# SPDX-License-Identifier: GPL-3.0-or-later
"""Renderhog: measures what makes your render slow."""

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty

from . import measure

state = {"result": None, "scene": "", "engine": "", "done": 0, "total": 0, "label": "", "running": False, "error": ""}

ICONS = {"object": "OBJECT_DATA", "light": "LIGHT", "material": "MATERIAL", "world": "WORLD", "setting": "SCENE"}
EFFORT = {"QUICK": (160, 1, 5), "NORMAL": (240, 2, 8), "CAREFUL": (320, 3, 16)}


def redraw(context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "PROPERTIES":
                area.tag_redraw()


class RENDERHOG_OT_measure(bpy.types.Operator):
    bl_idname = "renderhog.measure"
    bl_label = "Find What Is Slow"
    bl_description = "Render many small pictures, each with one thing left out, and compare the times. Esc stops. The scene stays as it is"

    _timer = None
    _steps = None
    _slot = None
    _wait = False

    @classmethod
    def poll(cls, context):
        if not context.scene.camera:
            cls.poll_message_set("The scene has no camera")
            return False
        return not state["running"]

    def start(self, context):
        size, repeat, most = EFFORT[context.scene.renderhog_effort]
        state.update(result=None, scene=context.scene.name, engine=context.scene.render.engine, done=0, total=1, label="", error="")
        self._steps = measure.steps(context, size=size, repeat=repeat, most=most)
        # The last render stays: the small pictures go into a slot of their own
        image = bpy.data.images.get("Render Result")
        if image and image.type == "RENDER_RESULT":
            slots = image.render_slots
            self._slot = slots.active_index
            mine = next((i for i, slot in enumerate(slots) if slot.name == "Renderhog"), None)
            if mine is None:
                slots.new(name="Renderhog")
                mine = len(slots) - 1
            slots.active_index = mine

    def finish(self, context):
        if self._steps:
            self._steps.close()
        if self._timer:
            context.window_manager.event_timer_remove(self._timer)
        image = bpy.data.images.get("Render Result")
        if image and self._slot is not None:
            image.render_slots.active_index = self._slot
        state["running"] = False
        redraw(context)

    def step(self):
        done, total, label, result = next(self._steps)
        state.update(done=done, total=total, label=label)
        if done == total:
            state["result"] = result
            return False
        return True

    def execute(self, context):
        self.start(context)
        try:
            while self.step():
                pass
        except RuntimeError as problem:
            self.report({"ERROR"}, str(problem))
            return {"CANCELLED"}
        finally:
            self.finish(context)
        return {"FINISHED"}

    def invoke(self, context, event):
        self.start(context)
        state["running"] = True
        self._timer = context.window_manager.event_timer_add(0.05, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC" or not state["running"]:
            self.finish(context)
            self.report({"INFO"}, "Stopped. The scene is as it was")
            return {"CANCELLED"}
        if event.type != "TIMER":
            # Changing the scene in the middle would make the times worthless
            return {"RUNNING_MODAL"}
        # Every second time only the panel is drawn, so that it shows what is being tried
        self._wait = not self._wait
        if self._wait:
            redraw(context)
            return {"RUNNING_MODAL"}
        try:
            more = self.step()
        except (RuntimeError, ReferenceError, KeyError) as problem:
            state["error"] = str(problem).strip()
            self.finish(context)
            self.report({"ERROR"}, state["error"])
            return {"CANCELLED"}
        if not more:
            self.finish(context)
            return {"FINISHED"}
        return {"RUNNING_MODAL"}


class RENDERHOG_OT_show(bpy.types.Operator):
    bl_idname = "renderhog.show"
    bl_label = "Select"
    bl_description = "Select the objects that this is about"
    bl_options = {"UNDO", "INTERNAL"}  # noqa: RUF012

    kind: StringProperty()
    name: StringProperty()

    def execute(self, context):
        if self.kind in {"object", "light"}:
            found = [o for o in context.view_layer.objects if o.name == self.name]
        else:
            found = [o for o in context.view_layer.objects if any(s.material and s.material.name == self.name for s in o.material_slots)]
        found = [o for o in found if o.visible_get()]
        if not found:
            self.report({"WARNING"}, "It is hidden in the viewport, or not there any more")
            return {"CANCELLED"}
        for thing in context.view_layer.objects:
            thing.select_set(thing in found)
        context.view_layer.objects.active = found[0]
        return {"FINISHED"}


def wrapped(layout, text, width):
    line = ""
    for word in text.split():
        if line and len(line) + len(word) + 1 > width:
            layout.label(text=line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        layout.label(text=line)


class RENDERHOG_PT_panel(bpy.types.Panel):
    bl_label = "Renderhog"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "render"
    bl_options = {"DEFAULT_CLOSED"}  # noqa: RUF012

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        width = max(24, int(context.region.width / context.preferences.system.ui_scale / 7.5))
        if state["running"]:
            layout.progress(factor=state["done"] / max(state["total"], 1), text=f"{state['done']} of {state['total']}")
            if state["label"] in {"everything", "warming up", "finding the pace"}:
                layout.label(text=state["label"].capitalize())
            else:
                layout.label(text=f"Without {state['label']}")
            layout.label(text="Esc stops", icon="EVENT_ESC")
            return
        layout.row().prop(scene, "renderhog_effort", expand=True)
        row = layout.row()
        row.scale_y = 1.4
        row.operator("renderhog.measure", icon="VIEWZOOM", text="Find What Is Slow" if not state["result"] else "Measure Again")
        if state["error"]:
            box = layout.column(align=True)
            box.alert = True
            wrapped(box, state["error"], width)
        result = state["result"]
        if not result or state["scene"] != scene.name:
            wrapped(layout.column(align=True), "Renders small pictures, each with one thing left out, and shows how much time that would save in the real render.", width)
            return
        if state["engine"] != scene.render.engine:
            layout.label(text="Measured with another render engine", icon="INFO")
        column = layout.column(align=True)
        column.label(text=f"The render takes about {measure.clock(result.base)}")
        column.label(text=f"{measure.clock(result.prepare)} of it before the first ray")
        sure = [s for s in result.suspects if s.sure]
        rest = [s for s in result.suspects if not s.sure]
        if not sure:
            wrapped(layout.column(align=True), "Nothing alone makes a difference. The time is spread over the whole scene, so fewer samples or a smaller picture help most.", width)
        for suspect in sure:
            block = layout.column(align=True)
            line = block.row(align=True)
            line.label(text=suspect.label, icon=ICONS[suspect.kind])
            if suspect.kind in {"object", "light", "material"}:
                show = line.operator("renderhog.show", text="", icon="RESTRICT_SELECT_OFF", emboss=False)
                show.kind, show.name = suspect.kind, suspect.name
            block.progress(factor=min(1.0, suspect.share), text=f"{suspect.share * 100:.0f} %, {measure.clock(suspect.seconds)}")
            if suspect.advice:
                wrapped(block, suspect.advice, width)
        if rest:
            layout.prop(scene, "renderhog_rest", text=f"{len(rest)} that make no clear difference", icon="TRIA_DOWN" if scene.renderhog_rest else "TRIA_RIGHT", emboss=False)
            if scene.renderhog_rest:
                column = layout.column(align=True)
                for suspect in rest:
                    column.label(text=suspect.label, icon=ICONS[suspect.kind])


classes = (RENDERHOG_OT_measure, RENDERHOG_OT_show, RENDERHOG_PT_panel)


def register():
    for one in classes:
        bpy.utils.register_class(one)
    bpy.types.Scene.renderhog_effort = EnumProperty(
        name="Effort",
        items=[
            ("QUICK", "Quick", "The 5 largest things of each kind, once"),
            ("NORMAL", "Normal", "The 8 largest things of each kind, twice"),
            ("CAREFUL", "Careful", "The 16 largest things of each kind, three times, with larger pictures"),
        ],
        default="NORMAL",
    )
    bpy.types.Scene.renderhog_rest = BoolProperty(name="Show the rest")


def unregister():
    del bpy.types.Scene.renderhog_rest
    del bpy.types.Scene.renderhog_effort
    for one in reversed(classes):
        bpy.utils.unregister_class(one)
