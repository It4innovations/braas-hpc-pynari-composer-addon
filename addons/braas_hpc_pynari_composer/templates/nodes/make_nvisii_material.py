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
def make_nvisii_material(device, base_color=(0.8, 0.8, 0.8), base_color_sampler=None, base_color_attribute=None,
                         subsurface_color=(0.8, 0.8, 0.8), metallic=0.0, specular=0.5, roughness=0.5,
                         specular_tint=0.0, anisotropy=0.0, sheen=0.0, sheen_tint=0.5, clearcoat=0.0,
                         clearcoat_gloss=0.9991, ior=1.45, specular_transmission=0.0, transmission_roughness=0.04,
                         flatness=0.0, opacity=1.0, alpha_mode=None, alpha_cutoff=0.5, existing=None):
    """NVISII material of barney ('nvisii', a Disney principled BSDF); the base
    color is an RGB tuple or, with base_color_sampler, a texture or, with
    base_color_attribute, an attribute of the geometry ('color',
    'attribute0' to 'attribute3'). The defaults are those of barney.
    alpha_mode: None (not set: opaque), 'opaque', 'blend' or 'mask' (see
    make_physically_based_material())."""
    material = existing if existing is not None else device.newMaterial('nvisii')
    if base_color_sampler is not None:
        material.setParameter('baseColor', pynari.SAMPLER, base_color_sampler)
    elif base_color_attribute is not None:
        material.setParameter('baseColor', pynari.STRING, base_color_attribute)
    else:
        material.setParameter('baseColor', pynari.float3, base_color)
    material.setParameter('subsurfaceColor', pynari.float3, subsurface_color)
    for name, value in (('metallic', metallic), ('specular', specular), ('roughness', roughness),
                        ('specularTint', specular_tint), ('anisotropy', anisotropy), ('sheen', sheen),
                        ('sheenTint', sheen_tint), ('clearcoat', clearcoat), ('clearcoatGloss', clearcoat_gloss),
                        ('ior', ior), ('specularTransmission', specular_transmission),
                        ('transmissionRoughness', transmission_roughness), ('flatness', flatness),
                        ('opacity', opacity)):
        material.setParameter(name, pynari.FLOAT32, value)
    if alpha_mode is not None:
        material.setParameter('alphaMode', pynari.STRING, alpha_mode)
        material.setParameter('alphaCutoff', pynari.FLOAT32, alpha_cutoff)
    elif existing is not None:
        material.unsetParameter('alphaMode')  # set by an earlier update
        material.unsetParameter('alphaCutoff')
    material.commitParameters()
    return material
