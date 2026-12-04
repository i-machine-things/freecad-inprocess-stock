# SPDX-License-Identifier: LGPL-2.1-or-later
"""A Stock choice in the Job editor (Setup tab): "In-process stock from previous job".

The job's stock becomes the stock left after another job, or after one of its
operations: an In-process Stock solid of that job, made on the spot (or reused when
one already exists), and used the way "Use existing solid" uses a solid.

FreeCAD's Job editor has no way to add a stock choice, so this module wraps two of its
TaskPanel methods when Path.Main.Gui.Job is imported. A job whose stock is not an
In-process Stock goes through FreeCAD's own code unchanged.
"""

import importlib.abc
import sys

import FreeCAD

MODULE = "Path.Main.Gui.Job"
TEXT = "In-process stock from previous job"
TOOLTIP = (
    "The stock left after another job, or after one of its operations.\n"
    "It is an In-process Stock solid of that job, and updates when that job changes."
)
NO_SOURCE = "Needs another job in this document (one whose stock does not come from this job)"
MARK = "_inprocess_stock_original"


# --------------------------------------------------------------------------- what to offer


def in_process_stock(stock):
    """The In-process Stock a job's stock is a clone of, or None."""
    from . import feature

    base = (getattr(stock, "Objects", None) or [None])[0]
    return base if isinstance(getattr(base, "Proxy", None), feature.InProcessStock) else None


def sources(job):
    """[(text, job or operation)]: what this job's stock can come from. Jobs whose own
    stock depends on this job are left out (the stock would depend on itself)."""
    from . import model

    found = []
    for other in job.Document.Objects:
        if other == job or not model.is_job(other) or job in other.OutListRecursive:
            continue
        found.append(("%s (all operations)" % other.Label, other))
        for op in other.Operations.Group:
            found.append(("%s, up to %s" % (other.Label, op.Label), op))
    return found


def default_source(job, found):
    """The job just before this one in the document, else the first one offered."""
    from . import model

    jobs = [s for _, s in found if model.is_job(s)]
    before = [o for o in job.Document.Objects[: job.Document.Objects.index(job)] if o in jobs]
    return before[-1] if before else (jobs[0] if jobs else None)


def part_motion(job, source):
    """Where this job has the part, relative to where the source's job has it: none unless
    both jobs model the same part and one of them moved or turned it (turned over for a
    second setup, say). The stock left on the part goes where the part goes."""
    from . import model

    def models(j):
        return [((getattr(m, "Objects", None) or [m])[0], m) for m in j.Model.Group]

    other = model.find_job(source)
    theirs = models(other) if other is not None else []
    for base, mine in models(job):
        for their_base, their in theirs:
            if their_base == base:
                return mine.Placement.multiply(their.Placement.inverse())
    return FreeCAD.Placement()


def place(job, ips):
    """Put the job's stock (a clone of `ips`) where the part is in this job."""
    if ips.Source is not None:
        job.Stock.Placement = part_motion(job, ips.Source).multiply(ips.Placement)


def problem(ips):
    """What is wrong with an In-process Stock as a job's stock, or "". FreeCAD keeps the
    last good shape of an object whose recompute failed, so its error is checked too."""
    if ips.Source is None:  # nothing recomputes it: its shape is the last one made
        return "%s has no Source" % ips.Label
    if not ips.isValid():
        return ips.getStatusString()
    if ips.Shape.isNull() or not ips.Shape.Solids:
        return "no solid left"
    return ""


def find_existing(source):
    """An In-process Stock already made for `source`, or None."""
    from . import feature

    for o in source.Document.Objects:
        if isinstance(getattr(o, "Proxy", None), feature.InProcessStock) and o.Source == source:
            return o
    return None


# --------------------------------------------------------------------------- the editor


