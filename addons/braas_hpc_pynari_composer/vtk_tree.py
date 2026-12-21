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
"""VTK Tree node: a VTK pipeline (PYNARI VTK tree) used inside a PYNARI Composer tree.

VTK nodes are edited in their own node editor ("PYNARI VTK" tree type, see
bvtk_nodes.core). The interface of a VTK tree (the sockets of its Group Input
and Group Output nodes, edited in the sidebar Group tab) defines the inputs and
outputs of the VTK Tree node that references it.

Generated code: the values linked to the node inputs are assigned to the Group
Input variables, the code of the nodes the outputs depend on (and of writers)
follows (variable names prefixed with the name of the VTK Tree node, so one tree
can be used by several nodes), and the values linked to the Group Output become
the node outputs. VTK sockets of the interface pass output ports
(algorithm.GetOutputPort(n)) or VTK objects (the 'self' output).
"""

import bpy
from bpy.props import PointerProperty, StringProperty
import nodeitems_utils
from nodeitems_utils import NodeItem

from . import utility
from .codegen import Code
from .base_nodes import PYNARIComposerNode, PYNARIComposerNodeCategory
from .bvtk_nodes import core as vtk_core

VTK_TREE_NODE_IDNAME = 'PYNARIVTKTreeNode'

# Built-in nodes of a VTK tree that produce no code
_NO_CODE_NODES = {'NodeGroupInput', 'NodeGroupOutput', 'NodeReroute', 'NodeFrame'}


##################################
# Interface and socket handling
##################################

def interface_sockets(tree, in_out):
    """Interface sockets ('INPUT' or 'OUTPUT') of a VTK tree, in order"""
    if tree is None:
        return []
    return [item for item in tree.interface.items_tree
            if item.item_type == 'SOCKET' and item.in_out == in_out]


def _sockets_match(sockets, items):
    if len(sockets) != len(items):
        return False
    for socket, item in zip(sockets, items):
        if (socket.identifier != item.identifier or socket.name != item.name
                or socket.bl_idname != item.socket_type):
            return False
    return True


def _sync_socket_list(sockets, items):
    """Make node sockets match interface items (links are kept by identifier)"""
    wanted = {item.identifier: item for item in items}
    for socket in list(sockets):
        item = wanted.get(socket.identifier)
        if item is None or socket.bl_idname != item.socket_type:
            sockets.remove(socket)
    existing = {socket.identifier for socket in sockets}
    for item in items:
        if item.identifier not in existing:
            sockets.new(item.socket_type, item.name, identifier=item.identifier)
    for index, item in enumerate(items):
        current = [socket.identifier for socket in sockets].index(item.identifier)
        if current != index:
            sockets.move(current, index)
        if sockets[index].name != item.name:
            sockets[index].name = item.name


_syncing = False


def sync_tree_users(tree):
    """Update the sockets of all VTK Tree nodes that reference the VTK tree"""
    global _syncing
    if _syncing:
        return
    _syncing = True
    try:
        for node in tree_users(tree):
            node.sync_sockets()
    finally:
        _syncing = False


def tree_users(tree):
    """VTK Tree nodes (in PYNARI Composer trees) that reference the VTK tree"""
    users = []
    if not hasattr(bpy.data, "node_groups"):
        # bpy.data is not available while the add-on is being registered
        return users
    for group in bpy.data.node_groups:
        if group.bl_idname != 'PYNARIComposerNodeTree':
            continue
        for node in group.nodes:
            if node.bl_idname == VTK_TREE_NODE_IDNAME and node.vtk_tree == tree:
                users.append(node)
    return users


##################################
# Code generation
##################################

