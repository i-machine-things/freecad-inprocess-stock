# SPDX-License-Identifier: LGPL-2.1-or-later
"""Makes the README screenshots in FreeCAD 26.3. Run with docs/make_screenshots.sh."""

import math
import os
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore, QtGui

IMAGES = os.environ["IMAGES"]
LOG = open(os.path.join(IMAGES, "make_screenshots.log"), "w")


def settle(n=10):
    """Process events for n * 50 ms: the tree, the 3D view and Draft update on timers."""
    for _ in range(n):
        QtGui.QApplication.processEvents()
        time.sleep(0.05)
    QtGui.QApplication.processEvents()


def faces(obj, test):
    return ["Face%d" % (i + 1) for i, f in enumerate(obj.Shape.Faces) if test(f)]


def floor(f):
    bb = f.BoundBox
    return isinstance(f.Surface, Part.Plane) and abs(bb.ZMin - 20) < 1e-6 and bb.ZLength < 1e-6 and f.Area < 2500


def hole(f):
    return isinstance(f.Surface, Part.Cylinder) and abs(f.Surface.Radius - 2.5) < 1e-6


def job_for(doc, label):
    import Path.Main.Gui.Job as PathJobGui

    part = doc.getObject("Part")
    job = PathJobGui.Create([part], openTaskPanel=False)
    job.Label = label
    for e in ("ExtXneg", "ExtXpos", "ExtYneg", "ExtYpos", "ExtZneg", "ExtZpos"):
        setattr(job.Stock, e, 0)
    doc.recompute()
    return job, job.Model.Group[0]


def controller(doc, job, bit, nr):
    import Path.Main.Job as PathJob
    import Path.Tool.Controller as PathToolController
    from Path.Tool.toolbit import ToolBit

    bits = os.path.join(os.path.dirname(PathJob.__file__), "..", "..", "Tools", "Bit")
    tool = ToolBit.from_file(os.path.join(bits, bit + ".fctb")).attach_to_doc(doc)
    tc = PathToolController.Create("TC: " + tool.Label, tool=tool, toolNumber=nr)
    job.Proxy.addToolController(tc)
    return tc


def build(doc):
    import Path.Main.Job as PathJob
    import Path.Main.Stock as PathStock
    import Path.Op.Adaptive as PathAdaptive
    import Path.Op.Drilling as PathDrilling

    shape = Part.makeBox(100, 80, 30).cut(Part.makeBox(60, 40, 10, FreeCAD.Vector(20, 20, 20)))
    for x, y in ((10, 10), (90, 10), (10, 70), (90, 70)):
        shape = shape.cut(Part.makeCylinder(2.5, 15, FreeCAD.Vector(x, y, 15)))
    part = doc.addObject("Part::Feature", "Part")
    part.Shape = shape.removeSplitter()
    doc.recompute()

    rough, model = job_for(doc, "Roughing")
    ad = PathAdaptive.Create("Adaptive", parentJob=rough)
    ad.Base = [(model, faces(model, floor))]
    ad.ToolController = controller(doc, rough, "5mm_Endmill", 1)
    drill = PathDrilling.Create("Drilling", parentJob=rough)
    drill.Base = [(model, faces(model, hole))]
    drill.ToolController = controller(doc, rough, "5mm_Drill", 2)
    doc.recompute()

    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(rough)
    FreeCADGui.runCommand("InProcessStock_Create")
    stock = [o for o in doc.Objects if o.Name.startswith("InProcessStock")][0]

    finish, model2 = job_for(doc, "Finishing")
    clone = PathJob.createResourceClone(finish, stock, "Stock", "Stock")
    PathStock.SetupStockObject(clone, PathStock.StockType.Unknown)
    old = finish.Stock
    finish.Stock = clone
    doc.removeObject(old.Name)
    rest = PathAdaptive.Create("Adaptive", parentJob=finish)
    rest.Base = [(model2, faces(model2, floor))]
    rest.ToolController = controller(doc, finish, "3.175mm_Endmill", 3)
    rest.ModelAwareExperiment = True
    doc.recompute()
    return rough, finish, stock


