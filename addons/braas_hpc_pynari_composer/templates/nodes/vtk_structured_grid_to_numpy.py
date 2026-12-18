#####################################################################################################################
# Copyright(C) 2025-2026 IT4Innovations National Supercomputing Center, VSB - Technical University of Ostrava
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
#
#####################################################################################################################
import numpy as np

# --- template start ---
def vtk_structured_grid_to_numpy(grid):
    """Numpy arrays of a vtkStructuredGrid: (points, dimensions, scalars);
    scalars are None when the point data has none"""
    from vtk.util.numpy_support import vtk_to_numpy
    points = vtk_to_numpy(grid.GetPoints().GetData()).astype(np.float32)
    # (GetDimensions() without an argument is not wrapped in recent VTK versions)
    dims = [0, 0, 0]
    grid.GetDimensions(dims)
    dimensions = np.array(dims, dtype=np.int32)
    if grid.GetPointData().GetScalars():
        scalars = vtk_to_numpy(grid.GetPointData().GetScalars()).astype(np.float32)
    else:
        scalars = None
    return points, dimensions, scalars
