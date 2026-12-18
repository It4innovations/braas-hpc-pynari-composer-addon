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
def make_isosurface_geometry(device, field=None, isovalue=0.5, existing=None):
    """Isosurface of a spatial field at the isovalue"""
    geometry = existing if existing is not None else device.newGeometry('isosurface')
    geometry.setParameter('isovalue', pynari.FLOAT32, isovalue)
    geometry.setParameter('field', pynari.SPATIAL_FIELD, field)
    geometry.commitParameters()
    return geometry
