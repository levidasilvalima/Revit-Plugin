# Revit performance diagnostic - read-only, changes nothing in the model.
# Run inside Dynamo (Python Script node, CPython3 / PythonNet3 engine).
# Writes  Diagnostico_<project name>.txt  to the Desktop.
import clr
clr.AddReference('RevitServices')
from RevitServices.Persistence import DocumentManager
clr.AddReference('RevitAPI')
from Autodesk.Revit.DB import *
import System
import os, collections, math, time

doc = DocumentManager.Instance.CurrentDBDocument
t0 = time.time()
L = []
def out(s=''):
    L.append(str(s))

def fec():
    return FilteredElementCollector(doc)

def safe(fn, default='n/a'):
    try:
        return fn()
    except Exception as ex:
        return default

out('REVIT DIAGNOSTIC - ' + doc.Title)
out('Path: ' + str(doc.PathName))
out('=' * 70)

# ---------- general counts ----------
out('')
out('[GENERAL]')
out('Total elements (instances): %s' % safe(lambda: fec().WhereElementIsNotElementType().GetElementCount()))
out('Total element types:        %s' % safe(lambda: fec().WhereElementIsElementType().GetElementCount()))
views = [v for v in fec().OfClass(View) if not v.IsTemplate]
out('Views: %d  (templates: %d)' % (len(views), sum(1 for v in fec().OfClass(View) if v.IsTemplate)))
out('Sheets: %s' % fec().OfClass(ViewSheet).GetElementCount())
out('3D views: %d' % sum(1 for v in views if isinstance(v, View3D)))
out('Views in Realistic style: %d' % sum(1 for v in views if safe(lambda: v.DisplayStyle == DisplayStyle.Realistic, False)))
out('Rooms: %s' % fec().OfCategory(BuiltInCategory.OST_Rooms).WhereElementIsNotElementType().GetElementCount())
out('Levels: %s' % fec().OfClass(Level).GetElementCount())
out('Materials: %s' % fec().OfClass(Material).GetElementCount())
out('Appearance assets: %s' % fec().OfClass(AppearanceAssetElement).GetElementCount())
out('Model groups/detail groups (types): %s, (instances): %s' % (fec().OfClass(GroupType).GetElementCount(), fec().OfClass(Group).GetElementCount()))
out('Design options: %s' % fec().OfClass(DesignOption).GetElementCount())
out('Lines (model+detail): %s' % fec().OfClass(CurveElement).GetElementCount())
out('Filled regions: %s' % fec().OfClass(FilledRegion).GetElementCount())
out('Text notes: %s' % fec().OfClass(TextNote).GetElementCount())
out('Dimensions: %s' % fec().OfClass(Dimension).GetElementCount())
out('Raster image types: %s, placed images: %s' % (fec().OfClass(ImageType).GetElementCount(), safe(lambda: fec().OfClass(ImageInstance).GetElementCount())))
out('Point clouds: %s' % fec().OfClass(PointCloudInstance).GetElementCount())
out('Revit links: %s' % fec().OfClass(RevitLinkInstance).GetElementCount())
out('DirectShapes (imported meshes): %s' % fec().OfClass(DirectShape).GetElementCount())
out('Purgeable (unused) elements: %s' % safe(lambda: doc.GetUnusedElements(System.Collections.Generic.HashSet[ElementId]()).Count))

# ---------- warnings ----------
out('')
out('[WARNINGS]')
warns = list(doc.GetWarnings())
out('Total warnings: %d' % len(warns))
wc = collections.Counter(w.GetDescriptionText() for w in warns)
for txt, n in wc.most_common(15):
    out('  %5d  %s' % (n, txt[:120]))

# ---------- geometry complexity helpers ----------
opt = Options()
opt.DetailLevel = ViewDetailLevel.Fine
opt.IncludeNonVisibleObjects = False

def count_geom(geo, depth=0):
    faces = tris = curves = 0
    if geo is None or depth > 8:
        return 0, 0, 0
    for g in geo:
        try:
            if isinstance(g, Solid):
                faces += g.Faces.Size
            elif isinstance(g, Mesh):
                tris += g.NumTriangles
            elif isinstance(g, GeometryInstance):
                f, t, c = count_geom(g.GetSymbolGeometry(), depth + 1)
                faces += f; tris += t; curves += c
            elif isinstance(g, (Curve, PolyLine)):
                curves += 1
        except Exception:
            pass
    return faces, tris, curves

# ---------- CAD imports ----------
out('')
out('[CAD IMPORTS / LINKS (DWG, SKP, etc.)]')
imps = list(fec().OfClass(ImportInstance))
out('Count: %d' % len(imps))
for i in imps:
    tname = safe(lambda: doc.GetElement(i.GetTypeId()).get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString(), '?')
    if tname in (None, '?'):
        tname = safe(lambda: i.Category.Name, '?')
    f, t, c = count_geom(i.get_Geometry(opt))
    vs = 'view-specific' if i.ViewSpecific else 'model (3D)'
    out('  id %s | %s | %s | %s | curves=%d faces=%d mesh-tris=%d' % (i.Id, tname, 'LINKED' if i.IsLinked else 'IMPORTED', vs, c, f, t))

