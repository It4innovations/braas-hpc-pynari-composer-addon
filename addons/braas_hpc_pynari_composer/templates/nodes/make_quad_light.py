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
def make_quad_light(device, position=(0.0, 0.0, 0.0), edge1=(1.0, 0.0, 0.0), edge2=(0.0, 1.0, 0.0),
                    color=(1.0, 1.0, 1.0), intensity=1.0, power=None, radiance=None, existing=None):
    """Quad (area) light: the parallelogram position + a * edge1 + b * edge2.
    The brightness is the intensity (W/sr in the direction of the normal) or,
    when given, the radiance (W/sr/m^2) or the power (W); barney uses the
    radiance, else the intensity, else the power."""
    light = existing if existing is not None else device.newLight('quad')
    light.setParameter('position', pynari.FLOAT32_VEC3, position)
    light.setParameter('edge1', pynari.FLOAT32_VEC3, edge1)
    light.setParameter('edge2', pynari.FLOAT32_VEC3, edge2)
    light.setParameter('color', pynari.float3, color)
    if radiance is not None:
        name, value = 'radiance', radiance
    elif power is not None:
        name, value = 'power', power
    else:
        name, value = 'intensity', intensity
    if existing is not None:
        for other in ('radiance', 'power', 'intensity'):
            if other != name:
                light.unsetParameter(other)  # set by an earlier update
    light.setParameter(name, pynari.FLOAT32, value)
    light.commitParameters()
    return light
