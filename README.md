# In-process Stock

A FreeCAD add-on that puts an **In-process Stock** button in the CAM workbench. It makes a clean
solid of the stock left after a job, or after one of its operations, so that a later job can
start from it.

![The stock left after a roughing job (adaptive pocket and drilled holes), with its properties](docs/images/stock.png)

## Use

1. Select a CAM **Job** (all its active operations) or an **operation** (that operation and the
   active ones above it).
2. Press **In-process Stock** (CAM toolbar, next to the simulators, or the CAM menu).

   ![The In-process Stock button in the CAM toolbar, with its tooltip](docs/images/button.png)

3. A solid "Stock after ..." appears. In the next job: **Job > Setup > Stock > Use existing
   solid**, and pick it.

   ![A finishing job using "Stock after Roughing" as its stock](docs/images/existing-solid.png)

The solid is parametric: it recomputes when the operations it models change. Its properties:

| Property | Meaning |
|---|---|
| Source | The job, or the last operation to include |
| ZStep | 3D toolpaths: sloped moves are counted on depth levels this far apart (default 0.5 mm) |
| ProfileTolerance | How closely ball, bull-nose, chamfer and drill tips are followed (default 0.05 mm) |
| Operations | What was modelled, per operation (read only) |
| RemovedVolume | Material removed (read only) |

## Which FreeCAD operations use the stock's shape

As of FreeCAD 26.3:

- **Adaptive** uses the stock's shape only with **Model Aware Experiment** turned on. Without
  it, Adaptive only uses the stock's outline (a known FIXME in FreeCAD) and cuts everything
  again.
- Most other operations only take heights from the stock. To skip material that earlier
  operations already removed, put the operations in one job and tick **Use rest machining**
  (Pocket Shape, 3D Pocket, Adaptive).

## How the stock is modelled

A tool removes everything its body passes through. For each operation:

- The toolpath is split into depth levels, and at each level the area the tool sweeps is the
  level's moves buffered by the tool radius (shapely/GEOS).
- The tool body's radius above its tip comes from the tool bit's own solid, so ball, bull-nose,
  chamfer, drill and necked tools all work. Curved tips are stepped into up to 8 bands.
- 2.5D operations are modelled at their exact cutting depths. 3D operations (mostly sloped
  moves) are modelled on a ZStep grid.
- The swept areas are stacked in Z and cut from the job's stock. Round boundaries are fitted
  back to arcs, so tool-radius corners come out as cylinders.

Every approximation leaves material rather than removing it (within 0.01 mm). Rapid moves are
not counted as cutting, and gaps under 0.05 mm between neighbouring passes count as cut.

Not modelled: tool holders, simultaneous 4/5-axis moves and incremental (G91) toolpaths. Tilted
work planes (3+2) are modelled along each operation's tool axis.

Don't use the solid as the stock of the job it was made from: that is a circular dependency.

## Requirements

- FreeCAD 26.3.
- The Python package shapely, which FreeCAD ships (it comes with BIM's IfcOpenShell).

## Tests

```sh
tests/run_tests.sh [FreeCADCmd]               # headless model tests
tests/run_gui_test.sh <test document> [FreeCAD]   # button, restore, Job dialog (needs xvfb-run)
```

Both run on a throwaway FreeCAD profile. `run_tests.sh` prints the test document for the GUI
test.

`docs/make_screenshots.sh [FreeCAD]` remakes the screenshots above (needs xvfb-run; `SHOW=1` runs it
on your screen instead). It keeps them at most 720 px wide, so the Addon Manager shows them
unscaled.

## License

LGPL-2.1-or-later, the same as FreeCAD.
