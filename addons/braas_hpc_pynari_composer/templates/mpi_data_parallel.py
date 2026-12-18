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
# Template of the MPI data parallel rendering (output nodes with "MPI (data parallel)", see mpi_codegen.py).
#
# The code below the start line is copied into the generated script after the
# functions of the nodes; mpi_codegen.py then wraps the node functions that
# make fields and geometries (e.g. make_sphere_geometry =
# mpi_partition_geometry(make_sphere_geometry, 'sphere')). The code uses the
# names of the generated script: np, pynari, mpi_comm, mpi_rank and mpi_size
# (set at the device initialization).
import numpy as np
import pynari

mpi_comm, mpi_rank, mpi_size = None, 0, 1

# --- template start ---
# MPI data parallel rendering
####################################################################################################
# Every rank runs this script and makes the whole scene (camera, materials,
# lights, ...), but only its part of the data: the node functions that make
# spatial fields and geometries are wrapped below, so that each rank keeps its
# part. barney renders the parts of all ranks together (one data group per
# rank); rank 0 gets the image.
import sys
import time


def mpi_abort_on_error(kind, value, traceback):
    """An error on one rank ends all ranks (the others would wait for it forever)"""
    sys.__excepthook__(kind, value, traceback)
    sys.stderr.flush()
    mpi_comm.Abort(1)


sys.excepthook = mpi_abort_on_error

# How the primitives of a geometry are split among the ranks:
# 'spatial'     - sorted along the longest axis of their bounds, then in equal parts (compact parts)
# 'chunk'       - equal parts in the order of the arrays
# 'round_robin' - primitive i belongs to rank i % mpi_size
mpi_geometry_split = 'spatial'


def mpi_part_range(count):
    """Range [begin, end) of the part of this rank of count items"""
    return count * mpi_rank // mpi_size, count * (mpi_rank + 1) // mpi_size


def mpi_select(centers):
    """Indices (ascending) of the items of this rank; centers (M, 3) are the
    positions of the items (see mpi_geometry_split)"""
    count = len(centers)
    if mpi_geometry_split == 'round_robin':
        return np.arange(mpi_rank, count, mpi_size)
    order = np.arange(count)
    if mpi_geometry_split == 'spatial' and count > 0:
        extent = centers.max(axis=0) - centers.min(axis=0)
        order = np.argsort(centers[:, int(np.argmax(extent))], kind='stable')
    begin, end = mpi_part_range(count)
    return np.sort(order[begin:end])


def mpi_structured_slab(data, origin, spacing):
    """Part of a regular grid of values (nz, ny, nx) of this rank: a slab of
    whole cells along the longest axis. Neighbouring slabs share the layer of
    values at their border (one ghost layer), so the values between them are
    interpolated as in the whole grid and no cell is rendered twice. Returns
    the values and the origin of the slab."""
    data = np.asarray(data)
    spacing = [float(s) for s in spacing]
    origin = [float(o) for o in origin]
    # numpy axes (z, y, x) -> axes x, y, z
    extent = [(data.shape[2 - a] - 1) * abs(spacing[a]) for a in range(3)]
    axis = int(np.argmax(extent))
    cells = data.shape[2 - axis] - 1
    begin, end = mpi_part_range(cells)
    if begin == end:
        # more ranks than cells: an empty part would be invalid, the rank gets the last cell twice
        # (a thin slab rendered twice instead of none)
        begin, end = max(cells - 1, 0), max(cells, 1)
    index = [slice(None)] * 3
    index[2 - axis] = slice(begin, end + 1)
    origin[axis] += begin * spacing[axis]
    return np.ascontiguousarray(data[tuple(index)]), tuple(origin)


def mpi_partition_structured_field(make_field):
    """make_structured_regular_field() that makes the slab of this rank"""
    def make_part(device, data=None, origin=(0.0, 0.0, 0.0), spacing=(1.0, 1.0, 1.0), **kwargs):
        if data is not None:
            data, origin = mpi_structured_slab(data, origin, spacing)
            print(f"@mpi rank {mpi_rank}: structured field slab {data.shape[::-1]} at {origin}")
        return make_field(device, data=data, origin=origin, spacing=spacing, **kwargs)
    return make_part


