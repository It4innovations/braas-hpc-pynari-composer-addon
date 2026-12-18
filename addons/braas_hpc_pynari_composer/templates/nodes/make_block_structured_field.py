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
def make_block_structured_field(device, block_origins=None, block_dimensions=None, block_levels=None, data=None,
                                existing=None):
    """Spatial field of AMR blocks (barney 'blockStructured'): for each block
    its origin (M, 3) and dimensions (M, 3) in cells of its level and its
    level (M,) (cells of level L have the size 1 / 2^L); data are the cell
    values (float) of all blocks, block after block, x fastest."""
    if block_origins is None or block_dimensions is None or block_levels is None or data is None:
        raise ValueError("Block structured field: the block origins, dimensions, levels and data are required")
    # pynari copies the memory of the arrays: contiguous, the int32 values as uint32 (copied as they are)
    origins = np.ascontiguousarray(block_origins, dtype=np.int32).reshape(-1, 3)
    dimensions = np.ascontiguousarray(block_dimensions, dtype=np.int32).reshape(-1, 3)
    levels = np.ascontiguousarray(block_levels, dtype=np.int32).reshape(-1)
    values = np.ascontiguousarray(data, dtype=np.float32).reshape(-1)
    if not len(origins) == len(dimensions) == len(levels):
        raise ValueError(f"Block structured field: {len(origins)} origins, {len(dimensions)} dimensions and "
                         f"{len(levels)} levels (one of each per block)")
    cells = int(np.prod(dimensions.astype(np.int64), axis=1).sum())
    if cells != len(values):
        raise ValueError(f"Block structured field: {len(values)} values for {cells} cells of the blocks")
    field = existing if existing is not None else device.newSpatialField('blockStructured')
    field.setParameter('block.origin', pynari.ARRAY1D, device.newArray1D(pynari.INT32_VEC3, origins.view(np.uint32)))
    field.setParameter('block.dimensions', pynari.ARRAY1D,
                       device.newArray1D(pynari.INT32_VEC3, dimensions.view(np.uint32)))
    field.setParameter('block.level', pynari.ARRAY1D, device.newArray1D(pynari.INT32, levels.view(np.uint32)))
    field.setParameter('data', pynari.ARRAY1D, device.newArray1D(pynari.FLOAT32, values))
    field.commitParameters()
    return field
