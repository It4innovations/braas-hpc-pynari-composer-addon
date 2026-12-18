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
import pynari

# --- template start ---
def make_unstructured_field(device, vertices=None, vertex_data=None, cell_data=None, indexes=None,
                            cell_types=None, cell_index_first=None, existing=None):
    """Unstructured spatial field from numpy arrays: vertices (N, 3), the
    values per vertex (vertex_data) or per cell (cell_data), the vertex
    indexes of all cells, the VTK cell types and the index of the first
    vertex index of each cell (as returned by read_pyvista_unstructured)"""
    field = existing if existing is not None else device.newSpatialField('unstructured')
    if vertices is not None:
        field.setParameter('vertex.position', pynari.ARRAY1D, device.newArray1D(pynari.FLOAT32_VEC3, vertices))
    if vertex_data is not None:
        field.setParameter('vertex.data', pynari.ARRAY1D, device.newArray1D(pynari.FLOAT32, vertex_data))
    if cell_data is not None:
        field.setParameter('cell.data', pynari.ARRAY1D, device.newArray1D(pynari.FLOAT32, cell_data))
    if indexes is not None:
        field.setParameter('index', pynari.ARRAY1D, device.newArray1D(pynari.UINT32, indexes))
    if cell_types is not None:
        field.setParameter('cell.type', pynari.ARRAY1D, device.newArray1D(pynari.UINT8, cell_types))
    if cell_index_first is not None:
        field.setParameter('cell.index', pynari.ARRAY1D, device.newArray1D(pynari.UINT32, cell_index_first))
    field.commitParameters()
    return field
