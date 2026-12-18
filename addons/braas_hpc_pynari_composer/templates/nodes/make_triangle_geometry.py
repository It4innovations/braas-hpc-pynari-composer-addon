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
def make_triangle_geometry(device, vertices=None, indices=None, normals=None, colors=None, tex_coords=None,
                           tangents=None, attribute0=None, attribute1=None, attribute2=None, attribute3=None,
                           attributes_per='vertex', existing=None):
    """Triangle mesh from numpy arrays: vertices (N, 3), indices (M, 3) (without
    them every 3 vertices are a triangle), normals (N, 3), colors RGBA (N, 4),
    tex_coords (N, 2) (attribute0, for an Image2D Sampler), tangents (N, 4)
    (xyz and the handedness +-1, as glTF) or (N, 3) (for normal maps) and the
    attributes 0-3 (N,) or (N, 1-4) per vertex or, with attributes_per
    'primitive', per triangle (M, ...); attribute0 replaces tex_coords. The
    attributes are used by samplers (input attribute) and material inputs
    ('attribute0', ...). pynari copies the memory of the arrays, so they are
    made contiguous of the right type"""
    geometry = existing if existing is not None else device.newGeometry('triangle')

    def array(array_type, values, dtype=np.float32):
        return device.newArray1D(array_type, np.ascontiguousarray(values, dtype=dtype))

    if vertices is not None:
        geometry.setParameter('vertex.position', pynari.ARRAY1D, array(pynari.FLOAT32_VEC3, vertices))
    if indices is not None:
        geometry.setParameter('primitive.index', pynari.ARRAY1D, array(pynari.UINT32_VEC3, indices, np.uint32))
    if normals is not None:
        geometry.setParameter('vertex.normal', pynari.ARRAY1D, array(pynari.FLOAT32_VEC3, normals))
    if colors is not None:
        geometry.setParameter('vertex.color', pynari.ARRAY1D, array(pynari.FLOAT32_VEC4, colors))
    if tex_coords is not None:
        geometry.setParameter('vertex.attribute0', pynari.ARRAY1D, array(pynari.FLOAT32_VEC2, tex_coords))
    if tangents is not None:
        tangents = np.ascontiguousarray(tangents, dtype=np.float32)
        if tangents.ndim != 2 or tangents.shape[1] not in (3, 4):
            raise ValueError(f"tangents: an array (N, 3) or (N, 4) is expected, not {tangents.shape}")
        array_type = pynari.FLOAT32_VEC4 if tangents.shape[1] == 4 else pynari.FLOAT32_VEC3
        geometry.setParameter('vertex.tangent', pynari.ARRAY1D, device.newArray1D(array_type, tangents))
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
