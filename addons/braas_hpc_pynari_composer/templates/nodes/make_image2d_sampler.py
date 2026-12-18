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
def make_image2d_sampler(device, image=None, filter='linear', wrap_mode='clampToEdge', in_attribute='attribute0',
                         wrap_mode2=None, border_color=(0.0, 0.0, 0.0, 0.0), existing=None):
    """Texture from an image: numpy array (height, width) gray, (height, width, 3)
    RGB or (height, width, 4) RGBA; uint8 values are 0-255, float values 0-1.
    Without an image a checkerboard. The texture coordinates are the geometry
    attribute in_attribute (NP Tex Coords of the geometry nodes is 'attribute0').
    wrap_mode ('clampToEdge', 'repeat', 'mirrorRepeat' or 'clampToBorder':
    border_color RGBA outside) is the wrap mode of both texture coordinates
    or, with wrap_mode2 (that of the second one), of the first one."""
    sampler = existing if existing is not None else device.newSampler('image2D')
    if image is not None:
        # Float RGBA (height, width, 4)
        texels = np.asarray(image)
        if texels.dtype == np.uint8:
            texels = texels.astype(np.float32) / 255.0
        texels = texels.astype(np.float32)
        if texels.ndim == 2:
            texels = np.stack([texels] * 3, axis=-1)
        if texels.shape[2] == 3:
            texels = np.concatenate([texels, np.ones(texels.shape[:2] + (1,), np.float32)], axis=2)
        texels = np.ascontiguousarray(texels[:, :, :4])
    else:
        # Checkerboard (8 x 8 squares)
        check = (np.indices((256, 256)) // 32).sum(axis=0) % 2
        texels = np.ones((256, 256, 4), np.float32)
        texels[:, :, :3] = (0.2 + 0.6 * check)[:, :, None]
    sampler.setParameter('image', pynari.ARRAY2D, device.newArray2D(pynari.FLOAT32_VEC4, texels))
    sampler.setParameter('inAttribute', pynari.STRING, in_attribute)
    sampler.setParameter('filter', pynari.STRING, filter)
    sampler.setParameter('wrapMode1', pynari.STRING, wrap_mode)
    sampler.setParameter('wrapMode2', pynari.STRING, wrap_mode2 if wrap_mode2 is not None else wrap_mode)
    sampler.setParameter('borderColor', pynari.float4, tuple(float(v) for v in border_color))
    sampler.commitParameters()
    return sampler
