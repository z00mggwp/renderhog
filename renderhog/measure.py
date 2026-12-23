# SPDX-License-Identifier: GPL-3.0-or-later
"""Renders small pictures, leaves one thing out at a time, and takes the time.

Nothing here knows about the user interface. Everything that is changed is put back.
"""

import os
import statistics
import tempfile
import time
from contextlib import contextmanager

import bpy


class Suspect:
    """One thing that may cost time: how to leave it out, and what to say about it."""

    def __init__(self, kind, name, label, changes, advice=""):
        self.kind = kind  # "object", "light", "material", "world" or "setting"
        self.name = name  # the name in the file, to find it again
        self.label = label
        self.changes = changes  # list of (owner, attribute, value)
        self.advice = advice
        self.seconds = 0.0  # saved without it, in the real render
        self.share = 0.0  # the same as a part of the whole
        self.sure = False  # more than the times differ by themselves


class Result:
    def __init__(self):
        self.base = 0.0  # seconds that the real render would take
        self.noise = 0.0  # how much the time differs by itself
        self.prepare = 0.0  # seconds before the first ray
        self.suspects = []
        self.stopped = False


@contextmanager
def changed(changes):
    """Sets attributes, and puts the old values back whatever happens."""
    before = []
    try:
        for owner, name, value in changes:
            before.append((owner, name, getattr(owner, name)))
            setattr(owner, name, value)
        yield
    finally:
        for owner, name, value in reversed(before):
            setattr(owner, name, value)


def small_picture(scene, size, samples):
    """The changes that turn the render into a quick try."""
    render = scene.render
    longest = max(render.resolution_x, render.resolution_y, 1)
    changes = [
        (render, "resolution_percentage", max(1, min(100, round(size * 100 / longest)))),
        (render, "use_compositing", False),
        (render, "use_sequencer", False),
        (render, "use_lock_interface", True),
        (render, "use_border", False),
        (render, "use_persistent_data", False),
        (render, "filepath", os.path.join(tempfile.gettempdir(), "renderhog")),
    ]
    if render.engine == "CYCLES":
        cycles = scene.cycles
        changes += [
            (cycles, "samples", samples),
            # The same number of rays every time. Otherwise a noisy corner would change the time
            (cycles, "use_adaptive_sampling", False),
            (cycles, "use_denoising", False),
            (cycles, "time_limit", 0.0),
        ]
    else:
        eevee = scene.eevee
        changes += [(eevee, "taa_render_samples", samples)]
    return changes


def users_of_materials(objects):
    found = {}
    for thing in objects:
        for slot in thing.material_slots:
            if slot.material:
                found.setdefault(slot.material, []).append(thing)
    return found


def nodes_of(tree, seen=None):
    """All nodes, also the ones in groups."""
    seen = set() if seen is None else seen
    if tree is None or tree in seen:
        return
    seen.add(tree)
    for node in tree.nodes:
        yield node
        if node.type == "GROUP":
            yield from nodes_of(node.node_tree, seen)


def has_volume(tree):
    if tree is None:
        return False
    return any(
        node.type == "OUTPUT_MATERIAL" or node.type == "OUTPUT_WORLD"
        for node in tree.nodes
        if "Volume" in node.inputs and node.inputs["Volume"].is_linked
    )


def faces_of(thing, depsgraph):
    if thing.type not in {"MESH", "CURVE", "SURFACE", "FONT", "META"}:
        return 0
    evaluated = thing.evaluated_get(depsgraph)
    try:
        mesh = evaluated.to_mesh()
        return len(mesh.polygons) if mesh else 0
    except RuntimeError:
        return 0
    finally:
        evaluated.to_mesh_clear()


def advice_for_object(thing, faces):
    said = []
    for modifier in thing.modifiers:
        if modifier.type == "SUBSURF" and modifier.show_render and modifier.render_levels > 2:
            said.append(f"Subdivision has {modifier.render_levels} levels in the render, each makes four times the faces")
    for system in thing.particle_systems:
        children = system.settings.rendered_child_count if system.settings.child_type != "NONE" else 0
        count = system.settings.count * max(children, 1)
        if count > 10000:
            said.append(f"{system.name} makes {count:,} hairs or particles")
    if faces >= 500_000:
        said.append(f"{faces:,} faces")
    return ". ".join(said)


