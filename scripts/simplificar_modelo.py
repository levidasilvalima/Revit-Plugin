r"""Simplify a heavy OBJ (e.g. 3D Warehouse furniture) for Revit, using Blender in background mode.

Usage (PowerShell):
  & "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b --factory-startup `
      --python simplificar_modelo.py -- entrada.obj pasta_saida 5000 10000 20000

- Splits the file into separate pieces (a collection with several sofas -> one file each).
- Skips flat panels (labels/images) and tiny debris.
- Fuses each piece into one surface (voxel remesh) and decimates to each target face count.
- Moves each piece to the origin (centered, sitting on Z=0).
- Writes  <name>_<n>_<W>x<D>x<H>cm_<N>faces.obj  plus preview PNGs.
OBJ in/out: meters, Z-up (same as Revit).
"""
import bpy, bmesh, sys, os, json, math
from mathutils import Vector

argv = sys.argv[sys.argv.index('--') + 1:]
src, out_dir = argv[0], argv[1]
targets = [int(x) for x in argv[2:]] or [5000, 10000, 20000]
os.makedirs(out_dir, exist_ok=True)
name = os.path.splitext(os.path.basename(src))[0]
if name.lower() == 'model':  # 3D Warehouse zips always call it model.dae
    name = os.path.basename(os.path.dirname(os.path.abspath(src))) or name
name = os.environ.get('MOVEIS_NOME') or name  # set by the Revit add-in

# .dae input: convert to OBJ first with dae_para_obj.py (same folder as this script)
if src.lower().endswith('.dae'):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import dae_para_obj
    obj_tmp = os.path.join(out_dir, '_convertido.obj')
    dae_para_obj.main(src, obj_tmp)
    src = obj_tmp
manifest = {'source': name, 'targets': targets, 'pieces': []}

GAP = 0.03        # pieces closer than 3 cm are treated as one piece
FLAT = 0.01       # anything thinner than 1 cm in every... in its smallest dimension is a flat panel
MIN_FACES = 50    # ignore debris
VOXEL_DIV = 300   # voxel size = largest dimension / VOXEL_DIV
ALT_MULTS = (0.8, 1.3, 0.6)   # spare triangulations per element (see *_altN.obj)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
bpy.ops.wm.obj_import(filepath=src, forward_axis='Y', up_axis='Z')
meshes = [o for o in scene.objects if o.type == 'MESH']
# Each OBJ object named E<k>_... belongs to logical element k (pillow, foot, duvet...),
# as written by dae_para_obj.py. Keep it on every face so the join does not lose it.
elem_names = {}
try:
    with open(src + '.elements.json', encoding='utf-8') as fh:
        elem_names = {int(k): v for k, v in json.load(fh).items()}
except (OSError, ValueError):
    pass
for o in meshes:
    k = int(o.name[1:4]) if o.name[:1] == 'E' and o.name[1:4].isdigit() else 0
    a = o.data.attributes.new('elem', 'INT', 'FACE')
    a.data.foreach_set('value', [k] * len(o.data.polygons))
for o in scene.objects:
    o.select_set(o.type == 'MESH')
bpy.context.view_layer.objects.active = meshes[0]
if len(meshes) > 1:
    bpy.ops.object.join()
base = bpy.context.view_layer.objects.active
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

# weld duplicate vertices
bm = bmesh.new()
bm.from_mesh(base.data)
n0 = len(bm.faces)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0005)
bm.to_mesh(base.data)
bm.free()
me = base.data
print('ORIGINAL faces: %d (after weld %d)' % (n0, len(me.polygons)))

# ---- connected islands (union-find on vertices) ----
nv = len(me.vertices)
parent = list(range(nv))
def find(a):
    while parent[a] != a:
        parent[a] = parent[parent[a]]
        a = parent[a]
    return a
for p in me.polygons:
    vs = p.vertices
    r0 = find(vs[0])
    for v in vs[1:]:
        r = find(v)
        if r != r0:
            parent[r] = r0
co = [v.co.copy() for v in me.vertices]
islands = {}
for p in me.polygons:
    islands.setdefault(find(p.vertices[0]), []).append(p.index)
isl = []
for faces in islands.values():
    vids = {v for f in faces for v in me.polygons[f].vertices}
    xs = [co[v].x for v in vids]; ys = [co[v].y for v in vids]; zs = [co[v].z for v in vids]
    isl.append([min(xs), max(xs), min(ys), max(ys), min(zs), max(zs), faces])
