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
def make_orthographic_camera(device, position=(0.0, 0.0, 0.0), direction=(0.0, 0.0, -1.0), up=(0.0, 1.0, 0.0),
                             height=1.0, aspect=1.333, image_region=None, existing=None):
    """Orthographic camera; height is the height of the view in world units,
    aspect the image width / height. image_region (x0, y0, x1, y1): the part
    of the image plane that is rendered, e.g. a tile or a crop (None:
    (0, 0, 1, 1), the whole image)."""
    camera = existing if existing is not None else device.newCamera('orthographic')
    camera.setParameter('position', pynari.FLOAT32_VEC3, position)
    camera.setParameter('direction', pynari.FLOAT32_VEC3, direction)
    camera.setParameter('up', pynari.FLOAT32_VEC3, up)
    camera.setParameter('height', pynari.FLOAT32, height)
    camera.setParameter('aspect', pynari.FLOAT32, aspect)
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