def frame(view, shift=0.0):
    """Isometric, fitted with some margin, the model moved left by `shift` of the view."""
    from pivy import coin

    view.viewIsometric()
    view.fitAll()
    settle(20)
    cam = view.getCameraNode()
    rot = cam.orientation.getValue()
    if cam.getTypeId().getName() == "OrthographicCamera":
        cam.height.setValue(cam.height.getValue() * 1.15)
        height = cam.height.getValue()
    else:  # perspective: step back
        dist = cam.focalDistance.getValue()
        cam.position.setValue(cam.position.getValue() + rot.multVec(coin.SbVec3f(0, 0, 1)) * (0.15 * dist))
        cam.focalDistance.setValue(dist * 1.15)
        height = 2 * cam.focalDistance.getValue() * math.tan(cam.heightAngle.getValue() / 2)
    width = height * view.getSize()[0] / view.getSize()[1]
    cam.position.setValue(cam.position.getValue() + rot.multVec(coin.SbVec3f(1, 0, 0)) * (shift * width))
    settle(20)


def show_only(doc, keep):
    for o in doc.Objects:
        if o.ViewObject:
            o.ViewObject.Visibility = o in keep


def main():
    view_prefs = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/View")
    view_prefs.SetBool("UseNavigationAnimations", False)
    view_prefs.SetBool("EnableSelection", False)  # properties shown, no 3D highlight
    mw = FreeCADGui.getMainWindow()
    mw.resize(1400, 860)
    for dock in mw.findChildren(QtGui.QDockWidget):
        if dock.objectName() in ("Report view", "Python console", "Selection view"):
            dock.hide()
    FreeCADGui.activateWorkbench("CAMWorkbench")
    doc = FreeCAD.newDocument("Example")
    settle()
    rough, finish, stock = build(doc)

    # 1. the button and its tooltip: the toolbar strip with the tooltip painted on
    tb = [t for t in mw.findChildren(QtGui.QToolBar) if t.objectName() == "Tool Commands"][0]
    action = [a for a in tb.actions() if a.text() == "In-process Stock"][0]
    button = tb.widgetForAction(action)
    corner = button.mapToGlobal(QtCore.QPoint(button.width() // 2, button.height()))
    QtGui.QToolTip.showText(corner + QtCore.QPoint(4, 4), action.toolTip(), button)
    for _ in range(20):  # no waiting: the tip hides again once the pointer is checked
        QtGui.QApplication.processEvents()
    tips = [
        w for w in QtGui.QApplication.topLevelWidgets()
        if w.metaObject().className() == "QTipLabel" and w.isVisible()
    ]
    if not tips:
        raise RuntimeError("the button's tooltip did not show")
    origin = tb.mapTo(mw, QtCore.QPoint(0, 0))
    strip = QtCore.QRect(origin.x() - 4, origin.y() - 4, 520, 44)
    tip = tips[0].grab()
    height = strip.height() + tip.height() + 8
    out = QtGui.QPixmap(strip.width(), height)
    out.fill(mw.palette().color(QtGui.QPalette.Window))
    painter = QtGui.QPainter(out)
    painter.drawPixmap(0, 0, mw.grab(strip))
    at = mw.mapFromGlobal(tips[0].mapToGlobal(QtCore.QPoint(0, 0)))
    painter.drawPixmap(at.x() - strip.x(), strip.height() + 2, tip)
    painter.end()
    out.save(os.path.join(IMAGES, "button.png"))
    QtGui.QToolTip.hideText()

    # 2. the stock after the roughing job, with its properties
    show_only(doc, [stock])
    settle(20)  # Draft selects its clones after a delay: let that happen first
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(stock)
    view = FreeCADGui.ActiveDocument.ActiveView
    frame(view)
    mw.grab().save(os.path.join(IMAGES, "stock.png"))
    FreeCADGui.Selection.clearSelection()

    # 3. a later job using it: Job > Setup > Stock > Use existing solid
    stock.ViewObject.Visibility = False  # the job shows its own copy
    FreeCADGui.ActiveDocument.setEdit(finish)
    settle(30)
    frame(view, shift=0.21)  # the task panel floats over the right of the view
    mw.grab().save(os.path.join(IMAGES, "existing-solid.png"))
    LOG.write("done\n")


ok = False
try:
    main()
    ok = True
except Exception:
    LOG.write(traceback.format_exc())
LOG.close()
os._exit(0 if ok else 1)
