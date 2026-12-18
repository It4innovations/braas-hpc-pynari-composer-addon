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
def make_hdri_light(device, radiance=None, direction=(1.0, 0.0, 0.0), up=(0.0, 0.0, 1.0), scale=1.0,
                    visible=True, existing=None):
    """Environment light from an equirectangular HDRI: radiance is a numpy array
    (height, width, 3 or 4) of linear values; its row 0 is the direction -up
    (down) and its column 0 the direction -direction, as an Environment Texture
    of Blender (Cycles) with direction (1, 0, 0) and up (0, 0, 1); scale
    multiplies the radiance (Strength of the Background). barney shows the HDRI
    also as the background of the image (see the background of the PILImage
    output node); visible False: it only lights the scene."""
    if radiance is None:
        raise ValueError("HDRI light: the radiance (NP Radiance, numpy array (height, width, 3 or 4)) is required")
    light = existing if existing is not None else device.newLight('hdri')
    texels = np.ascontiguousarray(np.asarray(radiance, dtype=np.float32)[:, :, :3])
    light.setParameter('radiance', pynari.ARRAY2D, device.newArray2D(pynari.float3, texels))
    light.setParameter('direction', pynari.float3, tuple(float(v) for v in direction))
    light.setParameter('up', pynari.float3, tuple(float(v) for v in up))
    light.setParameter('scale', pynari.FLOAT32, scale)
    light.setParameter('visible', pynari.BOOL, bool(visible))
    light.commitParameters()
    return light
