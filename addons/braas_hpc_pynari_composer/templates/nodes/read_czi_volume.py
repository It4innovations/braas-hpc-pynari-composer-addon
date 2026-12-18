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

# --- template start ---
def read_czi_volume(file_path):
    """Read a CZI (Zeiss) image with czifile. Returns (volume_data, dimension):
    float32 array of all dimensions of the file (e.g. T, Z, C, Y, X) and its shape."""
    import czifile
    with czifile.CziFile(file_path) as czi:
        volume_data = czi.asarray().astype(np.float32)
    return volume_data, np.array(volume_data.shape, dtype=np.int32)
