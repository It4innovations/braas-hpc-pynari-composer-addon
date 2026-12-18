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
def read_skimage_volume(file_path):
    """Read an image or image stack (TIFF, PNG, ...) with scikit-image.
    Returns (volume_data, dimension): float32 array and its shape."""
    from skimage import io
    volume_data = io.imread(file_path).astype(np.float32)
    return volume_data, np.array(volume_data.shape, dtype=np.int32)
