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
def make_principled_volume(device, field=None, colors=None, opacities=None, opacity=1.0, unit_distance=1.0,
                           value_range=(0.0, 1.0), anisotropy=0.0, emission_strength=0.0, emission_map=None,
                           color_ramp=False, visible=True, existing=None):
    """Principled volume (barney 'principledVolume', like the Principled Volume of Cycles): the values in
    value_range are mapped to the scattering color (the albedo, numpy (N, 3) or (N, 4)) and the opacity
    ((N,) array, or the alpha of RGBA colors, or the uniform opacity); the density (extinction per unit
    length) is opacity / unit_distance. anisotropy is the Henyey-Greenstein g. Emission: emission_strength
    times the emission_map ((N, 4): RGB color, alpha mask) or, with color_ramp and no emission_map, times
    the color/opacity transfer function. Barney needs BARNEY_USE_MULTI_SCATTERING for the scattering and
    the emission of this volume (renderer: volumeMultiScatter, maxVolumeBounces)."""
    volume = existing if existing is not None else device.newVolume('principledVolume')
    volume.setParameter('value', pynari.SPATIAL_FIELD, field)
    volume.setParameter('valueRange', pynari.FLOAT32_BOX1, value_range)
    volume.setParameter('unitDistance', pynari.FLOAT32, unit_distance)
    volume.setParameter('anisotropy', pynari.FLOAT32, anisotropy)
    volume.setParameter('emissionStrength', pynari.FLOAT32, emission_strength)
    volume.setParameter('colorRamp', pynari.BOOL, color_ramp)
    volume.setParameter('visible', pynari.BOOL, visible)
    if colors is not None:
        colors = np.ascontiguousarray(colors, dtype=np.float32)
        if opacities is not None and colors.shape[1] == 4:
            colors = np.ascontiguousarray(colors[:, :3])  # the opacity array replaces the alpha
        color_type = pynari.float4 if colors.shape[1] == 4 else pynari.float3
        volume.setParameter('color', pynari.ARRAY1D, device.newArray1D(color_type, colors))
    if opacities is not None:
        volume.setParameter('opacity', pynari.ARRAY1D,
                            device.newArray1D(pynari.FLOAT32, np.ascontiguousarray(opacities, dtype=np.float32)))
    else:
        volume.setParameter('opacity', pynari.FLOAT32, opacity)
    if emission_map is not None:
        emission_map = np.ascontiguousarray(emission_map, dtype=np.float32)
        map_type = {1: pynari.FLOAT32, 3: pynari.float3, 4: pynari.float4}[1 if emission_map.ndim == 1 else emission_map.shape[1]]
        volume.setParameter('emissionMap', pynari.ARRAY1D, device.newArray1D(map_type, emission_map))
    volume.commitParameters()
    return volume
