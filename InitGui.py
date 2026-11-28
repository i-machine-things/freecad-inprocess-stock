# SPDX-License-Identifier: LGPL-2.1-or-later
# In-process Stock: adds its button to the CAM workbench. Importing the package
# here also lets FreeCAD restore saved In-process Stock objects.

import inprocess_stock.command

inprocess_stock.command.register()
