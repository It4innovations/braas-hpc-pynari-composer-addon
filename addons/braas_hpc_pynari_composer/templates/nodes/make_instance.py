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
def make_instance(device, group=None, translation=(0.0, 0.0, 0.0), rotation=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0),
                  existing=None):
    """Instance of a group with the transformation translation @ rotation @ scale
    (rotation: Euler angles XYZ in radians, as in Blender)"""
    instance = existing if existing is not None else device.newInstance('transform')
    c = np.cos(np.asarray(rotation, dtype=np.float64))
    s = np.sin(np.asarray(rotation, dtype=np.float64))
    matrix = np.eye(4)
    matrix[:3, :3] = np.array([
        [c[1] * c[2], s[0] * s[1] * c[2] - c[0] * s[2], c[0] * s[1] * c[2] + s[0] * s[2]],
        [c[1] * s[2], s[0] * s[1] * s[2] + c[0] * c[2], c[0] * s[1] * s[2] - s[0] * c[2]],
        [-s[1], s[0] * c[1], c[0] * c[1]],
    ]) * np.asarray(scale, dtype=np.float64)
    matrix[:3, 3] = np.asarray(translation, dtype=np.float64)
    instance.setParameter('group', pynari.GROUP, group)
    # Column-major: 16 floats
    instance.setParameter('transform', pynari.FLOAT32_MAT4, tuple(float(v) for v in matrix.T.flatten()))
    instance.commitParameters()
    return instance
