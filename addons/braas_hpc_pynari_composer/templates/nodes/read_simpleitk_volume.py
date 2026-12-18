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
def read_simpleitk_volume(file_path):
    """Read a medical image (DICOM, NIfTI, MHA, ...) with SimpleITK. Returns
    (volume_data, dimension): float32 array (Z, Y, X) and its shape."""
    import SimpleITK as sitk
    reader = sitk.ImageFileReader()
    reader.SetFileName(file_path)
    volume_data = sitk.GetArrayFromImage(reader.Execute()).astype(np.float32)
    return volume_data, np.array(volume_data.shape, dtype=np.int32)
