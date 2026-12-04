# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI check: the button is in the CAM workbench, saved objects restore, the
command makes a stock the Job dialog offers, and the Job editor's "In-process stock
from previous job" choice works. Run with tests/run_gui_test.sh after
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

    job_editor(doc)


def ips_objects(doc):
    from inprocess_stock import feature

    return [o for o in doc.Objects if isinstance(getattr(o, "Proxy", None), feature.InProcessStock)]


def open_editor(job, tries=5):
    """The job's editor, opened again when it comes up broken: FreeCAD 26.3's Job editor now
    and then gets stale Qt objects when opened repeatedly ("Job.ERROR: 'QWidget' object has
    no attribute 'setModel'"), with or without this add-on."""
    import FreeCADGui
    from PySide import QtGui

    for _ in range(tries):
        FreeCADGui.ActiveDocument.setEdit(job, 0)
        QtGui.QApplication.processEvents()
        panel = job.ViewObject.Proxy.taskPanel
        frame = panel.form.findChild(QtGui.QFrame, "stockInProcess")
        if frame is not None and all(op.model is not None for op in panel.setupOps.ops):
            return panel
        LOG.write("    (the Job editor came up broken: opened again)\n")
        panel.reject()
        QtGui.QApplication.processEvents()
    raise RuntimeError("the Job editor came up broken %d times" % tries)


