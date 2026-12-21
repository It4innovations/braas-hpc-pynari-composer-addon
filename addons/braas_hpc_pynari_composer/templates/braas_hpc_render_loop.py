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
# Template of the BRaaS-HPC output node (PYNARIOutputBRAASHPCNode).
#
# The code below the start line is copied into the generated script as it is;
# the node then adds the call of render_loop(). The scene (frame, camera and
# world) is in the SceneServer of templates/braas_hpc_scene.py. The code uses
# the names of the generated script: np, pynari and device.
# --- template start ---
# BRAAS HPC Rendering Output
####################################################################################################
import time
import ctypes
import os
from ctypes import Array, cdll, c_void_p, c_char, c_char_p, c_int, c_int32, c_uint32, c_float, c_bool, c_ulong, POINTER

import braas_hpc_renderengine_dll as _renderengine_dll

####################################################################################################
# Matrix/Vector transformation utilities

def mul_vec(mat, vec):
    """Multiply 4x4 matrix with vector (direction/normal transformation)"""
    x, y, z = vec[0], vec[1], vec[2]
    return np.array([
        x * mat[0] + y * mat[1] + z * mat[2],
        x * mat[4] + y * mat[5] + z * mat[6],
        x * mat[8] + y * mat[9] + z * mat[10]
    ], dtype=np.float32)

def mul_point(mat, vec):
    """Multiply 4x4 matrix with point (position transformation)"""
    x, y, z = vec[0], vec[1], vec[2]
    return np.array([
        x * mat[0] + y * mat[1] + z * mat[2] + mat[3],
        x * mat[4] + y * mat[5] + z * mat[6] + mat[7],
        x * mat[8] + y * mat[9] + z * mat[10] + mat[11]
    ], dtype=np.float32)

####################################################################################################
# BRAAS HPC Render Loop