# ---------- families ----------
out('')
out('[FAMILIES]')
fams = list(fec().OfClass(Family))
inplace = [f for f in fams if f.IsInPlace]
out('Loaded families: %d   In-place families: %d' % (len(fams), len(inplace)))
for f in inplace[:30]:
    out('  in-place: %s (%s)' % (f.Name, safe(lambda: f.FamilyCategory.Name, '?')))

insts = list(fec().OfClass(FamilyInstance))
out('Family instances placed: %d' % len(insts))
by_sym = collections.OrderedDict()
for fi in insts:
    try:
        sid = fi.Symbol.Id
    except Exception:
        continue
    if sid not in by_sym:
        by_sym[sid] = [fi, 0]
    by_sym[sid][1] += 1

rows = []
for sid, (fi, n) in by_sym.items():
    f, t, c = count_geom(fi.get_Geometry(opt))
    fam = safe(lambda: fi.Symbol.Family.Name, '?')
    typ = safe(lambda: fi.Symbol.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString(), '?')
    cat = safe(lambda: fi.Category.Name, '?')
    per = f + t
    rows.append((per * n, per, n, f, t, fam, typ, cat))
rows.sort(key=lambda r: -r[0])
total_weight = sum(r[0] for r in rows) or 1
out('Total geometry weight (faces + mesh triangles, all instances): %d' % total_weight)
out('Heaviest family types (weight = complexity x instances):')
out('  %10s %8s %5s %6s  %s' % ('weight', 'per-inst', 'qty', '%tot', 'family : type [category]'))
for r in rows[:30]:
    out('  %10d %8d %5d %5.1f%%  %s : %s [%s]' % (r[0], r[1], r[2], 100.0 * r[0] / total_weight, r[5], r[6], r[7]))

# DirectShapes complexity
ds = list(fec().OfClass(DirectShape))
if ds:
    dsw = []
    for d in ds:
        f, t, c = count_geom(d.get_Geometry(opt))
        dsw.append((f + t, d.Id, safe(lambda: d.Category.Name, '?')))
    dsw.sort(key=lambda r: -r[0])
    out('DirectShape total weight: %d' % sum(r[0] for r in dsw))
    for w, i, c in dsw[:10]:
        out('  %8d  id %s [%s]' % (w, i, c))

# ---------- model extents / far-away elements ----------
out('')
out('[ELEMENTS FAR FROM ORIGIN]  (Revit gets slow/glitchy past ~20 miles / 32 km)')
far = []
for e in fec().WhereElementIsNotElementType():
    try:
        if e.Category is None or e.Category.CategoryType != CategoryType.Model:
            continue
        bb = e.get_BoundingBox(None)
        if bb is None:
            continue
        d = max(abs(bb.Min.X), abs(bb.Min.Y), abs(bb.Min.Z), abs(bb.Max.X), abs(bb.Max.Y), abs(bb.Max.Z))
        far.append((d * 0.3048, e.Id, e.Category.Name))
    except Exception:
        pass
far.sort(key=lambda r: -r[0])
out('Farthest model elements (meters from internal origin):')
for d, i, c in far[:10]:
    out('  %12.1f m  id %s [%s]' % (d, i, c))
out('Elements beyond 1 km: %d' % sum(1 for r in far if r[0] > 1000))

# ---------- groups detail ----------
out('')
out('[GROUPS DETAIL]')
grps = list(fec().OfClass(Group))
gused = collections.Counter(safe(lambda: g.GetTypeId().ToString(), '?') for g in grps)
out('Group types:  kind | placed | name')
for t in fec().OfClass(GroupType):
    out('  %-26s %4d  %s' % (safe(lambda: t.Category.Name, '?')[:26], gused[t.Id.ToString()], safe(lambda: t.Name, '?')))
out('Placed groups:  id | kind | members | parent group | view | name')
for g in grps:
    par = safe(lambda: '' if g.GroupId == ElementId.InvalidElementId else 'in %s' % g.GroupId, '')
    vw = safe(lambda: '' if g.OwnerViewId == ElementId.InvalidElementId else doc.GetElement(g.OwnerViewId).Name, '')
    out('  %-10s %-24s %4s  %-12s %-25s %s' % (g.Id, safe(lambda: g.Category.Name, '?')[:24], safe(lambda: g.GetMemberIds().Count, '?'), par, vw[:25], safe(lambda: g.Name, '?')))

out('')
out('Finished in %.1f s' % (time.time() - t0))

text = '\r\n'.join(L)
desk = System.Environment.GetFolderPath(System.Environment.SpecialFolder.Desktop)
safe_title = ''.join(ch for ch in doc.Title if ch not in '\\/:*?"<>|')
path = os.path.join(desk, 'Diagnostico_' + safe_title + '.txt')
with open(path, 'w', encoding='utf-8') as fh:
    fh.write(text)
OUT = 'Report saved to: ' + path
