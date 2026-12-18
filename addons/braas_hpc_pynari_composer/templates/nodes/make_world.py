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
def make_world(device, instances=None, surfaces=None, volumes=None, lights=None, existing=None):
    """World with lists of instances, surfaces, volumes and lights"""
    world = existing if existing is not None else device.newWorld()
    if instances:
        world.setParameterArray1D('instance', pynari.INSTANCE, instances)
    if surfaces:
        world.setParameterArray1D('surface', pynari.SURFACE, surfaces)
    if volumes:
        world.setParameterArray1D('volume', pynari.VOLUME, volumes)
    if lights:
        world.setParameterArray1D('light', pynari.LIGHT, lights)
    world.commitParameters()
    return world
