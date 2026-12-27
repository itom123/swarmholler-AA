import argparse
import math
import tempfile
from pathlib import Path

import numpy as np
import bpy
import bmesh
from mathutils import Matrix, Vector
from PIL import Image

SHEET = Path(__file__).resolve().parents[1] / 'babel' / 'reader' / 'hand.webp'
CELL, ACROSS, SHADE = 156, 7, 0.42
LEFT, TOP, SPAN, PER = -6, 6, 52, 9
MM = 0.4
LIFT = math.radians(38)
AXIS = Vector((math.cos(LIFT) * math.cos(math.radians(-45)), math.cos(LIFT) * math.sin(math.radians(-45)), math.sin(LIFT)))
EDGE = Vector((math.cos(math.radians(72)), math.sin(math.radians(72)), 0))
INKS = {'ink': (30, 28, 52), 'black': (24, 23, 22), 'red': (172, 36, 34), 'blue': (28, 68, 168), 'green': (26, 104, 70)}
RESIN = {'ink': (48, 52, 92), 'black': (54, 55, 60)}
MARKS = {'yellow': (244, 228, 0), 'pink': (255, 95, 168), 'green': (95, 211, 90), 'blue': (63, 169, 245), 'orange': (255, 154, 46), 'violet': (167, 123, 255)}
LEADS = {'graphite': ((48, 48, 52), (70, 80, 100)), 'red': ((184, 50, 44),) * 2, 'blue': ((44, 84, 170),) * 2}


def lin(colour):
    return (*((v / 255 / 12.92 if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4) for v in colour), 1)


def fresh():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.render.engine = 'CYCLES'
    prefs = bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type = 'OPTIX'
    prefs.get_devices()
    for d in prefs.devices:
        d.use = d.type == 'OPTIX'
    s.cycles.device = 'GPU'
    s.cycles.samples = 192
    s.cycles.use_denoising = True
    s.cycles.max_bounces = 10
    s.render.film_transparent = True
    s.render.resolution_x = s.render.resolution_y = SPAN * PER
    s.render.image_settings.file_format = 'PNG'
    s.render.image_settings.color_mode = 'RGBA'
    s.render.image_settings.color_depth = '16'
    s.view_settings.view_transform = 'Standard'
    s.view_settings.look = 'None'
    world = bpy.data.worlds.new('w')
    s.world = world
    world.use_nodes = True
    world.node_tree.nodes['Background'].inputs[0].default_value = (0.8, 0.88, 1, 1)
    t = world.node_tree
    path = t.nodes.new('ShaderNodeLightPath')
    dim = t.nodes.new('ShaderNodeMapRange')
    dim.inputs['To Min'].default_value = 0.16
    dim.inputs['To Max'].default_value = 0.012
    t.links.new(path.outputs['Is Glossy Ray'], dim.inputs['Value'])
    t.links.new(dim.outputs[0], t.nodes['Background'].inputs[1])
    return s


def material(name, colour, rough=0.3, metal=0, coat=0, sss=0, spec=0.5):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    i = b.inputs
    i['Base Color'].default_value = lin(colour)
    i['Roughness'].default_value = rough
    i['Metallic'].default_value = metal
    i['Coat Weight'].default_value = coat
    i['Coat Roughness'].default_value = 0.06
    i['Specular IOR Level'].default_value = spec
    if sss:
        i['Subsurface Weight'].default_value = sss
        i['Subsurface Radius'].default_value = (2, 1.4, 1)
        i['Subsurface Scale'].default_value = 1
    return m


def place(o):
    side = AXIS.cross(Vector((0, 0, 1))).normalized()
    up = side.cross(AXIS).normalized()
    o.matrix_world = Matrix((side, up, AXIS)).transposed().to_4x4() @ Matrix.Scale(MM, 4)


def link(name, bm, mats, smooth=True, put=True):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
        me.set_sharp_from_angle(angle=math.radians(32))
    if put:
        place(o)
    return o


