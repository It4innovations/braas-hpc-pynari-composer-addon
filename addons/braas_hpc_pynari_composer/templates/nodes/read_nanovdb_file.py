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
def read_nanovdb_file(file_path, grid_index=0):
    """Read the grid grid_index of a NanoVDB file (.nvdb, uncompressed: saved
    without the ZIP or BLOSC codec; also a raw grid buffer) and return its
    bytes as a numpy uint8 array (for the NanoVDB field)."""
    data = np.fromfile(file_path, dtype=np.uint8)
    grid_magics = (b'NanoVDB0', b'NanoVDB1')

    def number(offset, size):
        return int.from_bytes(data[offset:offset + size].tobytes(), 'little')

    def file_grids():
        """(offset, size, codec) of the grids of a file: segments of a header (16 bytes), the
        meta data of their grids (176 bytes and the name of each) and the grids"""
        offset = 0
        while offset + 16 <= len(data) and data[offset:offset + 8].tobytes() in (b'NanoVDB0', b'NanoVDB2'):
            count, codec = number(offset + 12, 2), number(offset + 14, 2)
            offset += 16
            sizes = []
            for _ in range(count):
                sizes.append((number(offset, 8), number(offset + 8, 8)))  # in memory, in the file
                offset += 176 + number(offset + 136, 4)
            for grid_size, file_size in sizes:
                yield offset, grid_size, codec
                offset += file_size

    def raw_grids():
        """(offset, size, codec) of the grids of a raw grid buffer (the size is in each grid)"""
        offset = 0
        while offset + 40 <= len(data) and data[offset:offset + 8].tobytes() in grid_magics:
            size = number(offset + 32, 8)
            yield offset, size, 0
            offset += size

    grids = list(file_grids())
    first = grids[0] if grids else None
    if first is None or first[0] >= len(data) or (
            first[2] not in (1, 2) and data[first[0]:first[0] + 8].tobytes() not in grid_magics):
        grids = list(raw_grids())  # not a file with meta data: a raw grid buffer
    if grid_index >= len(grids):
        raise ValueError(f"{file_path}: not a NanoVDB file or no grid {grid_index} ({len(grids)} grids)")
    offset, size, codec = grids[grid_index]
    if codec != 0:
        raise ValueError(f"{file_path}: compressed NanoVDB file (ZIP/BLOSC); save it without compression")
    grid = np.array(data[offset:offset + size])
    if len(grid) != size or grid[:8].tobytes() not in grid_magics:
        raise ValueError(f"{file_path}: invalid NanoVDB grid {grid_index}")
    # One grid (barney needs a buffer of one grid): index 0 of 1, then without the checksum
    if int.from_bytes(grid[24:32].tobytes(), 'little') != 1 << 32:
        grid[24:32] = np.frombuffer((1 << 32).to_bytes(8, 'little'), dtype=np.uint8)
        grid[8:16] = 255
    print(f'Loaded NanoVDB grid {grid_index}: {size} bytes')
    return grid
