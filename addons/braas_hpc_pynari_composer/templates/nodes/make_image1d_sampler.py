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
def make_image1d_sampler(device, image=None, filter='linear', wrap_mode='clampToEdge', in_attribute='attribute0',
                         in_transform=None, in_offset=None, existing=None):
    """Texture from a 1D image, e.g. a color map of a value of the geometry
    (in_attribute, the x component; 0-1 is the image): numpy array (N,) gray,
    (N, 3) RGB or (N, 4) RGBA (e.g. NP Colors of a Color Ramp); uint8 values
    are 0-255, float values 0-1. in_transform (4x4 matrix given by its rows)
    and in_offset (4 values) map the attribute: in_transform * a + in_offset
    (None: not set)."""
    if image is None:
        raise ValueError("Image1D sampler: the image (NP Image, numpy array (N,), (N, 3) or (N, 4)) is required")
    sampler = existing if existing is not None else device.newSampler('image1D')
    # Float RGBA (N, 4), contiguous (pynari copies the memory of the array)
    texels = np.asarray(image)
    texels = texels.astype(np.float32) / 255.0 if texels.dtype == np.uint8 else texels.astype(np.float32)
    if texels.ndim == 1:
        texels = np.stack([texels] * 3, axis=-1)
    if texels.shape[1] == 3:
        texels = np.concatenate([texels, np.ones((len(texels), 1), np.float32)], axis=1)
    texels = np.ascontiguousarray(texels[:, :4], dtype=np.float32)
    sampler.setParameter('image', pynari.ARRAY1D, device.newArray1D(pynari.float4, texels))
    sampler.setParameter('inAttribute', pynari.STRING, in_attribute)
    sampler.setParameter('filter', pynari.STRING, filter)
    sampler.setParameter('wrapMode', pynari.STRING, wrap_mode)
    if in_transform is not None:
        # ANARI matrices are column major: the columns of the matrix
        columns = np.asarray(in_transform, dtype=np.float32).reshape(4, 4).T.reshape(-1)
        sampler.setParameter('inTransform', pynari.FLOAT32_MAT4, tuple(float(v) for v in columns))
    if in_offset is not None:
        sampler.setParameter('inOffset', pynari.float4, tuple(float(v) for v in in_offset))
    sampler.commitParameters()
    return sampler