def generate_tree_code(tree, prefix, input_values):
    """Generate the code of a VTK tree.

    input_values maps interface input identifiers to expressions. Returns
    (code lines, {output identifier: expression}).
    """
    body = Code()
    outputs = {}
    used_inputs = set()
    with vtk_core.var_prefix(prefix):
        # The nodes the outputs depend on, each after the nodes it depends on
        visited = set()

        def visit(node):
            if node.name in visited:
                return
            visited.add(node.name)
            for socket in node.inputs:
                # (all links: repeatable input ports of VTK nodes take several)
                for source, source_socket in utility.link_sources(socket):
                    if getattr(source, 'mute', False):
                        continue
                    if source.bl_idname == 'NodeGroupInput' and node.bl_idname != 'NodeGroupOutput':
                        # Used by a node (passed through to an output it may be None)
                        used_inputs.add(source_socket.identifier)
                    visit(source)
            if (node.bl_idname in _NO_CODE_NODES or not hasattr(node, 'generate_code')
                    or getattr(node, 'mute', False)):
                return
            body.extend(vtk_core.node_code(node))
            body.append("")

        output_nodes = [n for n in tree.nodes if n.bl_idname == 'NodeGroupOutput']
        output_node = next((n for n in output_nodes if n.is_active_output), output_nodes[0] if output_nodes else None)
        if output_node is not None:
            visit(output_node)
        # Algorithms without output ports (writers) are run too
        for node in tree.nodes:
            if (vtk_core.is_algorithm(node) and not node.mute
                    and not any(vtk_core.is_port_socket(s) for s in node.outputs)):
                visit(node)

        # Values passed in (the inputs used by the tree must be connected)
        code = Code()
        for item in interface_sockets(tree, 'INPUT'):
            var = vtk_core.group_input_var(item.identifier)
            value = input_values.get(item.identifier)
            if value is not None:
                code.append(f"{var} = {value}  # input: {utility.py_comment(item.name)}")
            elif item.identifier in used_inputs:
                message = f"VTK tree {tree.name!r}: input {item.name!r} is not connected"
                code.append(f"raise ValueError({utility.py_str(message)})")
            else:
                code.append(f"{var} = None  # input (not connected): {utility.py_comment(item.name)}")
        code.append("")
        code.extend(body)

        # Values linked to the (active) Group Output node
        for item in interface_sockets(tree, 'OUTPUT'):
            expression = "None"
            if output_node is not None:
                socket = next((s for s in output_node.inputs if s.identifier == item.identifier), None)
                if socket is not None:
                    source, source_socket = vtk_core.resolve_link_source(socket)
                    if source is not None:
                        expression = vtk_core.source_var(source, source_socket)
            outputs[item.identifier] = expression
    return code, outputs


##################################
# VTK Tree node (PYNARI Composer)
##################################

def _poll_vtk_tree(self, tree):
    return tree.bl_idname == vtk_core.VTK_TREE_IDNAME


class PYNARIVTKTreeNode(PYNARIComposerNode):
    """Runs a VTK pipeline edited in the PYNARI VTK editor"""
    bl_idname = VTK_TREE_NODE_IDNAME
    bl_label = 'VTK Tree'
    bl_icon = 'MESH_DATA'

    def _update_vtk_tree(self, context):
        self.sync_sockets()

    vtk_tree: PointerProperty(  # type: ignore
        name="VTK Tree",
        type=bpy.types.NodeTree,
        poll=_poll_vtk_tree,
        update=_update_vtk_tree,
        description="VTK node tree (PYNARI VTK editor) whose Group Input/Output sockets are the inputs and outputs of this node",
    )

    def init(self, context):
        super().init(context)
        self.width = 220

    def sockets_in_sync(self):
        return (_sockets_match(self.inputs, interface_sockets(self.vtk_tree, 'INPUT'))
                and _sockets_match(self.outputs, interface_sockets(self.vtk_tree, 'OUTPUT')))

    def sync_sockets(self):
        """Make the node sockets match the interface of the VTK tree"""
        if self.sockets_in_sync():
            return
        _sync_socket_list(self.inputs, interface_sockets(self.vtk_tree, 'INPUT'))
        _sync_socket_list(self.outputs, interface_sockets(self.vtk_tree, 'OUTPUT'))

    def draw_buttons(self, context, layout):
        layout.context_pointer_set("node", self)
        layout.template_ID(self, "vtk_tree", new=PYNARIVTK_OT_tree_new.bl_idname)
        if self.vtk_tree:
            layout.operator(PYNARIVTK_OT_tree_edit.bl_idname, text="Edit VTK Tree", icon='NODETREE')
            if not self.sockets_in_sync():
                layout.operator(PYNARIVTK_OT_sync_sockets.bl_idname, text="Update Sockets", icon='FILE_REFRESH')

    def generate_code(self, auto_gen_enabled=False):
        code = Code()
        code.append(f"# Label: {utility.py_comment(self.label or self.name)}")
        tree = self.vtk_tree
        if tree is None:
            code.append("# No VTK tree selected")
            output_values = {}
        else:
            self.sync_sockets()
            code.append(f"# VTK Tree: {utility.py_comment(tree.name)}")
            input_values = {}
            for socket in self.inputs:
                value = self.linked_var(socket)
                if value is not None:
                    input_values[socket.identifier] = value
            tree_code, output_values = generate_tree_code(tree, self.get_var_name() + "__", input_values)
            code.extend(tree_code)

        # Outputs: the variables named after the output sockets
        for socket in self.outputs:
            code.append(f"{self.get_output_var(socket)} = {output_values.get(socket.identifier, 'None')}")
        return code


