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

"""PYNARI Composer node tree, sockets, nodes, operators and panels.

Every node implements ``generate_code()`` which returns lines of Python code;
``PYNARIComposerNodeTree.generate_python_code()`` walks the tree from the output
node and writes a stand-alone pynari script into a Blender text block.
User-provided strings are emitted with ``utility.py_str()`` (escaped literals).
"""

# Note: the optional braas_hpc_renderengine_dll module is only imported by the
# generated BRAAS HPC script (on the cluster), never by the add-on itself.
import bpy
import os
import posixpath  # remote (Linux) paths
import shlex
from bpy.types import NodeTree, Node, NodeSocket, Panel
from bpy.props import (StringProperty, FloatProperty, FloatVectorProperty, IntProperty, BoolProperty, EnumProperty, PointerProperty, CollectionProperty)
import nodeitems_utils
from nodeitems_utils import NodeCategory, NodeItem

from . import utility
from .codegen import Code, format_value
from . import pynari_pref
from . import mpi_codegen

##################################
# Helpers of the node properties
##################################

def same_value(value, default):
    """Whether a socket value (float32) equals a default value (number or tuple)"""
    if isinstance(default, (tuple, list)):
        return len(value) == len(default) and all(same_value(v, d) for v, d in zip(value, default))
    return abs(float(value) - float(default)) <= 1e-6 * max(1.0, abs(float(default)))


def update_advanced_inputs(self, context):
    """Show the advanced inputs of a node (ADVANCED_INPUTS) when show_advanced is on"""
    self.show_inputs(self.ADVANCED_INPUTS, self.show_advanced)


def update_light_unit(self, context):
    """Show the input of the selected light unit (LIGHT_UNIT_INPUTS: unit -> input)"""
    for unit, name in self.LIGHT_UNIT_INPUTS.items():
        self.show_inputs([name], unit == self.light_unit)


# Geometry attributes a material color can come from (barney reads an attribute when the
# parameter is a string, not a color)
COLOR_SOURCES = [
    ('VALUE', "Value / Sampler", "The color input or, when a sampler is linked, its texture"),
    ('color', "Geometry Color", "The color of the geometry (NP Colors of the geometry nodes: vertex or primitive color)"),
] + [(f'attribute{i}', f"Attribute {i}", f"The geometry attribute {i} (vertex or primitive attribute{i}; "
      "NP Tex Coords of the geometry nodes is attribute 0)") for i in range(4)]

# Inputs of samplers besides the geometry attributes 0-3
SAMPLER_EXTRA_ATTRIBUTES = [
    ('color', "Color", "The color of the geometry (NP Colors of the geometry nodes)"),
    ('worldPosition', "World Position", "The position of the hit point in world space"),
    ('objectPosition', "Object Position", "The position of the hit point in object space"),
]
SAMPLER_ATTRIBUTES = [(f'attribute{i}', f"Attribute {i}", f"The geometry attribute {i} (vertex or primitive "
                       f"attribute{i}; NP Tex Coords of the geometry nodes is attribute 0)")
                      for i in range(4)] + SAMPLER_EXTRA_ATTRIBUTES

WRAP_MODES = [
    ('clampToEdge', "Clamp To Edge", "Clamp coordinates to edge"),
    ('repeat', "Repeat", "Repeat texture coordinates"),
    ('mirrorRepeat', "Mirror Repeat", "Mirror and repeat texture coordinates"),
    ('clampToBorder', "Clamp To Border", "Outside of the texture the border color"),
]

ALPHA_MODES = [
    ('AUTO', "Auto", "Blend when the opacity is not 1 (or is linked), else not set"),
    ('DEFAULT', "Not Set", "Not set: opaque (ANARI 1.2 / barney), the opacity is not used"),
    ('opaque', "Opaque", "Opaque, the opacity is not used"),
    ('blend', "Blend", "The opacity makes the material transparent"),
    ('mask', "Mask", "Cut out where the opacity is below the alpha cutoff"),
]


def color_source_property():
    return EnumProperty(name="Color Source", items=COLOR_SOURCES, default='VALUE',
                        description="Where the color comes from: the value (or the linked sampler) or an "
                                    "attribute of the geometry, e.g. its vertex colors")


def alpha_mode_property():
    return EnumProperty(name="Alpha Mode", items=ALPHA_MODES, default='AUTO',
                        description="How the opacity is used (barney uses it only with Blend or Mask)")


def alpha_cutoff_property():
    return FloatProperty(name="Alpha Cutoff", default=0.5, min=0.0, max=1.0,
                         description="Alpha mode Mask: cut out where the opacity is below this value")


def filter_property():
    return EnumProperty(name="Filter", items=[('nearest', "Nearest", "Nearest neighbor filtering"),
                                              ('linear', "Linear", "Linear interpolation filtering")],
                        default='linear', description="Filter of the sampler")


def image_region_property():
    return FloatVectorProperty(name="Image Region", size=4, default=(0.0, 0.0, 1.0, 1.0), soft_min=0.0,
                               soft_max=1.0,
                               description="Part of the image plane that is rendered: x0, y0, x1, y1 "
                                           "(0, 0, 1, 1: the whole image), e.g. a crop or a tile (barney "
                                           "imageRegion; set only when changed)")


# Inputs of the geometry attributes 0-3 (barney: vertex.attributeN / primitive.attributeN)
ATTRIBUTE_INPUTS = [f"NP Attribute {i}" for i in range(4)]


def update_attribute_inputs(self, context):
    """Show the inputs of the geometry attributes (ATTRIBUTE_INPUTS of the node) when show_attributes is on"""
    self.show_inputs(self.ATTRIBUTE_INPUTS, self.show_attributes)


def show_attributes_property():
    return BoolProperty(name="Attributes", default=False, update=update_attribute_inputs,
                        description="Show the inputs of the geometry attributes 0-3 (read by samplers, "
                                    "Input Attribute, and by material colors, Color Source)")


def attributes_per_property():
    return EnumProperty(name="Attributes Per",
                        items=[('vertex', "Vertex", "One value per vertex (interpolated)"),
                               ('primitive', "Primitive", "One value per primitive (triangle, sphere, segment, ...)")],
                        default='vertex', description="Whether the attributes 0-3 are per vertex or per primitive")


class GeometryAttributes:
    """Inputs NP Attribute 0-3 of a geometry node: arrays (N,) or (N, 1-4) of
    the geometry attributes 0-3 (per vertex or per primitive), which samplers
    (Input Attribute) and material colors (Color Source) can read"""
    ATTRIBUTE_INPUTS = ATTRIBUTE_INPUTS

    def init_attribute_inputs(self):
        """Inputs of ATTRIBUTE_INPUTS (hidden until Attributes is on)"""
        for name in self.ATTRIBUTE_INPUTS:
            socket = self.inputs.new('PYNARINumpyArraySocket', name)
            socket.link_limit = 1
            socket.hide = True

    def draw_attributes(self, layout):
        layout.prop(self, "show_attributes")
        if self.show_attributes:
            layout.prop(self, "attributes_per")

    def attribute_args(self):
        """Arguments attribute0-3 / attributes_per of a geometry node function (None: left out)"""
        args = {f'attribute{i}': self.linked_var(f"NP Attribute {i}") for i in range(4)}
        per = getattr(self, 'attributes_per', 'vertex')
        if per != 'vertex' and any(value is not None for value in args.values()):
            args['attributes_per'] = utility.py_str(per)
        return args


##################################
# Timer for Auto Code Generation
##################################

def with_definitions(code):
    """Code preceded by the definitions of the node functions it calls (for
    the code of single nodes, which is run on its own)"""
    if not code.functions:
        return code
    lines = Code()
    lines.line("# Functions of the nodes")
    lines.line()
    lines.extend(code.definitions())
    lines.line()
    lines.line("#" * 100)
    lines.line()
    lines.extend(code)
    return lines


def auto_generate_timer():
    """Timer function to automatically generate code for selected nodes"""
    
    def order_nodes_by_connections(nodes, tree):
        """Order nodes by their connection dependencies (topological sort)"""
        visited = set()
        ordered = []
        selected_set = set(nodes)
        
        def visit(node):
            if node in visited or node not in selected_set:
                return
            visited.add(node)
            
            # Visit input nodes first (dependencies)
            for input_socket in node.inputs:
                for from_node, _ in utility.link_sources(input_socket):
                    if from_node in selected_set:
                        visit(from_node)
            
            ordered.append(node)
        
        # Visit all selected nodes
        for node in nodes:
            visit(node)
        
        return ordered
    
    # Stop when no tree has auto-generate on (started again by the toggle or after loading a file)
    if not any(getattr(tree, 'auto_generate_code', False) for tree in bpy.data.node_groups):
        return None

    # No screen (e.g. background mode or while loading a file): try again later
    if bpy.context.screen is None:
        return 0.5

    for area in bpy.context.screen.areas:
        if area.type == 'NODE_EDITOR':
            for space in area.spaces:
                if space.type == 'NODE_EDITOR' and space.tree_type == 'PYNARIComposerNodeTree':
                    tree = space.edit_tree
                    if tree and hasattr(tree, 'auto_generate_code') and tree.auto_generate_code:
                        # Get all selected nodes
                        selected_nodes = [node for node in tree.nodes if node.select and hasattr(node, 'generate_code')]
                        
                        if selected_nodes:
                            try:
                                # Order nodes by their connections
                                ordered_nodes = order_nodes_by_connections(selected_nodes, tree)
                                
                                # Generate code for all selected nodes in dependency order
                                code_lines = Code()
                                
                                for node in ordered_nodes:
                                    code_lines.comment(f"Code for node: {node.name} ({node.bl_idname})")
                                    code_lines.line()
                                    
                                    try:
                                        node_code = node.generate_code(auto_gen_enabled=True)
                                        code_lines.extend(node_code)
                                    except Exception as e:
                                        code_lines.comment(f"Error: {e}")
                                    
                                    code_lines.line()
                                    code_lines.line("#" * 100)
                                    code_lines.line()
                                
                                utility.write_text_block(f"{tree.name}_code_node.py",
                                                         "\n".join(with_definitions(code_lines)))

                            except Exception as e:
                                print(f"Auto-generate error: {str(e)}")
                        
                        # Return interval based on FPS setting
                        return 1.0 / tree.auto_generate_code_fps
    
    # Check again in 0.5 seconds if no active tree found
    return 0.5


@bpy.app.handlers.persistent
def restart_auto_generate_timer(*args):
    """After a file is loaded: run the timer if a tree has auto-generate on
    (timers do not survive loading a file)"""
    if any(getattr(tree, 'auto_generate_code', False) for tree in bpy.data.node_groups):
        if not bpy.app.timers.is_registered(auto_generate_timer):
            bpy.app.timers.register(auto_generate_timer, first_interval=0.5, persistent=True)

##################################
# PYNARI Composer Node Tree
##################################

# Windows paths found in the last generated script of each tree (name -> paths)
_CODE_WARNINGS = {}


def code_warnings(tree):
    """Warnings of the last generate_python_code() of the tree (Windows paths
    in the script that runs on the Linux cluster); [] when there are none"""
    return path_warnings(_CODE_WARNINGS.get(tree.name, []))


def path_warnings(paths):
    """Warning about Windows paths in a script that runs on the Linux cluster; [] without paths"""
    if not paths:
        return []
    shown = ", ".join(repr(p) for p in paths[:3]) + (", ..." if len(paths) > 3 else "")
    return [f"The script uses Windows paths that do not exist on the cluster (Linux): {shown}. "
            "Enable Remote Access in the add-on preferences and select the files on the cluster."]


class PYNARIComposerNodeTree(NodeTree):
    """PYNARI Composer Node Tree for composing PYNARI scenes"""
    bl_idname = 'PYNARIComposerNodeTree'
    bl_label = 'PYNARI Composer'
    bl_icon = 'NODETREE'

    auto_generate_code_fps: IntProperty(  # type: ignore
        name="Auto Generate Code FPS",
        min=1,
        max=30,
        default=10,
        description="Set FPS for auto-generating code when enabled"
    )

    def _update_auto_generate_code(self, context):
        """Start or stop the timer when auto-generate is toggled"""
        if self.auto_generate_code:
            # Start timer if not already running
            if not bpy.app.timers.is_registered(auto_generate_timer):
                bpy.app.timers.register(auto_generate_timer, first_interval=0.1, persistent=True)
        elif not any(getattr(tree, 'auto_generate_code', False) for tree in bpy.data.node_groups):
            # Stop timer (no other tree has auto-generate on)
            if bpy.app.timers.is_registered(auto_generate_timer):
                bpy.app.timers.unregister(auto_generate_timer)
    
    auto_generate_code: BoolProperty(  # type: ignore
        name="Auto Generate Code",
        default=False,
        description="Automatically generate code when selected node values change",
        update=_update_auto_generate_code
    )
    
    def update(self):
        """Update the node tree"""
        pass
    
    def generate_python_code(self):
        """Generate executable Python code with pynari from the node tree"""
        from . import python_modules
        code_lines = Code()
        # venv and check of the Python modules of the nodes (python_modules.py)
        code_lines.extend(python_modules.script_preamble(self))
        code_lines.add('''
            import pynari
            import numpy as np
            ''')
        code_lines.extend(self.vtk_imports())
        code_lines.line()

        # Find device node
        output_node = None
        for node in self.nodes:
            if node.bl_idname == 'PYNARIOutputPILImageNode' or node.bl_idname == 'PYNARIOutputBRAASHPCNode':
                output_node = node
                break

        if output_node is None:
            raise ValueError("No Device node found in the node tree.")
        
        code_lines.separator()

        # Generate device code
        if mpi_codegen.enabled(output_node):
            code_lines.extend(mpi_codegen.device_code(output_node))
        else:
            code_lines.add('''
                # Device initialization
                device = pynari.newDevice($lib, $dev)
                ''', lib=utility.py_str(output_node.lib_name), dev=utility.py_str(output_node.dev_name))
        code_lines.line()
        code_lines.separator()

        # BRaaS-HPC output: the scene can be replaced while the script runs (scene_update.py)
        interactive = output_node.bl_idname == 'PYNARIOutputBRAASHPCNode'
        if interactive:
            body = self.scene_code(output_node)
        else:
            body = self.nodes_code(output_node)
            body.extend(output_node.generate_code())
            body.line()

        # Functions of the nodes (templates/nodes/), then the code of the nodes
        if body.functions:
            code_lines.line("# Functions of the nodes")
            code_lines.line()
            code_lines.extend(body.definitions())
            code_lines.line()
            code_lines.separator()
        # MPI data parallel: each rank makes its part of the data (mpi_codegen.py)
        if mpi_codegen.enabled(output_node):
            code_lines.extend(mpi_codegen.partition_code(output_node, body.functions))
            code_lines.separator()
        if interactive:
            from . import scene_update
            code_lines.extend(scene_update.server_code(self, output_node, body))
            code_lines.extend(output_node.generate_code())
            code_lines.line()
        else:
            code_lines.extend(body)

        text_name = f"{self.name}_code_tree.py"
        code_text = "\n".join(code_lines)
        # Paths of the Windows workstation (e.g. local files with Remote Access off) do not
        # exist on the cluster: warn at the start of the script and in code_warnings()
        paths = utility.windows_paths(code_text)
        _CODE_WARNINGS[self.name] = paths
        if paths:
            code_text = "\n".join(utility.windows_path_comment(paths)) + "\n" + code_text
        utility.write_text_block(text_name, code_text)
        python_modules.write_requirements_text(self)  # <tree>_requirements.txt
        mpi_codegen.write_job_script(output_node, text_name)
        return text_name
    
    def vtk_imports(self):
        """Import of VTK, only when VTK nodes or VTK Tree nodes are used (it is an optional package)"""
        code = Code()
        if any(node.bl_idname.startswith('VTK') or node.bl_idname == 'PYNARIVTKTreeNode' for node in self.nodes):
            code.add('''
                import vtk
                from vtk.util.numpy_support import vtk_to_numpy
                ''')
        return code

    @staticmethod
    def frame_node(output_node):
        """Frame node linked to the output node"""
        frame_node = None
        for input_socket in output_node.inputs:
            sources = utility.link_sources(input_socket)
            if len(sources) > 1:
                raise ValueError("Frame input socket has multiple links.")
            if sources:
                frame_node = sources[0][0]
        if frame_node is None or frame_node.bl_idname != 'PYNARIFrameNode':
            raise ValueError("No Frame node found in the node tree (connected to Device node).")
        return frame_node

    def nodes_code(self, output_node):
        """Code of the nodes linked to the output node (without the output node)"""
        code = Code()
        code.extend(self._generate_node_code(self.frame_node(output_node), set()))
        return code

    def scene_code(self, output_node):
        """Code of the nodes for the BRaaS-HPC render loop: ends with the main objects of the scene"""
        frame_node = self.frame_node(output_node)
        from .bvtk_nodes import core as vtk_core
        with vtk_core.reuse_results():
            code = self.nodes_code(output_node)
        objects = {'frame': output_node.linked_var("Frame")}
        for name in ("Camera", "World"):
            objects[name.lower()] = frame_node.linked_var(name)
            if objects[name.lower()] is None:
                raise ValueError(f"Node '{frame_node.name}': input '{name}' is not linked.")
        code.call_plain("scene_server.scene", **objects)
        return code

    def _generate_node_code(self, node, visited):
        """Recursively generate code for a node and its dependencies"""
        if node in visited or not hasattr(node, 'generate_code'):
            return []
        
        visited.add(node)
        code_lines = Code()

        # Generate code for input nodes first (reroute nodes are skipped)
        for input_socket in node.inputs:
            for from_node, _ in utility.link_sources(input_socket):
                code_lines.extend(self._generate_node_code(from_node, visited))

        # Generate code for this node
        if node.bl_idname.startswith('VTK'):
            from .bvtk_nodes import core as vtk_core
            code_lines.extend(vtk_core.node_code(node))
        else:
            code_lines.extend(node.generate_code())
        code_lines.line()
        code_lines.separator()

        return code_lines


##################################
# Base Node Classes
##################################

