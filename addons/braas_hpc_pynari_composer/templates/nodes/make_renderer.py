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
def make_renderer(device, subtype='default', background1=(0.9, 0.9, 0.9, 1.0), background2=(0.15, 0.25, 0.8, 1.0),
                  pixel_samples=1, ambient_radiance=1.0, denoise=True, background_gradient=True,
                  sample_limit=None, fade_out_denoiser=None, upscale=None, cut_plane=None,
                  max_bounce=None, max_diffuse_bounce=None, max_glossy_bounce=None, max_transmission_bounce=None,
                  clamp_direct=None, clamp_indirect=None, volume_multi_scatter=None, max_volume_bounces=None,
                  existing=None):
    """Renderer of the given subtype (e.g. 'default', 'scivis', 'pathtracer'). The background is a
    gradient between two RGBA colors (background_gradient) or the color background1.

    Optional (None: not set, the device default applies), barney names and meaning:
    sample_limit (samples accumulated), fade_out_denoiser, upscale, cut_plane (a, b, c, d),
    path length limits with the meaning of Cycles (max_bounce, max_diffuse_bounce, max_glossy_bounce,
    max_transmission_bounce; barney counts a volume scattering as a diffuse bounce unless it is built
    with BARNEY_USE_MULTI_SCATTERING, and its built-in limit is 1 diffuse bounce), clamp_direct,
    clamp_indirect, and volume_multi_scatter, max_volume_bounces (BARNEY_USE_MULTI_SCATTERING)."""
    renderer = existing if existing is not None else device.newRenderer(subtype)
    if background_gradient:
        background = np.array((background1, background2), dtype=np.float32).reshape((2, 1, 4))
        renderer.setParameter('background', pynari.ARRAY2D, device.newArray2D(pynari.float4, background))
    else:
        renderer.setParameter('background', pynari.float4, tuple(float(v) for v in background1))
    renderer.setParameter('pixelSamples', pynari.INT32, pixel_samples)
    renderer.setParameter('ambientRadiance', pynari.FLOAT32, ambient_radiance)
    renderer.setParameter('denoise', pynari.BOOL, denoise)
    for name, value in (('sampleLimit', sample_limit), ('maxBounce', max_bounce),
                        ('maxDiffuseBounce', max_diffuse_bounce), ('maxGlossyBounce', max_glossy_bounce),
                        ('maxTransmissionBounce', max_transmission_bounce), ('maxVolumeBounces', max_volume_bounces)):
        if value is not None and value >= 0:  # pynari passes only non-negative INT32 values
            renderer.setParameter(name, pynari.INT32, int(value))
    for name, value in (('fadeOutDenoiser', fade_out_denoiser), ('upscale', upscale),
                        ('volumeMultiScatter', volume_multi_scatter)):
        if value is not None:
            renderer.setParameter(name, pynari.BOOL, bool(value))
    for name, value in (('clampDirect', clamp_direct), ('clampIndirect', clamp_indirect)):
        if value is not None:
            renderer.setParameter(name, pynari.FLOAT32, float(value))
    if cut_plane is not None:
        renderer.setParameter('cutPlane', pynari.float4, tuple(float(v) for v in cut_plane))
    renderer.commitParameters()
    return renderer
