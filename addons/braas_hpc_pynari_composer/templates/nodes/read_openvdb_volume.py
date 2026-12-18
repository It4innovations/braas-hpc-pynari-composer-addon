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
def read_openvdb_volume(file_path, grid_name=''):
    """Read a grid of an OpenVDB file (the first one without grid_name) with
    pyopenvdb. Returns (volume_data, dimension, origin, spacing)."""
    import openvdb as vdb
    grids = vdb.readAllGridMetadata(file_path)
    if grid_name:
        for grid in grids:
            if grid.name == grid_name:
                break
        else:
            raise ValueError(f"Grid {grid_name!r} not found in OpenVDB file.")
    else:
        if len(grids) == 0:
            raise ValueError("No grids found in OpenVDB file")
        grid = grids[0]
        print(f"Using grid: {grid.name}")

    bbox = grid.evalActiveVoxelBoundingBox()
    dim = bbox[1] - bbox[0] + vdb.Vec3i(1, 1, 1)
    dimension = np.array([dim.x, dim.y, dim.z], dtype=np.int32)

    transform = grid.transform
    voxel_size = transform.voxelSize()
    spacing = np.array([voxel_size[0], voxel_size[1], voxel_size[2]], dtype=np.float32)
    world_min = transform.indexToWorld(bbox[0])
    origin = np.array([world_min.x, world_min.y, world_min.z], dtype=np.float32)

    volume_data = np.zeros((dim.z, dim.y, dim.x), dtype=np.float32)
    grid.copyToArray(volume_data)
    print(f'Loaded OpenVDB volume: shape={volume_data.shape}, origin={origin}, spacing={spacing}')
    return volume_data, dimension, origin, spacing
