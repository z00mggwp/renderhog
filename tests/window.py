"""Presses the button in a real window, waits, and takes pictures of the panel."""

import os
import subprocess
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
    # Blender's own screenshot is black with a graphics card made of software, so this takes the screen
    subprocess.run(["import", "-window", "root", f"picture/{name}.png"], check=True)


def press():
    build()
    window = bpy.context.window_manager.windows[0]
    for area in window.screen.areas:
        if area.type == "VIEW_3D":
            area.spaces.active.show_region_ui = True
    bpy.app.timers.register(start, first_interval=1)


def start():
    window = bpy.context.window_manager.windows[0]
    for area in window.screen.areas:
        if area.type == "VIEW_3D":
            sidebar = next(r for r in area.regions if r.type == "UI")
            try:
                sidebar.active_panel_category = "Renderhog"
            except (TypeError, AttributeError) as problem:
                # The tabs are known only after the sidebar was drawn
                print("not yet:", problem, flush=True)
                area.tag_redraw()
                if time.time() - started < 60:
                    return 1
                os._exit(1)
            area.tag_redraw()
    with bpy.context.temp_override(window=window):
        print("button", bpy.ops.renderhog.measure("INVOKE_DEFAULT"), flush=True)
    bpy.app.timers.register(wait, first_interval=1)
    return None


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


renderhog.register()


def give_up():
    print("FAILED nothing happened for 5 minutes", renderhog.state, flush=True)
    os._exit(1)


bpy.app.timers.register(press, first_interval=3)
bpy.app.timers.register(give_up, first_interval=300)
