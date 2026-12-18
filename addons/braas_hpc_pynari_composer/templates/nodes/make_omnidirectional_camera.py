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
def make_omnidirectional_camera(device, position=(0.0, 0.0, 0.0), direction=(0.0, 0.0, -1.0), up=(0.0, 1.0, 0.0),
                                image_region=None, existing=None):
    """Omnidirectional camera: an equirectangular (latitude-longitude)
    panorama of all directions around position; direction is the center of
    the image and up its top (use an image of aspect 2:1). image_region
    (x0, y0, x1, y1): the part of the image plane that is rendered (None:
    (0, 0, 1, 1), the whole image)."""
    camera = existing if existing is not None else device.newCamera('omnidirectional')
    camera.setParameter('position', pynari.float3, tuple(float(v) for v in position))
    camera.setParameter('direction', pynari.float3, tuple(float(v) for v in direction))
    camera.setParameter('up', pynari.float3, tuple(float(v) for v in up))
    if image_region is not None:
        # ANARI FLOAT32_BOX2: setParameter() of pynari has no box2, the raw memory is set
        if not hasattr(camera, 'setParameterRaw'):
            raise RuntimeError("image_region needs a pynari with setParameterRaw() (FLOAT32_BOX2 parameter)")
        camera.setParameterRaw('imageRegion', pynari.FLOAT32_BOX2,
                               np.ascontiguousarray(image_region, dtype=np.float32))
    elif existing is not None:
        camera.unsetParameter('imageRegion')  # set by an earlier update
    camera.commitParameters()
    return camera
