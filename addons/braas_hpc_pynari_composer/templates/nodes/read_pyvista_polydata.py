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
def read_pyvista_polydata(file_path, triangulate=True, compute_normals=False):
    """Read a surface mesh with PyVista (OBJ, STL, PLY, VTK, VTP, ...).

    Returns the numpy arrays (indices, vertices, normals, colors, tex_coords):
    triangles (M, 3) uint32, vertices (N, 3), normals (N, 3) or None, colors
    RGBA (N, 4) or None (point data 'RGBA'/'RGB' or active scalars with 3 or 4
    components) and texture coordinates (N, 2) or None.
    """
    import pyvista as pv
    mesh = pv.read(file_path)
    if triangulate:
        mesh = mesh.triangulate()

    vertices = np.asarray(mesh.points, dtype=np.float32)

    # Faces are [n, i0, ..., n, i0, ...]
    faces = np.asarray(mesh.faces)
    if faces.size % 4 == 0 and np.all(faces[::4] == 3):
        # Triangles only
        indices = faces.reshape(-1, 4)[:, 1:4].astype(np.uint32)
    else:
        # Polygons of any size are split into triangles (fan)
        triangles = []
        i = 0
        while i < len(faces):
            n = int(faces[i])
            polygon = faces[i + 1:i + 1 + n]
            for k in range(1, n - 1):
                triangles.append((polygon[0], polygon[k], polygon[k + 1]))
            i += n + 1
        indices = np.array(triangles, dtype=np.uint32).reshape(-1, 3)

    if compute_normals and (mesh.point_normals is None or len(mesh.point_normals) == 0):
        mesh.compute_normals(inplace=True)
    if mesh.point_normals is not None and len(mesh.point_normals) > 0:
        normals = np.asarray(mesh.point_normals, dtype=np.float32)
    else:
        normals = None

    colors = None
    if 'RGBA' in mesh.point_data:
        colors = np.asarray(mesh.point_data['RGBA'], dtype=np.float32) / 255.0
    elif 'RGB' in mesh.point_data:
        rgb = np.asarray(mesh.point_data['RGB'], dtype=np.float32) / 255.0
        colors = np.c_[rgb, np.ones(rgb.shape[0], dtype=np.float32)]
    elif mesh.active_scalars is not None and np.ndim(mesh.active_scalars) == 2 \
            and np.shape(mesh.active_scalars)[1] in (3, 4):
        # Active scalars with 3 or 4 components are colors (1 component values are
        # not: map them with a Transfer Function or Color Ramp)
        scalars = np.asarray(mesh.active_scalars)
        colors = scalars.astype(np.float32)
        if scalars.dtype == np.uint8:
            colors = colors / 255.0
        if colors.shape[1] == 3:
            colors = np.c_[colors, np.ones(len(colors), dtype=np.float32)]

    tcoords = getattr(mesh, 'active_texture_coordinates', None)
    tex_coords = None if tcoords is None else np.asarray(tcoords, dtype=np.float32)[:, :2]
    return indices, vertices, normals, colors, tex_coords
