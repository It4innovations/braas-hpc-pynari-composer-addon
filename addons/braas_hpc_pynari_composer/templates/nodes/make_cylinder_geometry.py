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
def make_cylinder_geometry(device, vertices=None, indices=None, radiuses=None, colors=None, radius=0.5,
                           attribute0=None, attribute1=None, attribute2=None, attribute3=None,
                           attributes_per='vertex', existing=None):
    """Cylinders from numpy arrays: end points (N, 3), indices (M, 2) of the end
    points of each cylinder (without them every 2 points are a cylinder),
    radiuses (M,) per cylinder (without them all have the radius),
    colors RGBA (M, 4) per cylinder and the attributes 0-3 (N,) or (N, 1-4)
    per end point or, with attributes_per 'primitive', per cylinder (used by
    samplers (input attribute) and material inputs ('attribute0', ...))"""
    geometry = existing if existing is not None else device.newGeometry('cylinder')
    if vertices is not None:
        geometry.setParameter('vertex.position', pynari.ARRAY1D, device.newArray1D(pynari.FLOAT32_VEC3, vertices))
    if indices is not None:
        geometry.setParameter('primitive.index', pynari.ARRAY1D, device.newArray1D(pynari.UINT32_VEC2, indices))
    if radiuses is not None:
        geometry.setParameter('primitive.radius', pynari.ARRAY1D, device.newArray1D(pynari.FLOAT32, radiuses))
    else:
        geometry.setParameter('radius', pynari.FLOAT32, radius)
    if colors is not None:
        geometry.setParameter('primitive.color', pynari.ARRAY1D, device.newArray1D(pynari.FLOAT32_VEC4, colors))
    # Attributes 0-3 (barney: vertex.attributeN / primitive.attributeN of every geometry)
    if attributes_per not in ('vertex', 'primitive'):
        raise ValueError(f"attributes_per: 'vertex' or 'primitive' is expected, not {attributes_per!r}")
    for i, values in enumerate((attribute0, attribute1, attribute2, attribute3)):
        if values is not None:
            values = np.ascontiguousarray(values, dtype=np.float32)
            width = 1 if values.ndim == 1 else values.shape[-1]
            if values.ndim > 2 or not 1 <= width <= 4:
                raise ValueError(f"attribute{i}: an array (N,) or (N, 1-4) is expected, not {values.shape}")
            array_type = (pynari.FLOAT32, pynari.FLOAT32_VEC2, pynari.FLOAT32_VEC3, pynari.FLOAT32_VEC4)[width - 1]
            values = values.reshape(-1) if width == 1 else values
            geometry.setParameter(f'{attributes_per}.attribute{i}', pynari.ARRAY1D,
                                  device.newArray1D(array_type, values))
    geometry.commitParameters()
    return geometry