class PYNARIComposerNode(Node):
    """Base class for all PYNARI nodes"""

    
    @classmethod
    def poll(cls, ntree):
        return ntree.bl_idname == 'PYNARIComposerNodeTree'

    def init(self, context):
        """Create and initialize a new node.
        """
        # Node properties
        self.width = 200
    
    def get_input_value(self, input_name, default=None):
        """Variable linked to an input socket, else its default value"""
        input_socket = self.inputs.get(input_name)
        if input_socket is not None:
            sources = self.linked_vars(input_name)
            if len(sources) > 1:
                raise ValueError(f"Node '{self.name}': input '{input_name}' has multiple links.")
            if sources:
                return sources[0]
        if hasattr(input_socket, 'default_value'):
            return input_socket.default_value
        return default
    
    def get_input_value_or_linked(self, input_name, use_tuple=False):
        """Variable linked to an input socket, else its default value (as a tuple with use_tuple)"""
        linked = self.linked_var(input_name)
        if linked is not None:
            return linked
        value = self.inputs[input_name].default_value
        if use_tuple:
            return tuple(value)
        return value

    def get_input_rgb_or_linked(self, input_name):
        """Like get_input_value_or_linked() for a color input: an (r, g, b) tuple (alpha dropped) or the linked variable"""
        value = self.get_input_value_or_linked(input_name, use_tuple=True)
        if isinstance(value, tuple):
            value = value[:3]
        return value

    def optional_input(self, input_name, default=None, rgb=False):
        """Argument of an input for an optional argument of a node function: the
        linked variable, else the socket value (a tuple for vectors, (r, g, b)
        with rgb). None (the argument is left out: the default of the function,
        that of barney, applies) when the value equals default or the node has
        no such input (a node of an older file)."""
        socket = self.inputs.get(input_name)
        if socket is None:
            return None
        linked = self.linked_var(socket)
        if linked is not None:
            return linked
        value = socket.default_value
        if hasattr(value, '__len__'):
            value = tuple(value)[:3] if rgb else tuple(value)
        if default is not None and same_value(value, default):
            return None
        return value

    def show_inputs(self, names, show):
        """Show or hide input sockets (linked ones stay visible)"""
        for name in names:
            socket = self.inputs.get(name)
            if socket is not None:
                socket.hide = not show and not socket.is_linked

    def alpha_mode_args(self, opacity_input="Opacity"):
        """alpha_mode and alpha_cutoff arguments of a material node function (None: left out)"""
        mode = getattr(self, 'alpha_mode', 'AUTO')
        if mode == 'AUTO':
            # Blend when the opacity is used (barney ignores the opacity without an alpha mode)
            opacity = self.optional_input(opacity_input, 1.0)
            mode = 'blend' if opacity is not None else 'DEFAULT'
        if mode == 'DEFAULT':
            return {}
        cutoff = self.alpha_cutoff if mode == 'mask' and not same_value(self.alpha_cutoff, 0.5) else None
        return {'alpha_mode': utility.py_str(mode), 'alpha_cutoff': cutoff}

    def draw_alpha_mode(self, layout):
        layout.prop(self, "alpha_mode")
        if self.alpha_mode == 'mask':
            layout.prop(self, "alpha_cutoff")

    def color_args(self, name, sampler_input):
        """Arguments <name>_sampler / <name>_attribute of a material color: the
        geometry attribute of color_source, else the linked sampler"""
        source = getattr(self, 'color_source', 'VALUE')
        if source != 'VALUE':
            return {f'{name}_attribute': utility.py_str(source)}
        return {f'{name}_sampler': self.linked_var(sampler_input)}

    def linked_vars(self, input_name):
        """Variables of the values linked to an input socket.

        Each is the variable of the linked output socket (see
        get_output_var()); reroute nodes are skipped. A link from an output
        of another socket type raises ValueError. input_name may also be
        the input socket itself.
        """
        socket = self.inputs.get(input_name) if isinstance(input_name, str) else input_name
        variables = []
        if socket is None:
            # Input added in a later version (node from an older file)
            return variables
        for from_node, from_socket in utility.link_sources(socket):
            utility.check_link_types(self, socket, from_node, from_socket)
            variables.append(utility.output_var(from_node, from_socket))
        return variables

    def linked_var(self, input_name):
        """Variable of the value linked to an input socket, or None"""
        variables = self.linked_vars(input_name)
        return variables[0] if variables else None

    def get_output_var(self, socket):
        """Variable that holds the value of an output socket of this node"""
        return self.get_var_name(socket.name)

    def begin_code(self, title, create=None, auto_gen_enabled=False):
        """Start the code of a node: Code() with the label comment (if the node
        has a label) and "# <title>".

        create is the line creating the ANARI object of the node; it is left
        out when auto_gen_enabled (the code is generated for an object that
        exists already).
        """
        code = Code()
        if self.label:
            code.comment(f"Label: {self.label}")
        code.line(f"# {title}")
        if create and not auto_gen_enabled:
            code.line(create)
        return code

    def call_function(self, code, function, output, auto_gen_enabled=False, **arguments):
        """Add the call of the node function templates/nodes/<function>.py that
        makes the ANARI object of the node: output = function(device, ...).

        With auto_gen_enabled the existing object (output) is updated instead
        (argument existing). Arguments that are None are left out.
        """
        if auto_gen_enabled:
            arguments['existing'] = output
        code.call(function, output, 'device', **arguments)
        return code

    def get_var_name(self, postfix=""):
        """Get the variable name for this node's output"""
        if len(postfix) > 0:
            return utility.safe_var_name(f"{utility.str_to_var_name(self.name)}_{utility.str_to_var_name(postfix)}")
        
        return utility.safe_var_name(utility.str_to_var_name(self.name))
    

    def generate_code(self, auto_gen_enabled=False):
        """Generate Python code for this node - override in subclasses"""
        return []

    def get_file_path(self):
        """Return the input file path: the remote path (remote access enabled) or the absolute local path."""
        if pynari_pref.preferences().braas_hpc_pynari_composer_remote:
            return str(self.file_path_remote)
        else:
            return str(bpy.path.abspath(self.file_path))
        
    def draw_file_path(self, layout):
        row = layout.column(align=True)
        if pynari_pref.preferences().braas_hpc_pynari_composer_remote:
            row.prop(self, "file_path_remote")
        else:
            row.prop(self, "file_path")

    def get_dir_path(self):
        """Return the output directory: the remote path (remote access enabled) or the absolute local path."""
        if pynari_pref.preferences().braas_hpc_pynari_composer_remote:
            return str(self.dir_path_remote)
        else:
            return str(bpy.path.abspath(self.dir_path))
        
    def draw_dir_path(self, layout):
        row = layout.column(align=True)
        if pynari_pref.preferences().braas_hpc_pynari_composer_remote:
            row.prop(self, "dir_path_remote")
        else:
            row.prop(self, "dir_path")

##################################
# Frame Node
##################################

class PYNARIFrameNode(PYNARIComposerNode):
    """Frame node for PYNARI rendering"""
    bl_idname = 'PYNARIFrameNode'
    bl_label = 'Frame'
    bl_icon = 'RENDER_RESULT'
    
    def init(self, context):
        self.inputs.new('PYNARICameraSocket', "Camera").link_limit = 1
        self.inputs.new('PYNARIWorldSocket', "World").link_limit = 1
        self.inputs.new('PYNARIRendererSocket', "Renderer").link_limit = 1
        
        width_socket = self.inputs.new('NodeSocketInt', "Width") #.link_limit = 1
        width_socket.default_value = 1024
        
        height_socket = self.inputs.new('NodeSocketInt', "Height") #.link_limit = 1
        height_socket.default_value = 768

        self.outputs.new('PYNARIFrameSocket', "Frame")
    
    def draw_buttons(self, context, layout):
        pass
    
    def generate_code(self, auto_gen_enabled=False):
        frame = self.get_var_name("Frame")
        code = self.begin_code("Frame")
        return self.call_function(code, 'make_frame', frame, auto_gen_enabled,
                                  world=self.get_input_value("World"),
                                  camera=self.get_input_value("Camera"),
                                  renderer=self.get_input_value("Renderer"),
                                  width=self.get_input_value_or_linked("Width"),
                                  height=self.get_input_value_or_linked("Height"))


##################################
# Camera Nodes
##################################

class PYNARICameraNode(PYNARIComposerNode):
    """Base camera node"""
    
    def init_camera_sockets(self, context):
        position_socket = self.inputs.new('NodeSocketVector', "Position") #.link_limit = 1
        position_socket.default_value = (0.0, 0.0, 0.0)
        
        direction_socket = self.inputs.new('NodeSocketVector', "Direction") #.link_limit = 1
        direction_socket.default_value = (0.0, 0.0, -1.0)
        
        up_socket = self.inputs.new('NodeSocketVector', "Up") #.link_limit = 1
        up_socket.default_value = (0.0, 1.0, 0.0)

    def image_region_arg(self):
        """image_region argument of a camera node function: (x0, y0, x1, y1), None for the whole image"""
        region = tuple(getattr(self, 'image_region', (0.0, 0.0, 1.0, 1.0)))
        return None if same_value(region, (0.0, 0.0, 1.0, 1.0)) else region

    def draw_buttons(self, context, layout):
        pass


class PYNARIPerspectiveCameraNode(PYNARICameraNode):
    """Perspective camera node"""
    bl_idname = 'PYNARIPerspectiveCameraNode'
    bl_label = 'Perspective Camera'
    bl_icon = 'CAMERA_DATA'

    image_region: image_region_property()  # type: ignore

    def init(self, context):
        self.init_camera_sockets(context)
        
        fovy_socket = self.inputs.new('NodeSocketFloat', "Fovy") #.link_limit = 1
        fovy_socket.default_value = 1.047

        aspect_socket = self.inputs.new('NodeSocketFloat', "Aspect") #.link_limit = 1
        aspect_socket.default_value = 1.333

        # Depth of field (0: off, the default of barney)
        self.inputs.new('NodeSocketFloat', "Focus Distance").default_value = 0.0
        self.inputs.new('NodeSocketFloat', "Aperture Radius").default_value = 0.0

        self.outputs.new('PYNARICameraSocket', "Camera")

    def draw_buttons(self, context, layout):
        layout.prop(self, "image_region")

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Perspective Camera")
        return self.call_function(code, 'make_perspective_camera', self.get_var_name("Camera"), auto_gen_enabled,
                                  position=self.get_input_value_or_linked("Position", use_tuple=True),
                                  direction=self.get_input_value_or_linked("Direction", use_tuple=True),
                                  up=self.get_input_value_or_linked("Up", use_tuple=True),
                                  fovy=self.get_input_value_or_linked("Fovy"),
                                  aspect=self.get_input_value_or_linked("Aspect"),
                                  focus_distance=self.optional_input("Focus Distance", 0.0),
                                  aperture_radius=self.optional_input("Aperture Radius", 0.0),
                                  image_region=self.image_region_arg())


class PYNARIOrthographicCameraNode(PYNARICameraNode):
    """Orthographic camera node"""
    bl_idname = 'PYNARIOrthographicCameraNode'
    bl_label = 'Orthographic Camera'
    bl_icon = 'CAMERA_DATA'

    image_region: image_region_property()  # type: ignore

    def init(self, context):
        self.init_camera_sockets(context)
        
        height_socket = self.inputs.new('NodeSocketFloat', "Height") #.link_limit = 1
        height_socket.default_value = 1.0
        
        aspect_socket = self.inputs.new('NodeSocketFloat', "Aspect") #.link_limit = 1
        aspect_socket.default_value = 1.333
        
        self.outputs.new('PYNARICameraSocket', "Camera")

    def draw_buttons(self, context, layout):
        layout.prop(self, "image_region")

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Orthographic Camera")
        return self.call_function(code, 'make_orthographic_camera', self.get_var_name("Camera"), auto_gen_enabled,
                                  position=self.get_input_value_or_linked("Position", use_tuple=True),
                                  direction=self.get_input_value_or_linked("Direction", use_tuple=True),
                                  up=self.get_input_value_or_linked("Up", use_tuple=True),
                                  height=self.get_input_value_or_linked("Height"),
                                  aspect=self.get_input_value_or_linked("Aspect"),
                                  image_region=self.image_region_arg())


class PYNARIOmnidirectionalCameraNode(PYNARICameraNode):
    """Omnidirectional camera node: an equirectangular panorama around the position (barney 'omnidirectional')"""
    bl_idname = 'PYNARIOmnidirectionalCameraNode'
    bl_label = 'Omnidirectional Camera'
    bl_icon = 'CAMERA_DATA'

    image_region: image_region_property()  # type: ignore

    def init(self, context):
        self.init_camera_sockets(context)
        self.outputs.new('PYNARICameraSocket', "Camera")

    def draw_buttons(self, context, layout):
        layout.prop(self, "image_region")

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Omnidirectional Camera")
        return self.call_function(code, 'make_omnidirectional_camera', self.get_var_name("Camera"), auto_gen_enabled,
                                  position=self.get_input_value_or_linked("Position", use_tuple=True),
                                  direction=self.get_input_value_or_linked("Direction", use_tuple=True),
                                  up=self.get_input_value_or_linked("Up", use_tuple=True),
                                  image_region=self.image_region_arg())


class PYNARIBlenderCameraNode(PYNARICameraNode):
    """Blender camera node - uses active camera from scene"""
    bl_idname = 'PYNARIBlenderCameraNode'
    bl_label = 'Blender Camera'
    bl_icon = 'CAMERA_DATA'
    
    def init(self, context):
        self.outputs.new('PYNARICameraSocket', "Camera")
    
    def draw_buttons(self, context, layout):
        pass
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Blender Camera")
        return self.call_function(code, 'make_blender_camera', self.get_var_name("Camera"), auto_gen_enabled)


##################################
# Device Node
##################################

class PYNARIOutputPILImageNode(mpi_codegen.MPIOutputSettings, PYNARIComposerNode):
    """Device node for PYNARI initialization"""
    bl_idname = 'PYNARIOutputPILImageNode'
    bl_label = 'PILImage'
    bl_icon = 'SETTINGS'
    
    lib_name: StringProperty(  # type: ignore
        name="Library Name",
        default="default",
        description="ANARI library name; 'default' uses the ANARI_LIBRARY environment variable (e.g., barney_cpu, barney, helide, visrtx)",
    )

    dev_name: StringProperty(  # type: ignore
        name="Device Name",
        default="default",
        description="PYNARI device name",
    )

    image_file_name: bpy.props.StringProperty(
        name="Name",
        default="output.png",
        subtype="FILE_NAME",
        # update = update_property
    ) # type: ignore

    dir_path: bpy.props.StringProperty(
        name="Path",
        default="",
        subtype="DIR_PATH",
    ) # type: ignore

    dir_path_remote: bpy.props.StringProperty(
        name="Path",
        default="",
    ) # type: ignore     

    background_mode: EnumProperty(  # type: ignore
        name="Background",
        items=[
            ('RENDERED', "Rendered", "The image as rendered"),
            ('COLOR', "Color", "The background of the renderer (pixels with alpha < 1, e.g. a background color "
                               "with alpha 0 and an HDRI light) composited over the color"),
        ],
        default='RENDERED',
        description="Background of the saved image",
    )

    background_color: FloatVectorProperty(  # type: ignore
        name="Background Color",
        subtype='COLOR',
        size=3,
        min=0.0,
        max=1.0,
        default=(1.0, 1.0, 1.0),
    )
    
    def init(self, context):
        self.inputs.new('PYNARIFrameSocket', "Frame").link_limit = 1
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "lib_name")
        layout.prop(self, "dev_name")
        self.draw_dir_path(layout)
        layout.prop(self, "image_file_name")
        layout.prop(self, "background_mode")
        if self.background_mode == 'COLOR':
            layout.prop(self, "background_color")
        self.draw_mpi(layout)

    def generate_code(self, auto_gen_enabled=False):
        output_path = self.get_dir_path()
        if len(output_path) > 0:
            fullpath = f"{output_path}/{self.image_file_name}"
        else:
            fullpath = f"{self.image_file_name}"

        code = self.begin_code("Render")
        background = tuple(self.background_color) if self.background_mode == 'COLOR' else None
        code.call('render_to_image_file', None, self.get_input_value("Frame"), utility.py_str(fullpath),
                  background=background)
        return code


##################################
# Renderer Node
##################################

class PYNARIRendererNode(PYNARIComposerNode):
    """Renderer node"""
    bl_idname = 'PYNARIRendererNode'
    bl_label = 'Renderer'
    bl_icon = 'SHADING_RENDERED'
    
    renderer_subtype: StringProperty(  # type: ignore
        name="Type", 
        default="default",
        description="Renderer subtype to use (default, scivis, pathtracer, etc.)",
    )
    background_color1: FloatVectorProperty(  # type: ignore
        name="Background1", 
        default=(0.9,0.9,0.9,1.0),
        size=4, 
        min=0.0, 
        max=1.0, 
        subtype='COLOR',
        description="The background color (RGBA)",
    )
    background_color2: FloatVectorProperty(  # type: ignore
        name="Background2", 
        default=(0.15,0.25,0.8,1.0), 
        size=4, 
        min=0.0, 
        max=1.0, 
        subtype='COLOR',
        description="The background color (RGBA)",
    )
    pixel_samples: IntProperty(  # type: ignore
        name="Pixel Samples", 
        default=1, 
        min=1,
        description="Number of pixel samples",
    )    
    ambient_radiance: FloatProperty(  # type: ignore
        name="Ambient Radiance", 
        default=1.0, 
        min=0.0,
        description="Ambient radiance intensity",
    )
    denoise: BoolProperty(  # type: ignore
        name="Denoise",
        default=True,
        description="Enable denoising",
    )
    background_gradient: BoolProperty(  # type: ignore
        name="Background Gradient",
        default=True,
        description="Background: a gradient from Background1 to Background2 (off: the color Background1)",
    )
    # Settings of barney (-1 / 0 / off: not set, the default of the device applies)
    show_advanced: BoolProperty(  # type: ignore
        name="Advanced",
        default=False,
        description="Show the path length limits and the other settings of barney",
    )
    sample_limit: IntProperty(  # type: ignore
        name="Sample Limit",
        default=-1, min=-1,
        description="Maximum number of accumulated samples (-1: device default, barney 1024)",
    )
    max_bounce: IntProperty(  # type: ignore
        name="Max Bounces",
        default=-1, min=-1,
        description="Maximum number of bounces of a path, as in Cycles (-1: device default, barney 10)",
    )
    max_diffuse_bounce: IntProperty(  # type: ignore
        name="Max Diffuse Bounces",
        default=-1, min=-1,
        description="Maximum number of diffuse bounces, as in Cycles (-1: device default, barney 1). "
                    "Without multi scattering barney counts a volume scattering as a diffuse bounce: "
                    "raise it for dense scattering volumes",
    )
    max_glossy_bounce: IntProperty(  # type: ignore
        name="Max Glossy Bounces",
        default=-1, min=-1,
        description="Maximum number of glossy bounces, as in Cycles (-1: device default)",
    )
    max_transmission_bounce: IntProperty(  # type: ignore
        name="Max Transmission Bounces",
        default=-1, min=-1,
        description="Maximum number of transmission bounces, as in Cycles (-1: device default)",
    )
    clamp_direct: FloatProperty(  # type: ignore
        name="Clamp Direct",
        default=0.0, min=0.0,
        description="Clamp of the direct light of a sample, as in Cycles (0: off)",
    )
    clamp_indirect: FloatProperty(  # type: ignore
        name="Clamp Indirect",
        default=0.0, min=0.0,
        description="Clamp of the indirect light of a sample, as in Cycles (0: off)",
    )
    volume_multi_scatter: BoolProperty(  # type: ignore
        name="Volume Multi Scatter",
        default=False,
        description="Multiple scattering in volumes (barney built with BARNEY_USE_MULTI_SCATTERING; "
                    "needed by the Principled Volume)",
    )
    max_volume_bounces: IntProperty(  # type: ignore
        name="Max Volume Bounces",
        default=-1, min=-1,
        description="Maximum number of volume scatterings, as in Cycles (-1: device default, barney 8; "
                    "barney built with BARNEY_USE_MULTI_SCATTERING)",
    )
    upscale: BoolProperty(  # type: ignore
        name="Upscale",
        default=False,
        description="Render at a lower resolution and upscale with the denoiser (barney)",
    )
    fade_out_denoiser: BoolProperty(  # type: ignore
        name="Fade Out Denoiser",
        default=True,
        description="Blend the denoised image with the converged image (barney)",
    )
    
    def init(self, context):
        self.outputs.new('PYNARIRendererSocket', "Renderer")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "renderer_subtype")
        layout.prop(self, "background_gradient")
        layout.prop(self, "background_color1")
        if self.background_gradient:
            layout.prop(self, "background_color2")
        layout.prop(self, "pixel_samples")
        layout.prop(self, "ambient_radiance")
        layout.prop(self, "denoise")
        layout.prop(self, "show_advanced")
        if self.show_advanced:
            col = layout.column(align=True)
            for name in ("sample_limit", "max_bounce", "max_diffuse_bounce", "max_glossy_bounce",
                         "max_transmission_bounce", "clamp_direct", "clamp_indirect"):
                col.prop(self, name)
            col = layout.column(align=True)
            col.prop(self, "volume_multi_scatter")
            col.prop(self, "max_volume_bounces")
            col.prop(self, "upscale")
            col.prop(self, "fade_out_denoiser")
    
    def generate_code(self, auto_gen_enabled=False):
        def int_or_none(value):
            return value if value >= 0 else None

        def float_or_none(value):
            return value if value > 0.0 else None

        code = self.begin_code("Renderer")
        return self.call_function(code, 'make_renderer', self.get_var_name("Renderer"), auto_gen_enabled,
                                  subtype=utility.py_str(self.renderer_subtype),
                                  background1=tuple(self.background_color1),
                                  background2=tuple(self.background_color2),
                                  pixel_samples=self.pixel_samples,
                                  ambient_radiance=self.ambient_radiance,
                                  denoise=self.denoise,
                                  background_gradient=None if self.background_gradient else False,
                                  sample_limit=int_or_none(self.sample_limit),
                                  max_bounce=int_or_none(self.max_bounce),
                                  max_diffuse_bounce=int_or_none(self.max_diffuse_bounce),
                                  max_glossy_bounce=int_or_none(self.max_glossy_bounce),
                                  max_transmission_bounce=int_or_none(self.max_transmission_bounce),
                                  clamp_direct=float_or_none(self.clamp_direct),
                                  clamp_indirect=float_or_none(self.clamp_indirect),
                                  volume_multi_scatter=True if self.volume_multi_scatter else None,
                                  max_volume_bounces=int_or_none(self.max_volume_bounces),
                                  upscale=True if self.upscale else None,
                                  fade_out_denoiser=None if self.fade_out_denoiser else False)


##################################
# World Node
##################################

class PYNARIWorldNode(PYNARIComposerNode):
    """World node"""
    bl_idname = 'PYNARIWorldNode'
    bl_label = 'World'
    bl_icon = 'WORLD'
    
    def init(self, context):
        self.inputs.new('PYNARIInstanceSocket', "Instances").link_limit = 100
        self.inputs.new('PYNARISurfaceSocket', "Surfaces").link_limit = 100
        self.inputs.new('PYNARIVolumeSocket', "Volumes").link_limit = 100
        self.inputs.new('PYNARILightSocket', "Lights").link_limit = 100

        self.outputs.new('PYNARIWorldSocket', "World")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("World")
        # Linked objects as lists
        objects = {key: self.linked_vars(socket) for key, socket in (("instances", "Instances"),
                                                                     ("surfaces", "Surfaces"),
                                                                     ("volumes", "Volumes"),
                                                                     ("lights", "Lights"))}
        return self.call_function(code, 'make_world', self.get_var_name("World"), auto_gen_enabled,
                                  **{key: f"[{', '.join(v)}]" for key, v in objects.items() if v})


##################################
# Group Node
##################################

class PYNARIGroupNode(PYNARIComposerNode):
    """Group node"""
    bl_idname = 'PYNARIGroupNode'
    bl_label = 'Group'
    bl_icon = 'GROUP'
    
    def init(self, context):
        self.inputs.new('PYNARIVolumeSocket', "Volumes").link_limit = 100
        self.inputs.new('PYNARILightSocket', "Lights").link_limit = 100
        self.inputs.new('PYNARISurfaceSocket', "Surfaces").link_limit = 100      

        self.outputs.new('PYNARIGroupSocket', "Group")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Group")
        # Linked objects as lists
        objects = {key: self.linked_vars(socket) for key, socket in (("surfaces", "Surfaces"),
                                                                     ("volumes", "Volumes"),
                                                                     ("lights", "Lights"))}
        return self.call_function(code, 'make_group', self.get_var_name("Group"), auto_gen_enabled,
                                  **{key: f"[{', '.join(v)}]" for key, v in objects.items() if v})