def render_loop(scene, server_host='localhost', server_port=8000, width=1024, height=768,
                use_mpi=False, use_gpujpeg=False):
    """Main rendering loop for BRAAS HPC.

    scene: the SceneServer with the frame, camera and world. The client (Blender)
    sends the view size and camera and new versions of the scene; the rendered
    pixels are sent back.
    """

    # Initialize render state
    render_time = 0.0
    acc_render_time = 0.0
    acc_samples = 0

    # Initialize MPI (data parallel): rank 0 talks to the client and shares its
    # camera with the other ranks (mpi_share()); all ranks render together. The
    # device got the communicator at its initialization.
    if use_mpi:
        from mpi4py import MPI
        mpi_comm = MPI.COMM_WORLD
        mpi_rank, mpi_size = mpi_comm.Get_rank(), mpi_comm.Get_size()
        result_recv_cam_data = 0
    else:
        mpi_comm = None
        mpi_rank = 0
        mpi_size = 1

    # Initialize renderengine_dll: pixel format of the frame
    if use_gpujpeg:
        color_format = pynari.UFIXED8_RGBA_SRGB
        if mpi_rank == 0:
            _renderengine_dll.enable_gpujpeg(1)
            _renderengine_dll.set_pixsize(8) #pynari.UFIXED8_RGBA_SRGB
    else:
        color_format = pynari.FLOAT32_VEC4
        if mpi_rank == 0:
            _renderengine_dll.enable_gpujpeg(0)
            _renderengine_dll.set_pixsize(32) #pynari.FLOAT32_VEC4

    # The library announces the pixel format in front of every frame (rank 0 only, nothing to share
    # with the other ranks); the client follows it ("Auto" pixel size of the BRaaS-HPC add-on).
    if mpi_rank == 0:
        pixel_format = f"{_renderengine_dll.get_pixsize()} bit RGBA" + (" GPUJPEG" if _renderengine_dll.is_gpujpeg() else "")
        if getattr(_renderengine_dll, 'has_pixel_format_negotiation', lambda: False)():
            print(f"Pixel format: {pixel_format} (announced to the client)")
        else:
            print(f"Pixel format: {pixel_format} - this braas_hpc_renderengine_dll does not announce it: "
                  f"select {_renderengine_dll.get_pixsize()} as Pixel Size in the BRaaS-HPC add-on preferences")

    # Initialize server connection
    if mpi_rank == 0:
        server_address = server_host.encode('utf-8')
        _renderengine_dll.server_init(server_address, server_port, int(width), int(height))

        # Check for connection errors
        if _renderengine_dll.com_error() != 0:
            print(f"Failed to connect to server at {server_host}:{server_port}")
            return 1

    print("Start rendering...")

    # Camera state storage
    view_matrix = (ctypes.c_float * 16)()
    lens = ctypes.c_float()
    nearclip = ctypes.c_float()
    farclip = ctypes.c_float()
    sensor_width = ctypes.c_float()
    sensor_height = ctypes.c_float()
    sensor_fit = ctypes.c_int32()
    view_camera_zoom = ctypes.c_float()
    view_camera_offset0 = ctypes.c_float()
    view_camera_offset1 = ctypes.c_float()
    use_view_camera = ctypes.c_int32()
    shift_x = ctypes.c_float()
    shift_y = ctypes.c_float()
    view_perspective = ctypes.c_int32()

    # Initial camera vectors (in camera/local space)
    camera_pos_local = np.array([0.0, 0.0, 0.0], dtype=np.float32)
    camera_dir_local = np.array([0.0, 0.0, -1.0], dtype=np.float32)
    camera_up_local = np.array([0.0, 1.0, 0.0], dtype=np.float32)

    # World bounds for scene information (set by prepare_scene())
    world_bounds_lower = np.zeros(3, dtype=np.float32)
    world_bounds_upper = np.zeros(3, dtype=np.float32)
    scalars_range = np.array([0.0, 1.0], dtype=np.float32)

    current_width = int(width)
    current_height = int(height)

    # Orthographic views of the client use an orthographic camera (made when needed)
    ortho_camera = None
    active_view = None  # (frame, camera) that show the view of the client
    view_received = False

    def set_view(frame, camera):
        """Give the view of the client (view_matrix, lens, ...) to the frame"""
        nonlocal ortho_camera, active_view
        # Calculate aspect ratio
        camera_aspect = float(current_width) / float(current_height)

        # Update camera in PYNARI - transform to world space using inverse view matrix
        view_matrix_np = np.array(view_matrix, dtype=np.float32)
        camera_pos_world = mul_point(view_matrix_np, camera_pos_local)
        camera_dir_world = mul_vec(view_matrix_np, camera_dir_local)
        camera_up_world = mul_vec(view_matrix_np, camera_up_local)

        if view_perspective.value == 1:
            # Orthographic view: 'lens' is the size of the shorter image side
            # (world units); Blender also shows what is behind the view point
            # (near clip < 0), so the camera is moved back by that distance.
            if ortho_camera is None:
                ortho_camera = device.newCamera('orthographic')
            view_camera = ortho_camera
            view_height = float(lens.value) if camera_aspect >= 1.0 else float(lens.value) / camera_aspect
            view_camera.setParameter('height', pynari.FLOAT32, view_height)
            camera_pos_world = camera_pos_world + camera_dir_world * min(float(nearclip.value), 0.0)
        else:
            # Perspective view: 'lens' is the vertical field of view (radians)
            view_camera = camera
            view_camera.setParameter('fovy', pynari.FLOAT32, float(lens.value))

        # Update the camera with transformed parameters
        # (plain floats: pynari would truncate numpy.float32 values to integers)
        view_camera.setParameter('aspect', pynari.FLOAT32, camera_aspect)
        view_camera.setParameter('position', pynari.FLOAT32_VEC3, tuple(float(v) for v in camera_pos_world))
        view_camera.setParameter('direction', pynari.FLOAT32_VEC3, tuple(float(v) for v in camera_dir_world))
        view_camera.setParameter('up', pynari.FLOAT32_VEC3, tuple(float(v) for v in camera_up_world))
        view_camera.commitParameters()

        # Switch the camera of the frame between perspective and orthographic
        if active_view is None or active_view[0] is not frame or active_view[1] is not view_camera:
            frame.setParameter('camera', pynari.CAMERA, view_camera)
            frame.commitParameters()
            active_view = (frame, view_camera)

    def prepare_scene(frame, camera, world):
        """Get a scene ready: pixel format, size and view of the client, one rendered sample
        (an error of a new scene shows here, while the current scene can still be used)"""
        frame.setParameter('channel.color', pynari.DATA_TYPE, color_format)
        frame.setParameter('size', pynari.uint2, [int(width), int(height)])
        frame.commitParameters()
        bbox = [float(v) for v in world.getBounds()]
        if view_received:
            set_view(frame, camera)
            frame.render()
        world_bounds_lower[:] = bbox[:3]
        world_bounds_upper[:] = bbox[3:6]

    prepare_scene(scene.frame, scene.camera, scene.world)

    render_running = True
    last_loop_time = 1.0/25.0  # Initial estimate: 40ms (25 FPS)

    # Main render loop
    while render_running:
        loop_start = time.perf_counter()

        # Receive camera data from client
        receive_start = time.perf_counter()
        if mpi_rank == 0:
            result_recv_cam_data = _renderengine_dll.recv_cam_data()

            if _renderengine_dll.com_error() != 0:
                print("TCP Error or connection closed")
                break

            # Check for resolution changes
            current_width = _renderengine_dll.get_width()
            current_height = _renderengine_dll.get_height()

            # Get camera parameters from client
            _renderengine_dll.get_camera(
                ctypes.cast(view_matrix, ctypes.c_void_p),
                ctypes.byref(lens),
                ctypes.byref(nearclip),
                ctypes.byref(farclip),
                ctypes.byref(sensor_width),
                ctypes.byref(sensor_height),
                ctypes.byref(sensor_fit),
                ctypes.byref(view_camera_zoom),
                ctypes.byref(view_camera_offset0),
                ctypes.byref(view_camera_offset1),
                ctypes.byref(use_view_camera),
                ctypes.byref(shift_x),
                ctypes.byref(shift_y),
                ctypes.byref(view_perspective)
            )

        if use_mpi:
            # The other ranks get the view size and camera of the client from rank 0
            current_width, current_height, result_recv_cam_data = mpi_share(
                (current_width, current_height, result_recv_cam_data))
            mpi_share_ctypes(view_matrix, lens, nearclip, farclip, sensor_width, sensor_height, sensor_fit,
                             view_camera_zoom, view_camera_offset0, view_camera_offset1, use_view_camera,
                             shift_x, shift_y, view_perspective)

        if current_width != width or current_height != height:
            width = current_width
            height = current_height
            print(f"Resizing to {width}x{height}")
            scene.frame.setParameter('size', pynari.uint2, [int(width), int(height)])
            scene.frame.commitParameters()
            acc_samples = 0
            acc_render_time = 0.0

        # Validate resolution
        if current_width == 0 or current_height == 0:
            print("Width or height is 0!")
            break

        if result_recv_cam_data != 0: # Camera changed
            view_received = True
            set_view(scene.frame, scene.camera)

            acc_samples = 0
            acc_render_time = 0.0

        # Receive custom BRAAS HPC data: the Command Script of the client, sent when it changes
        client_code = ''
        if mpi_rank == 0:
            data_buffer = (ctypes.c_char * 4)()
            _renderengine_dll.recv_braas_hpc_renderengine_data(data_buffer, 4)

            # Get data size
            client_code_size = ctypes.cast(data_buffer, POINTER(c_int32))[0]

            if client_code_size > 0:
                data_buffer = (ctypes.c_char * client_code_size)()
                _renderengine_dll.recv_braas_hpc_renderengine_data(data_buffer, client_code_size)
                client_code = bytes(data_buffer).decode('utf-8', 'replace')

        if use_mpi:
            # The other ranks run the code of the client too
            client_code = mpi_comm.bcast(client_code, root=0)

        if client_code:
            # A new scene or code that changes the current one (errors are printed, the scene is kept)
            active_view = None  # (keeps no object of a replaced scene)
            scene.handle(client_code, prepare_scene)
            if active_view is not None and active_view[0] is not scene.frame:
                active_view = None
            acc_samples = 0
            acc_render_time = 0.0

        # Render multiple samples based on previous loop time
        # (perf_counter: precise clock; max(): a sample may take less than its resolution)
        # Adaptive time budget: use time of previous iteration (TCP + render)
        fps_loop_time = 1.0 / max(last_loop_time, 1e-6)
        fps_budget = max(25.0, fps_loop_time * 0.8)  # Use 80% of last loop time, max 1/25ms
        render_batch_start = time.perf_counter()
        samples_this_batch = 0

        while True:
            # Render one sample
            render_start = time.perf_counter()
            scene.frame.render()
            render_time = time.perf_counter() - render_start

            acc_samples += 1
            acc_render_time += render_time
            samples_this_batch += 1

            # Check if we've exceeded the time budget
            fps_elapsed = 1.0 / max(time.perf_counter() - render_batch_start, 1e-6)
            # Stop if single render takes longer than budget (avoid getting stuck)
            fps_render = 1.0 / max(render_time, 1e-6)
            stop = fps_elapsed <= fps_budget or fps_render < fps_budget or acc_samples < 3
            if use_mpi:
                stop = mpi_comm.bcast(stop, root=0)  # all ranks render the same samples (decided by rank 0)
            if stop:
                break

        acc_fps = float(acc_samples) / acc_render_time if acc_render_time > 0.0 else 0.0

        # Map frame buffer and send pixels to client
        fb_color = scene.frame.map('channel.color')
        if mpi_rank == 0:
            _renderengine_dll.set_pixels(fb_color, False)
        scene.frame.unmap('channel.color')

        # Send scene metadata (bounds, ranges, FPS)
        if mpi_rank == 0:
            _renderengine_dll.set_braas_hpc_renderengine_range(
                world_bounds_lower.ctypes.data_as(c_void_p),
                world_bounds_upper.ctypes.data_as(c_void_p),
                scalars_range.ctypes.data_as(c_void_p),
                acc_samples,
                acc_fps
            )

        # Send pixel data to client
        if mpi_rank == 0:
            result_send_pixels = _renderengine_dll.send_pixels_data()

            if _renderengine_dll.com_error() != 0:
                print("TCP Error during send")
                break

        # Update last loop time for next iteration's time budget
        last_loop_time = time.perf_counter() - loop_start

    # Cleanup
    if mpi_rank == 0:
        _renderengine_dll.server_close_connection()

    # (MPI is not finalized here: render_loop() is called again for the next
    # client; mpi4py finalizes it at the exit)

    print("Rendering stopped.")
