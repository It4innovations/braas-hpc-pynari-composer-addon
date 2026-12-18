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
def read_raw_volume(file_path, dimension, data_type='uint16', big_endian=False):
    """Read a raw binary volume of the given (X, Y, Z) dimension and numpy data
    type (e.g. 'uint8', 'uint16', 'float32'). Returns (volume_data, dimension):
    float32 array and the dimension in (Z, Y, X) order."""
    dimension = tuple(int(v) for v in dimension)[::-1]  # Z, Y, X order
    with open(file_path, 'rb') as f:
        raw_data = np.fromfile(f, dtype=np.dtype(data_type))
    if big_endian:
        # Read with the native (little endian) dtype: byteswap() gives the values
        raw_data = raw_data.byteswap()
    volume_data = raw_data.reshape(dimension, order='F').astype(np.float32)
    print(f'Loaded RAW volume: {len(raw_data)} values, shape: {volume_data.shape}')
    return volume_data, dimension
