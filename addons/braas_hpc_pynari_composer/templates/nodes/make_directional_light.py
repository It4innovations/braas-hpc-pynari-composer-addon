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
def make_directional_light(device, direction=(0.0, 0.0, -1.0), color=(1.0, 1.0, 1.0), irradiance=1.0,
                           radiance=None, existing=None):
    """Directional light (like the sun). The brightness is the irradiance
    (W/m^2) or, when radiance is given, the radiance (barney uses the
    irradiance when it is set)."""
    light = existing if existing is not None else device.newLight('directional')
    light.setParameter('direction', pynari.float3, direction)
    light.setParameter('color', pynari.float3, color)
    if radiance is not None:
        light.setParameter('radiance', pynari.FLOAT32, radiance)
        if existing is not None:
            light.unsetParameter('irradiance')  # set by an earlier update
    else:
        light.setParameter('irradiance', pynari.FLOAT32, irradiance)
    light.commitParameters()
    return light
