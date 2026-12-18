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
def make_primitive_sampler(device, array=None, in_offset=0, existing=None):
    """Sampler of one value per primitive (e.g. a color per triangle): the
    value of array (numpy (N,) or (N, 2-4) floats, e.g. RGBA (N, 4)) at the
    primitive index + in_offset (>= 0)."""
    if array is None:
        raise ValueError("Primitive sampler: the array (NP Array, numpy array (N,) or (N, 2-4)) is required")
    sampler = existing if existing is not None else device.newSampler('primitive')
    # Contiguous float32 (pynari copies the memory of the array)
    values = np.ascontiguousarray(array, dtype=np.float32)
    components = 1 if values.ndim == 1 else values.shape[1]
    value_type = {1: pynari.FLOAT32, 2: pynari.float2, 3: pynari.float3, 4: pynari.float4}[components]
    sampler.setParameter('array', pynari.ARRAY1D, device.newArray1D(value_type, values))
    sampler.setParameter('inOffset', pynari.INT32, max(int(in_offset), 0))  # pynari: INT32 >= 0
    sampler.commitParameters()
    return sampler