# Geometries: vertices per primitive (without indices), arrays per vertex, arrays per primitive
MPI_GEOMETRY_KINDS = {
    'sphere': (1, ('radiuses', 'colors'), ()),
    'triangle': (3, ('normals', 'colors', 'tex_coords'), ()),
    'quad': (4, ('normals', 'colors', 'tex_coords'), ()),
    'cylinder': (2, (), ('radiuses', 'colors')),
    'cone': (2, ('radiuses',), ('colors',)),
    'curve': (1, ('radiuses',), ('colors',)),  # index i: the segment of the points i and i + 1
}


def mpi_partition_geometry(make_geometry, kind):
    """Geometry node function that makes the primitives of this rank (see
    mpi_geometry_split). The vertices used by them are kept (except for
    curves, whose segments need the next point), the indices renumbered."""
    per_primitive, vertex_arrays, primitive_arrays = MPI_GEOMETRY_KINDS[kind]

    def make_part(device, vertices=None, indices=None, **kwargs):
        if vertices is None:
            return make_geometry(device, vertices=vertices, indices=indices, **kwargs)
        vertices = np.asarray(vertices, dtype=np.float32).reshape(-1, 3)
        implicit = indices is None
        if implicit:
            count = len(vertices) - 1 if kind == 'curve' else len(vertices) // per_primitive
            indices = np.arange(max(count, 0) * per_primitive)
        primitives = np.asarray(indices).astype(np.int64).reshape(-1, per_primitive)
        if kind == 'curve':
            centers = 0.5 * (vertices[primitives[:, 0]] + vertices[primitives[:, 0] + 1])
        else:
            centers = vertices[primitives].mean(axis=1)
        selected = mpi_select(centers)
        if len(selected) == 0:
            # an empty geometry is invalid: the rank gets the first primitive of the whole geometry
            selected = np.arange(min(1, len(primitives)))
        primitives = primitives[selected]
        for name in primitive_arrays:
            if kwargs.get(name) is not None:
                kwargs[name] = np.asarray(kwargs[name])[selected]
        if kind == 'curve':
            indices = primitives.reshape(-1).astype(np.uint32)
        else:
            used, renumbered = np.unique(primitives, return_inverse=True)
            vertices = vertices[used]
            for name in vertex_arrays:
                if kwargs.get(name) is not None:
                    kwargs[name] = np.asarray(kwargs[name])[used]
            renumbered = renumbered.reshape(-1).astype(np.uint32)
            if implicit and np.array_equal(renumbered, np.arange(len(renumbered))):
                indices = None  # consecutive vertices again: without indices, as the whole geometry
            else:
                indices = renumbered if per_primitive == 1 else renumbered.reshape(-1, per_primitive)
        print(f"@mpi rank {mpi_rank}: {kind} geometry {len(primitives)} primitives")
        return make_geometry(device, vertices=vertices, indices=indices, **kwargs)
    return make_part


