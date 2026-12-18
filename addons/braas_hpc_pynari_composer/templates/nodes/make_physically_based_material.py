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
def make_physically_based_material(device, base_color=(1.0, 1.0, 1.0), base_color_sampler=None,
                                   base_color_attribute=None, emissive=(0.0, 0.0, 0.0),
                                   specular_color=(1.0, 1.0, 1.0), opacity=1.0, metallic=1.0, roughness=1.0,
                                   specular=0.0, transmission=0.0, ior=1.5, occlusion=1.0, clearcoat=0.0,
                                   clearcoat_roughness=0.0, sheen_color=(0.0, 0.0, 0.0), sheen_roughness=0.0,
                                   attenuation_color=(1.0, 1.0, 1.0), thickness=0.0,
                                   attenuation_distance=float('inf'), iridescence=0.0, iridescence_thickness=0.0,
                                   iridescence_ior=1.3, diffuse_transmission=0.0, alpha_mode=None,
                                   alpha_cutoff=0.5, normal_sampler=None, clearcoat_normal_sampler=None,
                                   existing=None):
    """Physically based material (as glTF); the base color is an RGB tuple
    or, with base_color_sampler, a texture (Image2D Sampler) or, with
    base_color_attribute, an attribute of the geometry ('color', 'attribute0'
    to 'attribute3'). The defaults of the other parameters are those of
    barney. alpha_mode: None (not set: opaque, the opacity is not used),
    'opaque', 'blend' (the opacity makes it transparent) or 'mask' (cut out
    where the opacity is below alpha_cutoff). normal_sampler and
    clearcoat_normal_sampler: normal maps (a sampler of a tangent-space normal
    texture, RGB 0-1 as glTF; the tangents of the geometry or, without them,
    a frame from the normal)."""
    material = existing if existing is not None else device.newMaterial('physicallyBased')
    if base_color_sampler is not None:
        material.setParameter('baseColor', pynari.SAMPLER, base_color_sampler)
    elif base_color_attribute is not None:
        material.setParameter('baseColor', pynari.STRING, base_color_attribute)
    else:
        material.setParameter('baseColor', pynari.float3, base_color)
    for name, value in (('emissive', emissive), ('specularColor', specular_color), ('sheenColor', sheen_color),
                        ('attenuationColor', attenuation_color)):
        material.setParameter(name, pynari.float3, value)
    for name, value in (('opacity', opacity), ('metallic', metallic), ('roughness', roughness),
                        ('specular', specular), ('transmission', transmission), ('ior', ior),
                        ('occlusion', occlusion), ('clearcoat', clearcoat),
                        ('clearcoatRoughness', clearcoat_roughness), ('sheenRoughness', sheen_roughness),
                        ('thickness', thickness), ('attenuationDistance', attenuation_distance),
                        ('iridescence', iridescence), ('iridescenceThickness', iridescence_thickness),
                        ('iridescenceIor', iridescence_ior), ('diffuseTransmission', diffuse_transmission)):
        material.setParameter(name, pynari.FLOAT32, value)
    # Normal maps (barney: sampler only, the parameter is left unset without one)
    for name, sampler in (('normal', normal_sampler), ('clearcoatNormal', clearcoat_normal_sampler)):
        if sampler is not None:
            material.setParameter(name, pynari.SAMPLER, sampler)
        elif existing is not None:
            material.unsetParameter(name)  # set by an earlier update
    if alpha_mode is not None:
        material.setParameter('alphaMode', pynari.STRING, alpha_mode)
        material.setParameter('alphaCutoff', pynari.FLOAT32, alpha_cutoff)
    elif existing is not None:
        material.unsetParameter('alphaMode')  # set by an earlier update
        material.unsetParameter('alphaCutoff')
    material.commitParameters()
    return material