def turned(name, profile, mat, sides=96):
    bm = bmesh.new()
    rings = []
    for z, r in profile:
        rings.append(
            [bm.verts.new((r * math.cos(2 * math.pi * k / sides), r * math.sin(2 * math.pi * k / sides), z)) for k in range(sides)]
            if r > 1e-4
            else [bm.verts.new((0, 0, z))]
        )
    for a, b in zip(rings, rings[1:]):
        for k in range(sides):
            n = (k + 1) % sides
            f = [a[k % len(a)], a[n % len(a)], b[n % len(b)], b[k % len(b)]]
            f = list(dict.fromkeys(f))
            if len(f) > 2:
                bm.faces.new(f)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return link(name, bm, [mat])


def curve(points, n=14):
    out = []
    for (z0, r0), (zc, rc), (z1, r1) in points:
        out += [((1 - t) ** 2 * z0 + 2 * t * (1 - t) * zc + t * t * z1, (1 - t) ** 2 * r0 + 2 * t * (1 - t) * rc + t * t * r1) for t in [k / n for k in range(n + 1)]]
    return out


def box(name, size, at, mats, bevel, turn=0):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    bmesh.ops.rotate(bm, matrix=Matrix.Rotation(turn, 3, 'Z'), verts=bm.verts)
    bmesh.ops.translate(bm, vec=at, verts=bm.verts)
    if bevel:
        bmesh.ops.bevel(bm, geom=bm.edges[:] + bm.verts[:], offset=bevel, segments=6, profile=0.5, affect='EDGES')
    return link(name, bm, mats)


def pen(colour):
    ink = INKS[colour]
    body = material('resin', RESIN.get(colour, ink), 0.24, coat=0.35, spec=0.35)
    steel = material('steel', (198, 201, 208), 0.42, 0.25)
    tip = material('tip', ink, 0.3)
    turned('tip', curve([((0, 0), (0.1, 0.7), (1.2, 0.8))]) + [(3.4, 1.2)], tip)
    turned('cone', [(3.2, 1.2), (3.4, 1.5)] + curve([((3.6, 1.6), (11, 2.8), (17, 4.5))]) + [(17.4, 4.6)], steel)
    turned('grip', [(17.4, 4.4), (17.8, 4.9)] + curve([((18, 5), (34, 5.4), (56, 5.25))]) + [(56.4, 5.1)], body)
    turned('ring', [(56.4, 4.9), (56.6, 5.45), (58.6, 5.45), (58.8, 4.9)], steel)
    turned('barrel', [(58.8, 4.9), (59, 5.2), (128, 5)] + curve([((128, 5), (138, 4.8), (140, 3.6))]) + curve([((140, 3.6), (141.4, 2.4), (141.4, 0))]), body)


