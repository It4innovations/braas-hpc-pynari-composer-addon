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
"""Automatic layout of node trees (operator and function used by the MCP tool auto_layout).

- Columns by dependency depth: the nodes without consumers (outputs) are in the
  right column, every other node is one column left of its furthest consumer,
  so all links go from left to right.
- Bands: each node linked into a socket that takes several links (World
  Surfaces/Volumes/Lights/Instances, Group ...) starts a branch; the branch is
  the node with everything upstream of it. Branches are stacked vertically
  below the main band (output, frame, camera, renderer, world).
- Frames: with frames=True each band gets a frame (NodeFrame) labelled after
  the branch. Frames made by the layout are marked and are replaced on the
  next run; frames made by the user are kept.
"""

import bpy

AUTO_FRAME_KEY = "pynari_auto_frame"

ROW_HEIGHT = 22.0
HEADER_HEIGHT = 36.0
# Node properties of the Node base type (not drawn by draw_buttons)
_BASE_PROPERTIES = None


def _base_properties():
    global _BASE_PROPERTIES
    if _BASE_PROPERTIES is None:
        _BASE_PROPERTIES = {p.identifier for p in bpy.types.Node.bl_rna.properties}
    return _BASE_PROPERTIES


def node_size(node):
    """(width, height) of a node in the editor; the height is estimated when
    the node has not been drawn yet (e.g. background mode)"""
    width = float(node.width)
    if node.bl_idname == 'NodeReroute':
        return 16.0, 16.0
    height = HEADER_HEIGHT
    for socket in node.outputs:
        if socket.enabled and not socket.hide:
            height += ROW_HEIGHT
    for socket in node.inputs:
        if not socket.enabled or socket.hide:
            continue
        rows = 1
        if not socket.is_linked and socket.bl_idname.startswith('NodeSocketVector'):
            rows = 3 if '2D' in socket.bl_idname else 4
        height += rows * ROW_HEIGHT
    props = [p for p in node.bl_rna.properties
             if p.identifier not in _base_properties() and not p.is_hidden and p.type != 'COLLECTION']
    height += min(len(props), 12) * ROW_HEIGHT
    try:
        drawn = node.dimensions.y / max(bpy.context.preferences.system.ui_scale, 0.1)
    except (AttributeError, TypeError):
        drawn = 0.0
    return width, max(height, drawn)


def _get_location(node):
    return tuple(node.location_absolute) if hasattr(node, 'location_absolute') else tuple(node.location)


def _set_location(node, x, y):
    if hasattr(node, 'location_absolute'):
        node.location_absolute = (x, y)
    else:
        node.location = (x, y)


def _is_auto_frame(node):
    try:
        return node.bl_idname == 'NodeFrame' and bool(node.get(AUTO_FRAME_KEY))
    except TypeError:
        return False


def _multi_input(socket):
    return getattr(socket, 'link_limit', 1) > 1 or getattr(socket, 'is_multi_input', False)