##################################
# Instance Node
##################################

class PYNARIInstanceNode(PYNARIComposerNode):
    """Instance node"""
    bl_idname = 'PYNARIInstanceNode'
    bl_label = 'Instance'
    bl_icon = 'OBJECT_DATA'
    
    def init(self, context):
        self.inputs.new('PYNARIGroupSocket', "Group").link_limit = 1
        
        translation_socket = self.inputs.new('NodeSocketVector', "Translation") #.link_limit = 1
        translation_socket.default_value = (0.0, 0.0, 0.0)
        
        rotation_socket = self.inputs.new('NodeSocketVector', "Rotation") #.link_limit = 1
        rotation_socket.default_value = (0.0, 0.0, 0.0)
        
        scale_socket = self.inputs.new('NodeSocketVector', "Scale") #.link_limit = 1
        scale_socket.default_value = (1.0, 1.0, 1.0)

        self.outputs.new('PYNARIInstanceSocket', "Instance")
    
    def draw_buttons(self, context, layout):
        pass
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Instance")
        return self.call_function(code, 'make_instance', self.get_var_name("Instance"), auto_gen_enabled,
                                  group=self.get_input_value("Group"),
                                  translation=self.get_input_value_or_linked("Translation", use_tuple=True),
                                  rotation=self.get_input_value_or_linked("Rotation", use_tuple=True),
                                  scale=self.get_input_value_or_linked("Scale", use_tuple=True))


class PYNARIBlenderInstanceNode(PYNARIComposerNode):
    """Blender Instance node - uses Blender object transformation"""
    bl_idname = 'PYNARIBlenderInstanceNode'
    bl_label = 'Blender Instance'
    bl_icon = 'OBJECT_DATA'
    
    blender_object: PointerProperty(  # type: ignore
        name="Object",
        type=bpy.types.Object,
        description="Blender object to get transformation from",
    )
    
    def init(self, context):
        self.inputs.new('PYNARIGroupSocket', "Group").link_limit = 1
        self.outputs.new('PYNARIInstanceSocket', "Instance")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "blender_object")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Blender Instance")
        transform = None
        if self.blender_object:
            # Flatten the (column-major) matrix to a single tuple of 16 floats for pynari
            transform = tuple(val for row in self.blender_object.matrix_world.transposed() for val in row)
        else:
            code.line("# No object selected, using identity matrix")
        return self.call_function(code, 'make_matrix_instance', self.get_var_name("Instance"), auto_gen_enabled,
                                  group=self.get_input_value("Group"), transform=transform)


##################################
# Surface Node
##################################

class PYNARISurfaceNode(PYNARIComposerNode):
    """Surface node"""
    bl_idname = 'PYNARISurfaceNode'
    bl_label = 'Surface'
    bl_icon = 'MESH_DATA'

    visible: BoolProperty(  # type: ignore
        name="Visible",
        default=True,
        description="Whether the surface is visible (barney)",
    )

    def init(self, context):
        self.inputs.new('PYNARIGeometrySocket', "Geometry").link_limit = 1
        self.inputs.new('PYNARIMaterialSocket', "Material").link_limit = 1

        self.outputs.new('PYNARISurfaceSocket', "Surface")

    def draw_buttons(self, context, layout):
        layout.prop(self, "visible")

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Surface")
        return self.call_function(code, 'make_surface', self.get_var_name("Surface"), auto_gen_enabled,
                                  geometry=self.get_input_value("Geometry"),
                                  material=self.get_input_value("Material"),
                                  visible=None if self.visible else False)


##################################
# Geometry Nodes
##################################

class PYNARITriangleGeometryNode(PYNARIComposerNode, GeometryAttributes):
    """Triangle geometry node"""
    bl_idname = 'PYNARITriangleGeometryNode'
    bl_label = 'Triangle Geometry'
    bl_icon = 'MESH_DATA'

    # NP Tangents (vertex.tangent, for normal maps) is shown with the attributes
    ATTRIBUTE_INPUTS = ["NP Tangents"] + ATTRIBUTE_INPUTS
    show_attributes: show_attributes_property()  # type: ignore
    attributes_per: attributes_per_property()  # type: ignore

    def init(self, context):
        self.inputs.new('PYNARINumpyArraySocket', "NP Indices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Vertices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Normals").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Colors").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Tex Coords").link_limit = 1
        self.init_attribute_inputs()

        self.outputs.new('PYNARIGeometrySocket', "Geometry")

    def draw_buttons(self, context, layout):
        self.draw_attributes(layout)

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Triangle Geometry')
        # Linked numpy arrays (unlinked: None, left out)
        return self.call_function(code, 'make_triangle_geometry', self.get_var_name("Geometry"), auto_gen_enabled,
                                  vertices=self.linked_var('NP Vertices'),
                                  indices=self.linked_var('NP Indices'),
                                  normals=self.linked_var('NP Normals'),
                                  colors=self.linked_var('NP Colors'),
                                  tex_coords=self.linked_var('NP Tex Coords'),
                                  tangents=self.linked_var('NP Tangents'),
                                  **self.attribute_args())


class PYNARISphereGeometryNode(PYNARIComposerNode, GeometryAttributes):
    """Sphere geometry node"""
    bl_idname = 'PYNARISphereGeometryNode'
    bl_label = 'Sphere Geometry'
    bl_icon = 'MESH_UVSPHERE'

    show_attributes: show_attributes_property()  # type: ignore
    attributes_per: attributes_per_property()  # type: ignore

    def init(self, context):
        self.inputs.new('PYNARINumpyArraySocket', "NP Vertices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Indices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Radiuses").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Colors").link_limit = 1

        radius_socket = self.inputs.new('NodeSocketFloat', "Radius") #.link_limit = 1
        radius_socket.default_value = 1.0
        self.init_attribute_inputs()

        self.outputs.new('PYNARIGeometrySocket', "Geometry")

    def draw_buttons(self, context, layout):
        self.draw_attributes(layout)

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Sphere Geometry')
        # Linked numpy arrays (unlinked: None, left out)
        return self.call_function(code, 'make_sphere_geometry', self.get_var_name("Geometry"), auto_gen_enabled,
                                  vertices=self.linked_var('NP Vertices'),
                                  indices=self.linked_var('NP Indices'),
                                  radiuses=self.linked_var('NP Radiuses'),
                                  colors=self.linked_var('NP Colors'),
                                  radius=self.get_input_value_or_linked("Radius"),
                                  **self.attribute_args())


class PYNARICylinderGeometryNode(PYNARIComposerNode, GeometryAttributes):
    """Cylinder geometry node"""
    bl_idname = 'PYNARICylinderGeometryNode'
    bl_label = 'Cylinder Geometry'
    bl_icon = 'MESH_CYLINDER'

    show_attributes: show_attributes_property()  # type: ignore
    attributes_per: attributes_per_property()  # type: ignore

    def init(self, context):
        self.inputs.new('PYNARINumpyArraySocket', "NP Vertices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Indices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Radiuses").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Colors").link_limit = 1

        radius_socket = self.inputs.new('NodeSocketFloat', "Radius") #.link_limit = 1
        radius_socket.default_value = 0.5
        self.init_attribute_inputs()

        self.outputs.new('PYNARIGeometrySocket', "Geometry")

    def draw_buttons(self, context, layout):
        self.draw_attributes(layout)

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Cylinder Geometry')
        # Linked numpy arrays (unlinked: None, left out)
        return self.call_function(code, 'make_cylinder_geometry', self.get_var_name("Geometry"), auto_gen_enabled,
                                  vertices=self.linked_var('NP Vertices'),
                                  indices=self.linked_var('NP Indices'),
                                  radiuses=self.linked_var('NP Radiuses'),
                                  colors=self.linked_var('NP Colors'),
                                  radius=self.get_input_value_or_linked("Radius"),
                                  **self.attribute_args())


class PYNARIIsoSurfaceGeometryNode(PYNARIComposerNode):
    """IsoSurface geometry node: the surface of a spatial field (structured regular,
    unstructured, block structured or NanoVDB field) where it has the isovalue"""
    bl_idname = 'PYNARIIsoSurfaceGeometryNode'
    bl_label = 'IsoSurface Geometry'
    bl_icon = 'MESH_DATA'
    
    def init(self, context):
        self.inputs.new('PYNARISpatialFieldSocket', "Field").link_limit = 1
        
        isovalue_socket = self.inputs.new('NodeSocketFloat', "Isovalue") #.link_limit = 1
        isovalue_socket.default_value = 0.5

        self.outputs.new('PYNARIGeometrySocket', "Geometry")
    
    def draw_buttons(self, context, layout):
        pass
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("IsoSurface Geometry")
        return self.call_function(code, 'make_isosurface_geometry', self.get_var_name("Geometry"), auto_gen_enabled,
                                  field=self.get_input_value("Field"),
                                  isovalue=self.get_input_value_or_linked("Isovalue"))


class PYNARIConeGeometryNode(PYNARIComposerNode, GeometryAttributes):
    """Cone geometry node"""
    bl_idname = 'PYNARIConeGeometryNode'
    bl_label = 'Cone Geometry'
    bl_icon = 'MESH_CONE'

    show_attributes: show_attributes_property()  # type: ignore
    attributes_per: attributes_per_property()  # type: ignore

    def init(self, context):
        self.inputs.new('PYNARINumpyArraySocket', "NP Vertices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Indices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Radiuses").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Colors").link_limit = 1

        # Radius of all end points without NP Radiuses (barney needs the radii)
        self.inputs.new('NodeSocketFloat', "Radius").default_value = 0.1
        self.init_attribute_inputs()

        self.outputs.new('PYNARIGeometrySocket', "Geometry")

    def draw_buttons(self, context, layout):
        self.draw_attributes(layout)

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Cone Geometry')
        # Linked numpy arrays (unlinked: None, left out)
        return self.call_function(code, 'make_cone_geometry', self.get_var_name("Geometry"), auto_gen_enabled,
                                  vertices=self.linked_var('NP Vertices'),
                                  indices=self.linked_var('NP Indices'),
                                  radiuses=self.linked_var('NP Radiuses'),
                                  colors=self.linked_var('NP Colors'),
                                  radius=self.optional_input("Radius"),
                                  **self.attribute_args())


class PYNARICurveGeometryNode(PYNARIComposerNode, GeometryAttributes):
    """Curve geometry node"""
    bl_idname = 'PYNARICurveGeometryNode'
    bl_label = 'Curve Geometry'
    bl_icon = 'CURVE_DATA'

    show_attributes: show_attributes_property()  # type: ignore
    attributes_per: attributes_per_property()  # type: ignore

    def init(self, context):
        self.inputs.new('PYNARINumpyArraySocket', "NP Vertices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Indices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Radiuses").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Colors").link_limit = 1

        radius_socket = self.inputs.new('NodeSocketFloat', "Radius") #.link_limit = 1
        radius_socket.default_value = 0.1
        self.init_attribute_inputs()

        self.outputs.new('PYNARIGeometrySocket', "Geometry")

    def draw_buttons(self, context, layout):
        self.draw_attributes(layout)

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Curve Geometry')
        # Linked numpy arrays (unlinked: None, left out)
        return self.call_function(code, 'make_curve_geometry', self.get_var_name("Geometry"), auto_gen_enabled,
                                  vertices=self.linked_var('NP Vertices'),
                                  indices=self.linked_var('NP Indices'),
                                  radiuses=self.linked_var('NP Radiuses'),
                                  colors=self.linked_var('NP Colors'),
                                  radius=self.get_input_value_or_linked("Radius"),
                                  **self.attribute_args())


class PYNARIQuadGeometryNode(PYNARIComposerNode, GeometryAttributes):
    """Quad geometry node"""
    bl_idname = 'PYNARIQuadGeometryNode'
    bl_label = 'Quad Geometry'
    bl_icon = 'MESH_PLANE'

    # NP Tangents (vertex.tangent, for normal maps) is shown with the attributes
    ATTRIBUTE_INPUTS = ["NP Tangents"] + ATTRIBUTE_INPUTS
    show_attributes: show_attributes_property()  # type: ignore
    attributes_per: attributes_per_property()  # type: ignore

    def init(self, context):
        self.inputs.new('PYNARINumpyArraySocket', "NP Indices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Vertices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Normals").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Colors").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Tex Coords").link_limit = 1
        self.init_attribute_inputs()

        self.outputs.new('PYNARIGeometrySocket', "Geometry")

    def draw_buttons(self, context, layout):
        self.draw_attributes(layout)

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Quad Geometry')
        # Linked numpy arrays (unlinked: None, left out)
        return self.call_function(code, 'make_quad_geometry', self.get_var_name("Geometry"), auto_gen_enabled,
                                  vertices=self.linked_var('NP Vertices'),
                                  indices=self.linked_var('NP Indices'),
                                  normals=self.linked_var('NP Normals'),
                                  colors=self.linked_var('NP Colors'),
                                  tex_coords=self.linked_var('NP Tex Coords'),
                                  tangents=self.linked_var('NP Tangents'),
                                  **self.attribute_args())


##################################
# Material Nodes
##################################

class PYNARIMatteMaterialNode(PYNARIComposerNode):
    """Matte material node"""
    bl_idname = 'PYNARIMatteMaterialNode'
    bl_label = 'Matte Material'
    bl_icon = 'MATERIAL'

    color_source: color_source_property()  # type: ignore
    alpha_mode: alpha_mode_property()  # type: ignore
    alpha_cutoff: alpha_cutoff_property()  # type: ignore

    def init(self, context):
        color_socket = self.inputs.new('NodeSocketColor', "Color") #.link_limit = 1
        color_socket.default_value = (0.8, 0.8, 0.8, 1.0)
        # Texture (Image2D Sampler) instead of the color
        self.inputs.new('PYNARISamplerSocket', "Color Sampler").link_limit = 1

        opacity_socket = self.inputs.new('NodeSocketFloat', "Opacity") #.link_limit = 1
        opacity_socket.default_value = 1.0
        
        self.outputs.new('PYNARIMaterialSocket', "Material")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "color_source")
        self.draw_alpha_mode(layout)

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Matte Material")
        return self.call_function(code, 'make_matte_material', self.get_var_name("Material"), auto_gen_enabled,
                                  color=self.get_input_rgb_or_linked("Color"),
                                  **self.color_args('color', "Color Sampler"),
                                  opacity=self.get_input_value_or_linked("Opacity"),
                                  **self.alpha_mode_args())


class PYNARIPhysicallyBasedMaterialNode(PYNARIComposerNode):
    """Physically based material node"""
    bl_idname = 'PYNARIPhysicallyBasedMaterialNode'
    bl_label = 'Physically Based Material'
    bl_icon = 'MATERIAL'

    # Inputs shown with Advanced: (name, socket type, default of barney, argument of the function)
    ADVANCED = (
        ("Occlusion", 'NodeSocketFloat', 1.0, 'occlusion'),
        ("Clearcoat", 'NodeSocketFloat', 0.0, 'clearcoat'),
        ("Clearcoat Roughness", 'NodeSocketFloat', 0.0, 'clearcoat_roughness'),
        ("Sheen Color", 'NodeSocketColor', (0.0, 0.0, 0.0), 'sheen_color'),
        ("Sheen Roughness", 'NodeSocketFloat', 0.0, 'sheen_roughness'),
        ("Attenuation Color", 'NodeSocketColor', (1.0, 1.0, 1.0), 'attenuation_color'),
        ("Thickness", 'NodeSocketFloat', 0.0, 'thickness'),
        ("Attenuation Distance", 'NodeSocketFloat', 0.0, 'attenuation_distance'),  # 0: infinite
        ("Iridescence", 'NodeSocketFloat', 0.0, 'iridescence'),
        ("Iridescence Thickness", 'NodeSocketFloat', 0.0, 'iridescence_thickness'),
        ("Iridescence IOR", 'NodeSocketFloat', 1.3, 'iridescence_ior'),
        ("Diffuse Transmission", 'NodeSocketFloat', 0.0, 'diffuse_transmission'),
    )
    ADVANCED_INPUTS = [name for name, *_ in ADVANCED] + ["Clearcoat Normal Sampler"]

    color_source: color_source_property()  # type: ignore
    alpha_mode: alpha_mode_property()  # type: ignore
    alpha_cutoff: alpha_cutoff_property()  # type: ignore
    show_advanced: BoolProperty(  # type: ignore
        name="Advanced",
        default=False,
        description="Show the inputs of clearcoat, sheen, volume attenuation, iridescence, ... "
                    "(set only when changed from the default of barney)",
        update=update_advanced_inputs,
    )

    def init(self, context):
        base_color_socket = self.inputs.new('NodeSocketColor', "Base Color") #.link_limit = 1
        base_color_socket.default_value = (1.0, 1.0, 1.0, 1.0)
        # Texture (Image2D Sampler) instead of the base color
        self.inputs.new('PYNARISamplerSocket', "Base Color Sampler").link_limit = 1
        # Normal map: a sampler of a tangent-space normal texture (barney 'normal', sampler only)
        self.inputs.new('PYNARISamplerSocket', "Normal Sampler").link_limit = 1

        emissive_socket = self.inputs.new('NodeSocketColor', "Emissive") #.link_limit = 1
        emissive_socket.default_value = (0.0, 0.0, 0.0, 1.0)
        
        specular_color_socket = self.inputs.new('NodeSocketColor', "Specular Color") #.link_limit = 1
        specular_color_socket.default_value = (1.0, 1.0, 1.0, 1.0)
        
        opacity_socket = self.inputs.new('NodeSocketFloat', "Opacity") #.link_limit = 1
        opacity_socket.default_value = 1.0
        
        metallic_socket = self.inputs.new('NodeSocketFloat', "Metallic") #.link_limit = 1
        metallic_socket.default_value = 1.0
        
        roughness_socket = self.inputs.new('NodeSocketFloat', "Roughness") #.link_limit = 1
        roughness_socket.default_value = 1.0
        
        specular_socket = self.inputs.new('NodeSocketFloat', "Specular") #.link_limit = 1
        specular_socket.default_value = 0.0
        
        transmission_socket = self.inputs.new('NodeSocketFloat', "Transmission") #.link_limit = 1
        transmission_socket.default_value = 0.0
        
        ior_socket = self.inputs.new('NodeSocketFloat', "IOR") #.link_limit = 1
        ior_socket.default_value = 1.5

        # Advanced inputs (hidden until Advanced is on)
        for name, socket_type, default, _ in self.ADVANCED:
            socket = self.inputs.new(socket_type, name)
            socket.default_value = default + (1.0,) if socket_type == 'NodeSocketColor' else default
            socket.hide = True
        # Normal map of the clearcoat (barney 'clearcoatNormal', sampler only)
        socket = self.inputs.new('PYNARISamplerSocket', "Clearcoat Normal Sampler")
        socket.link_limit = 1
        socket.hide = True

        self.outputs.new('PYNARIMaterialSocket', "Material")

    def draw_buttons(self, context, layout):
        layout.prop(self, "color_source")
        self.draw_alpha_mode(layout)
        layout.prop(self, "show_advanced")

    def generate_code(self, auto_gen_enabled=False):
        # Advanced inputs: only when changed from the default of barney (or linked)
        advanced = {arg: self.optional_input(name, default, rgb=socket_type == 'NodeSocketColor')
                    for name, socket_type, default, arg in self.ADVANCED}
        distance = advanced['attenuation_distance']
        if isinstance(distance, float) and distance <= 0.0:
            advanced['attenuation_distance'] = None  # 0: infinite, the default
        code = self.begin_code("Physically Based Material")
        return self.call_function(code, 'make_physically_based_material', self.get_var_name("Material"),
                                  auto_gen_enabled,
                                  base_color=self.get_input_rgb_or_linked("Base Color"),
                                  **self.color_args('base_color', "Base Color Sampler"),
                                  emissive=self.get_input_rgb_or_linked("Emissive"),
                                  specular_color=self.get_input_rgb_or_linked("Specular Color"),
                                  opacity=self.get_input_value_or_linked("Opacity"),
                                  metallic=self.get_input_value_or_linked("Metallic"),
                                  roughness=self.get_input_value_or_linked("Roughness"),
                                  specular=self.get_input_value_or_linked("Specular"),
                                  transmission=self.get_input_value_or_linked("Transmission"),
                                  ior=self.get_input_value_or_linked("IOR"),
                                  **advanced,
                                  **self.alpha_mode_args(),
                                  normal_sampler=self.linked_var("Normal Sampler"),
                                  clearcoat_normal_sampler=self.linked_var("Clearcoat Normal Sampler"))


