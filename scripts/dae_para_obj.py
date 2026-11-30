"""Convert a Collada (.dae) file - e.g. a 3D Warehouse download - to OBJ.

Geometry only (no materials/textures). Applies node transforms and instancing,
converts to meters and to Z-up, so the OBJ matches Revit/Blender orientation.

Usage:  python dae_para_obj.py model.dae model.obj
"""
import sys, math, time
import xml.etree.ElementTree as ET


def floats(text):
    return [float(x) for x in text.split()] if text else []


def ints(text):
    return [int(x) for x in text.split()] if text else []


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


IDENT = [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]


def node_matrix(node):
    m = IDENT
    for ch in node:
        tag = ch.tag.split('}')[-1]
        if tag == 'matrix':
            v = floats(ch.text)
            t = [v[0:4], v[4:8], v[8:12], v[12:16]]
        elif tag == 'translate':
            x, y, z = floats(ch.text)
            t = [[1, 0, 0, x], [0, 1, 0, y], [0, 0, 1, z], [0, 0, 0, 1]]
        elif tag == 'scale':
            x, y, z = floats(ch.text)
            t = [[x, 0, 0, 0], [0, y, 0, 0], [0, 0, z, 0], [0, 0, 0, 1]]
        elif tag == 'rotate':
            x, y, z, ang = floats(ch.text)
            n = math.sqrt(x * x + y * y + z * z) or 1.0
            x, y, z = x / n, y / n, z / n
            c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
            C = 1 - c
            t = [[c + x * x * C, x * y * C - z * s, x * z * C + y * s, 0],
                 [y * x * C + z * s, c + y * y * C, y * z * C - x * s, 0],
                 [z * x * C - y * s, z * y * C + x * s, c + z * z * C, 0],
                 [0, 0, 0, 1]]
        else:
            continue
        m = mat_mul(m, t)
    return m


def read_geometry(geom):
    """Return (positions[x,y,z,...], triangles[i0,i1,i2,...]) for one <geometry>."""
    mesh = geom.find('{*}mesh')
    if mesh is None:
        return None
    sources = {}
    for src in mesh.findall('{*}source'):
        fa = src.find('{*}float_array')
        acc = src.find('{*}technique_common/{*}accessor')
        stride = int(acc.get('stride', '3')) if acc is not None else 3
        sources[src.get('id')] = (floats(fa.text) if fa is not None else [], stride)
    vert_src = {}
    for v in mesh.findall('{*}vertices'):
        for inp in v.findall('{*}input'):
            if inp.get('semantic') == 'POSITION':
                vert_src[v.get('id')] = inp.get('source').lstrip('#')

    pos_id = next(iter(vert_src.values()), None)
    if pos_id is None or pos_id not in sources:
        return None
    raw, stride = sources[pos_id]
    positions = [c for i in range(0, len(raw), stride) for c in raw[i:i + 3]] if stride != 3 else raw

    tris = []
    for prim in mesh:
        tag = prim.tag.split('}')[-1]
        if tag not in ('triangles', 'polylist', 'polygons'):
            continue
        inputs = prim.findall('{*}input')
        if not inputs:
            continue
        nstride = max(int(i.get('offset', '0')) for i in inputs) + 1
        voff = next((int(i.get('offset', '0')) for i in inputs if i.get('semantic') == 'VERTEX'), 0)
        if tag == 'triangles':
            p = ints(prim.findtext('{*}p'))
            idx = p[voff::nstride]
            tris.extend(idx[: len(idx) - len(idx) % 3])
        elif tag == 'polylist':
            p = ints(prim.findtext('{*}p'))
            idx = p[voff::nstride]
            k = 0
            for n in ints(prim.findtext('{*}vcount')):
                poly = idx[k:k + n]
                k += n
                for j in range(1, n - 1):
                    tris.extend((poly[0], poly[j], poly[j + 1]))
        else:  # polygons: one <p> per polygon
            for pe in prim.findall('{*}p'):
                poly = ints(pe.text)[voff::nstride]
                for j in range(1, len(poly) - 1):
                    tris.extend((poly[0], poly[j], poly[j + 1]))
    return positions, tris