print('ISLANDS: %d' % len(isl))

# ---- group islands into pieces: bounding boxes touching in XY (sweep on X) ----
isl.sort(key=lambda b: b[0])
gp = list(range(len(isl)))
def gfind(a):
    while gp[a] != a:
        gp[a] = gp[gp[a]]
        a = gp[a]
    return a
active = []
for i, b in enumerate(isl):
    active = [j for j in active if isl[j][1] + GAP >= b[0]]
    for j in active:
        c = isl[j]
        if c[2] - GAP <= b[3] and b[2] - GAP <= c[3]:
            ri, rj = gfind(i), gfind(j)
            if ri != rj:
                gp[ri] = rj
    active.append(i)
groups = {}
for i in range(len(isl)):
    groups.setdefault(gfind(i), []).append(i)

pieces = []
for members in groups.values():
    faces = [f for i in members for f in isl[i][6]]
    lo = Vector((min(isl[i][0] for i in members), min(isl[i][2] for i in members), min(isl[i][4] for i in members)))
    hi = Vector((max(isl[i][1] for i in members), max(isl[i][3] for i in members), max(isl[i][5] for i in members)))
    size = hi - lo
    if len(faces) < MIN_FACES:
        continue
    if min(size) < FLAT:
        print('SKIP flat panel %.2f x %.2f x %.2f m (%d faces)' % (size.x, size.y, size.z, len(faces)))
        continue
    pieces.append((lo.x, lo, hi, faces))
pieces.sort(key=lambda p: p[0])
print('PIECES: %d' % len(pieces))

# ---- render setup ----
scene.render.engine = 'BLENDER_WORKBENCH'
scene.display.shading.light = 'STUDIO'
scene.display.shading.color_type = 'SINGLE'
scene.display.shading.show_cavity = True
scene.render.resolution_x, scene.render.resolution_y = 700, 500
scene.world = bpy.data.worlds.new('w')
cam_data = bpy.data.cameras.new('cam')
cam = bpy.data.objects.new('cam', cam_data)
scene.collection.objects.link(cam)
scene.camera = cam

def render(objs, png):
    objs = objs if isinstance(objs, list) else [objs]
    for o in scene.objects:
        if o.type == 'MESH':
            o.hide_render = (o not in objs)
    bb = [o.matrix_world @ v.co for o in objs for v in o.data.vertices]
    lo = Vector((min(v.x for v in bb), min(v.y for v in bb), min(v.z for v in bb)))
    hi = Vector((max(v.x for v in bb), max(v.y for v in bb), max(v.z for v in bb)))
    center, d = (lo + hi) / 2, max(hi - lo) * 1.9
    cam.location = center + Vector((d * 0.7, -d, d * 0.6))
    cam.rotation_euler = (center - cam.location).to_track_quat('-Z', 'Y').to_euler()
    scene.render.filepath = png
    bpy.ops.render.render(write_still=True)

def collapse_short_edges(bm, tol):
    """Merge the two ends of each too-short edge when it is safe for a closed triangle mesh:
    the ends must share exactly two neighbours (otherwise the merge would pinch the surface)."""
    for _ in range(20):
        changed = False
        for e in list(bm.edges):
            if not e.is_valid or e.calc_length() >= tol:
                continue
            v1, v2 = e.verts
            n1 = {x.other_vert(v1) for x in v1.link_edges}
            n2 = {x.other_vert(v2) for x in v2.link_edges}
            if len(n1 & n2) == 2:
                bmesh.ops.pointmerge(bm, verts=[v1, v2], merge_co=(v1.co + v2.co) / 2)
                changed = True
                continue
            # typical blocker: a vertex with only 3 edges; removing it merges its 3 triangles into 1
            v3 = next((v for v in (v1, v2) if len(v.link_edges) == 3 and len(v.link_faces) == 3), None)
            if v3 is not None:
                res = bmesh.ops.dissolve_verts(bm, verts=[v3])
                changed = True
        if not changed:
            break
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3])
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-6)
    # drop loose fragments smaller than 5 mm
    seen, frag = set(), []
    for f in bm.faces:
        if f in seen:
            continue
        stack, island = [f], []
        seen.add(f)
        while stack:
            g = stack.pop()
            island.append(g)
            for ed in g.edges:
                for h in ed.link_faces:
                    if h not in seen:
                        seen.add(h)
                        stack.append(h)
        cos = [v.co for g in island for v in g.verts]
        span = max(max(c[i] for c in cos) - min(c[i] for c in cos) for i in range(3))
        if span < 0.005:
            frag.extend(island)
    if frag:
        bmesh.ops.delete(bm, geom=frag, context='FACES')
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')