def mpi_partition_unstructured_field(make_field):
    """make_unstructured_field() that makes the cells of this rank (see mpi_geometry_split)"""
    def make_part(device, vertices=None, vertex_data=None, cell_data=None, indexes=None, cell_types=None,
                  cell_index_first=None, **kwargs):
        if vertices is None or indexes is None or cell_index_first is None:
            return make_field(device, vertices=vertices, vertex_data=vertex_data, cell_data=cell_data,
                              indexes=indexes, cell_types=cell_types, cell_index_first=cell_index_first, **kwargs)
        vertices = np.asarray(vertices, dtype=np.float32).reshape(-1, 3)
        indexes = np.asarray(indexes).astype(np.int64).reshape(-1)
        first = np.asarray(cell_index_first).astype(np.int64).reshape(-1)
        sizes = np.diff(np.append(first, len(indexes)))
        centers = np.add.reduceat(vertices[indexes], first, axis=0) / np.maximum(sizes, 1)[:, None]
        selected = mpi_select(centers)
        if len(selected) == 0:
            selected = np.arange(min(1, len(first)))
        sizes = sizes[selected]
        new_first = np.cumsum(sizes) - sizes
        # the vertex indexes of the selected cells, cell after cell
        positions = np.repeat(first[selected] - new_first, sizes) + np.arange(int(sizes.sum()))
        used, renumbered = np.unique(indexes[positions], return_inverse=True)
        print(f"@mpi rank {mpi_rank}: unstructured field {len(selected)} cells")
        return make_field(
            device, vertices=vertices[used],
            vertex_data=None if vertex_data is None else np.asarray(vertex_data).reshape(-1)[used],
            cell_data=None if cell_data is None else np.asarray(cell_data).reshape(-1)[selected],
            indexes=renumbered.astype(np.uint32),
            cell_types=None if cell_types is None else np.asarray(cell_types).reshape(-1)[selected],
            cell_index_first=new_first.astype(np.uint32), **kwargs)
    return make_part


def mpi_partition_block_structured_field(make_field):
    """make_block_structured_field() that makes the AMR blocks of this rank (see mpi_geometry_split)"""
    def make_part(device, block_origins=None, block_dimensions=None, block_levels=None, data=None, **kwargs):
        if block_origins is None or block_dimensions is None or block_levels is None or data is None:
            return make_field(device, block_origins=block_origins, block_dimensions=block_dimensions,
                              block_levels=block_levels, data=data, **kwargs)
        origins = np.asarray(block_origins).astype(np.int64).reshape(-1, 3)
        dimensions = np.asarray(block_dimensions).astype(np.int64).reshape(-1, 3)
        levels = np.asarray(block_levels).astype(np.int64).reshape(-1)
        values = np.asarray(data, dtype=np.float32).reshape(-1)
        cell_size = 1.0 / (2.0 ** levels)[:, None]
        centers = (origins + 0.5 * dimensions) * cell_size
        selected = mpi_select(centers)
        if len(selected) == 0:
            selected = np.arange(min(1, len(levels)))
        cells = np.prod(dimensions, axis=1)
        offsets = np.cumsum(cells) - cells
        part = np.concatenate([values[offsets[b]:offsets[b] + cells[b]] for b in selected])
        print(f"@mpi rank {mpi_rank}: block structured field {len(selected)} blocks")
        return make_field(device, block_origins=origins[selected], block_dimensions=dimensions[selected],
                          block_levels=levels[selected], data=part, **kwargs)
    return make_part


def mpi_rank0_image_file(render_to_image_file):
    """render_to_image_file() of rank 0; the other ranks render with it"""
    def render_part(frame, file_name, **kwargs):
        mpi_comm.Barrier()
        start = time.perf_counter()
        if mpi_rank == 0:
            render_to_image_file(frame, file_name, **kwargs)
        else:
            frame.render()
            frame.get('channel.color')
        mpi_comm.Barrier()
        if mpi_rank == 0:
            print(f"@mpi: frame rendered on {mpi_size} ranks in {time.perf_counter() - start:.3f} s")
    return render_part


def mpi_share(value, poll_interval=0.001):
    """The value of rank 0 on all ranks. The other ranks wait for it without
    keeping the CPU busy (rank 0 may wait a long time for the client)."""
    if mpi_size == 1:
        return value
    if mpi_rank == 0:
        requests = [mpi_comm.isend(value, dest=rank, tag=7001) for rank in range(1, mpi_size)]
        for request in requests:
            request.wait()
        return value
    while not mpi_comm.Iprobe(source=0, tag=7001):
        time.sleep(poll_interval)
    return mpi_comm.recv(source=0, tag=7001)


def mpi_share_ctypes(*values):
    """Copy ctypes values (camera parameters of the client) from rank 0 to all ranks"""
    import ctypes
    data = mpi_share([bytes(v) for v in values] if mpi_rank == 0 else None)
    for value, raw in zip(values, data):
        ctypes.memmove(ctypes.addressof(value), raw, len(raw))