def pencil(colour):
    lead, paint = LEADS[colour]
    lacquer = material('lacquer', paint, 0.3, coat=0.3, spec=0.35)
    cedar = material('cedar', (222, 176, 122), 0.62)
    t = cedar.node_tree
    n = t.nodes
    b = n['Principled BSDF']
    at = n.new('ShaderNodeTexCoord')
    split = n.new('ShaderNodeSeparateXYZ')
    t.links.new(at.outputs['Object'], split.inputs[0])
    grow = n.new('ShaderNodeMapping')
    grow.inputs['Scale'].default_value = (0.9, 0.9, 0.07)
    t.links.new(at.outputs['Object'], grow.inputs[0])
    noise = n.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 1.6
    noise.inputs['Detail'].default_value = 5
    t.links.new(grow.outputs[0], noise.inputs['Vector'])
    ramp = n.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].color = lin((196, 142, 88))
    ramp.color_ramp.elements[1].color = lin((240, 204, 156))
    ramp.color_ramp.elements[0].position = 0.34
    ramp.color_ramp.elements[1].position = 0.66
    t.links.new(noise.outputs[0], ramp.inputs[0])
    isLead = n.new('ShaderNodeMath')
    isLead.operation = 'LESS_THAN'
    isLead.inputs[1].default_value = 6
    t.links.new(split.outputs[2], isLead.inputs[0])
    mix = n.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    t.links.new(isLead.outputs[0], mix.inputs['Factor'])
    t.links.new(ramp.outputs[0], mix.inputs[6])
    mix.inputs[7].default_value = lin(lead)
    t.links.new(mix.outputs[2], b.inputs['Base Color'])
    rough = n.new('ShaderNodeMapRange')
    rough.inputs['To Min'].default_value = 0.62
    rough.inputs['To Max'].default_value = 0.3
    t.links.new(isLead.outputs[0], rough.inputs['Value'])
    t.links.new(rough.outputs[0], b.inputs['Roughness'])
    hexa = turned('hexa', [(-3, 0), (-3, 4.2), (122, 4.2), (122, 0)], lacquer, 6)
    for p in hexa.data.polygons:
        p.use_smooth = False
    cone = turned('cone', [(0, 0), (0.15, 0.4), (0.6, 0.62), (23, 4.7), (200, 4.7), (200, 0)], cedar)
    m = hexa.modifiers.new('cut', 'BOOLEAN')
    m.operation = 'INTERSECT'
    m.object = cone
    m.solver = 'EXACT'
    m.material_mode = 'TRANSFER'
    r = hexa.modifiers.new('round', 'BEVEL')
    r.width = 0.3
    r.segments = 3
    r.limit_method = 'ANGLE'
    r.angle_limit = math.radians(40)
    r.harden_normals = False
    cone.hide_render = True
    turned('end', [(121.9, 0), (122.1, 1.1), (121.9, 1.1)], material('core', lead, 0.5))


def highlighter(colour, isRound=False):
    ink = MARKS[colour]
    deep = tuple(v * 0.8 for v in ink)
    felt = material('felt', ink, 0.92, sss=0.25, spec=0.15)
    shell = material('shell', ink, 0.3, coat=0.35, sss=0.35, spec=0.35)
    grip = material('grip', tuple(v * 0.16 + 26 for v in ink), 0.38, coat=0.2)
    if isRound:
        turned('felt', curve([((0, 0), (0.2, 2.2), (2.4, 2.4))]) + [(12, 2.4)], felt)
    else:
        wide = EDGE - EDGE.dot(AXIS) * AXIS
        wide.normalize()
        flat = AXIS.cross(wide).normalized()
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1)
        bmesh.ops.scale(bm, vec=(5.4, 3, 24), verts=bm.verts)
        bmesh.ops.bevel(bm, geom=[e for e in bm.edges if abs((e.verts[0].co - e.verts[1].co).z) > 1], offset=0.5, segments=4, profile=0.5, affect='EDGES')
        bm.transform(Matrix((wide, flat, AXIS)).transposed().to_4x4() @ Matrix.Scale(MM, 4))
        cut = bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=(0, 0, 0.02), plane_no=(0, 0, -1), clear_outer=True)
        bmesh.ops.contextual_create(bm, geom=[g for g in cut['geom_cut'] if isinstance(g, bmesh.types.BMEdge)])
        link('felt', bm, [felt], put=False)
    turned('neck', [(8.4, 2.6), (8.6, 3.4)] + curve([((8.8, 3.6), (15, 3.9), (19, 5.4))]) + [(19.4, 5.5)], grip)
    turned('shell', [(19.4, 5.4), (19.7, 5.9), (30, 6.1), (122, 6)] + curve([((122, 6), (131, 5.9), (132, 4.4))]) + curve([((132, 4.4), (133, 2.6), (133, 0))]), shell)
    if isRound:
        rest(bpy.data.objects['felt'], [o for o in bpy.data.objects if o.type == 'MESH'])


def rest(on, parts):
    bpy.context.view_layer.update()
    low = min((on.matrix_world @ v.co for v in on.data.vertices), key=lambda p: p.z)
    for o in parts:
        o.matrix_world = Matrix.Translation(-low) @ o.matrix_world