def tri_height(f):
    """Smallest altitude of a triangle (how 'thin' it is)."""
    a, b, c = (v.co for v in f.verts)
    longest = max((b - a).length, (c - b).length, (a - c).length)
    return 0.0 if longest == 0 else ((b - a).cross(c - a)).length / longest


MIN_ANGLE = 0.5  # degrees; Revit rejects solids with very acute triangle corners


def tri_min_angle(f):
    a, b, c = (v.co for v in f.verts)
    angs = []
    for p, q, r in ((a, b, c), (b, c, a), (c, a, b)):
        u, w = q - p, r - p
        if u.length == 0 or w.length == 0:
            return 0.0
        angs.append(math.degrees(u.angle(w)))
    return min(angs)


def is_sliver(f, hmin):
    return tri_height(f) < hmin or tri_min_angle(f) < MIN_ANGLE


def fix_slivers(bm, hmin):
    """Remove triangles thinner than hmin or with a corner under MIN_ANGLE (Revit rejects
    them in solids): flip the long edge of 'cap' triangles; collapse the short edge of 'needle' triangles."""
    for _ in range(15):
        bad = [f for f in bm.faces if f.is_valid and len(f.verts) == 3 and is_sliver(f, hmin)]
        if not bad:
            break
        changed = False
        for f in bad:
            if not f.is_valid or not is_sliver(f, hmin):
                continue
            edges = sorted(f.edges, key=lambda e: e.calc_length())
            short, longe = edges[0], edges[-1]
            if short.calc_length() < hmin * 2:  # needle: collapse its short edge if safe
                v1, v2 = short.verts
                n1 = {x.other_vert(v1) for x in v1.link_edges}
                n2 = {x.other_vert(v2) for x in v2.link_edges}
                if len(n1 & n2) == 2:
                    bmesh.ops.pointmerge(bm, verts=[v1, v2], merge_co=(v1.co + v2.co) / 2)
                    changed = True
                    continue
            if len(longe.link_faces) == 2:  # cap: flip the long edge
                if bmesh.utils.edge_rotate(longe, True) is not None:
                    changed = True
        if not changed:
            break
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-6)


def islands(bm):
    seen, out = set(), []
    for f in bm.faces:
        if f in seen:
            continue
        stack, isl = [f], []
        seen.add(f)
        while stack:
            g = stack.pop()
            isl.append(g)
            for ed in g.edges:
                for h in ed.link_faces:
                    if h not in seen:
                        seen.add(h)
                        stack.append(h)
        out.append(isl)
    return out


def drop_small_islands(bm, min_span=0.01, min_faces=20):
    """Tiny closed bits (a few faces, under 1 cm) are invisible but Revit cannot make solids of them."""
    junk = []
    for isl in islands(bm):
        cos = [v.co for g in isl for v in g.verts]
        span = max(max(c[i] for c in cos) - min(c[i] for c in cos) for i in range(3))
        if len(isl) < min_faces or span < min_span:
            junk.extend(isl)
    if junk:
        bmesh.ops.delete(bm, geom=junk, context='FACES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')


def patch_nonmanifold(bm, grow=0):
    """Cut out faces around open or non-manifold spots and close the hole again."""
    bad_e = [e for e in bm.edges if len(e.link_faces) != 2]
    bad_v = [v for v in bm.verts if v.link_faces and not v.is_manifold]
    faces = {f for e in bad_e for f in e.link_faces} | {f for v in bad_v for f in v.link_faces}
    if not bad_e and not bad_v:
        return False
    for _ in range(grow):  # widen the cut when a small patch keeps failing
        faces |= {h for f in faces for v in f.verts for h in v.link_faces}
    if faces:
        bmesh.ops.delete(bm, geom=list(faces), context='FACES')
    bmesh.ops.delete(bm, geom=[e for e in bm.edges if not e.link_faces], context='EDGES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=0)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3],
                          quad_method='BEAUTY', ngon_method='BEAUTY')
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return True


def revit_problems(bm, tol):
    return {
        'open': sum(1 for e in bm.edges if len(e.link_faces) != 2),
        'pinched': sum(1 for v in bm.verts if not v.is_manifold),
        'short': sum(1 for e in bm.edges if e.calc_length() < tol * 0.7),
        'slivers': sum(1 for f in bm.faces if len(f.verts) == 3 and tri_height(f) < tol * 0.7),
        'acute': sum(1 for f in bm.faces if len(f.verts) == 3 and tri_min_angle(f) < MIN_ANGLE * 0.8),
    }


