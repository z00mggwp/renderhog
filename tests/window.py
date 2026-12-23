"""Presses the button in a real window, waits, and takes pictures of the panel."""

import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(__file__))
import scenes
from scenes import renderhog

bpy.context.preferences.view.show_splash = False
bpy.context.preferences.view.ui_scale = 1.35
started = time.time()
took_running = False


def build():
    s = bpy.context.scene
    for thing in list(bpy.data.objects):
        bpy.data.objects.remove(thing)
    s.render.engine = "CYCLES"
    s.cycles.device = "CPU"
    s.cycles.samples = 256
    bpy.ops.object.camera_add(location=(0, -11, 4), rotation=(1.25, 0, 0))
    s.camera = bpy.context.object
    for name, where in (("Key light", (4, -4, 7)), ("Fill light", (-6, -3, 5))):
        bpy.ops.object.light_add(type="AREA", location=where)
        bpy.context.object.name = name
        bpy.context.object.data.energy = 500
    bpy.ops.mesh.primitive_plane_add(size=40)
    bpy.context.object.name = "Floor"
    for i, name in enumerate(("Vase", "Teapot", "Statue")):
        bpy.ops.mesh.primitive_monkey_add(location=(i * 3 - 3, 0, 1.2))
        bpy.context.object.name = name
        bpy.context.object.data.materials.append(scenes.material(f"{name} clay"))
    m = bpy.data.objects["Statue"].modifiers.new("Subdivision", "SUBSURF")
    m.levels, m.render_levels = 1, 6
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 1, 2.5))
    bpy.context.object.name = "Morning mist"
    bpy.context.object.scale = (12, 6, 5)
    bpy.context.object.display_type = "WIRE"
    fog = scenes.material("Mist")
    tree = fog.node_tree
    tree.nodes.clear()
    end, volume = tree.nodes.new("ShaderNodeOutputMaterial"), tree.nodes.new("ShaderNodeVolumePrincipled")
    noise = tree.nodes.new("ShaderNodeTexNoise")
    tree.links.new(noise.outputs[0], volume.inputs["Density"])
    tree.links.new(volume.outputs[0], end.inputs["Volume"])
    bpy.context.object.data.materials.append(fog)
    s.renderhog_effort = "QUICK"


def photograph(name):
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == "PROPERTIES")
    region = next(r for r in area.regions if r.type == "WINDOW")
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.screen.screenshot_area(filepath=os.path.abspath(f"picture/{name}-panel.png"))
        bpy.ops.screen.screenshot(filepath=os.path.abspath(f"picture/{name}.png"))


def press():
    build()
    window = bpy.context.window_manager.windows[0]
    for area in window.screen.areas:
        if area.type == "PROPERTIES":
            area.spaces.active.context = "RENDER"
    with bpy.context.temp_override(window=window):
        print("button", bpy.ops.renderhog.measure("INVOKE_DEFAULT"), flush=True)
    bpy.app.timers.register(wait, first_interval=1)


def wait():
    global took_running
    state = renderhog.state
    if state["running"]:
        if not took_running and state["done"] > 8:
            took_running = True
            photograph("running")
        return 0.5
    if state["result"] is None:
        print("FAILED", state, flush=True)
        os._exit(1)
    print(f"done after {time.time() - started:.0f} s\n{renderhog.measure.as_text(state['result'])}", flush=True)
    bpy.app.timers.register(finish, first_interval=2)
    return None


def finish():
    photograph("window")
    sys.stdout.flush()
    os._exit(0)


# At the top and open, so that it is in the picture
renderhog.RENDERHOG_PT_panel.bl_options = set()
renderhog.RENDERHOG_PT_panel.bl_order = -1
renderhog.register()
bpy.app.timers.register(press, first_interval=3)