def advice_for_material(material):
    said = []
    kinds = {node.type for node in nodes_of(material.node_tree)}
    if has_volume(material.node_tree):
        said.append("It has a volume, which needs many steps for every ray")
    if "BEVEL" in kinds or "AMBIENT_OCCLUSION" in kinds:
        said.append("Bevel and Ambient Occlusion nodes send extra rays. Bake them, or use a real bevel")
    for node in nodes_of(material.node_tree):
        if node.type == "BSDF_PRINCIPLED":
            weight = node.inputs.get("Subsurface Weight")
            if weight and (weight.is_linked or weight.default_value > 0):
                said.append("Subsurface scattering is on")
                break
    if material.name and any(n.type == "BSDF_TRANSPARENT" for n in nodes_of(material.node_tree)):
        said.append("Every transparent surface that a ray goes through counts, so cut leaves out of the mesh instead")
    return ". ".join(said)


def find_suspects(context, most=12):
    """What is worth leaving out. Big things first, because every try takes time."""
    scene = context.scene
    depsgraph = context.evaluated_depsgraph_get()
    seen = [o for o in context.view_layer.objects if not o.hide_render and o.type not in {"CAMERA", "EMPTY", "ARMATURE", "LATTICE", "SPEAKER"}]
    suspects = []

    solid = [o for o in seen if o.type != "LIGHT"]
    weights = {}
    for thing in solid:
        faces = faces_of(thing, depsgraph)
        extra = sum(s.settings.count * 10 for s in thing.particle_systems)
        weights[thing] = (faces + extra, faces)
    solid.sort(key=lambda o: -weights[o][0])
    for thing in solid[:most]:
        suspects.append(Suspect("object", thing.name, thing.name, [(thing, "hide_render", True)], advice_for_object(thing, weights[thing][1])))

    # Without its only light a scene is quick and black. That helps nobody
    lights = [o for o in seen if o.type == "LIGHT"]
    for thing in lights[:most] if len(lights) > 1 else []:
        suspects.append(Suspect("light", thing.name, thing.name, [(thing, "hide_render", True)]))

    cycles = scene.render.engine == "CYCLES"
    materials = users_of_materials(solid)

    def cost(material):
        return (has_volume(material.node_tree), len(list(nodes_of(material.node_tree))))

    for material in sorted((m for m in materials if m.node_tree), key=cost, reverse=True)[:most]:
        suspects.append(Suspect("material", material.name, material.name, None, advice_for_material(material)))

    world = scene.world
    if world and has_volume(world.node_tree):
        suspects.append(Suspect("world", world.name, "Volume of the world", None, "Fog in the whole world is slow. A box with a volume around the scene, or mist in the compositor, is quicker"))

    if cycles:
        c = scene.cycles

        def setting(label, attribute, value, advice):
            if getattr(c, attribute, value) > value:
                suspects.append(Suspect("setting", attribute, f"{label} {getattr(c, attribute)} instead of {value}", [(c, attribute, value)], advice))

        setting("Light bounces", "max_bounces", 4, "Few scenes look different with fewer bounces. Rooms and glass do")
        setting("Transparent bounces", "transparent_max_bounces", 8, "Needed only for many leaves or hairs behind each other")
        setting("Volume bounces", "volume_bounces", 0, "Only thick clouds need them")
        if c.caustics_reflective or c.caustics_refractive:
            suspects.append(Suspect("setting", "caustics", "Caustics", [(c, "caustics_reflective", False), (c, "caustics_refractive", False)], "Bright spots behind glass. They also make noise"))
        if scene.render.use_motion_blur:
            suspects.append(Suspect("setting", "use_motion_blur", "Motion blur", [(scene.render, "use_motion_blur", False)]))
    else:
        e = scene.eevee
        if getattr(e, "use_raytracing", False):
            suspects.append(Suspect("setting", "use_raytracing", "Raytracing", [(e, "use_raytracing", False)], "Reflections and light between surfaces"))
    return suspects


@contextmanager
def plain_material(material):
    """Gives every object a grey material in place of this one."""
    grey = bpy.data.materials.new("renderhog")
    before = []
    try:
        for thing in bpy.data.objects:
            for slot in thing.material_slots:
                if slot.material == material and (slot.link == "OBJECT" or not thing.data or thing.data.library is None):
                    before.append((slot, slot.material))
                    slot.material = grey
        yield
    finally:
        for slot, old in before:
            slot.material = old
        bpy.data.materials.remove(grey)


@contextmanager
def without_volume(world):
    tree = world.node_tree
    cut = []
    try:
        for node in tree.nodes:
            if node.type == "OUTPUT_WORLD" and node.inputs["Volume"].is_linked:
                for link in list(node.inputs["Volume"].links):
                    cut.append((link.from_socket, link.to_socket))
                    tree.links.remove(link)
        yield
    finally:
        for start, end in cut:
            tree.links.new(start, end)


