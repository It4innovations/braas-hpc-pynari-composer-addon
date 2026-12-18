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
def read_pyvista_volume(file_path, scalar_field=''):
    """Read volume data with PyVista (VTI, VTK, ...).

    Returns (volume_data, dimension): the values of scalar_field (without it the
    active scalars) as a 3D float32 array (X, Y, Z) and its dimensions.
    """
    import pyvista as pv
    volume = pv.read(file_path)
    if scalar_field:
        if scalar_field not in volume.point_data:
            raise ValueError(f"Scalar field {scalar_field!r} not found in volume data")
        scalars = np.asarray(volume.point_data[scalar_field], dtype=np.float32)
    else:
        if volume.active_scalars is None:
            raise ValueError("No active scalar field found in volume data")
        scalars = np.asarray(volume.active_scalars, dtype=np.float32)

    if hasattr(volume, 'dimensions'):
        dimension = np.array(volume.dimensions, dtype=np.int32)
        volume_data = scalars.reshape(volume.dimensions, order='F')
    else:
        # Unstructured grid: estimated dimensions of a cube
        dim = int(np.ceil(len(scalars) ** (1 / 3)))
        dimension = np.array([dim, dim, dim], dtype=np.int32)
        volume_data = scalars
    return volume_data, dimension