##################################
# Operators
##################################

def _context_vtk_tree_node(context):
    node = getattr(context, "node", None)
    if node is not None and node.bl_idname == VTK_TREE_NODE_IDNAME:
        return node
    space = context.space_data
    tree = getattr(space, "edit_tree", None)
    node = tree.nodes.active if tree else None
    if node is not None and node.bl_idname == VTK_TREE_NODE_IDNAME:
        return node
    return None


class PYNARIVTK_OT_tree_new(bpy.types.Operator):
    """Create a new VTK tree with Group Input and Group Output nodes"""
    bl_idname = "pynari_composer.vtk_tree_new"
    bl_label = "New VTK Tree"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        tree = bpy.data.node_groups.new("VTK Tree", vtk_core.VTK_TREE_IDNAME)
        group_input = tree.nodes.new('NodeGroupInput')
        group_input.location = (-400, 0)
        group_output = tree.nodes.new('NodeGroupOutput')
        group_output.location = (400, 0)
        node = _context_vtk_tree_node(context)
        if node is not None:
            node.vtk_tree = tree
        else:
            # Not used by any node yet: keep it when the file is saved
            tree.use_fake_user = True
        return {'FINISHED'}


class PYNARIVTK_OT_tree_edit(bpy.types.Operator):
    """Open the VTK tree of this node in the node editor"""
    bl_idname = "pynari_composer.vtk_tree_edit"
    bl_label = "Edit VTK Tree"

    @classmethod
    def poll(cls, context):
        node = _context_vtk_tree_node(context)
        return node is not None and node.vtk_tree is not None and context.space_data.type == 'NODE_EDITOR'

    def execute(self, context):
        node = _context_vtk_tree_node(context)
        space = context.space_data
        space.tree_type = vtk_core.VTK_TREE_IDNAME
        space.node_tree = node.vtk_tree
        return {'FINISHED'}


class PYNARIVTK_OT_sync_sockets(bpy.types.Operator):
    """Update the sockets of this node from the interface of its VTK tree"""
    bl_idname = "pynari_composer.vtk_tree_sync_sockets"
    bl_label = "Update Sockets"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _context_vtk_tree_node(context) is not None

    def execute(self, context):
        _context_vtk_tree_node(context).sync_sockets()
        return {'FINISHED'}


