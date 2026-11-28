# SPDX-License-Identifier: LGPL-2.1-or-later
"""Headless tests for the in-process stock model. Run with tests/run_tests.sh."""

import math
import os
import sys
import time
import traceback

import FreeCAD
import Part

REPO = os.environ["INPROCESS_STOCK_REPO"]
sys.path.insert(0, REPO)

import Path.Main.Job as PathJob  # noqa: E402
import Path.Op.Adaptive as PathAdaptive  # noqa: E402
import Path.Op.Custom as PathCustom  # noqa: E402
import Path.Op.Drilling as PathDrilling  # noqa: E402
import Path.Op.PocketShape as PathPocketShape  # noqa: E402
import Path.Op.Profile as PathProfile  # noqa: E402
import Path.Tool.Controller as PathToolController  # noqa: E402
from Path.Tool.toolbit import ToolBit  # noqa: E402

from inprocess_stock import feature, model  # noqa: E402

BITS = os.path.join(os.path.dirname(PathJob.__file__), "..", "..", "Tools", "Bit")
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print("%s %s %s" % ("PASS" if ok else "FAIL", name, detail), flush=True)


def tc(doc, job, bit, nr):
    tool = ToolBit.from_file(os.path.join(BITS, bit + ".fctb")).attach_to_doc(doc)
    c = PathToolController.Create("TC: " + bit, tool=tool, toolNumber=nr)
    job.Proxy.addToolController(c)
    return c


def part():
    """100 x 80 x 30 block, 60 x 40 x 10 pocket, four 5 mm holes 15 deep."""
    s = Part.makeBox(100, 80, 30)
    s = s.cut(Part.makeBox(60, 40, 10, FreeCAD.Vector(20, 20, 20)))
    for x, y in ((10, 10), (90, 10), (10, 70), (90, 70)):
        s = s.cut(Part.makeCylinder(2.5, 15, FreeCAD.Vector(x, y, 15)))
    return s.removeSplitter()


def faces(obj, test):
    return ["Face%d" % (i + 1) for i, f in enumerate(obj.Shape.Faces) if test(f)]


def is_floor(f, z):
    return isinstance(f.Surface, Part.Plane) and abs(f.BoundBox.ZMin - z) < 1e-6 and f.BoundBox.ZLength < 1e-6 and f.Area < 2500


def new_job(doc, name="Job"):
    m = doc.addObject("Part::Feature", "Block")
    m.Shape = part()
    doc.recompute()
    job = PathJob.Create(name, [m])
    for e in ("ExtXneg", "ExtXpos", "ExtYneg", "ExtYpos", "ExtZneg", "ExtZpos"):
        setattr(job.Stock, e, 0)
    doc.recompute()
    return job, job.Model.Group[0]


def pocket(doc, job, base, c, name="Pocket"):
    op = PathPocketShape.Create(name, parentJob=job)
    op.Base = [(base, faces(base, lambda f: is_floor(f, 20)))]
    op.ToolController = c
    op.StepDown = 2.5
    return op


def valid_stock(name, obj):
    s = obj.Shape
    check(name + " valid", s.isValid(), s.ShapeType)
    check(name + " closed solid", s.ShapeType == "Solid" and s.isClosed() and s.Volume > 0)
    # what the Job's "Use existing solid" list requires (Path.Base.Util.isSolid)
    import Path.Base.Util as PathUtil

    check(name + " offered as existing stock", PathUtil.isSolid(obj))


