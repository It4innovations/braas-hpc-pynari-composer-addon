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
def make_group(device, surfaces=None, volumes=None, lights=None, existing=None):
    """Group of surfaces, volumes and lights (placed into the world by instances)"""
    group = existing if existing is not None else device.newGroup([])
    if surfaces:
        group.setParameterArray1D('surface', pynari.SURFACE, surfaces)
    if volumes:
        group.setParameterArray1D('volume', pynari.VOLUME, volumes)
    if lights:
        group.setParameterArray1D('light', pynari.LIGHT, lights)
    group.commitParameters()
    return group
