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
def render_to_image_file(frame, file_name, background=None):
    """Render the frame and save the image (PNG, JPEG, ... by the file name).
    With background (RGB 0-1), the pixels that show the background of the
    renderer (alpha < 1: a background color with alpha 0, e.g. with an HDRI
    light that barney shows as the background) are composited over it: the
    color of the background in the pixels is estimated from the pixels without
    anything (alpha 0) around them, as in a render with a transparent film
    composited over a color."""
    from PIL import Image
    frame.render()
    pixels = np.flipud(np.array(frame.get('channel.color')))
    if background is not None:
        rgba = pixels.astype(np.float32) / 255.0
        color = np.where(rgba[..., :3] <= 0.04045, rgba[..., :3] / 12.92, ((rgba[..., :3] + 0.055) / 1.055) ** 2.4)
        alpha = rgba[..., 3:4]
        # background seen in the image: mean of the empty pixels in blocks of 16 x 16 pixels,
        # blocks without them filled from their neighbours, then bilinear to all the pixels
        b = 16
        h, w = color.shape[0] // b * b, color.shape[1] // b * b
        empty = (alpha[:h, :w, 0] < 0.01).astype(np.float32)
        count = empty.reshape(h // b, b, w // b, b).sum(axis=(1, 3))
        total = (color[:h, :w] * empty[..., None]).reshape(h // b, b, w // b, b, 3).sum(axis=(1, 3))
        known = count > 0
        env = np.where(known[..., None], total / np.maximum(count, 1.0)[..., None], 0.0)
        for _ in range(max(env.shape[:2])):
            if known.all() or not known.any():
                break
            grown_sum = np.zeros_like(env)
            grown_count = np.zeros(known.shape, np.float32)
            for axis in (0, 1):
                for shift in (1, -1):
                    grown_sum += np.roll(env * known[..., None], shift, axis)
                    grown_count += np.roll(known, shift, axis)
            fill = ~known & (grown_count > 0)
            env[fill] = grown_sum[fill] / grown_count[fill][:, None]
            known = known | fill
        ys = np.clip((np.arange(color.shape[0]) + 0.5) / b - 0.5, 0, env.shape[0] - 1)
        xs = np.clip((np.arange(color.shape[1]) + 0.5) / b - 0.5, 0, env.shape[1] - 1)
        y0, x0 = np.floor(ys).astype(int), np.floor(xs).astype(int)
        y1, x1 = np.minimum(y0 + 1, env.shape[0] - 1), np.minimum(x0 + 1, env.shape[1] - 1)
        fy, fx = (ys - y0)[:, None, None], (xs - x0)[None, :, None]
        env = ((env[y0][:, x0] * (1 - fx) + env[y0][:, x1] * fx) * (1 - fy)
               + (env[y1][:, x0] * (1 - fx) + env[y1][:, x1] * fx) * fy)
        env = np.where(alpha < 0.01, color, env)  # the empty pixels show only the background
        color = np.clip(color + (1.0 - alpha) * (np.asarray(background, np.float32) - env), 0.0, 1.0)
        color = np.where(color <= 0.0031308, color * 12.92, 1.055 * color ** (1 / 2.4) - 0.055)
        pixels = np.rint(color * 255.0).astype(np.uint8)
    print(f'@pynari: done. saving to {file_name}')
    Image.fromarray(pixels).convert('RGB').save(file_name)
