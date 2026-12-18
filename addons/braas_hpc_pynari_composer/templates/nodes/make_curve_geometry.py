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
def make_curve_geometry(device, vertices=None, indices=None, radiuses=None, colors=None, radius=0.1,
                        attribute0=None, attribute1=None, attribute2=None, attribute3=None,
                        attributes_per='vertex', existing=None):
    """Curves from numpy arrays: points (N, 3), indices (M,) of the first point
    of each segment (without them one curve through all points: the segments
    0-1, 1-2, ...), radiuses (N,) per point (without them all points have the
    radius), colors RGBA (M, 4) per segment and the attributes 0-3 (N,) or
    (N, 1-4) per point or, with attributes_per 'primitive', per segment (used
    by samplers (input attribute) and material inputs ('attribute0', ...))"""
    geometry = existing if existing is not None else device.newGeometry('curve')
    # pynari copies the memory of the arrays: contiguous and of the given type
    if vertices is not None:
        vertices = np.ascontiguousarray(vertices, dtype=np.float32)
        geometry.setParameter('vertex.position', pynari.ARRAY1D, device.newArray1D(pynari.FLOAT32_VEC3, vertices))
        if indices is None:
            # Barney needs the indices: consecutive segments
            indices = np.arange(max(len(vertices) - 1, 0), dtype=np.uint32)
    if indices is not None:
        indices = np.ascontiguousarray(indices, dtype=np.uint32)
        geometry.setParameter('primitive.index', pynari.ARRAY1D, device.newArray1D(pynari.UINT32, indices))
    if radiuses is not None:
        radiuses = np.ascontiguousarray(radiuses, dtype=np.float32)
        geometry.setParameter('vertex.radius', pynari.ARRAY1D, device.newArray1D(pynari.FLOAT32, radiuses))
    elif vertices is not None:
        # Barney needs per-vertex radii: the radius for every point
        radiuses = np.full(len(vertices), radius, dtype=np.float32)
        geometry.setParameter('vertex.radius', pynari.ARRAY1D, device.newArray1D(pynari.FLOAT32, radiuses))
    else:
        geometry.setParameter('radius', pynari.FLOAT32, radius)
    if colors is not None:
        colors = np.ascontiguousarray(colors, dtype=np.float32)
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
