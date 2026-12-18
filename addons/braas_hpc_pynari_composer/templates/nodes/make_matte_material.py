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
import pynari

# --- template start ---
def make_matte_material(device, color=(0.8, 0.8, 0.8), color_sampler=None, color_attribute=None, opacity=1.0,
                        alpha_mode=None, alpha_cutoff=0.5, existing=None):
    """Matte material; the color is an RGB tuple or, with color_sampler, a
    texture (Image2D Sampler) or, with color_attribute, an attribute of the
    geometry: 'color' (NP Colors of the geometry nodes) or 'attribute0' to
    'attribute3' (barney uses a geometry attribute only when the parameter is
    its name). alpha_mode: None (not set: opaque, the opacity is not used),
    'opaque', 'blend' (the opacity makes it transparent) or 'mask' (cut out
    where the opacity is below alpha_cutoff)."""
    material = existing if existing is not None else device.newMaterial('matte')
    if color_sampler is not None:
        material.setParameter('color', pynari.SAMPLER, color_sampler)
    elif color_attribute is not None:
        material.setParameter('color', pynari.STRING, color_attribute)
    else:
        material.setParameter('color', pynari.float3, color)
    material.setParameter('opacity', pynari.FLOAT32, opacity)
    if alpha_mode is not None:
        material.setParameter('alphaMode', pynari.STRING, alpha_mode)
        material.setParameter('alphaCutoff', pynari.FLOAT32, alpha_cutoff)
    elif existing is not None:
        material.unsetParameter('alphaMode')  # set by an earlier update
        material.unsetParameter('alphaCutoff')
    material.commitParameters()
    return material