def auto_layout(tree, frames=True, spacing_x=80.0, spacing_y=40.0):
    """Lay out the nodes of tree in columns by dependency depth, branches in
    bands (framed with frames=True). Returns a summary dict."""
    spacing_x = max(float(spacing_x), 10.0)
    spacing_y = max(float(spacing_y), 10.0)

    # Frames made by an earlier layout are removed (their nodes stay)
    for frame in [n for n in tree.nodes if _is_auto_frame(n)]:
        for node in tree.nodes:
            if node.parent == frame:
                location = _get_location(node)
                node.parent = None
                _set_location(node, *location)
        tree.nodes.remove(frame)

    nodes = [n for n in tree.nodes if n.bl_idname != 'NodeFrame']
    if not nodes:
        return {"nodes": 0, "columns": 0, "bands": 0, "frames": 0}

    # Old bounding box (the new layout keeps its top right corner)
    old_right = max(_get_location(n)[0] + node_size(n)[0] for n in nodes)
    old_top = max(_get_location(n)[1] for n in nodes)

    index = {n.as_pointer(): i for i, n in enumerate(nodes)}
    consumers = [[] for _ in nodes]   # (consumer index, to_socket)
    producers = [[] for _ in nodes]   # (producer index, to_socket)
    for link in tree.links:
        a = index.get(link.from_node.as_pointer())
        b = index.get(link.to_node.as_pointer())
        if a is None or b is None or a == b:
            continue
        consumers[a].append((b, link.to_socket))
        producers[b].append((a, link.to_socket))

    # Depth: longest path to a node without consumers
    depth = [None] * len(nodes)

    def get_depth(i, stack):
        if depth[i] is not None:
            return depth[i]
        if i in stack:
            return 0  # cycle (not possible in valid trees)
        stack.add(i)
        d = 0
        for c, _ in consumers[i]:
            d = max(d, get_depth(c, stack) + 1)
        stack.discard(i)
        depth[i] = d
        return d

    for i in range(len(nodes)):
        get_depth(i, set())

    # Bands: branches start at the producers linked into multi-input sockets,
    # collectors nearer to the output first (the World before a Group)
    band_of = [None] * len(nodes)
    bands = [{"label": "Scene", "nodes": []}]
    collectors = sorted(range(len(nodes)), key=lambda i: (depth[i], -_get_location(nodes[i])[1]))

    def upstream(i, band):
        todo = [i]
        while todo:
            j = todo.pop()
            if band_of[j] is not None:
                continue
            band_of[j] = band
            todo.extend(p for p, _ in producers[j])

    for c in collectors:
        node = nodes[c]
        for socket in node.inputs:
            if not _multi_input(socket):
                continue
            for p, to_socket in producers[c]:
                if to_socket != socket or band_of[p] is not None:
                    continue
                root = nodes[p]
                bands.append({"label": f"{socket.name}: {root.label or root.name}", "nodes": []})
                upstream(p, len(bands) - 1)
    for i in range(len(nodes)):
        if band_of[i] is None:
            band_of[i] = 0
        bands[band_of[i]]["nodes"].append(i)
    # Nodes without any link go to a band of their own
    loose = [i for i in bands[0]["nodes"] if not consumers[i] and not producers[i]]
    if loose and len(loose) < len(nodes):
        bands[0]["nodes"] = [i for i in bands[0]["nodes"] if i not in loose]
        bands.append({"label": "Unconnected", "nodes": loose})
    bands = [b for b in bands if b["nodes"]]

    # Columns: right edge of each depth
    sizes = [node_size(n) for n in nodes]
    max_depth = max(depth)
    col_width = [0.0] * (max_depth + 1)
    for i, d in enumerate(depth):
        col_width[d] = max(col_width[d], sizes[i][0])
    right = [0.0] * (max_depth + 1)
    for d in range(1, max_depth + 1):
        right[d] = right[d - 1] - col_width[d - 1] - spacing_x
    left = [right[d] - col_width[d] for d in range(max_depth + 1)]

    # Rows: in each band, columns from the right; a node is put at the mean
    # height of its consumers, below the nodes already in its column
    pos = [None] * len(nodes)
    order_y = [_get_location(n)[1] for n in nodes]
    # A band is a rectangle over the columns of its nodes; it goes below the
    # bands already in these columns (branches start beside the main band)
    column_bottom = [0.0] * (max_depth + 1)
    frame_gap = 60.0 if frames else 0.0
    band_ranges = []
    for band in bands:
        members = band["nodes"]
        first, last = min(depth[i] for i in members), max(depth[i] for i in members)
        top = min(column_bottom[first:last + 1]) - frame_gap
        free = {}
        bottom = top
        for d in range(max_depth + 1):
            column = [i for i in members if depth[i] == d]
            targets = {}
            for i in column:
                ys = [pos[c][1] for c, _ in consumers[i] if pos[c] is not None]
                targets[i] = sum(ys) / len(ys) if ys else None
            column.sort(key=lambda i: (-(targets[i] if targets[i] is not None else top), -order_y[i]))
            for i in column:
                y = top if targets[i] is None else targets[i]
                y = min(y, free.get(d, top))
                pos[i] = (left[d], y)
                free[d] = y - sizes[i][1] - spacing_y
                bottom = min(bottom, y - sizes[i][1])
        band_ranges.append((band, top, bottom))
        for d in range(first, last + 1):
            column_bottom[d] = bottom - spacing_y * 2

    # Move the layout to the old top right corner
    dx = old_right - right[0]
    dy = old_top
    for i, node in enumerate(nodes):
        _set_location(node, pos[i][0] + dx, pos[i][1] + dy)

    made_frames = 0
    if frames and len(bands) > 1:
        for band, _top, _bottom in band_ranges:
            members = [nodes[i] for i in band["nodes"]]
            # Nodes in frames of the user stay there
            free_members = [n for n in members if n.parent is None]
            if len(free_members) < 1:
                continue
            frame = tree.nodes.new('NodeFrame')
            frame.label = band["label"][:60]
            frame.name = "Layout " + band["label"][:50]
            frame[AUTO_FRAME_KEY] = True
            frame.shrink = True
            frame.label_size = 16
            for node in free_members:
                location = _get_location(node)
                node.parent = frame
                _set_location(node, *location)
            made_frames += 1

    return {"nodes": len(nodes), "columns": max_depth + 1, "bands": len(bands), "frames": made_frames}


class PYNARICOMPOSER_OT_auto_layout(bpy.types.Operator):
    """Arrange the nodes in columns by their dependencies, branches framed"""
    bl_idname = "pynari_composer.auto_layout"
    bl_label = "Auto Layout"
    bl_options = {'REGISTER', 'UNDO'}

    frames: bpy.props.BoolProperty(  # type: ignore
        name="Frames",
        default=True,
        description="Group the branches (surfaces, volumes, lights, ...) in frames",
    )
    spacing_x: bpy.props.FloatProperty(  # type: ignore
        name="Column Spacing", default=80.0, min=10.0, max=1000.0,
    )
    spacing_y: bpy.props.FloatProperty(  # type: ignore
        name="Row Spacing", default=40.0, min=10.0, max=1000.0,
    )

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return space is not None and space.type == 'NODE_EDITOR' and space.edit_tree is not None

    def execute(self, context):
        result = auto_layout(context.space_data.edit_tree, self.frames, self.spacing_x, self.spacing_y)
        self.report({'INFO'}, f"Arranged {result['nodes']} nodes in {result['columns']} columns")
        return {'FINISHED'}


def draw_layout_button(self, context):
    """Added to the PYNARI Composer panel of the node editor"""
    self.layout.operator(PYNARICOMPOSER_OT_auto_layout.bl_idname, icon='NODETREE')


def _composer_panel():
    return getattr(bpy.types, "PYNARICOMPOSER_PT_composer_panel", None)


def register():
    bpy.utils.register_class(PYNARICOMPOSER_OT_auto_layout)
    panel = _composer_panel()
    if panel is not None:
        panel.append(draw_layout_button)


def unregister():
    panel = _composer_panel()
    if panel is not None:
        try:
            panel.remove(draw_layout_button)
        except (ValueError, AttributeError):
            pass
    bpy.utils.unregister_class(PYNARICOMPOSER_OT_auto_layout)
