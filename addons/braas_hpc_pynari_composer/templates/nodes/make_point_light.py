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
def make_point_light(device, position=(0.0, 0.0, 0.0), color=(1.0, 1.0, 1.0), intensity=1.0, radius=0.0,
                     power=None, existing=None):
    """Point light (a sphere light with radius > 0). The brightness is the
    intensity (W/sr) or, when power is given, the power (W, emitted in all
    directions; barney uses the intensity when it is set)."""
    light = existing if existing is not None else device.newLight('point')
    light.setParameter('position', pynari.FLOAT32_VEC3, position)
    light.setParameter('color', pynari.float3, color)
    if power is not None:
        light.setParameter('power', pynari.FLOAT32, power)
        if existing is not None:
            light.unsetParameter('intensity')  # set by an earlier update
    else:
        light.setParameter('intensity', pynari.FLOAT32, intensity)
    light.setParameter('radius', pynari.FLOAT32, radius)
    light.commitParameters()
    return light
