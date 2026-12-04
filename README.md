# In-process Stock

A FreeCAD add-on for the CAM workbench that makes a clean solid of the stock left after a job, or
after one of its operations, so that a later job (the next setup) can start from it. It adds an
**In-process stock from previous job** choice to the Job editor's stock list, and an
**In-process Stock** button.

![The stock left after a roughing job (adaptive pocket and drilled holes), with its properties](docs/images/stock.png)

## Use

### From the Job editor

In the later job: **Job > Setup > Stock > In-process stock from previous job**. In **From**, pick
the job to start from (all its active operations), or "*job*, up to *operation*" (that operation
and the active ones above it). The job just before this one in the document is picked first.

![A finishing job whose stock is the stock left by the roughing job](docs/images/job-stock.png)

The job's stock becomes a solid "Stock after ...": the one already made for that job or
operation, or a new one (hidden, since the job shows its own copy). Jobs whose stock already
comes from this job are not offered. Cancel undoes it all.

### With the button

1. Select a CAM **Job** or an **operation**.
2. Press **In-process Stock** (CAM toolbar, next to the simulators, or the CAM menu).

   ![The In-process Stock button in the CAM toolbar, with its tooltip](docs/images/button.png)

3. A solid "Stock after ..." appears. Use it in a job with the choice above, or with **Use
   existing solid**.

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

Don't use the solid as the stock of the job it was made from: that is a circular dependency (the
Job editor's choice never offers it).

The stock stays on the part. When both jobs use the same part and the later job has it somewhere
else, or turned over for its second setup (Job > Setup > Origin & Alignment, Transform), the
stock is placed the same way. After moving or turning the model again, press **Refresh**.

## Requirements

- FreeCAD 26.3.
- The Python package shapely, which FreeCAD ships (it comes with BIM's IfcOpenShell).

## Tests

```sh
tests/run_tests.sh [FreeCADCmd]               # headless model tests
tests/run_gui_test.sh <test document> [FreeCAD]   # button, restore, Job editor (needs xvfb-run)
```

Both run on a throwaway FreeCAD profile. `run_tests.sh` prints the test document for the GUI
test.

`docs/make_screenshots.sh [FreeCAD]` remakes the screenshots above (needs xvfb-run; `SHOW=1` runs it
on your screen instead). It keeps them at most 720 px wide, so the Addon Manager shows them
unscaled.

## License

LGPL-2.1-or-later, the same as FreeCAD.
