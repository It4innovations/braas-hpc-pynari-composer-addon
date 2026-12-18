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
def vtk_unstructured_grid_to_numpy(ugrid):
    """Numpy arrays of a vtkUnstructuredGrid: (points, cells, cell_types,
    scalars, cells_indexes, cells_index_first); cells in the legacy layout
    [n, id0, ..., n, id0, ...], scalars are None when the point data has none;
    cells_indexes (the point ids of all cells) and cells_index_first (the
    index of the first point id of each cell) are the layout of the
    Unstructured Field"""
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy
    points = vtk_to_numpy(ugrid.GetPoints().GetData()).astype(np.float32)
    # (vtkCellArray.GetData() is deprecated since VTK 9.6)
    cells_legacy = vtk.vtkIdTypeArray()
    ugrid.GetCells().ExportLegacyFormat(cells_legacy)
    cells = vtk_to_numpy(cells_legacy)
    try:
        cell_types = vtk_to_numpy(ugrid.GetCellTypes())  # VTK >= 9.6 (GetCellTypesArray() is deprecated)
    except TypeError:
        cell_types = vtk_to_numpy(ugrid.GetCellTypesArray())
    if ugrid.GetPointData().GetScalars():
        scalars = vtk_to_numpy(ugrid.GetPointData().GetScalars()).astype(np.float32)
    else:
        scalars = None
    cells_indexes = vtk_to_numpy(ugrid.GetCells().GetConnectivityArray()).astype(np.uint32)
    cells_index_first = vtk_to_numpy(ugrid.GetCells().GetOffsetsArray())[:-1].astype(np.uint32)
    return points, cells, cell_types, scalars, cells_indexes, cells_index_first
