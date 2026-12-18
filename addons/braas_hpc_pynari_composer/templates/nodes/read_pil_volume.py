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
def read_pil_volume(file_path):
    """Read a multi-frame image (e.g. TIFF stack) with PIL. Returns
    (volume_data, dimension): float32 array (height, width, frames) and its shape."""
    from PIL import Image
    dataset = Image.open(file_path)
    h, w = np.shape(dataset)
    # dtype of the image mode
    dtype = np.float32
    if dataset.mode == 'I;16':
        dtype = np.uint16
    elif dataset.mode == 'I':
        dtype = np.int32
    volume_data = np.zeros((h, w, dataset.n_frames), dtype=dtype)
    for i in range(dataset.n_frames):
        dataset.seek(i)
        volume_data[:, :, i] = np.array(dataset)
    volume_data = volume_data.astype(np.float32)
    return volume_data, np.array(volume_data.shape, dtype=np.int32)
