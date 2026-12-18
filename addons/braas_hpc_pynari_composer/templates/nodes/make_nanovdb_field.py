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
import pynari

# --- template start ---
def make_nanovdb_field(device, data=None, filter='linear', existing=None):
    """Spatial field of a NanoVDB grid (e.g. a float grid): data are the
    bytes of one grid (numpy uint8 array, see read_nanovdb_file()); filter
    'nearest' or 'linear'."""
    if data is None:
        raise ValueError("NanoVDB field: the grid (NP NanoVDB Data, bytes of a NanoVDB grid) is required")
    if isinstance(data, (bytes, bytearray)):
        data = np.frombuffer(data, dtype=np.uint8)
    # The bytes of the grid, contiguous (pynari copies the memory of the array)
    data = np.ascontiguousarray(np.asarray(data)).reshape(-1).view(np.uint8)
    field = existing if existing is not None else device.newSpatialField('nanovdb')
    field.setParameter('filter', pynari.STRING, filter)
    field.setParameter('data', pynari.ARRAY1D, device.newArray1D(pynari.UINT8, data))
    field.commitParameters()
    return field
