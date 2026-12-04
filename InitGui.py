# SPDX-License-Identifier: LGPL-2.1-or-later
# In-process Stock: adds its button to the CAM workbench and its stock choice to the Job
# editor. Importing the package here also lets FreeCAD restore saved In-process Stock objects.

import inprocess_stock.command
import inprocess_stock.job_editor

inprocess_stock.command.register()
inprocess_stock.job_editor.install()