def _editor_class(m):
    from PySide import QtCore, QtGui

    class InProcessStockEdit(m.StockEdit):
        """Shown for the added Stock choice: which job (or operation) to start from."""

        StockType = m.PathStock.StockType.Unknown

        def __init__(self, obj, form, index, frame, combo, status):
            self.Index = index
            self.frame, self.combo, self.status = frame, combo, status
            self.failed = None  # the source that could not be modelled, not retried by itself
            super().__init__(obj, form, False)

        def editorFrame(self):
            return self.frame

        def setupUi(self, obj):
            self.combo.currentIndexChanged.connect(lambda: self.picked(obj))

        def picked(self, obj):
            self.failed = None
            self.getFields(obj)

        def activate(self, obj, select=False):
            super().activate(obj, select)  # hides FreeCAD's own stock editors
            self.frame.show()

        def refresh(self, obj):
            ips = in_process_stock(obj.Stock)
            if ips is not None:
                ips.touch()
                obj.Document.recompute()
                wrong = problem(ips)
                if not wrong:
                    place(obj, ips)  # the part may have been moved or turned since
                self.say(wrong)

        def setFields(self, obj):
            found = sources(obj)
            ips = in_process_stock(obj.Stock)
            chosen = ips.Source if ips is not None else default_source(obj, found)
            if chosen is not None and chosen not in [s for _, s in found]:
                found.insert(0, (chosen.Label, chosen))
            self.combo.blockSignals(True)
            self.combo.clear()
            for text, source in found:
                self.combo.addItem(text, source)
            self.combo.setCurrentIndex([s for _, s in found].index(chosen) if chosen else -1)
            self.combo.blockSignals(False)
            if ips is not None:
                self.say(problem(ips))
            elif chosen is None:
                self.say(NO_SOURCE + ".")
            else:
                self.getFields(obj)  # like FreeCAD's own choices: picking one makes the stock

        def getFields(self, obj):
            source = self.combo.currentData()
            ips = in_process_stock(obj.Stock)
            if source is None or source == self.failed:
                return
            if ips is not None and ips.Source == source:
                self.say(problem(ips))  # back on the job's own stock: only its own problem
                return
            QtGui.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
            try:
                ips = self.stock_after(source)
            except Exception as e:
                self.failed = source
                self.say("No stock after %s: %s" % (source.Label, e))
                FreeCAD.Console.PrintError("In-process Stock after %s: %s\n" % (source.Label, e))
                return
            finally:
                QtGui.QApplication.restoreOverrideCursor()
            stock = m.PathJob.createResourceClone(obj, ips, "Stock", "Stock")
            stock.ViewObject.Visibility = True
            m.PathStock.SetupStockObject(stock, m.PathStock.StockType.Unknown)
            stock.Proxy.execute(stock)
            self.setStock(obj, stock)
            place(obj, ips)
            self.say("")

        def stock_after(self, source):
            """The In-process Stock after `source`: the one already made, or a new one."""
            from . import feature

            ips = find_existing(source)
            if ips is not None:
                if "Touched" in ips.State:
                    source.Document.recompute()  # up to date first, then checked
                wrong = problem(ips)
                if wrong:
                    raise ValueError(wrong)  # not removed: it may be another job's stock
                return ips
            ips = feature.create(source)
            ips.ViewObject.Visibility = False  # the job's stock shows it
            source.Document.recompute()
            wrong = problem(ips)
            if wrong:
                source.Document.removeObject(ips.Name)
                raise ValueError(wrong)
            return ips

        def say(self, problem):
            """Show a problem under the choice; nothing when all is well."""
            self.status.setText(problem)
            self.status.setVisible(bool(problem))

    return InProcessStockEdit


