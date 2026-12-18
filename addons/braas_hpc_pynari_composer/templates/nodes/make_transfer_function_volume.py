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
def make_transfer_function_volume(device, field=None, colors=None, opacity=1.0, unit_distance=1.0,
                                  value_range=(0.0, 1.0), anisotropy=None, scattering_albedo=None, existing=None):
    """Volume of a spatial field; the values in value_range are mapped to the
    colors RGBA (N, 4) or RGB (N, 3) (numpy array, e.g. from a Color Ramp).
    Optional (None: not set, barney defaults 0.6 and 0.9): anisotropy (the
    Henyey-Greenstein g of the scattering) and scattering_albedo."""
    volume = existing if existing is not None else device.newVolume('transferFunction1D')
    volume.setParameter('value', pynari.SPATIAL_FIELD, field)
    volume.setParameter('opacity', pynari.FLOAT32, opacity)
    volume.setParameter('unitDistance', pynari.FLOAT32, unit_distance)
    volume.setParameter('valueRange', pynari.FLOAT32_BOX1, value_range)
    if colors is not None:
        # pynari copies the memory of the array: contiguous float32
        colors = np.ascontiguousarray(colors, dtype=np.float32)
        color_type = pynari.float4 if colors.shape[1] == 4 else pynari.float3
        volume.setParameter('color', pynari.ARRAY1D, device.newArray1D(color_type, colors))
    if anisotropy is not None:
        volume.setParameter('anisotropy', pynari.FLOAT32, anisotropy)
    if scattering_albedo is not None:
        volume.setParameter('scatteringAlbedo', pynari.FLOAT32, scattering_albedo)
    volume.commitParameters()
    return volume