def job_editor(doc):
    """The Job editor's "In-process stock from previous job" choice."""
    import FreeCAD
    import Part
    import FreeCADGui
    import Path.Main.Gui.Job as JobGui
    from PySide import QtGui

    from inprocess_stock import job_editor as je

    for o in doc.Objects:
        if o.ViewObject:
            o.ViewObject.Visibility = False
    job, job2 = doc.getObject("Job"), doc.getObject("Job2")
    for j in (job, job2):  # saved headless: give them the view provider a GUI-made job has
        if not isinstance(j.ViewObject.Proxy, JobGui.ViewProvider):
            vp = JobGui.ViewProvider(j.ViewObject)
            j.ViewObject.Proxy = vp
            j.ViewObject.addExtension("Gui::ViewProviderGroupExtensionPython")
            if getattr(vp, "vobj", None) is None:
                vp.attach(j.ViewObject)
            vp.deleteOnReject = False  # else Cancel deletes the job, as for a new one
    job3 = JobGui.Create([doc.getObject("Block")], openTaskPanel=False)
    jobs_before = [o.Name for o in doc.Objects if o.Name.startswith("Job")]
    job3.Label = "Job3"
    doc.recompute()
    stock3 = job3.Stock.Shape.Volume

    # Job2's stock is a clone of an In-process Stock of Job: the editor shows it that way
    panel = open_editor(job2)
    form = panel.form
    index = form.stock.findText(je.TEXT)
    check("Job editor offers the choice", index == 4, str([form.stock.itemText(i) for i in range(form.stock.count())]))
    frame = form.findChild(QtGui.QFrame, "stockInProcess")
    combo = form.findChild(QtGui.QComboBox, "stockInProcessSource")
    check(
        "a job whose stock is an In-process Stock opens on it",
        form.stock.currentIndex() == index and frame.isVisible() and combo.currentData() == job,
        "%d %s %s" % (form.stock.currentIndex(), frame.isVisible(), combo.currentText()),
    )
    offered = [combo.itemText(i) for i in range(combo.count())]
    check("other jobs are offered", any(t.startswith("Job3") for t in offered), str(offered))
    panel.reject()
    QtGui.QApplication.processEvents()

    # picking the choice on a new job makes the stock after the previous job (Job2)
    before = set(o.Name for o in ips_objects(doc))
    panel = open_editor(job3)
    form = panel.form
    frame = form.findChild(QtGui.QFrame, "stockInProcess")
    combo = form.findChild(QtGui.QComboBox, "stockInProcessSource")
    status = form.findChild(QtGui.QLabel, "stockInProcessStatus")
    check("hidden until chosen", not frame.isVisible() and form.stock.currentIndex() != index)
    form.stock.setCurrentIndex(index)
    QtGui.QApplication.processEvents()
    ips = je.in_process_stock(job3.Stock)
    made = [o for o in ips_objects(doc) if o.Name not in before]
    check("choosing it makes the stock after the previous job", ips is not None and ips.Source == job2 and len(made) == 1, combo.currentText())
    check("its frame shows, FreeCAD's stock editors hide", frame.isVisible() and not form.stockFromBase.isVisible() and not form.stockFromExisting.isVisible())
    check(
        "the job's stock is that solid, less than a fresh stock",
        job3.Stock.Shape.isValid() and 0 < job3.Stock.Shape.Volume < stock3 - 1000,
        "%.0f < %.0f mm3" % (job3.Stock.Shape.Volume, stock3),
    )
    check("the new In-process Stock is hidden, the job's stock shown", made and not made[0].ViewObject.Visibility and job3.Stock.ViewObject.Visibility)
    check("no message when all is well", status.isHidden() and not status.text(), status.text())

    # another source that already has an In-process Stock reuses it
    existing = je.find_existing(job)
    combo.setCurrentIndex(combo.findData(job))
    QtGui.QApplication.processEvents()
    check(
        "a source with an In-process Stock reuses it",
        existing is not None and je.in_process_stock(job3.Stock) == existing and len(ips_objects(doc)) == len(before) + 1,
        existing.Label if existing else "",
    )
    form.stock.setCurrentIndex(index)  # stays on the choice
    form.findChild(QtGui.QWidget, "stockGroup").grab().save(os.path.join(OUT, "gui_job_stock.png"))
    form.stock.showPopup()
    QtGui.QApplication.processEvents()
    form.stock.view().window().grab().save(os.path.join(OUT, "gui_job_stock_list.png"))
    form.stock.hidePopup()

    # Cancel undoes it all
    panel.reject()
    QtGui.QApplication.processEvents()
    check(
        "Cancel restores the stock and removes what it made",
        je.in_process_stock(job3.Stock) is None and set(o.Name for o in ips_objects(doc)) == before and abs(job3.Stock.Shape.Volume - stock3) < 1e-6,
        "%s %d" % (job3.Stock.Label, len(ips_objects(doc))),
    )

    # OK keeps it, and the editor opens on it again
    panel = open_editor(job3)
    panel.form.stock.setCurrentIndex(index)
    QtGui.QApplication.processEvents()
    panel.accept()
    QtGui.QApplication.processEvents()
    ips = je.in_process_stock(job3.Stock)
    check("OK keeps it", ips is not None and ips.Source == job2)
    panel = open_editor(job3)
    form = panel.form
    combo = form.findChild(QtGui.QComboBox, "stockInProcessSource")
    check("reopened on the choice and its source", form.stock.currentIndex() == index and combo.currentData() == job2, combo.currentText())
    for o in doc.Objects:
        if o.ViewObject:
            o.ViewObject.Visibility = o in (job3.Stock, job3.Model.Group[0])
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    view.fitAll()
    for _ in range(5):
        QtGui.QApplication.processEvents()
    FreeCADGui.getMainWindow().grab().save(os.path.join(OUT, "gui_job_editor.png"))
    panel.reject()
    QtGui.QApplication.processEvents()

    check("no job lost on the way", [o.Name for o in doc.Objects if o.Name.startswith("Job")] == jobs_before)

    # the stock stays on the part: Job4 models Job2's part, turned over for a second setup
    import Draft

    job4 = JobGui.Create([doc.getObject("Block001")], openTaskPanel=False)
    job4.Label = "Job4"
    doc.recompute()
    part4 = job4.Model.Group[0]
    Draft.rotate(part4, 180, part4.Shape.BoundBox.Center, FreeCAD.Vector(1, 0, 0))
    doc.recompute()
    top, bottom = FreeCAD.Vector(50, 40, 25), FreeCAD.Vector(50, 40, 5)  # in the pocket, and below it

    def cut_at(p):
        return not job4.Stock.Shape.isInside(p, 1e-6, True)

    panel = open_editor(job4)
    form = panel.form
    combo = form.findChild(QtGui.QComboBox, "stockInProcessSource")
    status = form.findChild(QtGui.QLabel, "stockInProcessStatus")
    form.stock.setCurrentIndex(index)
    QtGui.QApplication.processEvents()
    first = je.in_process_stock(job4.Stock)
    check("the previous job is picked first", first is not None and first.Source == job3, combo.currentText())

    # a source that cannot be modelled: said under the choice, nothing left behind
    from inprocess_stock import model

    def fail(*args, **kwargs):
        raise ValueError("test failure")

    real, model.remaining_stock = model.remaining_stock, fail
    count = len(ips_objects(doc))
    combo.setCurrentIndex(combo.findData(doc.getObject("Drill")))
    QtGui.QApplication.processEvents()
    check(
        "a failure is said, the stock kept, nothing left behind",
        "test failure" in status.text() and not status.isHidden() and je.in_process_stock(job4.Stock) == first and len(ips_objects(doc)) == count,
        status.text(),
    )
    def fail_drill(source, *args, **kwargs):  # only the picked source fails: the job's own recomputes
        return fail() if source.Name == "Drill" else real(source, *args, **kwargs)

    model.remaining_stock = fail_drill
    form.refreshStock.click()  # Refresh with a failed source picked: the editor shows the job's own again
    QtGui.QApplication.processEvents()
    model.remaining_stock = fail
    check(
        "after Refresh the picker shows the job's own source, not the failed one",
        combo.currentData() == job3 and je.in_process_stock(job4.Stock) == first and status.isHidden(),
        "%s / %s" % (combo.currentText(), status.text()),
    )
    combo.setCurrentIndex(combo.findData(doc.getObject("Drill")))  # failed again, for what follows
    QtGui.QApplication.processEvents()
    combo.setCurrentIndex(combo.findData(job3))  # back to the job's own source
    QtGui.QApplication.processEvents()
    check("back on the job's own source, the message goes", status.isHidden() and je.in_process_stock(job4.Stock) == first, status.text())

    # an existing In-process Stock that no longer recomputes is not used
    pocket = doc.getObject("Pocket")
    broken = je.find_existing(pocket)
    broken.touch()
    doc.recompute()
    combo.setCurrentIndex(combo.findData(pocket))
    QtGui.QApplication.processEvents()
    check(
        "a failing existing stock is refused, the stock kept",
        broken is not None and "test failure" in status.text() and je.in_process_stock(job4.Stock) == first,
        status.text(),
    )
    model.remaining_stock = real
    broken.touch()
    doc.recompute()

    combo.setCurrentIndex(combo.findData(job2))  # Job2 models the same part
    QtGui.QApplication.processEvents()
    ips = je.in_process_stock(job4.Stock)
    check(
        "turned-over part: the stock turns with it",
        ips is not None and ips.Source == job2 and cut_at(bottom) and not cut_at(top),
        "pocket at the bottom %s, top %s" % (cut_at(bottom), cut_at(top)),
    )
    Draft.rotate(part4, 180, part4.Shape.BoundBox.Center, FreeCAD.Vector(1, 0, 0))  # back
    doc.recompute()
    form.refreshStock.click()
    QtGui.QApplication.processEvents()
    check("Refresh puts it back on the part", cut_at(top) and not cut_at(bottom), "top %s, bottom %s" % (cut_at(top), cut_at(bottom)))

    # Refresh when the stock no longer recomputes: said, not hidden
    real, model.remaining_stock = model.remaining_stock, fail
    form.refreshStock.click()
    QtGui.QApplication.processEvents()
    model.remaining_stock = real
    check("a failing Refresh is said", "test failure" in status.text() and not status.isHidden(), status.text())
    form.refreshStock.click()
    QtGui.QApplication.processEvents()
    check("a working Refresh clears it", status.isHidden() and cut_at(top), status.text())

    # Refresh when the operations leave nothing: said, and the job keeps its solid
    def empty(*args, **kwargs):
        return model.Result(Part.Compound([]), [], 0.0, 0.0)

    feature_before = je.in_process_stock(job4.Stock).Shape.Volume
    stock_before = job4.Stock.Shape.Volume
    real, model.remaining_stock = model.remaining_stock, empty
    form.refreshStock.click()
    QtGui.QApplication.processEvents()
    model.remaining_stock = real
    kept = je.in_process_stock(job4.Stock).Shape
    check(
        "an empty result is refused, the solid and the job's stock kept",
        "no stock solid" in status.text() and kept.Solids and abs(kept.Volume - feature_before) < 1e-6
        and job4.Stock.Shape.Solids and abs(job4.Stock.Shape.Volume - stock_before) < 1e-6 and cut_at(top),
        status.text(),
    )
    form.refreshStock.click()
    QtGui.QApplication.processEvents()

    # an In-process Stock whose Source was cleared: said, not hidden behind its old shape
    attached = je.in_process_stock(job4.Stock)
    source = attached.Source
    attached.Source = None
    form.refreshStock.click()
    QtGui.QApplication.processEvents()
    check("a cleared Source is said", "has no Source" in status.text() and not status.isHidden(), status.text())
    attached.Source = source
    form.refreshStock.click()
    QtGui.QApplication.processEvents()
    check("Source back, message gone", status.isHidden(), status.text())
    panel.accept()  # kept: Job4 now depends on Job too
    QtGui.QApplication.processEvents()

    # Job: every other job's stock comes from it, so nothing to offer
    panel = open_editor(job)
    item = panel.form.stock.model().item(index)
    check("no source: the choice is greyed out", item is not None and not item.isEnabled(), panel.form.stock.itemData(index, 3) or "")
    panel.reject()
    QtGui.QApplication.processEvents()


try:
    main()
except Exception:
    LOG.write(traceback.format_exc())
    RESULTS.append(False)
LOG.write("%d pass, %d fail\n" % (sum(RESULTS), len(RESULTS) - sum(RESULTS)))
LOG.close()
os._exit(0)