def _add_to(panel, m):
    """The Stock choice and its frame, on this panel's form."""
    from PySide import QtCore, QtGui

    form = panel.form
    offered = bool(sources(panel.obj))

    frame = QtGui.QFrame()
    frame.setObjectName("stockInProcess")
    grid = QtGui.QGridLayout(frame)
    grid.addWidget(QtGui.QLabel("From"), 0, 0)
    combo = QtGui.QComboBox()
    combo.setObjectName("stockInProcessSource")
    combo.setToolTip("The job, or the last of its operations, whose remaining stock this job starts from")
    combo.setSizePolicy(QtGui.QSizePolicy.Policy.Expanding, QtGui.QSizePolicy.Policy.Fixed)
    grid.addWidget(combo, 0, 1)
    status = QtGui.QLabel()  # problems only
    status.setObjectName("stockInProcessStatus")
    status.setWordWrap(True)
    status.hide()
    grid.addWidget(status, 1, 0, 1, 2)
    grid.setColumnStretch(1, 1)
    layout = form.stockFromExisting.parentWidget().layout()
    layout.insertWidget(layout.indexOf(form.stockFromExisting) + 1, frame)
    frame.hide()

    # the choice only once its frame is in place, so it never shows without working
    index = form.stock.count()
    form.stock.addItem(TEXT)
    form.stock.setItemData(index, TOOLTIP if offered else NO_SOURCE, QtCore.Qt.ItemDataRole.ToolTipRole)
    if not offered:
        item = form.stock.model().item(index)
        if item is not None:
            item.setEnabled(False)

    panel._inProcessStock = None
    panel._inProcessStockUi = (index, frame, combo, status)


def _hook(m):
    def setup(original):
        def setupUi(self, activate):
            try:
                _add_to(self, m)
            except Exception as e:
                FreeCAD.Console.PrintError("In-process Stock: no stock choice in the Job editor: %s\n" % e)
            original(self, activate)

        return setupUi

    def update(original):
        def updateStockEditor(self, index, force=False):
            ui = getattr(self, "_inProcessStockUi", None)
            if ui is None:
                return original(self, index, force)
            mine, frame = ui[0], ui[1]
            if index == mine or (index == -1 and in_process_stock(self.obj.Stock) is not None):
                editor = self._inProcessStock
                if editor is None:
                    editor = self._inProcessStock = _editor_class(m)(self.obj, self.form, *ui)
                elif force:
                    editor.refresh(self.obj)
                self.stockEdit = editor
                editor.activate(self.obj, index == -1)
                return None
            frame.hide()
            return original(self, index, force)

        return updateStockEditor

    _replace(m.TaskPanel, "setupUi", setup)
    _replace(m.TaskPanel, "updateStockEditor", update)


def _replace(owner, name, make):
    function = getattr(owner, name)
    if getattr(function, MARK, None) is not None:
        return  # already wrapped
    new = make(function)
    setattr(new, MARK, function)
    new.__name__, new.__doc__ = function.__name__, function.__doc__
    setattr(owner, name, new)


# --------------------------------------------------------------------------- applying it


def _apply(module):
    try:
        _hook(module)
    except Exception as e:
        FreeCAD.Console.PrintError("In-process Stock: could not extend the Job editor: %s\n" % e)


class _Loader(importlib.abc.Loader):
    """The module's own loader, then the hook."""

    def __init__(self, loader):
        self._loader = loader

    def create_module(self, spec):
        return self._loader.create_module(spec)

    def exec_module(self, module):
        self._loader.exec_module(module)
        _apply(module)

    def __getattr__(self, name):
        return getattr(self._loader, name)


class _Finder(importlib.abc.MetaPathFinder):
    """Finds Path.Main.Gui.Job with the finders after it and wraps its loader. Other
    add-ons hooking modules the same way ask this finder too: while it is resolving the
    module it answers nothing, so the finders don't ask each other for ever."""

    def __init__(self):
        self._busy = False

    def find_spec(self, fullname, path, target=None):
        if fullname != MODULE or self._busy:
            return None
        self._busy = True
        try:
            for finder in sys.meta_path:
                find = getattr(finder, "find_spec", None)
                if finder is self or find is None:
                    continue
                spec = find(fullname, path, target)
                if spec is not None:
                    if spec.loader is not None and hasattr(spec.loader, "exec_module"):
                        spec.loader = _Loader(spec.loader)
                    return spec
            return None
        finally:
            self._busy = False


def install():
    """Extend the Job editor now if CAM's GUI is loaded, else when it is."""
    if MODULE in sys.modules:
        _apply(sys.modules[MODULE])
    elif not any(isinstance(f, _Finder) for f in sys.meta_path):
        sys.meta_path.insert(0, _Finder())