class PYNARINVisiiMaterialNode(PYNARIComposerNode):
    """NVISII material node (barney 'nvisii': a Disney principled BSDF)"""
    bl_idname = 'PYNARINVisiiMaterialNode'
    bl_label = 'NVISII Material'
    bl_icon = 'MATERIAL'

    # Inputs: (name, socket type, default of barney, argument of the function)
    VALUES = (
        ("Subsurface Color", 'NodeSocketColor', (0.8, 0.8, 0.8), 'subsurface_color'),
        ("Metallic", 'NodeSocketFloat', 0.0, 'metallic'),
        ("Specular", 'NodeSocketFloat', 0.5, 'specular'),
        ("Roughness", 'NodeSocketFloat', 0.5, 'roughness'),
        ("Specular Tint", 'NodeSocketFloat', 0.0, 'specular_tint'),
        ("Anisotropy", 'NodeSocketFloat', 0.0, 'anisotropy'),
        ("Sheen", 'NodeSocketFloat', 0.0, 'sheen'),
        ("Sheen Tint", 'NodeSocketFloat', 0.5, 'sheen_tint'),
        ("Clearcoat", 'NodeSocketFloat', 0.0, 'clearcoat'),
        ("Clearcoat Gloss", 'NodeSocketFloat', 0.9991, 'clearcoat_gloss'),
        ("IOR", 'NodeSocketFloat', 1.45, 'ior'),
        ("Specular Transmission", 'NodeSocketFloat', 0.0, 'specular_transmission'),
        ("Transmission Roughness", 'NodeSocketFloat', 0.04, 'transmission_roughness'),
        ("Flatness", 'NodeSocketFloat', 0.0, 'flatness'),
        ("Opacity", 'NodeSocketFloat', 1.0, 'opacity'),
    )

    color_source: color_source_property()  # type: ignore
    alpha_mode: alpha_mode_property()  # type: ignore
    alpha_cutoff: alpha_cutoff_property()  # type: ignore

    def init(self, context):
        self.inputs.new('NodeSocketColor', "Base Color").default_value = (0.8, 0.8, 0.8, 1.0)
        # Texture (Image2D Sampler) instead of the base color
        self.inputs.new('PYNARISamplerSocket', "Base Color Sampler").link_limit = 1
        for name, socket_type, default, _ in self.VALUES:
            socket = self.inputs.new(socket_type, name)
            socket.default_value = default + (1.0,) if socket_type == 'NodeSocketColor' else default
        self.outputs.new('PYNARIMaterialSocket', "Material")

    def draw_buttons(self, context, layout):
        layout.prop(self, "color_source")
        self.draw_alpha_mode(layout)

    def generate_code(self, auto_gen_enabled=False):
        # Values only when changed from the default of barney (or linked)
        values = {arg: self.optional_input(name, default, rgb=socket_type == 'NodeSocketColor')
                  for name, socket_type, default, arg in self.VALUES}
        code = self.begin_code("NVISII Material")
        return self.call_function(code, 'make_nvisii_material', self.get_var_name("Material"), auto_gen_enabled,
                                  base_color=self.get_input_rgb_or_linked("Base Color"),
                                  **self.color_args('base_color', "Base Color Sampler"),
                                  **values,
                                  **self.alpha_mode_args())


class PYNARIGlassMaterialNode(PYNARIComposerNode):
    """Glass material node (barney 'glass')"""
    bl_idname = 'PYNARIGlassMaterialNode'
    bl_label = 'Glass Material'
    bl_icon = 'MATERIAL'

    def init(self, context):
        self.inputs.new('NodeSocketFloat', "IOR").default_value = 1.45
        self.inputs.new('NodeSocketColor', "Attenuation Color").default_value = (1.0, 1.0, 1.0, 1.0)
        self.outputs.new('PYNARIMaterialSocket', "Material")

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Glass Material")
        return self.call_function(code, 'make_glass_material', self.get_var_name("Material"), auto_gen_enabled,
                                  ior=self.get_input_value_or_linked("IOR"),
                                  attenuation_color=self.get_input_rgb_or_linked("Attenuation Color"))


class PYNARIBlenderMaterialNode(PYNARIComposerNode):
    """Blender material node: a physically based material with the values of the
    Principled BSDF of a Blender material (taken when the code is generated)"""
    bl_idname = 'PYNARIBlenderMaterialNode'
    bl_label = 'Blender Material'
    bl_icon = 'MATERIAL'
    
    blender_material: PointerProperty(  # type: ignore
        name="Material",
        type=bpy.types.Material,
        description="Blender material to extract shader properties from",
    )
    
    def init(self, context):
        self.outputs.new('PYNARIMaterialSocket', "Material")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "blender_material")
    
    def principled_bsdf(self):
        """The Principled BSDF node of the material, or None"""
        # Material.use_nodes is deprecated in Blender 5.x (materials always use nodes);
        # checking node_tree works in all supported versions.
        if self.blender_material and self.blender_material.node_tree:
            for node in self.blender_material.node_tree.nodes:
                if node.type == 'BSDF_PRINCIPLED':
                    return node
        return None

    def generate_code(self, auto_gen_enabled=False):
        # Values of the Principled BSDF at design time: the values of its inputs
        # (linked textures or other shader nodes are not translated). Without a
        # material the defaults of the Principled BSDF are used.
        base_color = (0.8, 0.8, 0.8)
        emissive = (0.0, 0.0, 0.0)
        specular_color = (1.0, 1.0, 1.0)
        opacity = 1.0
        metallic = 0.0
        roughness = 0.5
        specular_level = 0.5
        transmission = 0.0
        ior = 1.5
        extra = {}

        bsdf_node = self.principled_bsdf()
        if bsdf_node:
            def value(*names, default=None):
                """Value of the first existing input (names of the inputs of the Blender versions)"""
                for name in names:
                    socket = bsdf_node.inputs.get(name)
                    if socket is not None and hasattr(socket, 'default_value'):
                        v = socket.default_value
                        return tuple(float(c) for c in v) if hasattr(v, '__len__') else float(v)
                return default

            def rgb(v):
                return v[:3] if isinstance(v, tuple) else (v, v, v)

            base_color = rgb(value('Base Color', default=base_color))
            metallic = value('Metallic', default=metallic)
            roughness = value('Roughness', default=roughness)
            transmission = value('Transmission Weight', 'Transmission', default=transmission)
            ior = value('IOR', default=ior)
            opacity = value('Alpha', default=opacity)
            # Emission: color * strength (Blender 4+: the color is white and the strength 0 by default)
            strength = value('Emission Strength', default=1.0)
            emissive = tuple(c * strength for c in rgb(value('Emission Color', 'Emission', default=emissive)))
            # Specular IOR Level (Blender 4+) / Specular: 0.5 is the reflection of the IOR, as the
            # specular 1.0 of glTF / ANARI (barney scales the dielectric reflection by it)
            specular_level = value('Specular IOR Level', 'Specular', default=specular_level)
            tint = value('Specular Tint', default=None)
            if isinstance(tint, tuple):
                specular_color = rgb(tint)  # Blender 4+: a color
            elif tint is not None:
                # Older Blender: a 0-1 blend towards the base color
                specular_color = tuple(c * tint + 1.0 * (1.0 - tint) for c in base_color)
            # Coat and sheen (only when used)
            coat = value('Coat Weight', 'Clearcoat', default=0.0)
            if coat > 0.0:
                extra['clearcoat'] = coat
                extra['clearcoat_roughness'] = value('Coat Roughness', 'Clearcoat Roughness', default=0.03)
            sheen = value('Sheen Weight', 'Sheen', default=0.0)
            if sheen > 0.0:
                sheen_tint = value('Sheen Tint', default=(1.0, 1.0, 1.0))
                tint_rgb = rgb(sheen_tint) if isinstance(sheen_tint, tuple) else (1.0, 1.0, 1.0)
                extra['sheen_color'] = tuple(sheen * c for c in tint_rgb)
                extra['sheen_roughness'] = value('Sheen Roughness', default=0.5)

        specular = min(max(2.0 * specular_level, 0.0), 1.0)
        code = self.begin_code("Blender Material")
        return self.call_function(code, 'make_physically_based_material', self.get_var_name("Material"),
                                  auto_gen_enabled,
                                  base_color=base_color, emissive=emissive, specular_color=specular_color,
                                  opacity=opacity, metallic=metallic, roughness=roughness, specular=specular,
                                  transmission=transmission, ior=ior, **extra,
                                  alpha_mode=utility.py_str('blend') if opacity < 1.0 else None)


##################################
# Light Nodes
##################################

class PYNARIDirectionalLightNode(PYNARIComposerNode):
    """Directional light node"""
    bl_idname = 'PYNARIDirectionalLightNode'
    bl_label = 'Directional Light'
    bl_icon = 'LIGHT_SUN'

    LIGHT_UNIT_INPUTS = {'IRRADIANCE': "Irradiance", 'RADIANCE': "Radiance"}
    light_unit: EnumProperty(  # type: ignore
        name="Unit",
        items=[('IRRADIANCE', "Irradiance", "Irradiance (W/m^2)"),
               ('RADIANCE', "Radiance", "Radiance (barney uses the irradiance when it is set)")],
        default='IRRADIANCE',
        description="Quantity that gives the brightness of the light",
        update=update_light_unit,
    )

    def init(self, context):
        direction_socket = self.inputs.new('NodeSocketVector', "Direction") #.link_limit = 1
        direction_socket.default_value = (0.0, 0.0, -1.0)
        
        color_socket = self.inputs.new('NodeSocketColor', "Color") #.link_limit = 1
        color_socket.default_value = (1.0, 1.0, 1.0, 1.0)
        
        irradiance_socket = self.inputs.new('NodeSocketFloat', "Irradiance") #.link_limit = 1
        irradiance_socket.default_value = 1.0

        radiance_socket = self.inputs.new('NodeSocketFloat', "Radiance")
        radiance_socket.default_value = 1.0
        radiance_socket.hide = True  # shown with the unit Radiance

        self.outputs.new('PYNARILightSocket', "Light")

    def draw_buttons(self, context, layout):
        layout.prop(self, "light_unit")

    def generate_code(self, auto_gen_enabled=False):
        radiance = self.optional_input("Radiance") if self.light_unit == 'RADIANCE' else None
        code = self.begin_code("Directional Light")
        return self.call_function(code, 'make_directional_light', self.get_var_name("Light"), auto_gen_enabled,
                                  direction=self.get_input_value_or_linked("Direction", use_tuple=True),
                                  color=self.get_input_rgb_or_linked("Color"),
                                  irradiance=None if radiance is not None else self.get_input_value_or_linked("Irradiance"),
                                  radiance=radiance)


class PYNARIPointLightNode(PYNARIComposerNode):
    """Point light node"""
    bl_idname = 'PYNARIPointLightNode'
    bl_label = 'Point Light'
    bl_icon = 'LIGHT_POINT'

    LIGHT_UNIT_INPUTS = {'INTENSITY': "Intensity", 'POWER': "Power"}
    light_unit: EnumProperty(  # type: ignore
        name="Unit",
        items=[('INTENSITY', "Intensity", "Intensity (W/sr)"),
               ('POWER', "Power", "Power (W), emitted in all directions")],
        default='INTENSITY',
        description="Quantity that gives the brightness of the light",
        update=update_light_unit,
    )

    def init(self, context):
        position_socket = self.inputs.new('NodeSocketVector', "Position") #.link_limit = 1
        position_socket.default_value = (0.0, 0.0, 0.0)
        
        color_socket = self.inputs.new('NodeSocketColor', "Color") #.link_limit = 1
        color_socket.default_value = (1.0, 1.0, 1.0, 1.0)
        
        intensity_socket = self.inputs.new('NodeSocketFloat', "Intensity") #.link_limit = 1
        intensity_socket.default_value = 1.0
        
        radius_socket = self.inputs.new('NodeSocketFloat', "Radius") #.link_limit = 1
        radius_socket.default_value = 0.0

        power_socket = self.inputs.new('NodeSocketFloat', "Power")
        power_socket.default_value = 1.0
        power_socket.hide = True  # shown with the unit Power

        self.outputs.new('PYNARILightSocket', "Light")

    def draw_buttons(self, context, layout):
        layout.prop(self, "light_unit")

    def generate_code(self, auto_gen_enabled=False):
        power = self.optional_input("Power") if self.light_unit == 'POWER' else None
        code = self.begin_code("Point Light")
        return self.call_function(code, 'make_point_light', self.get_var_name("Light"), auto_gen_enabled,
                                  position=self.get_input_value_or_linked("Position", use_tuple=True),
                                  color=self.get_input_rgb_or_linked("Color"),
                                  intensity=None if power is not None else self.get_input_value_or_linked("Intensity"),
                                  power=power,
                                  radius=self.get_input_value_or_linked("Radius"))


class PYNARISpotLightNode(PYNARIComposerNode):
    """Spot light node (a cone of light)"""
    bl_idname = 'PYNARISpotLightNode'
    bl_label = 'Spot Light'
    bl_icon = 'LIGHT_SPOT'

    LIGHT_UNIT_INPUTS = {'INTENSITY': "Intensity", 'POWER': "Power"}
    light_unit: EnumProperty(  # type: ignore
        name="Unit",
        items=[('INTENSITY', "Intensity", "Intensity (W/sr)"),
               ('POWER', "Power", "Power (W), spread over the cone")],
        default='INTENSITY',
        description="Quantity that gives the brightness of the light",
        update=update_light_unit,
    )

    def init(self, context):
        self.inputs.new('NodeSocketVector', "Position").default_value = (0.0, 0.0, 0.0)
        self.inputs.new('NodeSocketVector', "Direction").default_value = (0.0, 0.0, -1.0)
        self.inputs.new('NodeSocketColor', "Color").default_value = (1.0, 1.0, 1.0, 1.0)
        # Full angle of the cone and the angle over which its edge falls off
        self.inputs.new('NodeSocketFloatAngle', "Opening Angle").default_value = 1.0471976  # 60 degrees
        self.inputs.new('NodeSocketFloatAngle', "Falloff Angle").default_value = 0.1
        self.inputs.new('NodeSocketFloat', "Intensity").default_value = 1.0
        power_socket = self.inputs.new('NodeSocketFloat', "Power")
        power_socket.default_value = 1.0
        power_socket.hide = True  # shown with the unit Power
        self.outputs.new('PYNARILightSocket', "Light")

    def draw_buttons(self, context, layout):
        layout.prop(self, "light_unit")

    def generate_code(self, auto_gen_enabled=False):
        power = self.get_input_value_or_linked("Power") if self.light_unit == 'POWER' else None
        code = self.begin_code("Spot Light")
        return self.call_function(code, 'make_spot_light', self.get_var_name("Light"), auto_gen_enabled,
                                  position=self.get_input_value_or_linked("Position", use_tuple=True),
                                  direction=self.get_input_value_or_linked("Direction", use_tuple=True),
                                  color=self.get_input_rgb_or_linked("Color"),
                                  opening_angle=self.get_input_value_or_linked("Opening Angle"),
                                  falloff_angle=self.get_input_value_or_linked("Falloff Angle"),
                                  intensity=None if power is not None else self.get_input_value_or_linked("Intensity"),
                                  power=power)


class PYNARIQuadLightNode(PYNARIComposerNode):
    """Quad light node"""
    bl_idname = 'PYNARIQuadLightNode'
    bl_label = 'Quad Light'
    bl_icon = 'LIGHT_AREA'

    LIGHT_UNIT_INPUTS = {'INTENSITY': "Intensity", 'POWER': "Power", 'RADIANCE': "Radiance"}
    light_unit: EnumProperty(  # type: ignore
        name="Unit",
        items=[('INTENSITY', "Intensity", "Intensity (W/sr) in the direction of the normal"),
               ('POWER', "Power", "Power (W) of the light"),
               ('RADIANCE', "Radiance", "Radiance (W/sr/m^2)")],
        default='INTENSITY',
        description="Quantity that gives the brightness of the light",
        update=update_light_unit,
    )

    def init(self, context):
        position_socket = self.inputs.new('NodeSocketVector', "Position") #.link_limit = 1
        position_socket.default_value = (0.0, 0.0, 0.0)
        
        edge1_socket = self.inputs.new('NodeSocketVector', "Edge 1") #.link_limit = 1
        edge1_socket.default_value = (1.0, 0.0, 0.0)
        
        edge2_socket = self.inputs.new('NodeSocketVector', "Edge 2") #.link_limit = 1
        edge2_socket.default_value = (0.0, 1.0, 0.0)
        
        color_socket = self.inputs.new('NodeSocketColor', "Color") #.link_limit = 1
        color_socket.default_value = (1.0, 1.0, 1.0, 1.0)
        
        intensity_socket = self.inputs.new('NodeSocketFloat', "Intensity") #.link_limit = 1
        intensity_socket.default_value = 1.0

        for name in ("Power", "Radiance"):
            socket = self.inputs.new('NodeSocketFloat', name)
            socket.default_value = 1.0
            socket.hide = True  # shown with its unit

        self.outputs.new('PYNARILightSocket', "Light")

    def draw_buttons(self, context, layout):
        layout.prop(self, "light_unit")

    def generate_code(self, auto_gen_enabled=False):
        power = self.optional_input("Power") if self.light_unit == 'POWER' else None
        radiance = self.optional_input("Radiance") if self.light_unit == 'RADIANCE' else None
        code = self.begin_code("Quad Light")
        return self.call_function(code, 'make_quad_light', self.get_var_name("Light"), auto_gen_enabled,
                                  position=self.get_input_value_or_linked("Position", use_tuple=True),
                                  edge1=self.get_input_value_or_linked("Edge 1", use_tuple=True),
                                  edge2=self.get_input_value_or_linked("Edge 2", use_tuple=True),
                                  color=self.get_input_rgb_or_linked("Color"),
                                  intensity=(None if power is not None or radiance is not None
                                             else self.get_input_value_or_linked("Intensity")),
                                  power=power,
                                  radiance=radiance)


class PYNARIHDRILightNode(PYNARIComposerNode):
    """Environment light from an equirectangular HDRI (numpy array of linear RGB values)"""
    bl_idname = 'PYNARIHDRILightNode'
    bl_label = 'HDRI Light'
    bl_icon = 'WORLD'

    visible: BoolProperty(  # type: ignore
        name="Visible",
        default=True,
        description="The HDRI is seen as the background (off: it only lights the scene)",
    )

    def init(self, context):
        # Radiance: numpy array (height, width, 3 or 4) of linear values, row 0 is the direction -Up
        self.inputs.new('PYNARINumpyArraySocket', "NP Radiance").link_limit = 1

        direction_socket = self.inputs.new('NodeSocketVector', "Direction")
        direction_socket.default_value = (1.0, 0.0, 0.0)

        up_socket = self.inputs.new('NodeSocketVector', "Up")
        up_socket.default_value = (0.0, 0.0, 1.0)

        scale_socket = self.inputs.new('NodeSocketFloat', "Scale")
        scale_socket.default_value = 1.0

        self.outputs.new('PYNARILightSocket', "Light")

    def draw_buttons(self, context, layout):
        layout.prop(self, "visible")

    def generate_code(self, auto_gen_enabled=False):
        code = Code()
        if auto_gen_enabled:
            # The radiance is needed to try the code of this node alone
            for from_node, _ in utility.link_sources(self.inputs["NP Radiance"]):
                code.extend(from_node.generate_code(auto_gen_enabled))
        code.extend(self.begin_code("HDRI Light"))
        return self.call_function(code, 'make_hdri_light', self.get_var_name("Light"), auto_gen_enabled,
                                  radiance=self.linked_var("NP Radiance"),
                                  direction=self.get_input_value_or_linked("Direction", use_tuple=True),
                                  up=self.get_input_value_or_linked("Up", use_tuple=True),
                                  scale=self.get_input_value_or_linked("Scale"),
                                  visible=None if self.visible else False)


##################################
# Value Nodes
##################################

class PYNARIStringValueNode(PYNARIComposerNode):
    """String value node"""
    bl_idname = 'PYNARIStringValueNode'
    bl_label = 'String Value'
    bl_icon = 'DRIVER'
    
    value: StringProperty(  # type: ignore
        name="Value",
        default="",
        description="String value",
    )
    
    def init(self, context):
        self.outputs.new('NodeSocketString', "Value")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "value")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("String Value")
        code.line(f"{self.get_var_name('Value')} = {utility.py_str(self.value)}")
        return code


class PYNARIFloatValueNode(PYNARIComposerNode):
    """Float value node"""
    bl_idname = 'PYNARIFloatValueNode'
    bl_label = 'Float Value'
    bl_icon = 'DRIVER'
    
    value: FloatProperty(  # type: ignore
        name="Value",
        default=0.0,
        description="Float value",
    )
    
    def init(self, context):
        self.outputs.new('NodeSocketFloat', "Value")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "value")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Float Value")
        code.line(f"{self.get_var_name('Value')} = {self.value}")
        return code


class PYNARIFloatVector3DValueNode(PYNARIComposerNode):
    """Float vector value node"""
    bl_idname = 'PYNARIFloatVector3DValueNode'
    bl_label = 'Float Vector 3D Value'
    bl_icon = 'ORIENTATION_GLOBAL'
    
    value: FloatVectorProperty(  # type: ignore
        name="Value",
        default=(0.0, 0.0, 0.0),
        size=3,
        description="Float vector value",
    )
    
    def init(self, context):
        self.outputs.new('NodeSocketVector', "Value")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "value")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Float Vector Value")
        code.line(f"{self.get_var_name('Value')} = {tuple(self.value)}")
        return code

class PYNARIFloatVector2DValueNode(PYNARIComposerNode):
    """Float vector value node"""
    bl_idname = 'PYNARIFloatVector2DValueNode'
    bl_label = 'Float Vector 2D Value'
    bl_icon = 'ORIENTATION_GLOBAL'
    
    value: FloatVectorProperty(  # type: ignore
        name="Value",
        default=(0.0, 0.0),
        size=2,
        description="Float vector value",
    )
    
    def init(self, context):
        self.outputs.new('NodeSocketVector2D', "Value")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "value")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Float Vector Value")
        code.line(f"{self.get_var_name('Value')} = {tuple(self.value)}")
        return code

