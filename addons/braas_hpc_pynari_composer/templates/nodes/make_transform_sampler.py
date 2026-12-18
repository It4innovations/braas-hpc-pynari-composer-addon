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
def make_transform_sampler(device, in_attribute='attribute0', out_transform=None, out_offset=(0.0, 0.0, 0.0, 0.0),
                           existing=None):
    """Sampler of a transformed geometry attribute: out_transform * a +
    out_offset, a the attribute in_attribute ('attribute0'-'attribute3',
    'color', 'worldPosition', 'objectPosition') as 4 values; out_transform
    is a 4x4 matrix given by its rows (None: identity). E.g. a color from
    the position on the surface."""
    sampler = existing if existing is not None else device.newSampler('transform')
    sampler.setParameter('inAttribute', pynari.STRING, in_attribute)
    if out_transform is not None:
        # ANARI matrices are column major: the columns of the matrix
        columns = np.asarray(out_transform, dtype=np.float32).reshape(4, 4).T.reshape(-1)
        sampler.setParameter('outTransform', pynari.FLOAT32_MAT4, tuple(float(v) for v in columns))
    sampler.setParameter('outOffset', pynari.float4, tuple(float(v) for v in out_offset))
    sampler.commitParameters()
    return sampler
