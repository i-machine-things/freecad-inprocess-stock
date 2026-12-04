# SPDX-License-Identifier: LGPL-2.1-or-later
"""The In-process Stock document object: a parametric solid of the stock left
after a job's operations. It recomputes when those operations change."""

import FreeCAD

from . import ICON

GROUP = "In-process Stock"


class InProcessStock:
    def __init__(self, obj):
        obj.addProperty(
            "App::PropertyLink",
            "Source",
            GROUP,
            "The job (all its active operations), or the last operation to include",
        )
        obj.addProperty(
            "App::PropertyLinkList",
            "Inputs",
            GROUP,
            "The operations modelled (kept so the stock updates when they change)",
        )
        obj.addProperty(
            "App::PropertyLength",
            "ZStep",
            GROUP,
            "3D toolpaths: sloped moves are counted on depth levels this far apart",
        )
        obj.addProperty(
            "App::PropertyLength",
            "ProfileTolerance",
            GROUP,
            "How closely curved tool tips (ball, bull nose, chamfer, drill point) are followed",
        )
        obj.addProperty(
            "App::PropertyStringList", "Operations", GROUP, "What was modelled, per operation"
        )
        obj.addProperty("App::PropertyVolume", "RemovedVolume", GROUP, "Material removed")
        for prop in ("Inputs", "Operations", "RemovedVolume"):
            obj.setEditorMode(prop, 1)
        obj.ZStep = 0.5
        obj.ProfileTolerance = 0.05
        obj.Proxy = self

    def execute(self, obj):
        from . import model

        if obj.Source is None:
            return
        _, ops = model.operations(obj.Source)
        if list(obj.Inputs) != ops:
            obj.Inputs = ops
        result = model.remaining_stock(obj.Source, obj.ZStep.Value, obj.ProfileTolerance.Value)
        if result.shape.isNull() or not result.shape.Solids:
            # raised, not assigned: FreeCAD keeps the last good solid, so a job using it
            # keeps its stock
            raise ValueError("%s leaves no stock solid" % obj.Source.Label)
        obj.Shape = result.shape
        obj.Operations = result.notes
        obj.RemovedVolume = result.removed
        FreeCAD.Console.PrintLog(
            "In-process Stock %s: %.1f s\n  %s\n"
            % (obj.Label, result.seconds, "\n  ".join(result.notes))
        )

    def onDocumentRestored(self, obj):
        obj.Proxy = self

    def dumps(self):
        return None

    def loads(self, state):
        return None


class ViewProviderInProcessStock:
    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        return ICON

    def dumps(self):
        return None

    def loads(self, state):
        return None


def create(source, label=None):
    """A new In-process Stock object for `source` (a job or an operation)."""
    doc = source.Document
    obj = doc.addObject("Part::FeaturePython", "InProcessStock")
    InProcessStock(obj)
    obj.Source = source
    from . import model

    obj.Inputs = model.operations(source)[1]
    obj.Label = label or "Stock after %s" % source.Label
    if FreeCAD.GuiUp:
        ViewProviderInProcessStock(obj.ViewObject)
        _stock_look(obj)
    return obj


def _stock_look(obj):
    """CAM's own stock look: see-through, so the part and toolpaths show inside it."""
    try:
        from Path.Main.Stock import ApplyStockViewDefaults
    except ImportError:  # older FreeCAD
        obj.ViewObject.Transparency = 85
        return
    ApplyStockViewDefaults(obj)