class PYNARIIntValueNode(PYNARIComposerNode):
    """Int value node"""
    bl_idname = 'PYNARIIntValueNode'
    bl_label = 'Int Value'
    bl_icon = 'LINENUMBERS_ON'
    
    value: IntProperty(  # type: ignore
        name="Value",
        default=0,
        description="Integer value",
    )
    
    def init(self, context):
        self.outputs.new('NodeSocketInt', "Value")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "value")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Int Value")
        code.line(f"{self.get_var_name('Value')} = {self.value}")
        return code


##################################
# Math Nodes
##################################

class PYNARIIntMathNode(PYNARIComposerNode):
    """Int math operations node"""
    bl_idname = 'PYNARIIntMathNode'
    bl_label = 'Int Math'
    bl_icon = 'LINENUMBERS_ON'
    
    operation: EnumProperty(  # type: ignore
        name="Operation",
        items=[
            ('ADD', "Add", "A + B"),
            ('SUBTRACT', "Subtract", "A - B"),
            ('MULTIPLY', "Multiply", "A * B"),
            ('DIVIDE', "Divide", "A / B"),
        ],
        default='ADD',
        description="Math operation to perform",
    )
    
    def init(self, context):
        a_socket = self.inputs.new('NodeSocketInt', "A") #.link_limit = 1
        a_socket.default_value = 0
        
        b_socket = self.inputs.new('NodeSocketInt', "B") #.link_limit = 1
        b_socket.default_value = 0
        
        self.outputs.new('NodeSocketInt', "Result")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "operation", text="")
    
    def generate_code(self, auto_gen_enabled=False):
        a = self.linked_var("A")
        if a is None:
            a = self.inputs["A"].default_value
        b = self.linked_var("B")
        if b is None:
            b = self.inputs["B"].default_value
        op = {'ADD': '+', 'SUBTRACT': '-', 'MULTIPLY': '*', 'DIVIDE': '//'}[self.operation]

        code = self.begin_code(f"Int Math ({self.operation})")
        code.line(f"{self.get_var_name('Result')} = int({a} {op} {b})")
        return code


class PYNARIFloatMathNode(PYNARIComposerNode):
    """Float math operations node"""
    bl_idname = 'PYNARIFloatMathNode'
    bl_label = 'Float Math'
    bl_icon = 'DRIVER'
    
    operation: EnumProperty(  # type: ignore
        name="Operation",
        items=[
            ('ADD', "Add", "A + B"),
            ('SUBTRACT', "Subtract", "A - B"),
            ('MULTIPLY', "Multiply", "A * B"),
            ('DIVIDE', "Divide", "A / B"),
        ],
        default='ADD',
        description="Math operation to perform",
    )
    
    def init(self, context):
        a_socket = self.inputs.new('NodeSocketFloat', "A") #.link_limit = 1
        a_socket.default_value = 0.0
        
        b_socket = self.inputs.new('NodeSocketFloat', "B") #.link_limit = 1
        b_socket.default_value = 0.0
        
        self.outputs.new('NodeSocketFloat', "Result")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "operation", text="")
    
    def generate_code(self, auto_gen_enabled=False):
        a = self.get_input_value_or_linked("A")
        b = self.get_input_value_or_linked("B")
        op = {'ADD': '+', 'SUBTRACT': '-', 'MULTIPLY': '*', 'DIVIDE': '/'}[self.operation]

        code = self.begin_code(f"Float Math ({self.operation})")
        code.line(f"{self.get_var_name('Result')} = {a} {op} {b}")
        return code


class PYNARIVectorMathNode(PYNARIComposerNode):
    """Vector math operations node"""
    bl_idname = 'PYNARIVectorMathNode'
    bl_label = 'Vector Math'
    bl_icon = 'ORIENTATION_GIMBAL'
    
    operation: EnumProperty(  # type: ignore
        name="Operation",
        items=[
            ('ADD', "Add", "A + B"),
            ('SUBTRACT', "Subtract", "A - B"),
            ('MULTIPLY', "Multiply", "A * B (component-wise)"),
            ('DIVIDE', "Divide", "A / B (component-wise)"),
        ],
        default='ADD',
        description="Math operation to perform",
    )
    
    def init(self, context):
        a_socket = self.inputs.new('NodeSocketVector', "A") #.link_limit = 1
        a_socket.default_value = (0.0, 0.0, 0.0)
        
        b_socket = self.inputs.new('NodeSocketVector', "B") #.link_limit = 1
        b_socket.default_value = (0.0, 0.0, 0.0)
        
        self.outputs.new('NodeSocketVector', "Result")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "operation", text="")
    
    def generate_code(self, auto_gen_enabled=False):
        a = self.linked_var("A") or tuple(self.inputs["A"].default_value)
        b = self.linked_var("B") or tuple(self.inputs["B"].default_value)
        # Element-wise operation on the two vectors
        expression = {'ADD': "a + b",
                      'SUBTRACT': "a - b",
                      'MULTIPLY': "a * b",
                      'DIVIDE': "a / b if b != 0 else 0"}.get(self.operation)

        code = self.begin_code(f"Vector Math ({self.operation})")
        if expression:
            code.line(f"{self.get_var_name('Result')} = tuple({expression} for a, b in zip({a}, {b}))")
        return code


class PYNARIDimensionToSpacingNode(PYNARIComposerNode):
    """Dimension to spacing conversion node"""
    bl_idname = 'PYNARIDimensionToSpacingNode'
    bl_label = 'Dimension to Spacing'
    bl_icon = 'DRIVER_TRANSFORM'
    
    def init(self, context):
        resolution_socket = self.inputs.new('NodeSocketVector', "Dimension") #.link_limit = 1
        resolution_socket.default_value = (0.0, 0.0, 0.0)
        
        self.outputs.new('NodeSocketVector', "Spacing")
    
    def draw_buttons(self, context, layout):
        pass
    
    def generate_code(self, auto_gen_enabled=False):
        resolution = self.linked_var("Dimension") or tuple(self.inputs["Dimension"].default_value)
        code = self.begin_code("Dimension to Spacing Conversion")
        code.line(f"{self.get_var_name('Spacing')} = tuple(2/(r-1) if r > 1 else 1.0 for r in {resolution})")
        return code


class PYNARIFindMinMaxNode(PYNARIComposerNode):
    """Find min and max value from numpy array"""
    bl_idname = 'PYNARIFindMinMaxNode'
    bl_label = 'Find Min Max'
    bl_icon = 'SORTSIZE'
    
    def init(self, context):
        self.inputs.new('PYNARINumpyArraySocket', "NP Data").link_limit = 1
        
        self.outputs.new('NodeSocketVector2D', "Range")
    
    def draw_buttons(self, context, layout):
        pass
    
    def generate_code(self, auto_gen_enabled=False):
        min_max = self.get_var_name("Range")
        data = self.linked_vars("NP Data")
        code = self.begin_code("Find Min Max")
        if data:
            code.line(f"{min_max} = (float(np.min({data[0]})), float(np.max({data[0]})))")
        else:
            code.line(f"{min_max} = (0.0, 1.0)")
        return code


##################################
# Volume Nodes
##################################
#TODO
class PYNARITransferFunction1DVolumeNode(PYNARIComposerNode):
    """Transfer function 1D volume node"""
    bl_idname = 'PYNARITransferFunction1DVolumeNode'
    bl_label = 'Transfer Function 1D Volume'
    bl_icon = 'VOLUME_DATA'
    
    def init(self, context):
        self.inputs.new('PYNARISpatialFieldSocket', "Field").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Colors").link_limit = 1
        
        # Create input sockets for properties
        opacity_socket = self.inputs.new('NodeSocketFloat', "Opacity") #.link_limit = 1
        opacity_socket.default_value = 1.0
        # opacity_socket.min_value = 0.0
        # opacity_socket.max_value = 1.0
        
        unit_distance_socket = self.inputs.new('NodeSocketFloat', "Unit Distance") #.link_limit = 1
        unit_distance_socket.default_value = 1.0
        # unit_distance_socket.min_value = 0.001
        
        value_range_socket = self.inputs.new('NodeSocketVector2D', "Range") #.link_limit = 1
        value_range_socket.default_value = (0.0, 1.0)

        # Scattering (set only when changed from the default of barney)
        self.inputs.new('NodeSocketFloat', "Anisotropy").default_value = 0.6
        self.inputs.new('NodeSocketFloat', "Scattering Albedo").default_value = 0.9

        self.outputs.new('PYNARIVolumeSocket', "Volume")
    
    def draw_buttons(self, context, layout):
        # Properties are now shown as input sockets
        pass
    
    def generate_code(self, auto_gen_enabled=False):
        value_range = self.get_input_value_or_linked("Range", use_tuple=True)
        if isinstance(value_range, tuple):
            value_range = (value_range[0], value_range[1])

        code = Code()
        if auto_gen_enabled:
            # The colors are needed to try the code of this node alone
            for from_node, _ in utility.link_sources(self.inputs["NP Colors"]):
                code.extend(from_node.generate_code(auto_gen_enabled))
        code.extend(self.begin_code("Transfer Function Volume"))
        return self.call_function(code, 'make_transfer_function_volume', self.get_var_name("Volume"),
                                  auto_gen_enabled,
                                  field=self.get_input_value("Field"),
                                  colors=self.linked_var("NP Colors"),
                                  opacity=self.get_input_value_or_linked("Opacity"),
                                  unit_distance=self.get_input_value_or_linked("Unit Distance"),
                                  value_range=value_range,
                                  anisotropy=self.optional_input("Anisotropy", 0.6),
                                  scattering_albedo=self.optional_input("Scattering Albedo", 0.9))


class PYNARIPrincipledVolumeNode(PYNARIComposerNode):
    """Principled volume (barney 'principledVolume'): like the Principled Volume of Cycles"""
    bl_idname = 'PYNARIPrincipledVolumeNode'
    bl_label = 'Principled Volume'
    bl_icon = 'VOLUME_DATA'

    color_ramp: BoolProperty(  # type: ignore
        name="Emission from Colors",
        default=False,
        description="Without NP Emission Map: the emission color is the color/opacity transfer function "
                    "(as a Color Ramp to the Emission Color of Cycles)",
    )
    visible: BoolProperty(  # type: ignore
        name="Visible",
        default=True,
        description="Whether the volume is visible",
    )

    def init(self, context):
        self.inputs.new('PYNARISpatialFieldSocket', "Field").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Colors").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Opacities").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Emission Map").link_limit = 1
        self.inputs.new('NodeSocketFloat', "Opacity").default_value = 1.0
        self.inputs.new('NodeSocketFloat', "Unit Distance").default_value = 1.0
        self.inputs.new('NodeSocketVector2D', "Range").default_value = (0.0, 1.0)
        self.inputs.new('NodeSocketFloat', "Anisotropy").default_value = 0.0
        self.inputs.new('NodeSocketFloat', "Emission Strength").default_value = 0.0
        self.outputs.new('PYNARIVolumeSocket', "Volume")

    def draw_buttons(self, context, layout):
        layout.prop(self, "color_ramp")
        layout.prop(self, "visible")

    def generate_code(self, auto_gen_enabled=False):
        value_range = self.get_input_value_or_linked("Range", use_tuple=True)
        if isinstance(value_range, tuple):
            value_range = (value_range[0], value_range[1])

        code = Code()
        if auto_gen_enabled:
            # The arrays are needed to try the code of this node alone
            for name in ("NP Colors", "NP Opacities", "NP Emission Map"):
                for from_node, _ in utility.link_sources(self.inputs[name]):
                    code.extend(from_node.generate_code(auto_gen_enabled))
        code.extend(self.begin_code("Principled Volume"))
        return self.call_function(code, 'make_principled_volume', self.get_var_name("Volume"),
                                  auto_gen_enabled,
                                  field=self.get_input_value("Field"),
                                  colors=self.linked_var("NP Colors"),
                                  opacities=self.linked_var("NP Opacities"),
                                  opacity=self.get_input_value_or_linked("Opacity"),
                                  unit_distance=self.get_input_value_or_linked("Unit Distance"),
                                  value_range=value_range,
                                  anisotropy=self.get_input_value_or_linked("Anisotropy"),
                                  emission_strength=self.get_input_value_or_linked("Emission Strength"),
                                  emission_map=self.linked_var("NP Emission Map"),
                                  color_ramp=self.color_ramp,
                                  visible=None if self.visible else False)


##################################
# Transfer Function Utility Nodes
##################################

class PYNARIColorRampNode(PYNARIComposerNode):
    """Color ramp node for creating transfer function colors"""
    bl_idname = 'PYNARIColorRampNode'
    bl_label = 'Color Ramp'
    bl_icon = 'COLOR'
    
    num_samples: IntProperty(  # type: ignore
        name="Samples",
        default=256,
        min=2,
        max=4096,
        description="Number of colors of NP Colors: the ramp sampled at evenly spaced positions from 0 to 1",
    )
    
    # Color stop 1
    position_0: FloatProperty(  # type: ignore
        name="Position 0",
        default=0.0,
        min=0.0,
        max=1.0,
        description="Position of color stop (0-1)",
    )
    color_0: FloatVectorProperty(  # type: ignore
        name="Color 0",
        default=(0.0, 0.0, 0.0, 1.0),
        size=4,
        min=0.0,
        max=1.0,
        subtype='COLOR',
        description="RGBA color at this stop",
    )
    
    # Color stop 2
    position_1: FloatProperty(  # type: ignore
        name="Position 1",
        default=0.25,
        min=0.0,
        max=1.0,
        description="Position of color stop (0-1)",
    )
    color_1: FloatVectorProperty(  # type: ignore
        name="Color 1",
        default=(0.0, 0.0, 1.0, 1.0),
        size=4,
        min=0.0,
        max=1.0,
        subtype='COLOR',
        description="RGBA color at this stop",
    )
    
    # Color stop 3
    position_2: FloatProperty(  # type: ignore
        name="Position 2",
        default=0.5,
        min=0.0,
        max=1.0,
        description="Position of color stop (0-1)",
    )
    color_2: FloatVectorProperty(  # type: ignore
        name="Color 2",
        default=(0.0, 1.0, 0.0, 1.0),
        size=4,
        min=0.0,
        max=1.0,
        subtype='COLOR',
        description="RGBA color at this stop",
    )
    
    # Color stop 4
    position_3: FloatProperty(  # type: ignore
        name="Position 3",
        default=0.75,
        min=0.0,
        max=1.0,
        description="Position of color stop (0-1)",
    )
    color_3: FloatVectorProperty(  # type: ignore
        name="Color 3",
        default=(1.0, 1.0, 0.0, 1.0),
        size=4,
        min=0.0,
        max=1.0,
        subtype='COLOR',
        description="RGBA color at this stop",
    )
    
    # Color stop 5
    position_4: FloatProperty(  # type: ignore
        name="Position 4",
        default=1.0,
        min=0.0,
        max=1.0,
        description="Position of color stop (0-1)",
    )
    color_4: FloatVectorProperty(  # type: ignore
        name="Color 4",
        default=(1.0, 0.0, 0.0, 1.0),
        size=4,
        min=0.0,
        max=1.0,
        subtype='COLOR',
        description="RGBA color at this stop",
    )
    
    interpolation: EnumProperty(  # type: ignore
        name="Interpolation",
        items=[
            ('linear', "Linear", "Linear interpolation between color stops"),
            ('constant', "Constant", "No interpolation, constant color regions"),
            ('ease', "Ease", "Smooth interpolation between color stops (ease in and out)"),
        ],
        default='linear',
        description="Interpolation method between color stops",
    )

    NUM_STOPS = 5
    
    def init(self, context):
        self.outputs.new('PYNARINumpyArraySocket', "NP Colors")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "num_samples")
        layout.prop(self, "interpolation")
        layout.separator()
        
        box = layout.box()
        box.label(text="Color Stops:")
        
        for i in range(self.NUM_STOPS):
            row = box.row(align=True)
            row.prop(self, f"position_{i}", text=f"Stop {i}")
            row.prop(self, f"color_{i}", text="")

    def color_stops(self):
        """Positions and RGBA colors of the color stops (tuples, in the order of the stops)"""
        positions = tuple(getattr(self, f"position_{i}") for i in range(self.NUM_STOPS))
        colors = tuple(tuple(getattr(self, f"color_{i}")) for i in range(self.NUM_STOPS))
        return positions, colors

    def generate_code(self, auto_gen_enabled=False):
        # The ramp is sampled in the generated script (make_color_ramp(): the stops at
        # their positions, Interpolation, Samples colors RGBA (Samples, 4) float32)
        positions, colors = self.color_stops()
        code = self.begin_code("Color Ramp")
        code.call('make_color_ramp', self.get_var_name('NP Colors'), positions,
                  "(" + ", ".join(format_value(c) for c in colors) + ")",
                  samples=self.num_samples, interpolation=utility.py_str(self.interpolation))
        code.line()
        return code


class PYNARIBlenderColorRampNode(PYNARIComposerNode):
    """Blender Color Ramp node - extracts color ramp from Blender material shader"""
    bl_idname = 'PYNARIBlenderColorRampNode'
    bl_label = 'Blender Color Ramp'
    bl_icon = 'COLOR'
    
    blender_material: PointerProperty(  # type: ignore
        name="Material",
        type=bpy.types.Material,
        description="Blender material to extract color ramp from",
    )
    
    num_samples: IntProperty(  # type: ignore
        name="Samples",
        default=256,
        min=2,
        max=4096,
        description="Number of color samples to evaluate from the color ramp",
    )
    
    def init(self, context):
        self.outputs.new('PYNARINumpyArraySocket', "NP Colors")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "blender_material")
        layout.prop(self, "num_samples")
    
    def generate_code(self, auto_gen_enabled=False):
        # Extract color ramp from Blender material at design time
        colors_list = []
        
        # Material.use_nodes is deprecated in Blender 5.x (materials always use nodes);
        # checking node_tree works in all supported versions.
        if self.blender_material and self.blender_material.node_tree:
            # Find ColorRamp node in shader tree
            color_ramp_node = None
            for node in self.blender_material.node_tree.nodes:
                if node.type == 'VALTORGB':  # ColorRamp node type
                    color_ramp_node = node
                    break
            
            if color_ramp_node:
                # Evaluate color ramp at N evenly spaced positions
                for i in range(self.num_samples):
                    position = i / (self.num_samples - 1) if self.num_samples > 1 else 0.0
                    color = color_ramp_node.color_ramp.evaluate(position)
                    colors_list.append([color[0], color[1], color[2], color[3]])
        
        if not colors_list:
            for i in range(self.num_samples):
                position = i / (self.num_samples - 1) if self.num_samples > 1 else 0.0
                # Simple default gradient from black to white
                colors_list.append([position, position, position, 1.0])
        
        code = self.begin_code("Blender Color Ramp")
        code.line(f"{self.get_var_name('NP Colors')} = np.array([")
        for color in colors_list:
            code.line(f"    [{color[0]}, {color[1]}, {color[2]}, {color[3]}],")
        code.line("], dtype=np.float32)")
        code.line()
        
        return code


##################################
# Spatial Field Nodes
##################################

class PYNARIUnstructuredFieldNode(PYNARIComposerNode):
    """Unstructured spatial field node"""
    bl_idname = 'PYNARIUnstructuredFieldNode'
    bl_label = 'Unstructured Field'
    bl_icon = 'SNAP_VOLUME'
    
    use_vertex_data: BoolProperty(  # type: ignore
        name="Use Vertex Data",
        default=True,
        description="Use vertex (point) data instead of cell data",
    )
    
    def init(self, context):
        self.inputs.new('PYNARINumpyArraySocket', "NP Vertices").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Cells Indexes").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Cells Index First").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Cell Types").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Vertex Data").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Cell Data").link_limit = 1

        self.outputs.new('PYNARISpatialFieldSocket', "Field")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "use_vertex_data")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Unstructured Field")
        # Linked numpy arrays; either the vertex data or the cell data is used
        return self.call_function(code, 'make_unstructured_field', self.get_var_name("Field"), auto_gen_enabled,
                                  vertices=self.linked_var("NP Vertices"),
                                  vertex_data=self.linked_var("NP Vertex Data") if self.use_vertex_data else None,
                                  cell_data=None if self.use_vertex_data else self.linked_var("NP Cell Data"),
                                  indexes=self.linked_var("NP Cells Indexes"),
                                  cell_types=self.linked_var("NP Cell Types"),
                                  cell_index_first=self.linked_var("NP Cells Index First"))


