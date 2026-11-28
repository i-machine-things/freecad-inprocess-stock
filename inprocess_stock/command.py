# SPDX-License-Identifier: LGPL-2.1-or-later
"""The In-process Stock button in the CAM workbench."""

import FreeCAD
import FreeCADGui

from . import ICON

COMMAND = "InProcessStock_Create"


def _source():
    """The selected job or operation, or the only job in the document."""
    from . import model

    for obj in FreeCADGui.Selection.getSelection():
        if model.find_job(obj) is not None and (model.is_job(obj) or hasattr(obj, "Path")):
            return obj
    doc = FreeCAD.ActiveDocument
    jobs = [o for o in doc.Objects if model.is_job(o)] if doc else []
    return jobs[0] if len(jobs) == 1 else None


class CreateInProcessStock:
    def GetResources(self):
        return {
            "Pixmap": ICON,
            "MenuText": "In-process Stock",
            "ToolTip": (
                "Make a solid of the stock left after the selected job or operation.\n"
                "Use it in a later job: Job > Setup > Stock > Use existing solid."
            ),
        }

    def IsActive(self):
        doc = FreeCAD.ActiveDocument
        return doc is not None and any(
            hasattr(o, "Operations") and hasattr(o, "Stock") for o in doc.Objects
        )

    def Activated(self):
        from PySide import QtCore, QtGui

        from . import feature

        source = _source()
        if source is None:
            QtGui.QMessageBox.information(
                FreeCADGui.getMainWindow(),
                "In-process Stock",
                "Select a CAM job, or the last operation to include.",
            )
            return
        doc = source.Document
        doc.openTransaction("In-process Stock")
        QtGui.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            obj = feature.create(source)
            doc.recompute()
        except Exception as e:
            doc.abortTransaction()
            QtGui.QApplication.restoreOverrideCursor()
            FreeCAD.Console.PrintError("In-process Stock: %s\n" % e)
            QtGui.QMessageBox.warning(FreeCADGui.getMainWindow(), "In-process Stock", str(e))
            return
        QtGui.QApplication.restoreOverrideCursor()
        doc.commitTransaction()
        FreeCAD.Console.PrintMessage(
            "%s: %.0f mm³ removed\n  %s\n"
            % (obj.Label, obj.RemovedVolume.Value, "\n  ".join(obj.Operations))
        )
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(obj)


class _Manipulator:
    """Puts the button in the CAM workbench, next to the simulators
    (CAM_Inspect exists only there, so other workbenches are untouched)."""

    def modifyToolBars(self):
        return [{"insert": COMMAND, "toolItem": "CAM_Inspect"}]

    def modifyMenuBar(self):
        return [{"insert": COMMAND, "menuItem": "CAM_Inspect"}]


def register():
    FreeCADGui.addCommand(COMMAND, CreateInProcessStock())
    if not getattr(FreeCADGui, "_InProcessStockManipulator", None):
        FreeCADGui._InProcessStockManipulator = _Manipulator()
        FreeCADGui.addWorkbenchManipulator(FreeCADGui._InProcessStockManipulator)
