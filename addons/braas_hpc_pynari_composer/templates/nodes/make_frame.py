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
import pynari

# --- template start ---
def make_frame(device, world=None, camera=None, renderer=None, width=1024, height=768, existing=None):
    """Frame: renders the world seen by the camera with the renderer into an
    image of width x height pixels (8-bit sRGB RGBA)."""
    frame = existing if existing is not None else device.newFrame()
    frame.setParameter('world', pynari.WORLD, world)
    frame.setParameter('camera', pynari.CAMERA, camera)
    frame.setParameter('renderer', pynari.RENDERER, renderer)
    frame.setParameter('size', pynari.uint2, [int(width), int(height)])
    frame.setParameter('channel.color', pynari.DATA_TYPE, pynari.UFIXED8_RGBA_SRGB)
    frame.commitParameters()
    return frame