def main():
    doc = FreeCAD.newDocument("ips")
    job, base = new_job(doc)
    c5 = tc(doc, job, "5mm_Endmill", 1)
    op = pocket(doc, job, base, c5)
    doc.recompute()
    check("pocket has a path", op.Path and len(op.Path.Commands) > 10, str(len(op.Path.Commands)))

    # 1. flat end mill pocket: exact apart from the corners the 5 mm tool can't reach
    t = time.time()
    ips = feature.create(op)
    doc.recompute()
    valid_stock("pocket", ips)
    r = 2.5
    corners = 4 * (r * r - math.pi * r * r / 4) * 10
    expect = 60 * 40 * 10 - corners
    got = ips.RemovedVolume.Value
    check("pocket removed volume", abs(got - expect) / expect < 0.005, "%.1f vs %.1f mm3 (%.1f s)" % (got, expect, time.time() - t))
    check("pocket floor at z=20", abs(ips.Shape.BoundBox.ZMin) < 1e-6 and min(
        f.BoundBox.ZMin for f in ips.Shape.Faces if f.BoundBox.ZLength < 1e-6 and f.BoundBox.ZMin > 1) > 19.999)
    cyl = [f for f in ips.Shape.Faces if isinstance(f.Surface, Part.Cylinder)]
    check("pocket corners are cylinders", len(cyl) >= 4 and all(abs(f.Surface.Radius - 2.5) < 0.03 for f in cyl),
          "%d cylinders, %d faces" % (len(cyl), len(ips.Shape.Faces)))
    print("   ", "\n    ".join(ips.Operations))

    # 2. drilling: cylinders with a stepped 118 deg point, never more than the drill removes
    drill = PathDrilling.Create("Drill", parentJob=job)
    drill.Base = [(base, faces(base, lambda f: isinstance(f.Surface, Part.Cylinder) and abs(f.Surface.Radius - 2.5) < 1e-6))]
    drill.ToolController = tc(doc, job, "5mm_Drill", 2)
    doc.recompute()
    check("drill has a path", drill.Path and len(drill.Path.Commands) > 3, "final depth %s" % drill.FinalDepth)
    ips_j = feature.create(job)
    doc.recompute()
    valid_stock("pocket+drill", ips_j)
    holes = ips_j.RemovedVolume.Value - got
    tip = 2.5 / math.tan(math.radians(59))
    depth = 30 - drill.FinalDepth.Value
    per_hole = math.pi * 2.5**2 * (depth - tip) + math.pi * 2.5**2 * tip / 3
    check("drill removed volume", 0.97 * 4 * per_hole <= holes <= 4 * per_hole * 1.001, "%.1f vs %.1f mm3" % (holes, 4 * per_hole))
    print("   ", "\n    ".join(ips_j.Operations))

    # 3. the stock updates when an operation changes
    before = ips.RemovedVolume.Value
    op.setExpression("FinalDepth", None)
    op.FinalDepth = 25
    doc.recompute()
    zmin = min(c.Parameters["Z"] for c in op.Path.Commands if "Z" in c.Parameters)
    check("pocket op now stops at z=25", abs(zmin - 25) < 1e-3, "lowest Z %.4f, FinalDepth %s" % (zmin, op.FinalDepth))
    after = ips.RemovedVolume.Value
    check("recomputes after the op changes", after < before * 0.6, "%.0f -> %.0f mm3" % (before, after))
    op.FinalDepth = 20
    doc.recompute()

    # 4. ball end mill profile: stepped tip, never more than the tool removes
    cball = tc(doc, job, "6mm_Ball_End", 3)
    prof = PathProfile.Create("ProfileBall", parentJob=job)
    prof.Base = [(base, faces(base, lambda f: is_floor(f, 20)))]
    prof.ToolController = cball
    prof.Side = "Inside"
    prof.StepDown = 10
    doc.recompute()
    ips_b = feature.create(prof)
    doc.recompute()
    valid_stock("ball profile", ips_b)
    bands = model.tool_bands(cball.Tool, 10, 0.05)[0]
    check("ball end mill has several bands", len(bands) > 2, str([(round(h, 2), round(r, 2)) for h, r in bands]))
    print("   ", "\n    ".join(ips_b.Operations))

    # 5. adaptive, then a second job whose stock is the in-process stock: its adaptive
    # with a smaller tool only has the pocket corners left to cut
    ad = PathAdaptive.Create("Adaptive", parentJob=job)
    ad.Base = [(base, faces(base, lambda f: is_floor(f, 20)))]
    ad.ToolController = c5
    ad.StepDown = 5
    for o in (op, drill, prof):
        o.Active = False
    doc.recompute()
    ips_a = feature.create(job, "after adaptive")
    t = time.time()
    doc.recompute()
    valid_stock("adaptive", ips_a)
    removed = ips_a.RemovedVolume.Value
    check("adaptive removed volume", 0.97 * 24000 < removed <= 24000 * 1.0001, "%.1f mm3 (%.1f s)" % (removed, time.time() - t))
    print("   ", "\n    ".join(ips_a.Operations))

    job2, base2 = new_job(doc, "Job2")
    import Path.Main.Stock as PathStock

    clone = PathJob.createResourceClone(job2, ips_a, "Stock", "Stock")
    PathStock.SetupStockObject(clone, PathStock.StockType.Unknown)
    old = job2.Stock
    job2.Stock = clone
    doc.removeObject(old.Name)
    c3 = tc(doc, job2, "3.175mm_Endmill", 4)
    rest = PathAdaptive.Create("Rest", parentJob=job2)
    rest.Base = [(base2, faces(base2, lambda f: is_floor(f, 20)))]
    rest.ToolController = c3
    rest.StepDown = 5
    rest.ModelAwareExperiment = True  # 26.3's default Adaptive only uses the stock outline
    doc.recompute()

    def cut_length(o):
        p, total = None, 0.0
        for cmd in o.Path.Commands:
            q = cmd.Parameters
            if cmd.Name in ("G1", "G01", "G2", "G02", "G3", "G03") and p is not None:
                n = FreeCAD.Vector(q.get("X", p.x), q.get("Y", p.y), q.get("Z", p.z))
                total += (n - p).Length
            if cmd.Name in ("G0", "G00", "G1", "G01", "G2", "G02", "G3", "G03"):
                p = FreeCAD.Vector(q.get("X", p.x if p else 0), q.get("Y", p.y if p else 0), q.get("Z", p.z if p else 0))
        return total

    rest_len = cut_length(rest)
    full = PathAdaptive.Create("Full", parentJob=job)
    full.Base = [(base, faces(base, lambda f: is_floor(f, 20)))]
    full.ToolController = tc(doc, job, "3.175mm_Endmill", 5)
    full.StepDown = 5
    full.ModelAwareExperiment = True
    doc.recompute()
    full_len = cut_length(full)
    rest.ModelAwareExperiment = False
    doc.recompute()
    print("    default Adaptive (outline only) on the in-process stock: %.0f mm" % cut_length(rest))
    check("second job cuts only what is left", 0 < rest_len < 0.25 * full_len, "%.0f mm vs %.0f mm on fresh stock" % (rest_len, full_len))

    # 6. 3D: a flat end mill rasters a 1-in-10 slope (z 30 -> 20 across X). The model
    # counts sloped moves on a ZStep grid at or above their highest point, so it
    # removes a little less than the tool does, never more.
    for o in job.Operations.Group:
        o.Active = False
    slope = PathCustom.Create("Slope", parentJob=job)
    slope.ToolController = c5
    gcode = ["G0 Z35"]
    for y in range(0, 81, 2):
        gcode += ["G0 X-3 Y%d" % y, "G1 Z30.3", "G1 X103 Z19.7", "G0 Z35"]
    slope.Gcode = gcode
    doc.recompute()
    ips_s = feature.create(job, "after slope")
    t = time.time()
    doc.recompute()
    valid_stock("3D slope", ips_s)
    # what the tool really removes: at x the stock is cut down to the lowest point the
    # flat bottom reaches, z(x + 2.5); in the 60 x 40 pocket area nothing is left above 20
    true_removed = 0.0
    n = 2000
    for i in range(n):
        x = (i + 0.5) * 100 / n
        z = max(20.0, min(30.0, 30.0 - (x + 3 + 2.5) * 10.6 / 106 + 0.3))
        true_removed += (30.0 - z) * (100 / n) * 80
    removed = ips_s.RemovedVolume.Value
    check("3D slope: never more than the tool removes", removed <= true_removed * 1.002, "%.0f vs %.0f mm3" % (removed, true_removed))
    check("3D slope: close to it", removed >= true_removed * 0.9, "%.1f%% (%.1f s)" % (100 * removed / true_removed, time.time() - t))
    print("   ", "\n    ".join(ips_s.Operations))

    doc.saveAs(os.path.join(os.environ["OUT"], "inprocess_test.FCStd"))


try:
    main()
except Exception:
    traceback.print_exc()
    check("no exception", False)
fails = [r for r in RESULTS if not r[1]]
print("%d pass, %d fail" % (len(RESULTS) - len(fails), len(fails)), flush=True)
os._exit(1 if fails else 0)
