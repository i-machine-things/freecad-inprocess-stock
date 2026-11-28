# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI check: the button is in the CAM workbench, saved objects restore, and the
command makes a stock the Job dialog offers. Run with tests/run_gui_test.sh after
tests/run_tests.sh (it opens the document that run saved)."""

import os
import traceback

OUT = os.environ["OUT"]
LOG = open(os.path.join(OUT, "gui.log"), "w")
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    LOG.write("%s %s %s\n" % ("PASS" if ok else "FAIL", name, detail))
    LOG.flush()


def main():
    import FreeCAD
    import FreeCADGui
    from PySide import QtGui

    FreeCADGui.activateWorkbench("CAMWorkbench")
    QtGui.QApplication.processEvents()
    mw = FreeCADGui.getMainWindow()
    tools = [t for t in mw.findChildren(QtGui.QToolBar) if t.objectName() == "Tool Commands"]
    texts = [a.text() for t in tools for a in t.actions()]
    check("button in the CAM Tool Commands toolbar", "In-process Stock" in texts, str(texts[:6]))
    cam = [m for m in mw.menuBar().findChildren(QtGui.QMenu) if m.title() == "&CAM"]
    mtexts = [a.text() for m in cam for a in m.actions()]
    check("entry in the CAM menu", "In-process Stock" in mtexts)

    doc = FreeCAD.openDocument(os.environ["TEST_DOC"])
    saved = [o for o in doc.Objects if o.Name.startswith("InProcessStock")]
    check("saved objects restore with their proxy", saved and all(o.Proxy is not None for o in saved), str(len(saved)))

    for name, active in (("Pocket", True), ("Drill", True), ("ProfileBall", False), ("Adaptive", False), ("Full", False)):
        doc.getObject(name).Active = active
    doc.recompute()
    job = doc.getObject("Job")
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(job)
    before = set(o.Name for o in doc.Objects)
    FreeCADGui.runCommand("InProcessStock_Create")
    new = [o for o in doc.Objects if o.Name not in before and o.Name.startswith("InProcessStock")]
    check("command creates the stock", len(new) == 1 and new[0].Shape.isValid(), new[0].Label if new else "")
    obj = new[0]
    check("see-through by default, like CAM stock", obj.ViewObject.Transparency >= 50, str(obj.ViewObject.Transparency))
    check("undo entry", "In-process Stock" in (doc.UndoNames or [""])[0], str(doc.UndoNames[:1]))

    import Path.Main.Gui.Job as JobGui

    edit = JobGui.StockFromExistingEdit.__new__(JobGui.StockFromExistingEdit)
    offered = [o.Label for o in edit.candidates(doc.getObject("Job2"))]
    check("offered as Use existing solid in another job", obj.Label in offered, str(offered))

    for o in doc.Objects:
        if o.ViewObject:
            o.ViewObject.Visibility = o is obj
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    view.fitAll()
    for _ in range(5):
        QtGui.QApplication.processEvents()
    mw.grab().save(os.path.join(OUT, "gui_window.png"))
    tb = tools[0]
    tb.grab().save(os.path.join(OUT, "gui_toolbar.png"))


try:
    main()
except Exception:
    LOG.write(traceback.format_exc())
    RESULTS.append(False)
LOG.write("%d pass, %d fail\n" % (sum(RESULTS), len(RESULTS) - sum(RESULTS)))
LOG.close()
os._exit(0)