class PYNARIStructuredRegularFieldNode(PYNARIComposerNode):
    """Structured regular spatial field node"""
    bl_idname = 'PYNARIStructuredRegularFieldNode'
    bl_label = 'Structured Regular Field'
    bl_icon = 'SNAP_VOLUME'
    
    filter_type: EnumProperty(  # type: ignore
        name="Filter",
        items=[
            ('nearest', "Nearest", "Nearest neighbor filtering"),
            ('linear', "Linear", "Linear interpolation filtering"),
        ],
        default='linear',
        description="Filter used for reconstructing the field",
    )
    
    def init(self, context):
        self.inputs.new('PYNARINumpyArraySocket', "NP Volume Data").link_limit = 1
        
        origin_socket = self.inputs.new('NodeSocketVector', "Origin") #.link_limit = 1
        origin_socket.default_value = (0.0, 0.0, 0.0)
        
        spacing_socket = self.inputs.new('NodeSocketVector', "Spacing") #.link_limit = 1
        spacing_socket.default_value = (1.0, 1.0, 1.0)

        self.outputs.new('PYNARISpatialFieldSocket', "Field")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "filter_type")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Structured Regular Field")
        return self.call_function(code, 'make_structured_regular_field', self.get_var_name("Field"),
                                  auto_gen_enabled,
                                  data=self.linked_var("NP Volume Data"),
                                  origin=self.get_input_value_or_linked("Origin", use_tuple=True),
                                  spacing=self.get_input_value_or_linked("Spacing", use_tuple=True),
                                  filter=utility.py_str(self.filter_type))


class PYNARINanoVDBFieldNode(PYNARIComposerNode):
    """NanoVDB spatial field node: a grid of a NanoVDB file (see Read NanoVDB)"""
    bl_idname = 'PYNARINanoVDBFieldNode'
    bl_label = 'NanoVDB Field'
    bl_icon = 'SNAP_VOLUME'

    filter_type: filter_property()  # type: ignore

    def init(self, context):
        # Bytes of the grid (numpy uint8 array)
        self.inputs.new('PYNARINumpyArraySocket', "NP NanoVDB Data").link_limit = 1
        self.outputs.new('PYNARISpatialFieldSocket', "Field")

    def draw_buttons(self, context, layout):
        layout.prop(self, "filter_type")

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("NanoVDB Field")
        return self.call_function(code, 'make_nanovdb_field', self.get_var_name("Field"), auto_gen_enabled,
                                  data=self.linked_var("NP NanoVDB Data"),
                                  filter=utility.py_str(self.filter_type))


class PYNARIBlockStructuredFieldNode(PYNARIComposerNode):
    """Block structured (AMR) spatial field node (barney 'blockStructured')"""
    bl_idname = 'PYNARIBlockStructuredFieldNode'
    bl_label = 'Block Structured Field'
    bl_icon = 'SNAP_VOLUME'

    def init(self, context):
        # Per block: origin (M, 3) and dimensions (M, 3) in cells of its level, level (M,);
        # data: the cell values of all blocks
        self.inputs.new('PYNARINumpyArraySocket', "NP Block Origins").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Block Dimensions").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Block Levels").link_limit = 1
        self.inputs.new('PYNARINumpyArraySocket', "NP Data").link_limit = 1
        self.outputs.new('PYNARISpatialFieldSocket', "Field")

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Block Structured Field")
        return self.call_function(code, 'make_block_structured_field', self.get_var_name("Field"), auto_gen_enabled,
                                  block_origins=self.linked_var("NP Block Origins"),
                                  block_dimensions=self.linked_var("NP Block Dimensions"),
                                  block_levels=self.linked_var("NP Block Levels"),
                                  data=self.linked_var("NP Data"))


##################################
# Sampler Nodes
##################################

class PYNARIImage2DSamplerNode(PYNARIComposerNode):
    """Image 2D sampler node"""
    bl_idname = 'PYNARIImage2DSamplerNode'
    bl_label = 'Image2D Sampler'
    bl_icon = 'TEXTURE'
    
    filter_type: EnumProperty(  # type: ignore
        name="Filter",
        items=[
            ('nearest', "Nearest", "Nearest neighbor filtering"),
            ('linear', "Linear", "Linear interpolation filtering"),
        ],
        default='linear',
        description="Filter of the sampler",
    )
    wrap_mode: EnumProperty(  # type: ignore
        name="Wrap Mode",
        items=WRAP_MODES,
        default='clampToEdge',
        description="Wrap mode of the sampler for both dimensions (or the first one, see Wrap Mode 2)",
    )
    wrap_mode2: EnumProperty(  # type: ignore
        name="Wrap Mode 2",
        items=[('SAME', "Same", "The wrap mode of the first coordinate")] + WRAP_MODES,
        default='SAME',
        description="Wrap mode of the second texture coordinate",
    )
    border_color: FloatVectorProperty(  # type: ignore
        name="Border Color",
        subtype='COLOR',
        size=4,
        min=0.0,
        max=1.0,
        default=(0.0, 0.0, 0.0, 0.0),
        description="Color outside of the texture with the wrap mode Clamp To Border (RGBA)",
    )

    in_attribute: EnumProperty(  # type: ignore
        name="Texture Coordinates",
        items=[(f'attribute{i}', f"Attribute {i}", f"Texture coordinates from vertex.attribute{i} of the geometry")
               for i in range(4)] + SAMPLER_EXTRA_ATTRIBUTES,
        default='attribute0',
        description="Geometry attribute with the texture coordinates (NP Tex Coords of the geometry nodes is attribute 0)",
    )
    
    def init(self, context):
        # Image: numpy array (height, width) gray, (height, width, 3) RGB or (height, width, 4) RGBA;
        # uint8 values are 0-255, float values 0-1
        self.inputs.new('PYNARINumpyArraySocket', "NP Image").link_limit = 1
        self.outputs.new('PYNARISamplerSocket', "Sampler")

    def draw_buttons(self, context, layout):
        layout.prop(self, "filter_type")
        layout.prop(self, "wrap_mode")
        layout.prop(self, "wrap_mode2")
        if 'clampToBorder' in (self.wrap_mode, self.wrap_mode2):
            layout.prop(self, "border_color")
        layout.prop(self, "in_attribute")

    def generate_code(self, auto_gen_enabled=False):
        border_color = tuple(self.border_color)
        code = self.begin_code("Image2D Sampler")
        return self.call_function(code, 'make_image2d_sampler', self.get_var_name("Sampler"), auto_gen_enabled,
                                  image=self.linked_var("NP Image"),
                                  filter=utility.py_str(self.filter_type),
                                  wrap_mode=utility.py_str(self.wrap_mode),
                                  in_attribute=utility.py_str(self.in_attribute),
                                  wrap_mode2=None if self.wrap_mode2 == 'SAME' else utility.py_str(self.wrap_mode2),
                                  border_color=None if same_value(border_color, (0.0,) * 4) else border_color)


def diagonal_matrix(scale):
    """Rows of the 4x4 matrix scaling x, y, z by scale"""
    scale = tuple(scale) + (1.0,) * (4 - len(scale))
    return tuple(tuple(scale[i] if i == j else 0.0 for j in range(4)) for i in range(4))


class PYNARIImage1DSamplerNode(PYNARIComposerNode):
    """Image 1D sampler node, e.g. a color map of a geometry attribute"""
    bl_idname = 'PYNARIImage1DSamplerNode'
    bl_label = 'Image1D Sampler'
    bl_icon = 'TEXTURE'

    filter_type: filter_property()  # type: ignore
    wrap_mode: EnumProperty(  # type: ignore
        name="Wrap Mode",
        items=WRAP_MODES,
        default='clampToEdge',
        description="Wrap mode of the sampler",
    )
    in_attribute: EnumProperty(  # type: ignore
        name="Input",
        items=SAMPLER_ATTRIBUTES,
        default='attribute0',
        description="Geometry attribute whose (first) value is looked up in the image",
    )
    value_range: FloatVectorProperty(  # type: ignore
        name="Value Range",
        size=2,
        default=(0.0, 1.0),
        description="Values of the attribute mapped to the start and the end of the image",
    )

    def init(self, context):
        # Image: numpy array (N,) gray, (N, 3) RGB or (N, 4) RGBA, e.g. NP Colors of a Color Ramp
        self.inputs.new('PYNARINumpyArraySocket', "NP Image").link_limit = 1
        self.outputs.new('PYNARISamplerSocket', "Sampler")

    def draw_buttons(self, context, layout):
        layout.prop(self, "filter_type")
        layout.prop(self, "wrap_mode")
        layout.prop(self, "in_attribute")
        layout.prop(self, "value_range")

    def generate_code(self, auto_gen_enabled=False):
        # Value range: in_transform * value + in_offset maps it to 0-1
        low, high = self.value_range
        in_transform = in_offset = None
        if not same_value((low, high), (0.0, 1.0)) and high != low:
            scale = 1.0 / (high - low)
            in_transform = diagonal_matrix((scale, 1.0, 1.0))
            in_offset = (-low * scale, 0.0, 0.0, 0.0)
        code = self.begin_code("Image1D Sampler")
        return self.call_function(code, 'make_image1d_sampler', self.get_var_name("Sampler"), auto_gen_enabled,
                                  image=self.linked_var("NP Image"),
                                  filter=utility.py_str(self.filter_type),
                                  wrap_mode=utility.py_str(self.wrap_mode),
                                  in_attribute=utility.py_str(self.in_attribute),
                                  in_transform=in_transform,
                                  in_offset=in_offset)


class PYNARIImage3DSamplerNode(PYNARIComposerNode):
    """Image 3D sampler node: a 3D texture (a volume), e.g. looked up at the positions on a surface"""
    bl_idname = 'PYNARIImage3DSamplerNode'
    bl_label = 'Image3D Sampler'
    bl_icon = 'TEXTURE'

    filter_type: filter_property()  # type: ignore
    wrap_mode1: EnumProperty(name="Wrap Mode 1", items=WRAP_MODES, default='clampToEdge',  # type: ignore
                             description="Wrap mode of the first texture coordinate")
    wrap_mode2: EnumProperty(name="Wrap Mode 2", items=WRAP_MODES, default='clampToEdge',  # type: ignore
                             description="Wrap mode of the second texture coordinate")
    wrap_mode3: EnumProperty(name="Wrap Mode 3", items=WRAP_MODES, default='clampToEdge',  # type: ignore
                             description="Wrap mode of the third texture coordinate")
    in_attribute: EnumProperty(  # type: ignore
        name="Texture Coordinates",
        items=SAMPLER_ATTRIBUTES,
        default='attribute0',
        description="Geometry attribute with the texture coordinates (0-1 is the image)",
    )
    in_scale: FloatVectorProperty(  # type: ignore
        name="Scale",
        size=3,
        default=(1.0, 1.0, 1.0),
        description="Texture coordinates: the attribute times the scale plus the offset",
    )
    in_offset: FloatVectorProperty(  # type: ignore
        name="Offset",
        size=3,
        default=(0.0, 0.0, 0.0),
        description="Texture coordinates: the attribute times the scale plus the offset",
    )

    def init(self, context):
        # Image: numpy array (nz, ny, nx) gray or (nz, ny, nx, 3 or 4) RGB(A)
        self.inputs.new('PYNARINumpyArraySocket', "NP Image").link_limit = 1
        self.outputs.new('PYNARISamplerSocket', "Sampler")

    def draw_buttons(self, context, layout):
        layout.prop(self, "filter_type")
        col = layout.column(align=True)
        for name in ("wrap_mode1", "wrap_mode2", "wrap_mode3"):
            col.prop(self, name)
        layout.prop(self, "in_attribute")
        layout.prop(self, "in_scale")
        layout.prop(self, "in_offset")

    def generate_code(self, auto_gen_enabled=False):
        scale, offset = tuple(self.in_scale), tuple(self.in_offset)
        code = self.begin_code("Image3D Sampler")
        return self.call_function(code, 'make_image3d_sampler', self.get_var_name("Sampler"), auto_gen_enabled,
                                  image=self.linked_var("NP Image"),
                                  filter=utility.py_str(self.filter_type),
                                  wrap_mode1=utility.py_str(self.wrap_mode1),
                                  wrap_mode2=utility.py_str(self.wrap_mode2),
                                  wrap_mode3=utility.py_str(self.wrap_mode3),
                                  in_attribute=utility.py_str(self.in_attribute),
                                  in_transform=None if same_value(scale, (1.0,) * 3) else diagonal_matrix(scale),
                                  in_offset=None if same_value(offset, (0.0,) * 3) else offset + (0.0,))


class PYNARITransformSamplerNode(PYNARIComposerNode):
    """Transform sampler node: a transformed geometry attribute (out transform * attribute + out offset)"""
    bl_idname = 'PYNARITransformSamplerNode'
    bl_label = 'Transform Sampler'
    bl_icon = 'TEXTURE'

    in_attribute: EnumProperty(  # type: ignore
        name="Input",
        items=SAMPLER_ATTRIBUTES,
        default='attribute0',
        description="Geometry attribute that is transformed",
    )
    # Rows of the 4x4 matrix out_transform
    out_transform_0: FloatVectorProperty(name="Row 1", size=4, default=(1.0, 0.0, 0.0, 0.0))  # type: ignore
    out_transform_1: FloatVectorProperty(name="Row 2", size=4, default=(0.0, 1.0, 0.0, 0.0))  # type: ignore
    out_transform_2: FloatVectorProperty(name="Row 3", size=4, default=(0.0, 0.0, 1.0, 0.0))  # type: ignore
    out_transform_3: FloatVectorProperty(name="Row 4", size=4, default=(0.0, 0.0, 0.0, 1.0))  # type: ignore
    out_offset: FloatVectorProperty(  # type: ignore
        name="Offset",
        size=4,
        default=(0.0, 0.0, 0.0, 0.0),
        description="Added to the transformed attribute",
    )

    def init(self, context):
        self.outputs.new('PYNARISamplerSocket', "Sampler")

    def draw_buttons(self, context, layout):
        layout.prop(self, "in_attribute")
        col = layout.column(align=True)
        col.label(text="Transform:")
        for i in range(4):
            col.prop(self, f"out_transform_{i}", text="")
        layout.prop(self, "out_offset")

    def generate_code(self, auto_gen_enabled=False):
        rows = tuple(tuple(getattr(self, f"out_transform_{i}")) for i in range(4))
        offset = tuple(self.out_offset)
        code = self.begin_code("Transform Sampler")
        return self.call_function(code, 'make_transform_sampler', self.get_var_name("Sampler"), auto_gen_enabled,
                                  in_attribute=utility.py_str(self.in_attribute),
                                  out_transform=None if same_value(rows, diagonal_matrix((1.0,) * 3)) else rows,
                                  out_offset=None if same_value(offset, (0.0,) * 4) else offset)


class PYNARIPrimitiveSamplerNode(PYNARIComposerNode):
    """Primitive sampler node: one value per primitive of the geometry (e.g. a color per triangle)"""
    bl_idname = 'PYNARIPrimitiveSamplerNode'
    bl_label = 'Primitive Sampler'
    bl_icon = 'TEXTURE'

    in_offset: IntProperty(  # type: ignore
        name="Offset",
        default=0,
        min=0,
        description="Added to the index of the primitive",
    )

    def init(self, context):
        # Values: numpy array (N,) or (N, 2-4) of floats, e.g. RGBA (N, 4)
        self.inputs.new('PYNARINumpyArraySocket', "NP Array").link_limit = 1
        self.outputs.new('PYNARISamplerSocket', "Sampler")

    def draw_buttons(self, context, layout):
        layout.prop(self, "in_offset")

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code("Primitive Sampler")
        return self.call_function(code, 'make_primitive_sampler', self.get_var_name("Sampler"), auto_gen_enabled,
                                  array=self.linked_var("NP Array"),
                                  in_offset=self.in_offset if self.in_offset > 0 else None)


##################################
# PyVista Data Reader Nodes
##################################

class PYNARIReadPyVistaPolyDataNode(PYNARIComposerNode):
    """Read PolyData from file (e.g., OBJ, STL, VTK) and output numpy arrays"""
    bl_idname = 'PYNARIReadPyVistaPolyDataNode'
    bl_label = 'Read PolyData (PyVista)'
    bl_icon = 'FILE_FOLDER'
    
    file_path: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the mesh file (OBJ, STL, VTK, etc.)",
        subtype="FILE_PATH",
    ) # type: ignore

    file_path_remote: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the mesh file (OBJ, STL, VTK, etc.)",
    ) # type: ignore     
    
    compute_normals: BoolProperty(  # type: ignore
        name="Compute Normals",
        default=False,
        description="Automatically compute normals if not present in the file",
    )

    triangulate: BoolProperty(  # type: ignore
        name="Triangulate",
        default=True,
        description="Automatically triangulate the mesh if not already triangulated",
    )
    
    def init(self, context):
        self.outputs.new('PYNARINumpyArraySocket', "NP Indices")
        self.outputs.new('PYNARINumpyArraySocket', "NP Vertices")
        self.outputs.new('PYNARINumpyArraySocket', "NP Normals")
        self.outputs.new('PYNARINumpyArraySocket', "NP Colors")
        self.outputs.new('PYNARINumpyArraySocket', "NP Tex Coords")

    def draw_buttons(self, context, layout):
        self.draw_file_path(layout)
        layout.prop(self, "compute_normals")
        layout.prop(self, "triangulate")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Read PolyData (PyVista)')
        code.call('read_pyvista_polydata', [self.get_var_name('NP Indices'), self.get_var_name('NP Vertices'), self.get_var_name('NP Normals'), self.get_var_name('NP Colors'), self.get_var_name('NP Tex Coords')],
                  utility.py_str(self.get_file_path()),
                  triangulate=self.triangulate, compute_normals=self.compute_normals)
        return code


class PYNARIReadPyVistaUnstructuredDataNode(PYNARIComposerNode):
    """Read unstructured mesh data from file (e.g., VTU) and output numpy arrays for vertices, cells, and data"""
    bl_idname = 'PYNARIReadPyVistaUnstructuredDataNode'
    bl_label = 'Read Unstructured Data (PyVista)'
    bl_icon = 'FILE_FOLDER'
    
    file_path: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the unstructured mesh file (VTU, VTK, etc.)",
        subtype="FILE_PATH",
    ) # type: ignore

    file_path_remote: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the unstructured mesh file (VTU, VTK, etc.)",
    ) # type: ignore
    
    scalar_field: StringProperty(  # type: ignore
        name="Scalar Field",
        default="temperature",
        description="Name of the scalar field to extract (leave empty for active scalars)",
    )
    
    use_vertex_data: BoolProperty(  # type: ignore
        name="Use Vertex Data",
        default=True,
        description="Use vertex (point) data instead of cell data",
    )
    
    def init(self, context):
        self.outputs.new('PYNARINumpyArraySocket', "NP Vertices")
        self.outputs.new('PYNARINumpyArraySocket', "NP Cells Indexes")
        self.outputs.new('PYNARINumpyArraySocket', "NP Cells Index First")
        self.outputs.new('PYNARINumpyArraySocket', "NP Cell Types")
        self.outputs.new('PYNARINumpyArraySocket', "NP Vertex Data")
        self.outputs.new('PYNARINumpyArraySocket', "NP Cell Data")
    
    def draw_buttons(self, context, layout):
        self.draw_file_path(layout)
        layout.prop(self, "scalar_field")
        layout.prop(self, "use_vertex_data")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Read Unstructured Data (PyVista)')
        code.call('read_pyvista_unstructured', [self.get_var_name('NP Vertices'), self.get_var_name('NP Cells Indexes'), self.get_var_name('NP Cells Index First'), self.get_var_name('NP Cell Types'), self.get_var_name('NP Vertex Data'), self.get_var_name('NP Cell Data')],
                  utility.py_str(self.get_file_path()),
                  scalar_field=utility.py_str(self.scalar_field) if self.scalar_field else None)
        return code


class PYNARIReadPyVistaVolumeDataNode(PYNARIComposerNode):
    """Read volume data from file (e.g., VTU, VTI) and output numpy arrays"""
    bl_idname = 'PYNARIReadPyVistaVolumeDataNode'
    bl_label = 'Read Volume Data (PyVista)'
    bl_icon = 'FILE_FOLDER'
    
    # filename: StringProperty(  # type: ignore
    #     name="File Path",
    #     default="",
    #     description="Path to the volume file (VTU, VTI, VTK, etc.)",
    #     subtype='FILE_PATH'
    # )

    file_path: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the volume file (VTU, VTI, VTK, etc.)",
        subtype="FILE_PATH",        
        # update = update_property
    ) # type: ignore

    file_path_remote: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the volume file (VTU, VTI, VTK, etc.)",
        # update = update_property
    ) # type: ignore      
    
    scalar_field: StringProperty(  # type: ignore
        name="Scalar Field",
        default="",
        description="Name of the scalar field to extract (leave empty for active scalars)",
    )
    
    def init(self, context):        
        self.outputs.new('PYNARINumpyArraySocket', "NP Volume Data")
        self.outputs.new('NodeSocketVector', "Dimension")
    
    def draw_buttons(self, context, layout):
        # layout.prop(self, "filename")
        self.draw_file_path(layout)
        layout.prop(self, "scalar_field")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Read Volume Data (PyVista)')
        code.call('read_pyvista_volume', [self.get_var_name('NP Volume Data'), self.get_var_name('Dimension')],
                  utility.py_str(self.get_file_path()),
                  scalar_field=utility.py_str(self.scalar_field) if self.scalar_field else None)
        return code


class PYNARIReadCZIVolumeDataNode(PYNARIComposerNode):
    """Read CZI volume data from file using czifile package"""
    bl_idname = 'PYNARIReadCZIVolumeDataNode'
    bl_label = 'Read CZI Volume (czifile)'
    bl_icon = 'FILE_FOLDER'
    
    # filename: StringProperty(  # type: ignore
    #     name="File Path",
    #     default="",
    #     description="Path to the CZI file",
    #     subtype='FILE_PATH'
    # )

    file_path: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the CZI file",
        subtype="FILE_PATH",        
        # update = update_property
    ) # type: ignore

    file_path_remote: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the CZI file",
    ) # type: ignore     
    
    def init(self, context):        
        self.outputs.new('PYNARINumpyArraySocket', "NP Volume Data")
        self.outputs.new('NodeSocketVector', "Dimension")
    
    def draw_buttons(self, context, layout):
        self.draw_file_path(layout)
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Read CZI Volume Data')
        code.call('read_czi_volume', [self.get_var_name('NP Volume Data'), self.get_var_name('Dimension')],
                  utility.py_str(self.get_file_path()))
        return code


