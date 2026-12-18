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
def make_color_ramp(positions, colors, samples=256, interpolation='linear'):
    """Colors RGBA (samples, 4) float32 of a color ramp, sampled at samples
    evenly spaced positions from 0 to 1 (like the Color Ramp of Blender).

    positions are the positions (0-1) of the color stops, colors their RGBA
    colors; the stops are sorted by position. interpolation between the stops:
    'constant' - the color of the last stop at or before the position,
    'linear'   - linear interpolation,
    'ease'     - smooth interpolation (ease in and out, as Blender's Ease).
    Before the first and after the last stop the color of that stop."""
    positions = np.asarray(positions, dtype=np.float64).reshape(-1)
    colors = np.asarray(colors, dtype=np.float64).reshape(len(positions), -1)
    order = np.argsort(positions, kind='stable')
    positions, colors = positions[order], colors[order]
    t = np.linspace(0.0, 1.0, samples) if samples > 1 else np.zeros(1)
    last = len(positions) - 1
    # Stop at or before each sample (-1: before the first stop)
    left = np.searchsorted(positions, t, side='right') - 1
    lo = np.clip(left, 0, last)
    if interpolation == 'constant':
        return np.ascontiguousarray(colors[lo], dtype=np.float32)
    hi = np.clip(left + 1, 0, last)
    span = positions[hi] - positions[lo]
    f = np.where(span > 0.0, (t - positions[lo]) / np.where(span > 0.0, span, 1.0), 0.0)
    f = np.clip(f, 0.0, 1.0)
    if interpolation == 'ease':
        f = f * f * (3.0 - 2.0 * f)
    out = colors[lo] + (colors[hi] - colors[lo]) * f[:, None]
    return np.ascontiguousarray(out, dtype=np.float32)
