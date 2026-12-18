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
def make_surface(device, geometry=None, material=None, visible=True, existing=None):
    """Surface: a geometry with a material; visible False hides it (barney)"""
    surface = existing if existing is not None else device.newSurface()
    surface.setParameter('geometry', pynari.GEOMETRY, geometry)
    surface.setParameter('material', pynari.MATERIAL, material)
    if not visible or existing is not None:
        surface.setParameter('visible', pynari.BOOL, bool(visible))
    surface.commitParameters()
    return surface