class PYNARIReadSKImageVolumeDataNode(PYNARIComposerNode):
    """Read volume data from file using scikit-image package"""
    bl_idname = 'PYNARIReadSKImageVolumeDataNode'
    bl_label = 'Read Volume (scikit-image)'
    bl_icon = 'FILE_FOLDER'
    
    # filename: StringProperty(  # type: ignore
    #     name="File Path",
    #     default="",
    #     description="Path to the image file (TIFF, PNG, etc.)",
    #     subtype='FILE_PATH'
    # )

    file_path: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the image file (TIFF, PNG, etc.)",
        subtype="FILE_PATH",        
        # update = update_property
    ) # type: ignore

    file_path_remote: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the image file (TIFF, PNG, etc.)",
        # update = update_property
    ) # type: ignore      
    
    def init(self, context):       
        self.outputs.new('PYNARINumpyArraySocket', "NP Volume Data")
        self.outputs.new('NodeSocketVector', "Dimension")
    
    def draw_buttons(self, context, layout):
        # layout.prop(self, "filename")
        self.draw_file_path(layout)
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Read Volume Data (scikit-image)')
        code.call('read_skimage_volume', [self.get_var_name('NP Volume Data'), self.get_var_name('Dimension')],
                  utility.py_str(self.get_file_path()))
        return code


class PYNARIReadPILVolumeDataNode(PYNARIComposerNode):
    """Read volume data from file using PIL (Python Imaging Library)"""
    bl_idname = 'PYNARIReadPILVolumeDataNode'
    bl_label = 'Read Volume (PIL)'
    bl_icon = 'FILE_FOLDER'
    
    # filename: StringProperty(  # type: ignore
    #     name="File Path",
    #     default="",
    #     description="Path to the image file (supports multi-frame TIFF)",
    #     subtype='FILE_PATH'
    # )

    file_path: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the image file (supports multi-frame TIFF)",
        subtype="FILE_PATH",        
    ) # type: ignore

    file_path_remote: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the image file (supports multi-frame TIFF)",
        # update = update_property
    ) # type: ignore        
    
    def init(self, context):        
        self.outputs.new('PYNARINumpyArraySocket', "NP Volume Data")
        self.outputs.new('NodeSocketVector', "Dimension")
    
    def draw_buttons(self, context, layout):
        # layout.prop(self, "filename")
        self.draw_file_path(layout)
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Read Volume Data (PIL)')
        code.call('read_pil_volume', [self.get_var_name('NP Volume Data'), self.get_var_name('Dimension')],
                  utility.py_str(self.get_file_path()))
        return code


class PYNARIReadSimpleITKVolumeDataNode(PYNARIComposerNode):
    """Read volume data from file using SimpleITK (supports DICOM and medical imaging formats)"""
    bl_idname = 'PYNARIReadSimpleITKVolumeDataNode'
    bl_label = 'Read Volume (SimpleITK)'
    bl_icon = 'FILE_FOLDER'
    
    # filename: StringProperty(  # type: ignore
    #     name="File Path",
    #     default="",
    #     description="Path to the image file (DICOM, NIfTI, etc.)",
    #     subtype='FILE_PATH'
    # )

    file_path: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the image file (DICOM, NIfTI, etc.)",
        subtype="FILE_PATH",        
    ) # type: ignore

    file_path_remote: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the image file (DICOM, NIfTI, etc.)",
    ) # type: ignore         
    
    def init(self, context):        
        self.outputs.new('PYNARINumpyArraySocket', "NP Volume Data")
        self.outputs.new('NodeSocketVector', "Dimension")
    
    def draw_buttons(self, context, layout):
        # layout.prop(self, "filename")
        self.draw_file_path(layout)
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Read Volume Data (SimpleITK)')
        code.call('read_simpleitk_volume', [self.get_var_name('NP Volume Data'), self.get_var_name('Dimension')],
                  utility.py_str(self.get_file_path()))
        return code


class PYNARIReadRAWVolumeDataNode(PYNARIComposerNode):
    """Read raw volume data from binary file with configurable resolution and data type"""
    bl_idname = 'PYNARIReadRAWVolumeDataNode'
    bl_label = 'Read RAW Volume'
    bl_icon = 'FILE_FOLDER'
    
    file_path: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the raw volume file",
        subtype="FILE_PATH",        
    ) # type: ignore

    file_path_remote: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the raw volume file",
    ) # type: ignore
    
    data_type: EnumProperty(  # type: ignore
        name="Data Type",
        items=[
            ('int8', "int8", "8-bit signed integer"),
            ('uint8', "uint8", "8-bit unsigned integer"),
            ('int16', "int16", "16-bit signed integer"),
            ('uint16', "uint16", "16-bit unsigned integer"),
            ('int32', "int32", "32-bit signed integer"),
            ('uint32', "uint32", "32-bit unsigned integer"),
            ('float32', "float32", "32-bit floating point"),
            ('float64', "float64/double", "64-bit floating point (double)"),
        ],
        default='uint16',
        description="Data type of the raw volume data",
    )
    
    endianness: EnumProperty(  # type: ignore
        name="Endianness",
        items=[
            ('little', "Little Endian", "Little endian byte order"),
            ('big', "Big Endian", "Big endian byte order"),
        ],
        default='little',
        description="Byte order of the raw data",
    )
    
    def init(self, context):
        dimension_socket = self.inputs.new('NodeSocketVector', "Dimension") #.link_limit = 1
        dimension_socket.default_value = (0.0, 0.0, 0.0)
        
        self.outputs.new('PYNARINumpyArraySocket', "NP Volume Data")
        self.outputs.new('NodeSocketVector', "Dimension")
    
    def draw_buttons(self, context, layout):
        self.draw_file_path(layout)
        layout.prop(self, "data_type")
        layout.prop(self, "endianness")
    
    def generate_code(self, auto_gen_enabled=False):
        dimension = self.get_input_value_or_linked("Dimension", use_tuple=True)
        if not isinstance(dimension, str):
            dimension = tuple(int(v) for v in dimension)
        code = self.begin_code("Read RAW Volume Data")
        code.call('read_raw_volume', [self.get_var_name("NP Volume Data"), self.get_var_name("Dimension")],
                  utility.py_str(self.get_file_path()), dimension,
                  data_type=utility.py_str(self.data_type),
                  big_endian=True if self.endianness == 'big' else None)
        return code


class PYNARIReadOpenVDBVolumeDataNode(PYNARIComposerNode):
    """Read OpenVDB volume data from file using pyopenvdb"""
    bl_idname = 'PYNARIReadOpenVDBVolumeDataNode'
    bl_label = 'Read Volume (OpenVDB)'
    bl_icon = 'FILE_FOLDER'
    
    file_path: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the OpenVDB file (.vdb)",
        subtype="FILE_PATH",
    ) # type: ignore

    file_path_remote: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the OpenVDB file (.vdb)",
    ) # type: ignore
    
    grid_name: StringProperty(  # type: ignore
        name="Grid Name",
        default="",
        description="Name of the grid to extract (leave empty for first grid)",
    )
    
    def init(self, context):
        self.outputs.new('PYNARINumpyArraySocket', "NP Volume Data")
        self.outputs.new('NodeSocketVector', "Dimension")
        self.outputs.new('NodeSocketVector', "Origin")
        self.outputs.new('NodeSocketVector', "Spacing")
    
    def draw_buttons(self, context, layout):
        self.draw_file_path(layout)
        layout.prop(self, "grid_name")
    
    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Read OpenVDB Volume Data')
        code.call('read_openvdb_volume', [self.get_var_name('NP Volume Data'), self.get_var_name('Dimension'), self.get_var_name('Origin'), self.get_var_name('Spacing')],
                  utility.py_str(self.get_file_path()),
                  grid_name=utility.py_str(self.grid_name) if self.grid_name else None)
        return code


class PYNARIReadNanoVDBDataNode(PYNARIComposerNode):
    """Read a grid of a NanoVDB file (.nvdb) as bytes for the NanoVDB Field node"""
    bl_idname = 'PYNARIReadNanoVDBDataNode'
    bl_label = 'Read NanoVDB'
    bl_icon = 'FILE_FOLDER'

    file_path: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the NanoVDB file (.nvdb, uncompressed)",
        subtype="FILE_PATH",
    ) # type: ignore

    file_path_remote: bpy.props.StringProperty(
        name="File",
        default="",
        description="Path to the NanoVDB file (.nvdb, uncompressed)",
    ) # type: ignore

    grid_index: IntProperty(  # type: ignore
        name="Grid",
        default=0,
        min=0,
        description="Index of the grid in the file",
    )

    def init(self, context):
        self.outputs.new('PYNARINumpyArraySocket', "NP NanoVDB Data")

    def draw_buttons(self, context, layout):
        self.draw_file_path(layout)
        layout.prop(self, "grid_index")

    def generate_code(self, auto_gen_enabled=False):
        code = self.begin_code('Read NanoVDB Data')
        code.call('read_nanovdb_file', self.get_var_name('NP NanoVDB Data'), utility.py_str(self.get_file_path()),
                  grid_index=self.grid_index if self.grid_index > 0 else None)
        return code


class PYNARIObjectScriptNode(PYNARIComposerNode):
    """Script node for custom Python code"""
    bl_idname = 'PYNARIObjectScriptNode'
    bl_label = 'Object Script'
    bl_icon = 'TEXT'
    
    script: PointerProperty(  # type: ignore
        name="Script",
        type=bpy.types.Text,
        description="Python script text block",
    )
    
    def init(self, context):
        #self.inputs.new('PYNARIObjectSocket', "Input").link_limit = 1
        self.outputs.new('PYNARIObjectSocket', "Output")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "script")
    
    def generate_code(self, auto_gen_enabled=False):
        code = Code()
        code.comment(f"Label: {self.label}")
        if self.script:
            code.comment(f"Script: {self.script.name}")
            code.line(self.script.as_string())
        else:
            code.line("# No script selected")
        return code

class PYNARINumpyArrayScriptNode(PYNARIComposerNode):
    """Script node for custom Python code"""
    bl_idname = 'PYNARINumpyArrayScriptNode'
    bl_label = 'Numpy Array Script'
    bl_icon = 'TEXT'
    
    script: PointerProperty(  # type: ignore
        name="Script",
        type=bpy.types.Text,
        description="Python script text block",
    )
    
    def init(self, context):
        self.outputs.new('PYNARINumpyArraySocket', "NP")
    
    def draw_buttons(self, context, layout):
        layout.prop(self, "script")

    def get_var_name(self, postfix=""):
        """Call of the function of this node: the value of its output for every link"""
        return f"{utility.str_to_var_name(self.name)}_np()"
    
    def generate_code(self, auto_gen_enabled=False):
        code = Code()
        code.comment(f"Label: {self.label}")
        if self.script:
            code.comment(f"Script: {self.script.name}")
            code.line(f"def {self.get_var_name()}:")
            # The script is the body of the function (every line indented, also the empty ones)
            for line in self.script.as_string().split('\n'):
                code.line(f"    {line}")
        else:
            code.line("# No script selected")
        return code

##################################
# BRAAS HPC Output Node
##################################

class PYNARIOutputBRAASHPCNode(mpi_codegen.MPIOutputSettings, PYNARIComposerNode):
    """BRAAS HPC rendering output node"""
    bl_idname = 'PYNARIOutputBRAASHPCNode'
    bl_label = 'BRAAS HPC Output'
    bl_icon = 'NETWORK_DRIVE'
    
    lib_name: StringProperty(  # type: ignore
        name="Library Name",
        default="default",
        description="ANARI library name; 'default' uses the ANARI_LIBRARY environment variable (e.g., barney_cpu, barney, helide, visrtx)",
    )
    dev_name: StringProperty(  # type: ignore
        name="Device Name",
        default="default",
        description="PYNARI device name",
    )
    hostname: StringProperty(  # type: ignore
        name="Hostname",
        default="localhost",
        description="Server hostname or IP address",
    )
    port: IntProperty(  # type: ignore
        name="Port",
        default=8000,  # same default as the BRaaS-HPC RenderEngine add-on (used when it is not installed)
        min=1,
        max=65535,
        description="Server port number",
    )

    use_gpujpeg: BoolProperty(  # type: ignore
        name="Use GPUJPEG",
        default=False,
        description="Use GPUJPEG compression for image transmission",
    )

    # use_mpi and the other MPI properties: mpi_codegen.MPIOutputSettings

    def init(self, context):
        self.inputs.new('PYNARIFrameSocket', "Frame").link_limit = 1

    def draw_buttons(self, context, layout):
        layout.prop(self, "lib_name")
        layout.prop(self, "dev_name")
        layout.prop(self, "use_gpujpeg")
        self.draw_mpi(layout)
        #layout.prop(self, "port")
        from . import scene_update
        scene_update.draw_restart(layout, self, short=True)

    def get_port(self):
        """Port of the server: the one of the BRaaS-HPC-RenderEngine add-on when it is enabled"""
        engine = getattr(bpy.context.scene, "braas_hpc_renderengine", None)
        return self.port if engine is None else engine.server_settings.braas_hpc_renderengine_port
    
    def generate_code(self, auto_gen_enabled=False):
        """Generate BRAAS HPC render loop code"""
        code = Code()
        code.comment(f"Label: {self.label}")
        
        # Get the frame node
        frame_node = None
        if self.linked_var("Frame") is not None:
            frame_node = utility.link_sources(self.inputs["Frame"])[0][0]

        
        if not frame_node or frame_node.bl_idname != 'PYNARIFrameNode':
            raise ValueError("BRAAS HPC node requires a Frame node connection")
        
        # Get frame dimensions from the Frame node's Width/Height sockets
        # (Node.width/height are the node's UI size in the editor, not the image size)
        # The client sets the size of its view; variables of linked nodes belong to the scene
        width = frame_node.get_input_value_or_linked("Width")
        height = frame_node.get_input_value_or_linked("Height")
        if isinstance(width, str) or isinstance(height, str):
            width, height = 1024, 768

        # Port
        port = self.get_port()

        # GPUJPEG
        # enable_gpujpeg = 1 if self.use_gpujpeg else 0

        # The render loop is a template (templates/braas_hpc_render_loop.py);
        # the node adds the call with the scene (scene_server, scene_update.py).
        code.template("braas_hpc_render_loop.py")
        code.line()
        code.add('''
            # Start BRAAS HPC render loop
            while True:
                render_loop(scene_server, $host, $port, $width, $height,
                            use_mpi=$use_mpi, use_gpujpeg=$use_gpujpeg)
            ''', host=utility.py_str(self.hostname), port=int(port), width=width, height=height,
                 use_mpi=bool(self.use_mpi), use_gpujpeg=bool(self.use_gpujpeg))
        return code


##################################
# Socket Types
##################################
class PYNARIBaseSocket(NodeSocket):
    bl_idname = 'PYNARIBaseSocket'
    bl_label = 'Base Socket'

    def is_valid_color(self, r, g, b, a):
        for l in self.links:
            if l.from_socket.bl_idname != l.to_socket.bl_idname:
                return (1.0, 0.0, 0.0, 1.0)
            
        return (r, g, b, a)

class PYNARIFrameSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARIFrameSocket'
    bl_label = 'Frame Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(1.0, 0.4, 0.216, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (1.0, 0.4, 0.216, 1.0)


class PYNARIWorldSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARIWorldSocket'
    bl_label = 'World Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.2, 0.6, 1.0, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.2, 0.6, 1.0, 1.0)


class PYNARICameraSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARICameraSocket'
    bl_label = 'Camera Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.8, 0.8, 0.2, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.8, 0.8, 0.2, 1.0)


class PYNARIRendererSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARIRendererSocket'
    bl_label = 'Renderer Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(1.0, 0.5, 0.0, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (1.0, 0.5, 0.0, 1.0)


class PYNARIGroupSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARIGroupSocket'
    bl_label = 'Group Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.4, 0.8, 0.4, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.4, 0.8, 0.4, 1.0)


class PYNARIInstanceSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARIInstanceSocket'
    bl_label = 'Instance Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.6, 0.4, 0.8, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.6, 0.4, 0.8, 1.0)


class PYNARISurfaceSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARISurfaceSocket'
    bl_label = 'Surface Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.2, 0.8, 0.8, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.2, 0.8, 0.8, 1.0)


class PYNARIGeometrySocket(PYNARIBaseSocket):
    bl_idname = 'PYNARIGeometrySocket'
    bl_label = 'Geometry Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.1, 0.6, 0.9, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.1, 0.6, 0.9, 1.0)


class PYNARIMaterialSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARIMaterialSocket'
    bl_label = 'Material Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.9, 0.3, 0.5, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.9, 0.3, 0.5, 1.0)


class PYNARILightSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARILightSocket'
    bl_label = 'Light Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(1.0, 1.0, 0.4, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (1.0, 1.0, 0.4, 1.0)


class PYNARIVolumeSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARIVolumeSocket'
    bl_label = 'Volume Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.5, 0.3, 0.9, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.5, 0.3, 0.9, 1.0)


class PYNARISpatialFieldSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARISpatialFieldSocket'
    bl_label = 'Spatial Field Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.3, 0.9, 0.5, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.3, 0.9, 0.5, 1.0)


class PYNARISamplerSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARISamplerSocket'
    bl_label = 'Sampler Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.8, 0.5, 0.9, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.8, 0.5, 0.9, 1.0)


class PYNARINumpyArraySocket(PYNARIBaseSocket):
    bl_idname = 'PYNARINumpyArraySocket'
    bl_label = 'Numpy Array Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        return self.is_valid_color(0.9, 0.6, 0.2, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.9, 0.6, 0.2, 1.0)


class PYNARIObjectSocket(PYNARIBaseSocket):
    bl_idname = 'PYNARIObjectSocket'
    bl_label = 'Object Socket'
    
    def draw(self, context, layout, node, text):
        layout.label(text=text)
    
    def draw_color(self, context, node):
        # Always valid - compatible with any PYNARI socket
        return (0.7, 0.7, 0.7, 1.0)

##################################
# Node Categories
##################################

class PYNARIComposerNodeCategory(NodeCategory):
    @classmethod
    def poll(cls, context):
        return context.space_data.tree_type == 'PYNARIComposerNodeTree'