def make_revit_safe(bm, tol):
    """Repeat the clean-up steps until the mesh is closed, with no short edges and no slivers."""
    for it in range(10):
        collapse_short_edges(bm, tol)
        fix_slivers(bm, tol)
        patch_nonmanifold(bm)
        drop_small_islands(bm)
        p = revit_problems(bm, tol)
        if not any(p.values()):
            break
    return p


def select_only(obj):
    for o in scene.objects:
        o.select_set(o == obj)
    bpy.context.view_layer.objects.active = obj

# ---- per piece ----
for k, (_, lo, hi, faces) in enumerate(pieces, 1):
    size = hi - lo
    dims = '%dx%dx%dcm' % (round(size.x * 100), round(size.y * 100), round(size.z * 100))
    keep = set(faces)
    piece = base.copy()
    piece.data = base.data.copy()
    piece.name = '%s_%d' % (name, k)
    scene.collection.objects.link(piece)
    bm = bmesh.new()
    bm.from_mesh(piece.data)
    bm.faces.ensure_lookup_table()
    used = {v for f in bm.faces if f.index in keep for v in f.verts}
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v not in used], context='VERTS')
    offset = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    bmesh.ops.translate(bm, verts=bm.verts, vec=-offset)
    bm.to_mesh(piece.data)
    bm.free()
    piece.data.update()
    bpy.context.view_layer.update()
    orig = len(piece.data.polygons)
    orig_png = os.path.join(out_dir, '%s_%d_%s_original.png' % (name, k, dims))
    render(piece, orig_png)
    entry = {'index': k, 'name': '%s_%d_%s' % (name, k, dims), 'dims_cm': [round(size.x * 100), round(size.y * 100), round(size.z * 100)],
             'faces_original': orig, 'preview_original': orig_png, 'versions': []}
    manifest['pieces'].append(entry)

    # ---- split the piece into its logical elements (pillows, feet, duvet...) ----
    pm = piece.data
    ea = pm.attributes.get('elem')
    fe = [0] * len(pm.polygons)
    if ea is not None:
        ea.data.foreach_get('value', fe)
    areas = {}
    nfaces = {}
    boxes = {}
    for poly in pm.polygons:
        e = fe[poly.index]
        areas[e] = areas.get(e, 0.0) + poly.area
        nfaces[e] = nfaces.get(e, 0) + 1
        b = boxes.setdefault(e, [Vector((1e9,) * 3), Vector((-1e9,) * 3)])
        for vi in poly.vertices:
            c = pm.vertices[vi].co
            b[0] = Vector(map(min, b[0], c))
            b[1] = Vector(map(max, b[1], c))
    total_area = sum(areas.values()) or 1.0
    # tiny bits (< 3 cm or < 0.5% of the surface) and anything past the 12 largest go to "Outros"
    order = sorted(areas, key=lambda e: -areas[e])
    group_of = {}
    for e in order:
        span = max(boxes[e][1] - boxes[e][0])
        small = span < 0.03 or areas[e] < 0.005 * total_area or e == 0
        group_of[e] = -1 if (small or len(set(g for g in group_of.values() if g != -1)) >= 12) else e
    groups = {}
    for e, g in group_of.items():
        groups.setdefault(g, []).append(e)
    if len(groups) == 1:              # nothing to tell apart: one element, plain "Material"
        groups = {0: list(group_of)}
    import re
    GENERIC = re.compile(r'^(group|grupo|agrupar|instance|component|componente|node|mesh|object|objeto|box|cloth|image|cm|id|sha|part)[\W_\d]', re.I)
    elements = []
    for g in sorted(groups, key=lambda g: (g == -1, -sum(areas[e] for e in groups[g]))):
        es = groups[g]
        lo_e = Vector(map(min, *[boxes[e][0] for e in es])) if len(es) > 1 else boxes[es[0]][0]
        hi_e = Vector(map(max, *[boxes[e][1] for e in es])) if len(es) > 1 else boxes[es[0]][1]
        sz = hi_e - lo_e
        key = 'E%02d' % (len(elements) + 1)
        raw = elem_names.get(g, '') if g > 0 else ''
        nice = raw.replace('_', ' ').strip()
        if g == -1:
            label = 'Outros'
        elif not nice or GENERIC.match(raw + '_') or not re.search(r'[A-Za-z]{4}', nice):
            label = 'Elemento %d' % (len(elements) + 1)
        else:
            label = nice[:30]
        label += ' (%dx%dx%dcm)' % (round(sz.x * 100), round(sz.y * 100), round(sz.z * 100))
        elements.append({'key': key, 'label': label, 'src': es, 'area': sum(areas[e] for e in es),
                         'orig': sum(nfaces[e] for e in es), 'size': sz})
    if len(groups) == 1:
        elements[0]['label'] = ''
    entry['elements'] = [{'key': el['key'], 'label': el['label']} for el in elements]
    print('PIECE %d %s: original %d faces, %d element(s)' % (k, dims, orig, len(elements)))

    def fuse(el):
        """Closed, uniform copy of one element (voxel remesh). Open/thin surfaces such as a
        duvet are given some thickness first, otherwise the remesh tears them."""
        ob = piece.copy()
        ob.data = piece.data.copy()
        scene.collection.objects.link(ob)
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        lay = bm.faces.layers.int.get('elem')
        srcs = set(el['src'])
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if (f[lay] if lay else 0) not in srcs], context='FACES')
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        is_open = any(e.is_boundary or len(e.link_faces) > 2 for e in bm.edges)
        centers = [f.calc_center_median() for f in bm.faces]   # where the original detail is
        bm.to_mesh(ob.data)
        bm.free()
        ob.data.update()
        sz = el['size']
        voxel = max(max(sz) / VOXEL_DIV, 0.003)
        if is_open or min(sz) < voxel * 4:
            so = ob.modifiers.new('thick', 'SOLIDIFY')
            so.thickness = max(voxel * 3, 0.015)
            so.offset = 0.0
            so.use_even_offset = False   # "even" explodes into long spikes at sharp corners
            select_only(ob)
            bpy.ops.object.modifier_apply(modifier=so.name)
        rm = ob.modifiers.new('remesh', 'REMESH')
        rm.mode = 'VOXEL'
        rm.voxel_size = voxel
        rm.use_smooth_shade = False
        n_in = len(ob.data.polygons)
        select_only(ob)
        bpy.ops.object.modifier_apply(modifier=rm.name)
        n_out = len(ob.data.polygons)

        # One budget per separate solid (each leg, each caster...): otherwise the long, simple
        # parts take the faces and the small round ones end up as faceted lumps.
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.separate(type='LOOSE')
        bpy.ops.object.mode_set(mode='OBJECT')
        parts = [o for o in bpy.context.selected_objects if o.type == 'MESH']
        info = []
        for o in parts:
            cs = [v.co for v in o.data.vertices]
            lo = Vector((min(c.x for c in cs), min(c.y for c in cs), min(c.z for c in cs))) - Vector((voxel,) * 3) * 2
            hi = Vector((max(c.x for c in cs), max(c.y for c in cs), max(c.z for c in cs))) + Vector((voxel,) * 3) * 2
            info.append([o, sum(p.area for p in o.data.polygons), lo, hi, 0])
        for c in centers:
            inside = [r for r in info if all(r[2][i] <= c[i] <= r[3][i] for i in range(3))]
            if inside:   # the smallest box holding it
                min(inside, key=lambda r: (r[3] - r[2]).length)[4] += 1
        A = sum(r[1] for r in info) or 1.0
        O = sum(r[4] for r in info) or 1
        result = [(r[0], 0.5 * r[1] / A + 0.5 * r[4] / O, max(r[3] - r[2])) for r in info]
        print('  fuse %s: open=%s voxel=%.1fmm  %d -> %d faces, %d solid(s)' % (
            el['key'], is_open, voxel * 1000, n_in, n_out, len(result)))
        return result

    fused = [fuse(el) for el in elements]

    def simplified(parts, n):
        """Decimate copies of a fused element's solids to about n triangles in total
        (shared by weight, with a floor so small round parts keep their shape),
        join them and clean the result for Revit."""
        copies = []
        for src_ob, w, span in parts:
            dup = src_ob.copy()
            dup.data = src_ob.data.copy()
            scene.collection.objects.link(dup)
            floor = 120 if span > 0.03 else 24
            want = max(floor, int(n * w))
            cur = sum(len(p.vertices) - 2 for p in dup.data.polygons)  # in triangles
            if want < cur:
                dec = dup.modifiers.new('dec', 'DECIMATE')
                dec.decimate_type = 'COLLAPSE'
                dec.ratio = want / float(cur)
                dec.use_collapse_triangulate = True
                select_only(dup)
                bpy.ops.object.modifier_apply(modifier=dec.name)
            copies.append(dup)
        for o in scene.objects:
            o.select_set(o in copies)
        bpy.context.view_layer.objects.active = copies[0]
        if len(copies) > 1:
            bpy.ops.object.join()
        dup = bpy.context.view_layer.objects.active
        bm = bmesh.new()
        bm.from_mesh(dup.data)
        p = make_revit_safe(bm, 0.0012)
        bm.to_mesh(dup.data)
        bm.free()
        dup.data.update()
        return dup, p
    def score(p):  # holes/pinches block a solid outright; slivers only sometimes
        return (p['open'] + p['pinched']) * 100 + p['short'] + p['slivers'] + p['acute'] + p.get('lost', 0) * 50

    # Share the face budget by surface area AND by how detailed each element was in the original:
    # round parts (legs, casters, tubes) have little area but were modelled with many faces.
    total = sum(el['area'] for el in elements) or 1.0
    total_orig = sum(el['orig'] for el in elements) or 1
    for n in targets:
        outs, all_clean = [], True
        alts = [[] for _ in ALT_MULTS]
        for el, fo in zip(elements, fused):
            budget = max(150, int(n * (0.5 * el['area'] / total + 0.5 * el['orig'] / total_orig)))
            # if this detail level cannot be made Revit-safe (thin parts collapse at low
            # counts), try more detailed versions and keep the first clean one
            best = None
            for mult in (1, 1.5, 2, 3, 4):
                dup, p = simplified(fo, int(budget * mult))
                # a thin part that collapsed to a fraction of its budget lost its shape
                p['lost'] = int(len(dup.data.polygons) < 0.4 * budget * mult)
                if best is None or score(p) < score(best[1]):
                    if best is not None:
                        bpy.data.objects.remove(best[0])
                    best = (dup, p, int(budget * mult))
                else:
                    bpy.data.objects.remove(dup)
                if score(p) == 0:
                    break
            dup, p, used = best
            all_clean &= score(p) == 0
            dup.name = el['key']
            dup.data.name = el['key']
            print('  %s %-40s %5d faces (asked %d) problems %s' % (el['key'], el['label'], len(dup.data.polygons), budget, p))
            outs.append(dup)
            # Revit sometimes rejects a mesh that passes every check here; give the add-in
            # differently-triangulated spares of each element to try instead.
            for i, mult in enumerate(ALT_MULTS):
                alt, pa = simplified(fo, max(100, int(used * mult)))
                alt.name = '%s_alt%d' % (el['key'], i + 1)
                alts[i].append(alt)
        path = os.path.join(out_dir, '%s_%d_%s_%dfaces.obj' % (name, k, dims, n))

        def export(objs, fpath):
            for o in scene.objects:
                o.select_set(o in objs)
            bpy.context.view_layer.objects.active = objs[0]
            bpy.ops.wm.obj_export(filepath=fpath, export_selected_objects=True,
                                  forward_axis='Y', up_axis='Z', export_materials=False,
                                  export_uv=False, export_normals=False)

        export(outs, path)
        for i, objs in enumerate(alts):   # objects named E01_alt1...: the add-in keys on "E01"
            export(objs, path[:-4] + '_alt%d.obj' % (i + 1))
            for o in objs:
                bpy.data.objects.remove(o)
        with open(path + '.elements.json', 'w', encoding='utf-8') as fh:
            json.dump({el['key']: el['label'] for el in elements}, fh, ensure_ascii=False)
        nf = sum(len(o.data.polygons) for o in outs)
        print('  TARGET %d -> %d faces, %.2f MB  %s' % (n, nf, os.path.getsize(path) / 1048576, os.path.basename(path)))
        render(outs, path[:-4] + '.png')
        entry['versions'].append({'target': n, 'faces': nf, 'clean': all_clean, 'obj': path, 'preview': path[:-4] + '.png'})
        for o in outs:
            bpy.data.objects.remove(o)
    for parts in fused:
        for o, _, _ in parts:
            bpy.data.objects.remove(o)
    bpy.data.objects.remove(piece)
with open(os.path.join(out_dir, 'pecas.json'), 'w', encoding='utf-8') as fh:
    json.dump(manifest, fh, ensure_ascii=False, indent=1)
print('DONE')
