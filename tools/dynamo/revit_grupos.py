# Lists every group in the model (read-only). Writes Grupos_<project>.txt to the Desktop.
import os
import collections
import clr
import System
clr.AddReference('RevitAPI')
clr.AddReference('RevitServices')
from Autodesk.Revit.DB import FilteredElementCollector, Group, GroupType, ElementId
from RevitServices.Persistence import DocumentManager

doc = DocumentManager.Instance.CurrentDBDocument
L = []
def out(s=''):
    L.append(str(s))

def nm(e):
    try:
        return e.Name
    except Exception:
        return '?'

groups = list(FilteredElementCollector(doc).OfClass(Group))
types = list(FilteredElementCollector(doc).OfClass(GroupType))
out('GROUPS - ' + doc.Title)
out('Group types: %d   Placed groups: %d' % (len(types), len(groups)))
out('')

used = collections.Counter(g.GetTypeId() for g in groups)
out('[GROUP TYPES]  kind | placed | name')
for t in sorted(types, key=lambda t: -used[t.Id]):
    kind = '?'
    try:
        kind = t.Category.Name
    except Exception:
        pass
    out('  %-28s %4d  %s' % (kind[:28], used[t.Id], nm(t)))

out('')
out('[PLACED GROUPS]  id | kind | members | nested-in | view | name')
for g in groups:
    try:
        kind = g.Category.Name
    except Exception:
        kind = '?'
    try:
        n = g.GetMemberIds().Count
    except Exception:
        n = -1
    parent = ''
    try:
        if g.GroupId != ElementId.InvalidElementId:
            parent = 'inside group %s' % g.GroupId
    except Exception:
        pass
    view = ''
    try:
        if g.OwnerViewId != ElementId.InvalidElementId:
            view = nm(doc.GetElement(g.OwnerViewId))
    except Exception:
        pass
    out('  %-10s %-26s %5d  %-22s %-25s %s' % (g.Id, kind[:26], n, parent, view[:25], nm(g)))

desk = System.Environment.GetFolderPath(System.Environment.SpecialFolder.Desktop)
title = ''.join(ch for ch in doc.Title if ch not in '\\/:*?"<>|')
path = os.path.join(desk, 'Grupos_' + title + '.txt')
with open(path, 'w', encoding='utf-8') as fh:
    fh.write('\r\n'.join(L))
OUT = 'Saved: ' + path