node_categories = [
    PYNARIComposerNodeCategory('PYNARI_OUTPUT', "Output", items=[
        NodeItem('PYNARIOutputPILImageNode'),
        NodeItem('PYNARIOutputBRAASHPCNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_FRAME', "Frame", items=[
        NodeItem('PYNARIFrameNode'),
    ]),    
    PYNARIComposerNodeCategory('PYNARI_SCENE', "Scene", items=[
        NodeItem('PYNARIWorldNode'),
        NodeItem('PYNARIGroupNode'),
        NodeItem('PYNARIInstanceNode'),
        NodeItem('PYNARIBlenderInstanceNode'),
        NodeItem('PYNARISurfaceNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_CAMERA', "Cameras", items=[
        NodeItem('PYNARIPerspectiveCameraNode'),
        NodeItem('PYNARIOrthographicCameraNode'),
        NodeItem('PYNARIOmnidirectionalCameraNode'),
        NodeItem('PYNARIBlenderCameraNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_RENDER', "Render", items=[
        NodeItem('PYNARIRendererNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_GEOMETRY', "Geometry", items=[
        NodeItem('PYNARITriangleGeometryNode'),
        NodeItem('PYNARISphereGeometryNode'),
        NodeItem('PYNARICylinderGeometryNode'),
        NodeItem('PYNARIIsoSurfaceGeometryNode'),
        NodeItem('PYNARIConeGeometryNode'),
        NodeItem('PYNARICurveGeometryNode'),
        NodeItem('PYNARIQuadGeometryNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_MATERIAL', "Materials", items=[
        NodeItem('PYNARIMatteMaterialNode'),
        NodeItem('PYNARIPhysicallyBasedMaterialNode'),
        NodeItem('PYNARINVisiiMaterialNode'),
        NodeItem('PYNARIGlassMaterialNode'),
        NodeItem('PYNARIBlenderMaterialNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_LIGHT', "Lights", items=[
        NodeItem('PYNARIDirectionalLightNode'),
        NodeItem('PYNARIPointLightNode'),
        NodeItem('PYNARISpotLightNode'),
        NodeItem('PYNARIQuadLightNode'),
        NodeItem('PYNARIHDRILightNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_VOLUME', "Volumes", items=[
        NodeItem('PYNARITransferFunction1DVolumeNode'),
        NodeItem('PYNARIPrincipledVolumeNode'),
        NodeItem('PYNARIColorRampNode'),
        NodeItem('PYNARIBlenderColorRampNode'),
        NodeItem('PYNARIStructuredRegularFieldNode'),
        NodeItem('PYNARIUnstructuredFieldNode'),
        NodeItem('PYNARINanoVDBFieldNode'),
        NodeItem('PYNARIBlockStructuredFieldNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_SAMPLER', "Samplers", items=[
        NodeItem('PYNARIImage1DSamplerNode'),
        NodeItem('PYNARIImage2DSamplerNode'),
        NodeItem('PYNARIImage3DSamplerNode'),
        NodeItem('PYNARITransformSamplerNode'),
        NodeItem('PYNARIPrimitiveSamplerNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_READ', "Read Input", items=[
        NodeItem('PYNARIReadPyVistaPolyDataNode'),
        NodeItem('PYNARIReadPyVistaVolumeDataNode'),
        NodeItem('PYNARIReadPyVistaUnstructuredDataNode'),
        NodeItem('PYNARIReadCZIVolumeDataNode'),
        NodeItem('PYNARIReadSKImageVolumeDataNode'),
        NodeItem('PYNARIReadPILVolumeDataNode'),
        NodeItem('PYNARIReadSimpleITKVolumeDataNode'),
        NodeItem('PYNARIReadRAWVolumeDataNode'),
        NodeItem('PYNARIReadOpenVDBVolumeDataNode'),
        NodeItem('PYNARIReadNanoVDBDataNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_UTILITY', "Utility", items=[
        NodeItem('PYNARIObjectScriptNode'),
        NodeItem('PYNARINumpyArrayScriptNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_INPUT', "Input", items=[
        NodeItem('PYNARIStringValueNode'),
        NodeItem('PYNARIFloatValueNode'),
        NodeItem('PYNARIFloatVector2DValueNode'),
        NodeItem('PYNARIFloatVector3DValueNode'),
        NodeItem('PYNARIIntValueNode'),
    ]),
    PYNARIComposerNodeCategory('PYNARI_MATH', "Math", items=[
        NodeItem('PYNARIIntMathNode'),
        NodeItem('PYNARIFloatMathNode'),
        NodeItem('PYNARIVectorMathNode'),
        NodeItem('PYNARIDimensionToSpacingNode'),
        NodeItem('PYNARIFindMinMaxNode'),
    ]),

  
]


##################################
# Operators
##################################

class PYNARICOMPOSER_OT_GenerateCodeTree(bpy.types.Operator):
    """Generate Python code from PYNARI node tree"""
    bl_idname = "pynari_composer.generate_code_tree"
    bl_label = "Generate Tree Code"
    bl_options = {'REGISTER', 'UNDO'}
    
    @classmethod
    def poll(cls, context):
        space = context.space_data
        return space.type == 'NODE_EDITOR' and space.tree_type == 'PYNARIComposerNodeTree'
    
    def execute(self, context):
        tree = context.space_data.edit_tree
        if not tree:
            self.report({'ERROR'}, "No active node tree")
            return {'CANCELLED'}
        
        try:
            text_name = tree.generate_python_code()
        except ValueError as e:
            # Errors of the node tree (missing links, wrong socket types, ...)
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        warnings = code_warnings(tree)
        for warning in warnings:
            self.report({'WARNING'}, warning)
        if not warnings:
            self.report({'INFO'}, f"Generated code in text block '{text_name}'")
        
        return {'FINISHED'}


class PYNARICOMPOSER_OT_GenerateCodeNode(bpy.types.Operator):
    """Generate Python code for selected node only"""
    bl_idname = "pynari_composer.generate_code_node"
    bl_label = "Generate Node Code"
    bl_options = {'REGISTER', 'UNDO'}
    
    @classmethod
    def poll(cls, context):
        space = context.space_data
        if space.type != 'NODE_EDITOR' or space.tree_type != 'PYNARIComposerNodeTree':
            return False
        tree = space.edit_tree
        return tree and tree.nodes.active is not None
    
    def execute(self, context):
        tree = context.space_data.edit_tree
        if not tree:
            self.report({'ERROR'}, "No active node tree")
            return {'CANCELLED'}
        
        node = tree.nodes.active
        if not node:
            self.report({'ERROR'}, "No active node selected")
            return {'CANCELLED'}
        
        # Check if node has generate_code method
        if not hasattr(node, 'generate_code'):
            self.report({'ERROR'}, f"Node '{node.name}' does not support code generation")
            return {'CANCELLED'}
        
        # Generate code for the selected node
        code_lines = Code()
        code_lines.comment(f"Code for node: {node.name} ({node.bl_idname})")
        code_lines.line()
        
        try:
            node_code = node.generate_code(auto_gen_enabled=True)
            code_lines.extend(node_code)
        except Exception as e:
            self.report({'ERROR'}, f"Error generating code: {str(e)}")
            return {'CANCELLED'}
        
        code = "\n".join(with_definitions(code_lines))
        
        # Create or get text block
        text_name = f"{tree.name}_code_node.py"
        if text_name in bpy.data.texts:
            text = bpy.data.texts[text_name]
            text.clear()
        else:
            text = bpy.data.texts.new(text_name)
        
        text.write(code)
        
        self.report({'INFO'}, f"Generated code for node '{node.name}' in text block '{text_name}'")
        return {'FINISHED'}


##################################
# Remote File Management
##################################

def _braas_hpc():
    """The BRaaS-HPC add-on module (legacy add-on 'braas_hpc' or extension
    'bl_ext.<repo>.braas_hpc'); raises ImportError when it is not enabled"""
    import sys
    for name, module in list(sys.modules.items()):
        if name == 'braas_hpc' or name.endswith('.braas_hpc'):
            return module
    import braas_hpc
    return braas_hpc


def _remote_shell_quote(path):
    """Quote a remote path for the remote POSIX shell.

    Uses BRaaS-HPC's shell_quote_path() when available (keeps ``~/`` expansion),
    otherwise shlex.quote().
    """
    try:
        return _braas_hpc().raas_connection.shell_quote_path(path)
    except (ImportError, AttributeError):
        return shlex.quote(str(path))


class PYNARICOMPOSER_OT_update_remote_files(bpy.types.Operator):
    """Browse the remote cluster filesystem over SSH (uses the active BRaaS-HPC cluster preset)"""
    bl_idname = 'pynari_composer.update_remote_files'
    bl_label = 'Update remote files'

    name: bpy.props.StringProperty(        
        default="/"
    )  # type: ignore
    
    is_directory: bpy.props.BoolProperty(
        default=True
    )  # type: ignore


    def execute(self, context):
        pref = pynari_pref.preferences()

        if self.is_directory:
            context.scene.braas_hpc_pynari_composer_remote_list.clear()
            context.scene.braas_hpc_pynari_composer_remote_list_index = -1

            if self.name == "..":
                if context.scene.braas_hpc_pynari_composer_remote_path.endswith("/"):
                    context.scene.braas_hpc_pynari_composer_remote_path = posixpath.dirname(context.scene.braas_hpc_pynari_composer_remote_path)

                context.scene.braas_hpc_pynari_composer_remote_path = posixpath.dirname(context.scene.braas_hpc_pynari_composer_remote_path)
                context.scene.braas_hpc_pynari_composer_remote_path = str(context.scene.braas_hpc_pynari_composer_remote_path) + "/"
            else:
                divider = "/"
                if context.scene.braas_hpc_pynari_composer_remote_path.endswith("/"):
                    divider = ""

                context.scene.braas_hpc_pynari_composer_remote_path = str(context.scene.braas_hpc_pynari_composer_remote_path) + divider + str(self.name)

            item = context.scene.braas_hpc_pynari_composer_remote_list.add()
            item.Name = ".."
            item.is_directory = True

            # Check BRaaS HPC addon
            try:
                braas_hpc = _braas_hpc()

                # Note: keep 'pref' (this add-on's preferences) - it is used below.
                raas_prefs = braas_hpc.raas_pref.preferences()
                preset = raas_prefs.cluster_presets[bpy.context.scene.raas_cluster_presets_index]
                ssh_server_name = braas_hpc.raas_config.GetServerFromType(preset.cluster_name.upper())

            except ImportError:
                self.report({'ERROR'}, "BRAAS HPC addon not found. Please install and enable it.")
                return {'CANCELLED'}
            except (AttributeError, IndexError, KeyError):
                self.report({'ERROR'}, "No BRaaS-HPC cluster preset selected.")
                return {'CANCELLED'}

            # The path comes from a scene property: quote it for the remote shell.
            remote_path = _remote_shell_quote(context.scene.braas_hpc_pynari_composer_remote_path)

            # Folders
            try:
                remote_file_list = braas_hpc.raas_connection.ssh_command_sync(ssh_server_name, " ls -p " + remote_path + " | grep -e /", preset)
                lines = remote_file_list.split('\n')

                for line in lines:
                    if len(line) > 0:
                        item = context.scene.braas_hpc_pynari_composer_remote_list.add()
                        item.Name = line
                        item.is_directory = True
            except Exception as e:
                self.report({'WARNING'}, f"Listing remote folders failed: {e}")

            # Files
            try:
                remote_file_list = braas_hpc.raas_connection.ssh_command_sync(ssh_server_name, " ls -p " + remote_path + " | grep -v /", preset)
                lines = remote_file_list.split('\n')

                for line in lines:
                    if len(line) > 0:
                        item = context.scene.braas_hpc_pynari_composer_remote_list.add()
                        item.Name = line
                        item.is_directory = False

            except Exception as e:
                self.report({'WARNING'}, f"Listing remote files failed: {e}")

            try:
                if context.active_node is not None and isinstance(context.active_node, PYNARIComposerNode) and pref.braas_hpc_pynari_composer_remote:
                    context.active_node.dir_path_remote = str(context.scene.braas_hpc_pynari_composer_remote_path)
            except AttributeError:
                pass

        else:
            try:
                if context.active_node is not None and isinstance(context.active_node, PYNARIComposerNode) and pref.braas_hpc_pynari_composer_remote:
                    context.active_node.file_path_remote = str(context.scene.braas_hpc_pynari_composer_remote_path) + str(self.name)
            except AttributeError:
                pass

        return {"FINISHED"}
    

class PYNARICOMPOSER_PG_remote_files(bpy.types.PropertyGroup):
    Name: bpy.props.StringProperty(
        name="Name"
    )  # type: ignore
    
    is_directory: bpy.props.BoolProperty(
        default=False
    )  # type: ignore    
    

class PYNARICOMPOSER_UL_remote_files(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname):
        op = layout.operator("pynari_composer.update_remote_files", text=item.Name, icon='FILE_FOLDER' if item.is_directory else 'FILE_BLEND')
        op.name = item.Name
        op.is_directory = item.is_directory


class PYNARICOMPOSER_PT_remote_file_path_node(Panel):
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "PYNARI"
    bl_label = "Remote"   

    @classmethod
    def poll(cls, context):
        pref = pynari_pref.preferences()        
        return context.active_node is not None and isinstance(context.active_node, PYNARIComposerNode) and pref.braas_hpc_pynari_composer_remote

    def draw(self, context):
        layout = self.layout

        col = layout.column()
        col.prop(context.scene, "braas_hpc_pynari_composer_remote_path")
        col.operator("pynari_composer.update_remote_files")
        col.template_list("PYNARICOMPOSER_UL_remote_files", "", context.scene, "braas_hpc_pynari_composer_remote_list", context.scene, "braas_hpc_pynari_composer_remote_list_index")        


##################################
# UI Panel
##################################

class PYNARICOMPOSER_OT_NewDefaultTree(bpy.types.Operator):
    """Create a new tree with a ready scene for BRaaS-HPC-Interactive: a red sphere, a light, camera,
    renderer and the BRAAS HPC Output (interactive render loop, ANARI library of the cluster).
    Its script is generated and set as the interactive command"""
    bl_idname = "pynari_composer.new_default_tree"
    bl_label = "New Default Tree"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return space is not None and space.type == 'NODE_EDITOR'

    CENTERS_TEXT = "pynari_sphere_center.py"

    @classmethod
    def _centers_text(cls):
        """Text block of the Numpy Array Script node: the body of a function that returns the centers"""
        text = bpy.data.texts.get(cls.CENTERS_TEXT) or bpy.data.texts.new(cls.CENTERS_TEXT)
        text.from_string("# centers of the spheres (N, 3)\n"
                         "return np.array([[0.0, 0.0, 0.0]], dtype=np.float32)\n")
        return text

    def execute(self, context):
        from . import mcp_tools, node_layout
        tree = bpy.data.node_groups.new("PYNARI BRaaS-HPC", 'PYNARIComposerNodeTree')
        try:
            mcp_tools.ensure_scene(tree, output='braas_hpc', light=True, layout=False)
            world = mcp_tools.scene_nodes(tree)["world"]
            sphere = mcp_tools.new_node(tree, 'PYNARISphereGeometryNode')
            # the sphere node makes no sphere without centers: one sphere at the origin
            centers = mcp_tools.new_node(tree, 'PYNARINumpyArrayScriptNode')
            centers.label = "Sphere Center"
            centers.script = self._centers_text()
            mcp_tools.link_sockets(tree, centers.outputs["NP"], sphere.inputs["NP Vertices"])
            material = mcp_tools.new_node(tree, 'PYNARIMatteMaterialNode')
            material.inputs["Color"].default_value = (0.8, 0.1, 0.1, 1.0)
            surface = mcp_tools.new_node(tree, 'PYNARISurfaceNode')
            mcp_tools.link_sockets(tree, sphere.outputs["Geometry"], surface.inputs["Geometry"])
            mcp_tools.link_sockets(tree, material.outputs["Material"], surface.inputs["Material"])
            mcp_tools.link_sockets(tree, surface.outputs["Surface"], world.inputs["Surfaces"])
            node_layout.auto_layout(tree)
        except Exception as e:
            bpy.data.node_groups.remove(tree)
            self.report({'ERROR'}, f"The default tree could not be created: {e}")
            return {'CANCELLED'}

        space = context.space_data
        space.tree_type = 'PYNARIComposerNodeTree'
        space.node_tree = tree

        # The script, and the interactive command of BRaaS-HPC-Interactive (when it is enabled)
        try:
            text_name = tree.generate_python_code()
        except ValueError as e:
            self.report({'WARNING'}, f"Tree '{tree.name}' created, the code was not generated: {e}")
            return {'FINISHED'}
        message = f"Tree '{tree.name}' created, script in the text block '{text_name}'"
        if hasattr(context.scene, "raas_interactive_command") and text_name in bpy.data.texts:
            context.scene.raas_interactive_command = bpy.data.texts[text_name]
            message += " (set as the interactive command)"
        self.report({'INFO'}, message)
        return {'FINISHED'}


class PYNARICOMPOSER_PT_ComposerPanel(bpy.types.Panel):
    """PYNARI Composer panel in Node Editor"""
    bl_label = "PYNARI Composer"
    bl_idname = "PYNARICOMPOSER_PT_composer_panel"
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "PYNARI"
    
    @classmethod
    def poll(cls, context):
        space = context.space_data
        return space.type == 'NODE_EDITOR' and space.tree_type == 'PYNARIComposerNodeTree'
    
    def draw(self, context):
        layout = self.layout
        tree = context.space_data.edit_tree
        
        # A ready tree for BRaaS-HPC-Interactive
        layout.operator(PYNARICOMPOSER_OT_NewDefaultTree.bl_idname, icon='ADD')

        # Code generation buttons
        layout.operator(PYNARICOMPOSER_OT_GenerateCodeTree.bl_idname, icon='FILE_SCRIPT')

        box = layout.box()
        
        active_node = tree.nodes.active if tree else None

        if active_node:
            box.label(text=f"Active Node: {active_node.name}")
        else:
            box.label(text="No Active Node")

        col = box.column()
        # Auto-generate checkbox
        if tree:
            #box.separator()            
            col.prop(tree, "auto_generate_code_fps", text="Auto Generate Node Code FPS")
            col.prop(tree, "auto_generate_code", text="Auto Generate Node Code")

        col.separator()
        col.operator(PYNARICOMPOSER_OT_GenerateCodeNode.bl_idname, icon='NODE')


##################################
# Registration
##################################

classes = (
    # Sockets
    PYNARIFrameSocket,
    PYNARIWorldSocket,
    PYNARICameraSocket,
    PYNARIRendererSocket,
    PYNARIGroupSocket,
    PYNARIInstanceSocket,
    PYNARISurfaceSocket,
    PYNARIGeometrySocket,
    PYNARIMaterialSocket,
    PYNARILightSocket,
    PYNARIVolumeSocket,
    PYNARISpatialFieldSocket,
    PYNARISamplerSocket,
    PYNARINumpyArraySocket,
    PYNARIObjectSocket,
    
    # Node Tree
    PYNARIComposerNodeTree,
    
    # Nodes
    PYNARIFrameNode,
    PYNARIOutputPILImageNode,
    PYNARIOutputBRAASHPCNode,
    PYNARIPerspectiveCameraNode,
    PYNARIOrthographicCameraNode,
    PYNARIOmnidirectionalCameraNode,
    PYNARIBlenderCameraNode,
    PYNARIRendererNode,
    PYNARIWorldNode,
    PYNARIGroupNode,
    PYNARIInstanceNode,
    PYNARIBlenderInstanceNode,
    PYNARISurfaceNode,
    PYNARITriangleGeometryNode,
    PYNARISphereGeometryNode,
    PYNARICylinderGeometryNode,
    PYNARIIsoSurfaceGeometryNode,
    PYNARIConeGeometryNode,
    PYNARICurveGeometryNode,
    PYNARIQuadGeometryNode,
    PYNARIMatteMaterialNode,
    PYNARIPhysicallyBasedMaterialNode,
    PYNARINVisiiMaterialNode,
    PYNARIGlassMaterialNode,
    PYNARIBlenderMaterialNode,
    PYNARIDirectionalLightNode,
    PYNARIPointLightNode,
    PYNARISpotLightNode,
    PYNARIQuadLightNode,
    PYNARIHDRILightNode,
    PYNARITransferFunction1DVolumeNode,
    PYNARIPrincipledVolumeNode,
    PYNARIColorRampNode,
    PYNARIBlenderColorRampNode,
    PYNARIStructuredRegularFieldNode,
    PYNARINanoVDBFieldNode,
    PYNARIBlockStructuredFieldNode,
    PYNARIImage1DSamplerNode,
    PYNARIImage2DSamplerNode,
    PYNARIImage3DSamplerNode,
    PYNARITransformSamplerNode,
    PYNARIPrimitiveSamplerNode,
    PYNARIReadPyVistaPolyDataNode,
    PYNARIReadPyVistaVolumeDataNode,
    PYNARIReadCZIVolumeDataNode,
    PYNARIReadSKImageVolumeDataNode,
    PYNARIReadPILVolumeDataNode,
    PYNARIReadSimpleITKVolumeDataNode,
    PYNARIObjectScriptNode,
    PYNARINumpyArrayScriptNode,
    PYNARIReadPyVistaUnstructuredDataNode,
    PYNARIUnstructuredFieldNode,
    PYNARIReadRAWVolumeDataNode,
    PYNARIReadOpenVDBVolumeDataNode,
    PYNARIReadNanoVDBDataNode,

    PYNARIStringValueNode,
    PYNARIFloatValueNode,
    PYNARIFloatVector2DValueNode,
    PYNARIFloatVector3DValueNode,
    PYNARIIntValueNode,
    
    PYNARIIntMathNode,
    PYNARIFloatMathNode,
    PYNARIVectorMathNode,
    PYNARIDimensionToSpacingNode,
    PYNARIFindMinMaxNode,
    
    # Operators
    PYNARICOMPOSER_OT_GenerateCodeTree,
    PYNARICOMPOSER_OT_GenerateCodeNode,
    PYNARICOMPOSER_OT_update_remote_files,
    
    # Property Groups
    PYNARICOMPOSER_PG_remote_files,
    
    # UI Lists
    PYNARICOMPOSER_UL_remote_files,
    
    # Panels
    PYNARICOMPOSER_OT_NewDefaultTree,
    PYNARICOMPOSER_PT_ComposerPanel,
    PYNARICOMPOSER_PT_remote_file_path_node,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    
    # Register scene properties
    bpy.types.Scene.braas_hpc_pynari_composer_remote_path = StringProperty(
        name="Remote Path",
        description="Current remote file path",
        default="/"
    )
    bpy.types.Scene.braas_hpc_pynari_composer_remote_list = CollectionProperty(
        type=PYNARICOMPOSER_PG_remote_files
    )
    bpy.types.Scene.braas_hpc_pynari_composer_remote_list_index = IntProperty(
        name="Remote File List Index",
        default=-1
    )
    
    try:
        nodeitems_utils.register_node_categories('PYNARICOMPOSER_NODES', node_categories)
    except KeyError:
        # Left registered by a failed unregister: register again
        nodeitems_utils.unregister_node_categories('PYNARICOMPOSER_NODES')
        nodeitems_utils.register_node_categories('PYNARICOMPOSER_NODES', node_categories)

    bpy.app.handlers.load_post.append(restart_auto_generate_timer)


def unregister():
    if restart_auto_generate_timer in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(restart_auto_generate_timer)

    # Unregister timer if running
    if bpy.app.timers.is_registered(auto_generate_timer):
        bpy.app.timers.unregister(auto_generate_timer)
    
    try:
        nodeitems_utils.unregister_node_categories('PYNARICOMPOSER_NODES')
    except:
        pass
    
    # Unregister scene properties
    del bpy.types.Scene.braas_hpc_pynari_composer_remote_path
    del bpy.types.Scene.braas_hpc_pynari_composer_remote_list
    del bpy.types.Scene.braas_hpc_pynari_composer_remote_list_index
    
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