def eraser():
    rubber = material('rubber', (232, 140, 148), 0.7, sss=0.5, spec=0.25)
    sleeve = material('sleeve', (70, 80, 102), 0.32, coat=0.5)
    parts = [box('rubber', (17, 11, 40), (0, 0, 20), [rubber], 2.4), box('sleeve', (17.8, 11.8, 30), (0, 0, 28), [sleeve], 0.8)]
    rest(parts[0], parts)


def studio(s):
    bpy.ops.mesh.primitive_plane_add(size=900)
    floor = bpy.context.object
    floor.is_shadow_catcher = True
    floor.visible_glossy = False
    floor.visible_diffuse = False
    paper = material('paper', (243, 239, 229), 0.9)
    bpy.context.object.data.materials.append(paper)
    beside = Vector((0.7071, 0.7071, 0))
    middle = AXIS * 26

    def lamp(at, size, power, long=None, colour=(1, 1, 1)):
        l = bpy.data.lights.new('l', 'AREA')
        l.energy = power
        l.size = size
        l.color = colour
        if long:
            l.shape = 'RECTANGLE'
            l.size_y = long
        o = bpy.data.objects.new('l', l)
        bpy.context.collection.objects.link(o)
        back = (Vector(at) - middle).normalized()
        run = (AXIS - AXIS.dot(back) * back).normalized()
        side = run.cross(back)
        o.matrix_world = Matrix.Translation(at) @ Matrix((side, run, back)).transposed().to_4x4()
        return o

    lamp((4, 58, 250), 64, 340000, colour=(1, 0.975, 0.94))
    up = beside.cross(AXIS)
    up = up if up.z > 0 else -up
    back = (2 * up.z * up - Vector((0, 0, 1))).normalized()
    gleam = lamp(middle + (back + beside * 0.34 + Vector((0, 0, 0.1))).normalized() * 240, 44, 210000, 90)
    gleam.data.use_shadow = False
    gleam.data.diffuse_factor = 0.12
    cam = bpy.data.cameras.new('c')
    o = bpy.data.objects.new('c', cam)
    bpy.context.collection.objects.link(o)
    s.camera = o
    far = 420
    o.location = (LEFT + SPAN / 2, TOP - SPAN / 2, far)
    cam.sensor_width = 36
    cam.lens = 36 * far / SPAN
    cam.clip_end = 2000


JOBS = {
    **{f'pen-{c}': (pen, c) for c in INKS},
    **{f'pencil-{c}': (pencil, c) for c in LEADS},
    **{f'chisel-{c}': (highlighter, c) for c in MARKS},
    **{f'round-{c}': (highlighter, c, True) for c in MARKS},
    'eraser': (eraser,),
}


def drawn(name, folder):
    scene = fresh()
    make, *how = JOBS[name]
    make(*how)
    studio(scene)
    picture = folder / f'{name}.png'
    scene.render.filepath = str(picture)
    bpy.ops.render.render(write_still=True)
    pixels = np.asarray(Image.open(picture).convert('RGBA').resize((CELL, CELL), Image.LANCZOS)).astype(float) / 255
    colour, cover = pixels[..., :3], pixels[..., 3]
    tool = np.maximum(np.clip((cover - 0.72) / 0.2, 0, 1), np.clip(colour.max(-1) * 6, 0, 1) * (cover > 0.02))
    down, along = np.mgrid[0:CELL, 0:CELL] / CELL
    shadow = cover * SHADE * np.clip(np.minimum(1 - along, 1 - down) / 0.12, 0, 1)
    made = np.dstack([colour * tool[..., None], cover * tool + shadow * (1 - tool)])
    return Image.fromarray((np.clip(made, 0, 1) * 255 + 0.5).astype('uint8'), 'RGBA')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=SHEET)
    options = parser.parse_args()
    sheet = Image.new('RGBA', (CELL * ACROSS, CELL * -(-len(JOBS) // ACROSS)))
    with tempfile.TemporaryDirectory() as folder:
        for k, name in enumerate(JOBS):
            sheet.paste(drawn(name, Path(folder)), (k % ACROSS * CELL, k // ACROSS * CELL))
    sheet.save(options.out, quality=88, alpha_quality=92, method=6)


if __name__ == '__main__':
    main()
