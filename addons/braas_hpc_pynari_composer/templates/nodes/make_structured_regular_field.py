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
def make_structured_regular_field(device, data=None, origin=(0.0, 0.0, 0.0), spacing=(1.0, 1.0, 1.0),
                                  filter='linear', existing=None):
    """Regular grid spatial field: data is a 3D numpy array (nz, ny, nx) of
    floats, or of uint8 sampled as 0-1 (a quarter of the memory); origin the
    position of its first value, spacing the distance of the values; filter
    'nearest' or 'linear'"""
    field = existing if existing is not None else device.newSpatialField('structuredRegular')
    field.setParameter('origin', pynari.float3, tuple(float(v) for v in origin))
    field.setParameter('spacing', pynari.float3, tuple(float(v) for v in spacing))
    field.setParameter('filter', pynari.STRING, filter)
    if data is not None:
        # pynari copies the memory of the array: it must be contiguous and of the given type
        if np.asarray(data).dtype == np.uint8:
            array = device.newArray3D(pynari.UINT8, np.ascontiguousarray(data))
        else:
            array = device.newArray3D(pynari.float, np.ascontiguousarray(data, dtype=np.float32))
        field.setParameter('data', pynari.ARRAY3D, array)
    field.commitParameters()
    return field
