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
def read_pyvista_unstructured(file_path, scalar_field=''):
    """Read an unstructured grid with PyVista (VTU, VTK, ...).

    Returns the numpy arrays (vertices, cells_indexes, cells_index_first,
    cell_types, vertex_data, cell_data): the vertex indexes of all cells, the
    index of the first vertex index of each cell, the VTK cell types and the
    values of scalar_field per vertex and per cell (None where the field is
    not; without scalar_field the active scalars per vertex).
    """
    import pyvista as pv
    mesh = pv.get_reader(file_path).read()
    vertices = mesh.points
    cell_types = mesh.celltypes

    # Cells are [n, i0, ..., n, i0, ...]
    cells = mesh.cells
    indexes = []
    index_first = []
    i = 0
    while i < len(cells):
        n = int(cells[i])
        index_first.append(len(indexes))
        indexes.extend(cells[i + 1:i + 1 + n])
        i += n + 1
    cells_indexes = np.array(indexes)
    cells_index_first = np.array(index_first)

    if scalar_field:
        vertex_data = None
        cell_data = None
        if scalar_field in mesh.point_data:
            vertex_data = np.asarray(mesh.point_data[scalar_field], dtype=np.float32)
        if scalar_field in mesh.cell_data:
            cell_data = np.asarray(mesh.cell_data[scalar_field], dtype=np.float32)
    else:
        vertex_data = None
        if mesh.active_scalars is not None:
            vertex_data = np.asarray(mesh.active_scalars, dtype=np.float32)
        cell_data = None
    return vertices, cells_indexes, cells_index_first, cell_types, vertex_data, cell_data