class PYNARIVTK_OT_open_user(bpy.types.Operator):
    """Open the PYNARI Composer tree that uses this VTK tree"""
    bl_idname = "pynari_composer.vtk_tree_open_user"
    bl_label = "Open PYNARI Tree"

    tree_name: StringProperty()  # type: ignore
    node_name: StringProperty()  # type: ignore

    def execute(self, context):
        tree = bpy.data.node_groups.get(self.tree_name)
        if tree is None or context.space_data.type != 'NODE_EDITOR':
            return {'CANCELLED'}
        space = context.space_data
        space.tree_type = tree.bl_idname
        space.node_tree = tree
        node = tree.nodes.get(self.node_name)
        if node is not None:
            for other in tree.nodes:
                other.select = False
            node.select = True
            tree.nodes.active = node
        return {'FINISHED'}


class PYNARIVTK_OT_generate_code(bpy.types.Operator):
    """Generate the Python code of this VTK tree into a text block (inputs are None)"""
    bl_idname = "pynari_composer.vtk_tree_generate_code"
    bl_label = "Generate VTK Code"

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return (space.type == 'NODE_EDITOR' and space.tree_type == vtk_core.VTK_TREE_IDNAME
                and space.edit_tree is not None)

    def execute(self, context):
        tree = context.space_data.edit_tree
        try:
            tree_code, outputs = generate_tree_code(tree, "", {})
        except Exception as e:
            self.report({'ERROR'}, f"Code generation failed: {e}")
            return {'CANCELLED'}
        lines = ["import numpy as np", "import vtk", "from vtk.util.numpy_support import vtk_to_numpy", ""]
        if tree_code.functions:
            # Functions of the converter nodes (templates/nodes/)
            lines.extend(tree_code.definitions())
            lines.append("")
        lines.extend(tree_code)
        for item in interface_sockets(tree, 'OUTPUT'):
            lines.append(f"# output {utility.py_comment(item.name)}: {outputs[item.identifier]}")
        text_name = f"{tree.name}_vtk_code.py"
        text = bpy.data.texts.get(text_name) or bpy.data.texts.new(text_name)
        text.clear()
        text.write("\n".join(lines))
        self.report({'INFO'}, f"Code written to text block '{text_name}'")
        return {'FINISHED'}


##################################
# Sidebar panel of the VTK editor
##################################

class PYNARIVTK_PT_tree(bpy.types.Panel):
    bl_label = "PYNARI VTK"
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "PYNARI"

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return space.type == 'NODE_EDITOR' and space.tree_type == vtk_core.VTK_TREE_IDNAME

    def draw(self, context):
        layout = self.layout
        tree = context.space_data.edit_tree
        if tree is None:
            layout.label(text="Create or select a VTK tree")
            return
        layout.label(text="Inputs and outputs: Group tab")
        layout.operator(PYNARIVTK_OT_generate_code.bl_idname, icon='TEXT')
        users = tree_users(tree)
        box = layout.box()
        box.label(text="Used by:" if users else "Not used by any VTK Tree node")
        for node in users:
            op = box.operator(PYNARIVTK_OT_open_user.bl_idname, text=f"{node.id_data.name}: {node.name}", icon='NODETREE')
            op.tree_name = node.id_data.name
            op.node_name = node.name


##################################
# Registration
##################################

classes = (
    PYNARIVTKTreeNode,
    PYNARIVTK_OT_tree_new,
    PYNARIVTK_OT_tree_edit,
    PYNARIVTK_OT_sync_sockets,
    PYNARIVTK_OT_open_user,
    PYNARIVTK_OT_generate_code,
    PYNARIVTK_PT_tree,
)

node_categories = [
    PYNARIComposerNodeCategory('PYNARI_VTK', "VTK", items=[
        NodeItem(VTK_TREE_NODE_IDNAME),
    ]),
]


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    try:
        nodeitems_utils.register_node_categories('PYNARICOMPOSER_VTK_TREE', node_categories)
    except KeyError:
        # Left registered by a failed unregister: register again
        nodeitems_utils.unregister_node_categories('PYNARICOMPOSER_VTK_TREE')
        nodeitems_utils.register_node_categories('PYNARICOMPOSER_VTK_TREE', node_categories)


def unregister():
    try:
        nodeitems_utils.unregister_node_categories('PYNARICOMPOSER_VTK_TREE')
    except KeyError:
        pass
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