@contextmanager
def left_out(suspect):
    if suspect.kind == "material":
        with plain_material(bpy.data.materials[suspect.name]):
            yield
    elif suspect.kind == "world":
        with without_volume(bpy.data.worlds[suspect.name]):
            yield
    else:
        with changed(suspect.changes):
            yield


def render_once():
    started = time.perf_counter()
    bpy.ops.render.render(write_still=False)
    return time.perf_counter() - started


def work_of(render, samples):
    part = render.resolution_percentage / 100
    return max(1, int(render.resolution_x * part)) * max(1, int(render.resolution_y * part)) * samples


def real_work(scene):
    """Pixels times samples of the render as it is set."""
    samples = scene.cycles.samples if scene.render.engine == "CYCLES" else scene.eevee.taa_render_samples
    return work_of(scene.render, max(1, samples))


def clock(seconds):
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, rest = divmod(round(seconds), 60)
    if minutes < 60:
        return f"{minutes} min {rest:02d} s"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def steps(context, size=240, repeat=2, most=8):
    """Does the work bit by bit. Yields (done, all, what comes next, result).

    Every try is done twice, with few and with many samples. That tells the time before the first ray
    from the time of each ray, and so what the real render would take.
    """
    scene = context.scene
    result = Result()
    real = real_work(scene)
    suspects = find_suspects(context, most)
    total = 3 + 2 * (2 + min(repeat, 2) + len(suspects) * repeat)
    done = 0
    few, many = 1, 16

    def tried(samples, changes=()):
        # Everything is put back between two steps, so stopping is safe at any time
        with changed(small_picture(scene, size, samples)):
            pixels = work_of(scene.render, 1)
            with changed(changes):
                return render_once(), pixels

    # First once for nothing: the first render also loads and compiles
    yield done, total, "warming up", result
    tried(few)
    done += 1
    # A quick computer needs more samples, or there is nothing to measure
    for _ in range(2):
        yield done, total, "finding the pace", result
        spent = tried(many)[0] - tried(few)[0]
        if spent < 0.6:
            many = min(1024, int(many * min(16, 0.8 / max(spent, 0.01))) + 1)
        done += 1

    def real_seconds(low, high, pixels):
        each = max(0.0, high - low) / (many - few)
        before = max(0.0, low - each * few)
        return before + each * real / pixels, before

    base, times = [], {s: [] for s in suspects}

    def round_of(label, store, suspect=None):
        nonlocal done
        pair = []
        for samples in (few, many):
            yield done, total, label, result
            if suspect is None:
                seconds, pixels = tried(samples)
            else:
                with left_out(suspect):
                    seconds, pixels = tried(samples)
            pair.append(seconds)
            done += 1
        store.append(real_seconds(*pair, pixels))

    # The whole scene at the start, in the middle and at the end. If the computer gets slower, it shows
    yield from round_of("everything", base)
    yield from round_of("everything", base)
    for number in range(repeat):
        for suspect in suspects:
            yield from round_of(suspect.label, times[suspect], suspect)
        yield from round_of("everything", base) if number < 2 else ()

    whole = [seconds for seconds, _ in base]
    result.base = statistics.median(whole)
    result.noise = max(whole) - min(whole)
    result.prepare = statistics.median(before for _, before in base)
    for suspect in suspects:
        without = [seconds for seconds, _ in times[suspect]]
        suspect.seconds = result.base - statistics.median(without)
        suspect.share = suspect.seconds / result.base if result.base else 0.0
        suspect.sure = min(whole) > max(without) and suspect.share >= 0.05 and suspect.seconds > result.noise
    result.suspects = sorted(suspects, key=lambda s: -s.seconds)
    yield total, total, "", result


def run(context, **options):
    """All at once, for scripts."""
    result = None
    for _, _, _, result in steps(context, **options):
        pass
    return result


def as_text(result):
    lines = [
        f"The render takes about {clock(result.base)}, {clock(result.prepare)} of it before the first ray.",
        f"Measured again, the whole scene differs by {clock(result.noise)}.",
        "",
    ]
    sure = [s for s in result.suspects if s.sure]
    for s in sure:
        lines.append(f"{s.share * 100:4.0f} %  {clock(s.seconds):>12}  {s.kind:<9} {s.label}")
        if s.advice:
            lines.append(f"                     {s.advice}")
    if not sure:
        lines.append("Nothing alone makes a difference. The time is spread over the whole scene.")
    rest = len(result.suspects) - len(sure)
    if sure and rest:
        lines.append(f"        {rest} other things make no difference that can be measured")
    return "\n".join(lines)
