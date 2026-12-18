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
def vtk_polylines_to_numpy(polydata):
    """Numpy arrays of the lines and polylines of a vtkPolyData (e.g. stream
    lines) for the Curve Geometry: (vertices, indices, scalars); vertices are
    the points of the lines, one line after another (N, 3), indices the first
    vertex of each segment (M,) and scalars the active point scalars at the
    vertices (None when the point data has none)"""
    from vtk.util.numpy_support import vtk_to_numpy
    lines = polydata.GetLines()
    conn = vtk_to_numpy(lines.GetConnectivityArray())
    offsets = vtk_to_numpy(lines.GetOffsetsArray())
    if polydata.GetPoints() is None or len(conn) == 0:
        return np.zeros((0, 3), np.float32), np.zeros(0, np.uint32), None
    vertices = vtk_to_numpy(polydata.GetPoints().GetData())[conn].astype(np.float32)
    # A segment starts at every vertex but the last one of its line
    counts = np.diff(offsets)
    last = np.zeros(len(conn), dtype=bool)
    last[offsets[1:][counts > 0] - 1] = True
    indices = np.nonzero(~last)[0].astype(np.uint32)
    point_scalars = polydata.GetPointData().GetScalars()
    scalars = vtk_to_numpy(point_scalars)[conn].astype(np.float32) if point_scalars else None
    return vertices, indices, scalars
