"""Scenes with one known culprit. The add-on has to find it, and leave everything as it was."""

import os
import sys

import bpy

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import renderhog
from renderhog import measure

failed = 0


def check(what, good, more=""):
    global failed
    print(("ok      " if good else "FAILED  ") + what, "" if good else more, flush=True)
    failed += not good


def scene(engine="CYCLES"):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.render.engine = engine
    s.render.resolution_x, s.render.resolution_y = 1920, 1080
    if engine == "CYCLES":
        s.cycles.device = "CPU"
        s.cycles.samples = 128
    s.world = bpy.data.worlds.new("World")
    bpy.ops.object.camera_add(location=(0, -9, 3), rotation=(1.3, 0, 0))
    s.camera = bpy.context.object
    bpy.ops.object.light_add(type="AREA", location=(3, -3, 6))
    bpy.context.object.data.energy = 600
    bpy.ops.mesh.primitive_plane_add(size=30)
    bpy.context.object.name = "Floor"
    for i in range(4):
        bpy.ops.mesh.primitive_uv_sphere_add(location=(i * 2 - 3, 0, 1), segments=32, ring_count=16)
        bpy.context.object.name = f"Ball {i}"
        bpy.context.object.data.materials.append(material(f"Paint {i}"))
    return s


def material(name):
    m = bpy.data.materials.new(name)
    if not m.node_tree:
        m.use_nodes = True
    return m


def picture_of_file():
    """Everything that could be left changed."""
    s = bpy.context.scene
    out = {}
    for owner in [s.render, s.cycles, s.eevee]:
        for p in owner.bl_rna.properties:
            if not p.is_readonly and p.type in {"INT", "FLOAT", "BOOLEAN", "ENUM", "STRING"}:
                value = getattr(owner, p.identifier)
                out[owner.bl_rna.identifier, p.identifier] = tuple(value) if hasattr(value, "__len__") and not isinstance(value, (str, set)) else value
    for o in bpy.data.objects:
        out[o.name] = (o.hide_render, [x.material.name if x.material else None for x in o.material_slots])
    out["materials"] = sorted(m.name for m in bpy.data.materials)
    out["links"] = [(l.from_socket.identifier, l.to_socket.identifier) for w in bpy.data.worlds if w.node_tree for l in w.node_tree.links]
    return out


def measured(title, **options):
    before = picture_of_file()
    result = measure.run(bpy.context, **options)
    print(f"\n--- {title}\n{measure.as_text(result)}\n", flush=True)
    after = picture_of_file()
    check(f"{title}: everything is as it was", before == after, [(k, before.get(k), after.get(k)) for k in before if before.get(k) != after.get(k)])
    return result


def first(result):
    sure = [s for s in result.suspects if s.sure]
    return (sure[0].kind, sure[0].name) if sure else None


def fog():
    scene()
    bpy.ops.mesh.primitive_cube_add(size=6, location=(0, 0, 3))
    bpy.context.object.name = "Fog box"
    m = material("Fog")
    tree = m.node_tree
    tree.nodes.clear()
    end, fog = tree.nodes.new("ShaderNodeOutputMaterial"), tree.nodes.new("ShaderNodeVolumePrincipled")
    noise = tree.nodes.new("ShaderNodeTexNoise")
    fog.inputs["Density"].default_value = 0.2
    tree.links.new(noise.outputs[0], fog.inputs["Density"])
    tree.links.new(fog.outputs[0], end.inputs["Volume"])
    bpy.context.object.data.materials.append(m)
    r = measured("a box of fog")
    check("the fog is found first", first(r) in {("object", "Fog box"), ("material", "Fog")}, first(r))
    check("and the balls are not blamed", not any(s.sure and s.share > 0.25 and s.name.startswith("Ball") for s in r.suspects), measure.as_text(r))
    check("the only light is not blamed", not any(s.kind == "light" for s in r.suspects))
    check("with a word about volumes", any("volume" in s.advice for s in r.suspects if s.name == "Fog"))


def faces():
    s = scene()
    s.cycles.samples = 1
    s.render.resolution_percentage = 20
    ball = bpy.data.objects["Ball 2"]
    m = ball.modifiers.new("Subdivision", "SUBSURF")
    m.levels, m.render_levels = 0, 6
    r = measured("too many faces")
    check("the subdivided ball is found first", first(r) == ("object", "Ball 2"), first(r))
    check("most of the time is before the first ray", r.prepare > r.base * 0.5, (r.prepare, r.base))
    check("with a word about the levels", "6 levels" in next(x.advice for x in r.suspects if x.name == "Ball 2"))


def even():
    scene()
    r = measured("nothing special")
    check("no ball is blamed for a quarter", not any(x.sure and x.share > 0.25 and x.name.startswith("Ball") for x in r.suspects), measure.as_text(r))


def world():
    s = scene()
    tree = s.world.node_tree
    if tree is None:
        s.world.use_nodes = True
        tree = s.world.node_tree
    end = next((n for n in tree.nodes if n.type == "OUTPUT_WORLD"), None) or tree.nodes.new("ShaderNodeOutputWorld")
    fog = tree.nodes.new("ShaderNodeVolumeScatter")
    fog.inputs["Density"].default_value = 0.02
    tree.links.new(fog.outputs[0], end.inputs["Volume"])
    r = measured("fog in the whole world")
    check("the world is found", any(x.sure and x.kind == "world" for x in r.suspects), measure.as_text(r))


def truth():
    """The guess for the real render has to be near the real render."""
    s = scene()
    s.render.resolution_percentage = 50
    s.cycles.samples = 48
    s.cycles.use_adaptive_sampling = False
    s.cycles.use_denoising = False
    r = measure.run(bpy.context, most=1, repeat=1)
    real = min(measure.render_once() for _ in range(2))
    print(f"\n--- guess {r.base:.1f} s, real {real:.1f} s")
    check("the guess is within a third of the truth", abs(r.base - real) < real / 3, (r.base, real))


def panel():
    """Registering, the operator, stopping in the middle, and the slot of the last render."""
    scene()
    renderhog.register()
    s = bpy.context.scene
    s.renderhog_effort = "QUICK"
    s.render.resolution_percentage = 5
    s.cycles.samples = 1
    bpy.ops.render.render()
    slots = bpy.data.images["Render Result"].render_slots
    active = slots.active_index
    check("the operator works", bpy.ops.renderhog.measure() == {"FINISHED"})
    check("the result is there", renderhog.state["result"] is not None and not renderhog.state["running"])
    check("the slot of the last render is active again", slots.active_index == active, slots.active_index)
    before = picture_of_file()
    work = measure.steps(bpy.context, repeat=1, most=2)
    for _ in range(14):
        next(work)
    check("nothing is changed between two steps", picture_of_file() == before)
    work.close()
    check("nor after stopping", picture_of_file() == before)
    bpy.ops.renderhog.show(kind="material", name="Paint 1")
    check("the objects of a material are selected", [o.name for o in bpy.context.selected_objects] == ["Ball 1"])
    s.camera = None
    check("no camera, no button", not bpy.ops.renderhog.measure.poll())
    renderhog.unregister()


if __name__ == "__main__":
    names = sys.argv[sys.argv.index("--") + 1 :]
    for name in names:
        globals()[name]()
    print("\nRESULT", " ".join(names), "failed:", failed)
    sys.stdout.flush()
    os._exit(1 if failed else 0)