def main(src, dst):
    t0 = time.time()
    root = ET.parse(src).getroot()
    unit = root.find('{*}asset/{*}unit')
    meter = float(unit.get('meter', '1')) if unit is not None else 1.0
    up = (root.findtext('{*}asset/{*}up_axis') or 'Z_UP').strip()
    # convert source up-axis to Z-up
    if up == 'Y_UP':
        axis = [[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]]
    elif up == 'X_UP':
        axis = [[0, -1, 0, 0], [1, 0, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    else:
        axis = IDENT
    base = mat_mul([[meter, 0, 0, 0], [0, meter, 0, 0], [0, 0, meter, 0], [0, 0, 0, 1]], axis)

    geoms = {g.get('id'): g for g in root.iter() if g.tag.split('}')[-1] == 'geometry'}
    lib_nodes = {}
    for lib in root.findall('{*}library_nodes'):
        for n in lib.iter():
            if n.tag.split('}')[-1] == 'node' and n.get('id'):
                lib_nodes[n.get('id')] = n
    cache = {}

    scene_url = root.find('{*}scene/{*}instance_visual_scene')
    scenes = {s.get('id'): s for s in root.iter() if s.tag.split('}')[-1] == 'visual_scene'}
    scene = scenes.get(scene_url.get('url').lstrip('#')) if scene_url is not None else next(iter(scenes.values()))

    # ---- logical elements (SketchUp groups/components: pillows, feet, duvet...) ----
    def children(node):
        for ch in node:
            tag = ch.tag.split('}')[-1]
            if tag == 'node':
                yield ch
            elif tag == 'instance_node':
                ref = lib_nodes.get(ch.get('url').lstrip('#'))
                if ref is not None:
                    yield ref

    tri_cache = {}

    def own_tris(node):
        n = 0
        for ch in node:
            if ch.tag.split('}')[-1] == 'instance_geometry':
                g = geoms.get(ch.get('url').lstrip('#'))
                if g is not None:
                    n += sum(int(p.get('count', '0')) for p in g.iter()
                             if p.tag.split('}')[-1] in ('triangles', 'polylist', 'polygons'))
        return n

    def tris_of(node, depth=0):
        k = id(node)
        if k not in tri_cache:
            tri_cache[k] = own_tris(node) + (sum(tris_of(c, depth + 1) for c in children(node)) if depth < 32 else 0)
        return tri_cache[k]

    def unwrap(node):
        # skip wrapper nodes that only hold one sub-node
        while own_tris(node) == 0:
            kids = [c for c in children(node) if tris_of(c) > 0]
            if len(kids) != 1:
                break
            node = kids[0]
        return node

    top = [n for n in scene.findall('{*}node') if tris_of(n) > 0]
    if len(top) == 1:
        top = [top[0]]
        root_node = unwrap(top[0])
        level = [c for c in children(root_node) if tris_of(c) > 0] or [root_node]
    else:
        level = top
    elements = []
    for n in level:
        n = unwrap(n)
        kids = [c for c in children(n) if tris_of(c) > 0]
        # a group made of several sub-groups (6 pillows, base + feet) -> one element each
        if len(kids) >= 2 and own_tris(n) < 0.1 * tris_of(n):
            elements.extend(unwrap(k) for k in kids)
        else:
            elements.append(n)
    elem_of = {}
    for n in elements:
        elem_of.setdefault(id(n), len(elem_of) + 1)
    elem_names = {}
    for n in elements:
        elem_names[elem_of[id(n)]] = n.get('name') or ''

    out = open(dst, 'w', encoding='ascii', newline='\n')
    out.write('# converted from %s (meters, Z-up)\n' % src.replace('\\', '/').split('/')[-1])
    counts = {'v': 0, 'f': 0, 'parts': 0}
    cur_elem = [0]   # 0 = geometry outside any element

    def emit(gid, m):
        if gid not in cache:
            cache[gid] = read_geometry(geoms[gid]) if gid in geoms else None
        g = cache[gid]
        if not g or not g[1]:
            return
        pos, tris = g
        counts['parts'] += 1
        out.write('o E%03d_part_%d\n' % (cur_elem[0], counts['parts']))
        a, b, c = m[0], m[1], m[2]
        lines = []
        for i in range(0, len(pos) - 2, 3):
            x, y, z = pos[i], pos[i + 1], pos[i + 2]
            lines.append('v %.5f %.5f %.5f\n' % (
                a[0] * x + a[1] * y + a[2] * z + a[3],
                b[0] * x + b[1] * y + b[2] * z + b[3],
                c[0] * x + c[1] * y + c[2] * z + c[3]))
        out.writelines(lines)
        base_i = counts['v'] + 1
        nverts = len(pos) // 3
        flines = []
        for i in range(0, len(tris) - 2, 3):
            i0, i1, i2 = tris[i], tris[i + 1], tris[i + 2]
            if i0 == i1 or i1 == i2 or i0 == i2 or max(i0, i1, i2) >= nverts:
                continue
            flines.append('f %d %d %d\n' % (i0 + base_i, i1 + base_i, i2 + base_i))
        out.writelines(flines)
        counts['v'] += nverts
        counts['f'] += len(flines)

    def walk(node, m, depth=0):
        if depth > 32:
            return
        m = mat_mul(m, node_matrix(node))
        saved = cur_elem[0]
        if id(node) in elem_of:
            cur_elem[0] = elem_of[id(node)]
        for ch in node:
            tag = ch.tag.split('}')[-1]
            if tag == 'instance_geometry':
                emit(ch.get('url').lstrip('#'), m)
            elif tag == 'instance_node':
                ref = lib_nodes.get(ch.get('url').lstrip('#'))
                if ref is not None:
                    walk(ref, m, depth + 1)
            elif tag == 'node':
                walk(ch, m, depth + 1)
        cur_elem[0] = saved

    for n in scene.findall('{*}node'):
        walk(n, base)
    out.close()
    import json
    with open(dst + '.elements.json', 'w', encoding='utf-8') as fh:
        json.dump({str(k): v for k, v in elem_names.items()}, fh, ensure_ascii=False)
    print('elements: %d' % len(elem_names))
    print('OBJ written: %s' % dst)
    print('parts: %d  vertices: %d  triangles: %d  (%.1f s)' % (counts['parts'], counts['v'], counts['f'], time.time() - t0))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
