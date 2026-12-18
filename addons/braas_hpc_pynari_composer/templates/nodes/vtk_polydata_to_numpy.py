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
def vtk_polydata_to_numpy(polydata):
    """Numpy arrays of a vtkPolyData: (vertices, indices, normals, scalars,
    cell_scalars); polygons of any size are split into triangles (fan) and
    triangle strips into their triangles (vertices and lines are left out).
    normals and scalars are the point normals and the active point scalars,
    cell_scalars the active cell scalars of the triangles (one value per
    triangle, for attributes per primitive); None when there are none"""
    from vtk.util.numpy_support import vtk_to_numpy
    if polydata.GetPoints() is None:
        vertices = np.zeros((0, 3), np.float32)
    else:
        vertices = vtk_to_numpy(polydata.GetPoints().GetData()).astype(np.float32)

    def cells(cell_array):
        return (vtk_to_numpy(cell_array.GetConnectivityArray()),
                vtk_to_numpy(cell_array.GetOffsetsArray()))

    # Polygons: triangle fans
    conn, offsets = cells(polydata.GetPolys())
    ntri = np.maximum(np.diff(offsets) - 2, 0)
    first = np.repeat(offsets[:-1], ntri)
    k = np.arange(ntri.sum()) - np.repeat(np.cumsum(ntri) - ntri, ntri) + 1
    poly_tris = np.stack([conn[first], conn[first + k], conn[first + k + 1]], axis=1)
    # Triangle strips: triangle j is (j, j+1, j+2), every second one reversed (same orientation)
    sconn, soffsets = cells(polydata.GetStrips())
    nstrip = np.maximum(np.diff(soffsets) - 2, 0)
    j = np.arange(nstrip.sum()) - np.repeat(np.cumsum(nstrip) - nstrip, nstrip)
    start = np.repeat(soffsets[:-1], nstrip) + j
    odd = j % 2 == 1
    a, b, c = sconn[start], sconn[start + 1], sconn[start + 2]
    strip_tris = np.stack([a, np.where(odd, c, b), np.where(odd, b, c)], axis=1)
    indices = np.concatenate([poly_tris, strip_tris]).astype(np.uint32).reshape(-1, 3)

    point_data = polydata.GetPointData()
    normals = vtk_to_numpy(point_data.GetNormals()).astype(np.float32) if point_data.GetNormals() else None
    scalars = vtk_to_numpy(point_data.GetScalars()).astype(np.float32) if point_data.GetScalars() else None
    cell_scalars = None
    if polydata.GetCellData().GetScalars():
        # Cell ids: vertices, lines, polygons, strips
        before = polydata.GetNumberOfVerts() + polydata.GetNumberOfLines()
        cell_ids = np.concatenate([np.repeat(np.arange(len(ntri)), ntri) + before,
                                   np.repeat(np.arange(len(nstrip)), nstrip) + before + len(ntri)])
        cell_scalars = vtk_to_numpy(polydata.GetCellData().GetScalars()).astype(np.float32)[cell_ids]
    return vertices, indices, normals, scalars, cell_scalars
