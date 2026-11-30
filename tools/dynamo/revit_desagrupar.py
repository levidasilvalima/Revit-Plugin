# UNGROUPS every model/detail group in the open project (nested ones too),
# then deletes the group types left without instances.
# THIS CHANGES THE MODEL - run on a copy. Elements stay where they are.
# Can be undone in Revit with Ctrl+Z (one undo step) before saving.
import clr
clr.AddReference('RevitServices')
from RevitServices.Persistence import DocumentManager
clr.AddReference('RevitAPI')
from Autodesk.Revit.DB import *
import System
import os

# Dynamo's TransactionManager is the normal way; fall back to a plain
# Revit transaction if importing it fails on this machine.
TM = None
try:
    from RevitServices.Transactions import TransactionManager as TM
except Exception:
    TM = None

doc = DocumentManager.Instance.CurrentDBDocument
L = []
def out(s=''):
    L.append(str(s))

def nm(e):
    try:
        return e.Name
    except Exception:
        return '?'

def all_groups():
    return list(FilteredElementCollector(doc).OfClass(Group))

before_groups = len(all_groups())
before_types = FilteredElementCollector(doc).OfClass(GroupType).GetElementCount()
out('UNGROUP ALL - ' + doc.Title)
out('Transaction mode: ' + ('Dynamo TransactionManager' if TM else 'Revit Transaction'))
out('Before: %d placed groups, %d group types' % (before_groups, before_types))

ungrouped = 0
deleted_types = 0
errors = []
tx = None
if TM:
    TM.Instance.EnsureInTransaction(doc)
else:
    tx = Transaction(doc, 'Desagrupar todos os grupos')
    tx.Start()

try:
    for rnd in range(30):  # nested groups surface as top-level after each pass
        top = [g for g in all_groups() if g.GroupId == ElementId.InvalidElementId]
        if not top:
            break
        top_ids = set(g.Id.ToString() for g in top)  # read before ungrouping
        progress = 0
        for g in top:
            name, gid = nm(g), g.Id
            try:
                g.UngroupMembers()
                ungrouped += 1
                progress += 1
                out('  ungrouped: %s (id %s)' % (name, gid))
            except Exception as ex:
                errors.append('  FAILED: %s (id %s): %s' % (name, gid, ex))
        stuck = [g for g in all_groups() if g.Id.ToString() in top_ids]
        if progress == 0 or stuck:
            # Revit accepted the call but these groups are still there: stop.
            if stuck:
                errors.append('  %d groups could not be ungrouped (Revit kept them):' % len(stuck))
                for g in stuck:
                    errors.append('    id %s  %s' % (g.Id, nm(g)))
            break
    doc.Regenerate()

    used = set(g.GetTypeId().ToString() for g in all_groups())
    for t in list(FilteredElementCollector(doc).OfClass(GroupType)):
        if t.Id.ToString() in used:
            continue
        try:
            doc.Delete(t.Id)
            deleted_types += 1
        except Exception as ex:
            errors.append('  could not delete type %s: %s' % (nm(t), ex))

    if TM:
        TM.Instance.TransactionTaskDone()
    else:
        tx.Commit()
except Exception as ex:
    errors.append('  STOPPED, nothing changed: %s' % ex)
    if tx is not None and tx.HasStarted():
        tx.RollBack()
    elif TM:
        TM.Instance.ForceCloseTransaction()

after_groups = len(all_groups())
after_types = FilteredElementCollector(doc).OfClass(GroupType).GetElementCount()
out('')
out('Ungrouped: %d   Deleted unused group types: %d' % (ungrouped, deleted_types))
out('After: %d placed groups, %d group types' % (after_groups, after_types))
if errors:
    out('')
    out('[PROBLEMS]')
    L.extend(errors)

desk = System.Environment.GetFolderPath(System.Environment.SpecialFolder.Desktop)
title = ''.join(ch for ch in doc.Title if ch not in '\\/:*?"<>|')
path = os.path.join(desk, 'Desagrupar_' + title + '.txt')
with open(path, 'w', encoding='utf-8') as fh:
    fh.write('\r\n'.join(L))
OUT = 'Groups before: %d, after: %d. Log: %s' % (before_groups, after_groups, path)
