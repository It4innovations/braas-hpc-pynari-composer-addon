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
def vtk_image_data_to_numpy(image_data):
    """Numpy arrays of a vtkImageData: (volume, dimensions, spacing, origin);
    volume is the point scalars (the magnitude of a vector) as a 3D float32
    array (Z, Y, X) in C order, X varying fastest (the layout of the
    Structured Regular Field), dimensions and spacing are (X, Y, Z) and origin
    is the position of the first point (the origin of the image moved by the
    start of its extent)"""
    from vtk.util.numpy_support import vtk_to_numpy
    dims = image_data.GetDimensions()
    scalars = image_data.GetPointData().GetScalars()
    if scalars is None:
        raise ValueError("VTK Image Data to Numpy: the image has no point scalars")
    values = vtk_to_numpy(scalars)
    if values.ndim > 1:
        values = np.linalg.norm(values, axis=1)
    volume = np.ascontiguousarray(values.reshape(dims[::-1]), dtype=np.float32)
    dimensions = np.array(dims, dtype=np.int32)
    spacing = np.array(image_data.GetSpacing(), dtype=np.float32)
    first = image_data.GetPoint(0) if image_data.GetNumberOfPoints() else image_data.GetOrigin()
    origin = np.array(first, dtype=np.float32)
    return volume, dimensions, spacing, origin
