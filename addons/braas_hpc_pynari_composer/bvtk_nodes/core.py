# -----------------------------------------------------------------------------
# BVTK Node Tree Core Classes
# Based on BVTK by Simon Boden
# Modified by Timo Keskitalo
# References:
#   https://github.com/simboden/BVtkNodes
#   https://github.com/tkeskita/BVtkNodes
# -----------------------------------------------------------------------------
# Modified by Milan Jaros, IT4Innovations, 2025-2026

import ast
import builtins
import hashlib
import logging

l = logging.getLogger(__name__)

import bpy
from bpy.types import NodeTree, Node, NodeSocket
from nodeitems_utils import NodeCategory, NodeItem
import nodeitems_utils
# Note: 'vtk' is not imported here on purpose. The nodes only generate Python code
# (executed outside Blender), so the add-on works without VTK installed in Blender.
from .. import utility  # generated-code helpers (identifiers, comments)
from ..codegen import Code, node_function_version


# -----------------------------------------------------------------------------
# PBVTK_NodeTree: the VTK editor
#
# VTK nodes live in their own node tree type, so they are not listed among the
# PYNARI nodes. A "VTK Tree" node in a PYNARI Composer tree references such a
# tree; the tree's interface (Group Input / Group Output sockets) becomes the
# inputs and outputs of that node (see ..vtk_tree).
# -----------------------------------------------------------------------------

VTK_TREE_IDNAME = "PYNARIVTKNodeTree"

# Socket types that can be used in the interface of a VTK tree
INTERFACE_SOCKET_TYPES = ("PYNARINumpyArraySocket", "PBVTK_NodeSocketType")

# VTK classes whose input port takes several connections (AddInputConnection)
REPEATABLE_INPUTS = {
    "vtkAppendPolyData", "vtkAppendFilter", "vtkAppendDataSets", "vtkImageAppend",
    "vtkImageAppendComponents", "vtkMultiBlockDataGroupFilter", "vtkGroupDataSetsFilter",
    "vtkAppendCompositeDataLeaves", "vtkAppendSelection",
}


class PBVTK_NodeTree(NodeTree):
    """VTK pipeline, used by the VTK Tree node of the PYNARI Composer"""

    bl_idname = VTK_TREE_IDNAME
    bl_label = "PYNARI VTK"
    bl_icon = "MESH_DATA"
    bl_use_group_interface = True

    @classmethod
    def valid_socket_type(cls, idname):
        return idname in INTERFACE_SOCKET_TYPES

    def update(self):
        self._sync_users()

    def interface_update(self, context):
        self._sync_users()

    def _sync_users(self):
        """Update the sockets of the VTK Tree nodes that use this tree"""
        from .. import vtk_tree
        vtk_tree.sync_tree_users(self)


# Prefix of generated variable names. The VTK Tree node sets it while it
# generates the code of its tree, so that the same tree can be used by
# several nodes and its names do not clash with PYNARI node names.
_var_prefix = ""


class var_prefix:
    """Context manager that sets the prefix of generated variable names"""

    def __init__(self, prefix):
        self.prefix = prefix

    def __enter__(self):
        global _var_prefix
        self.saved = _var_prefix
        _var_prefix = self.prefix

    def __exit__(self, *args):
        global _var_prefix
        _var_prefix = self.saved


# Set while the code of a scene that a running server can replace is generated
# (PYNARIComposerNodeTree.scene_code()): the server reuses the results of the nodes.
_reuse_results = False


class reuse_results:
    """Context manager: node_code() lets the server reuse the results of VTK nodes"""

    def __enter__(self):
        global _reuse_results
        self.saved = _reuse_results
        _reuse_results = True

    def __exit__(self, *args):
        global _reuse_results
        _reuse_results = self.saved


# Names in the code of VTK nodes that are not made by other nodes
_SCRIPT_NAMES = {'vtk', 'np', 'pynari', 'vtk_to_numpy'}


def node_code(node):
    """Code of a VTK node. With reuse_results the code is a function that the
    server runs only when the code, a file in it or a node it uses changed
    (SceneServer.cached_code() of templates/braas_hpc_scene.py)."""
    lines = node.generate_code()
    if not _reuse_results:
        return lines
    converted = [s for s in node.outputs if s.bl_idname != "PBVTK_NodeSocketType"]
    if converted:
        outputs = [node.get_var_name(s.name) for s in converted]
    elif len(node.outputs):
        outputs = [node.get_var_name()]
    else:
        return lines  # a writer: it runs every time
    source = "\n".join(lines)
    names = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Name)]
    assigned = {n.id for n in names if isinstance(n.ctx, ast.Store)}
    if not assigned.issuperset(outputs):
        return lines  # e.g. a converter without input
    functions = getattr(lines, "functions", [])
    inputs = sorted({n.id for n in names} - assigned - _SCRIPT_NAMES - set(functions) - set(dir(builtins)))
    versions = [node_function_version(function) for function in functions]
    version = hashlib.sha256("\n".join([source] + versions).encode("utf-8")).hexdigest()[:12]
    make = f"make_{node.get_var_name()}"
    code = Code().require(*functions)
    code.line(f"def {make}():")
    code.indented(lines)
    code.line(f"    return {', '.join(outputs)}")
    code.line()
    code.line(f"{', '.join(outputs)} = scene_server.cached_code("
              f"{', '.join([repr(node.get_var_name()), repr(version), make] + inputs)})")
    return code


def group_input_var(identifier):
    """Variable that holds the value of a VTK tree input socket"""
    return f"{_var_prefix}group_input_{utility.str_to_var_name(identifier)}"


def resolve_link_source(socket):
    """Return (node, socket) that feeds an input socket, skipping reroutes"""
    sources = utility.link_sources(socket)
    return sources[0] if sources else (None, None)


# Values of VTK sockets in the generated code:
# - "VTK Output N" of an algorithm: its output port, var.GetOutputPort(N)
#   (used with SetInputConnection),
# - "self" of other VTK objects (implicit functions, transforms, ...): the
#   object itself (used with Set<Name>(object) of the extra inputs),
# - Group Input of a VTK tree: the value passed in by the VTK Tree node, one
#   of the two above.

def output_port_index(socket):
    """Port number of a VTK output socket ("VTK Output 1" -> 1)"""
    if socket.node.bl_idname == "NodeGroupInput":
        return 0
    name = socket.name
    if name.startswith("VTK Output ") and name[11:].isdigit():
        return int(name[11:])
    return 0


def is_port_socket(socket):
    """True for the output port sockets of VTK algorithms"""
    return socket.name.startswith("VTK Output")


def is_algorithm(node):
    """True for VTK algorithms (nodes with input or output ports); implicit
    functions, transforms and other VTK objects have only the 'self' output"""
    if not hasattr(node, "m_connections"):
        return False
    inputs, outputs, extra_inputs, extra_outputs = node.m_connections()
    return bool(inputs or outputs)


def source_var(node, socket):
    """Expression of the value produced by an output socket.

    VTK port sockets give the output port, the 'self' socket gives the VTK
    object; other sockets carry the variable named after the socket. Group
    Input sockets carry the value passed in by the VTK Tree node.
    """
    if node.bl_idname == "NodeGroupInput":
        return group_input_var(socket.identifier)
    if socket.bl_idname == "PBVTK_NodeSocketType":
        var = node.get_var_name()
        if not is_port_socket(socket):
            return var
        port = output_port_index(socket)
        return f"{var}.GetOutputPort({port})" if port else f"{var}.GetOutputPort()"
    return node.get_var_name(socket.name)


def object_var(node, socket):
    """Expression of a VTK object for Set<Name>() of an extra input: the 'self'
    object, or the data object of an output port"""
    if node.bl_idname == "NodeGroupInput":
        return group_input_var(socket.identifier)
    var = node.get_var_name()
    if is_port_socket(socket):
        return f"{var}.GetOutputDataObject({output_port_index(socket)})"
    return var


# -----------------------------------------------------------------------------
# Custom socket type
# -----------------------------------------------------------------------------


class PBVTK_NodeSocket(NodeSocket):
    """PBVTK Node Socket"""

    bl_idname = "PBVTK_NodeSocketType"
    bl_label = "PBVTK Node Socket"

    def is_valid_color(self, r, g, b, a):
        for l in self.links:
            if l.from_socket.bl_idname != l.to_socket.bl_idname:
                return (1.0, 0.0, 0.0, 1.0)
            
        return (r, g, b, a)    

    def draw(self, context, layout, node, txt):
        layout.label(text=txt)

    def draw_color(self, context, node):
        return self.is_valid_color(0.4, 1.0, 0.216, 1.0)

    @classmethod
    def draw_color_simple(cls):
        # Color of the socket in the interface (Group tab) of a VTK tree
        return (0.4, 1.0, 0.216, 1.0)

# -----------------------------------------------------------------------------
# base class for all PBVTK_Nodes
#
# The nodes generate Python code (generate_code()); VTK runs only in the
# generated script. The generated node classes (gen_VTK*.py) provide:
# - m_properties() - names of node properties (m_X: SetX(), e_X: SetXToY())
# - m_connections() - names of input/output sockets and extra inputs/outputs
# Special nodes may also provide draw_buttons_special() for their UI.
# -----------------------------------------------------------------------------


class PBVTK_Node:
    """Base class for VTK nodes and special nodes"""

    @classmethod
    def poll(cls, ntree):
        # VTK nodes are added only in the VTK editor (PYNARI VTK tree)
        return ntree.bl_idname == VTK_TREE_IDNAME

    def get_var_name(self, postfix=""):
        """Get the variable name for this node's output.
        This follows the pattern used in PYNARIComposerNode; inside a VTK
        Tree node the names get the prefix of that node (see var_prefix).
        """
        if len(postfix) > 0:
            return utility.safe_var_name(f"{_var_prefix}{utility.str_to_var_name(self.name)}_{utility.str_to_var_name(postfix)}")

        return utility.safe_var_name(f"{_var_prefix}{utility.str_to_var_name(self.name)}")

    def get_output_var(self, socket):
        """Expression of the value of an output socket (see source_var())"""
        return source_var(self, socket)

    def get_input_source(self, input_socket_name="VTK Input"):
        """Return (node, socket) connected to the named input socket"""
        socket = self.inputs.get(input_socket_name)
        if socket is None:
            return None, None
        return resolve_link_source(socket)

    def get_input_data(self, input_socket_name="VTK Input"):
        """Return (code lines that update the input, expression of its data
        object), or (None, None) when the input is not connected"""
        node, socket = self.get_input_source(input_socket_name)
        if node is None:
            return None, None
        if node.bl_idname == "NodeGroupInput":
            # Output port passed in by the VTK Tree node
            port = group_input_var(socket.identifier)
            return ([f"{port}.GetProducer().Update()"],
                    f"{port}.GetProducer().GetOutputDataObject({port}.GetIndex())")
        var = node.get_var_name()
        port = output_port_index(socket)
        data = f"{var}.GetOutputDataObject({port})" if port else f"{var}.GetOutput()"
        return [f"{var}.Update()"], data
    
    def converter_code(self, title, function, outputs):
        """Code of a converter node: update the input, then
        outputs = function(data object) (templates/nodes/<function>.py)"""
        code = Code()
        code.comment(f"Label: {self.label or self.name}")
        update_input, output_data = self.get_input_data("VTK Input")
        if output_data is None:
            code.line("# No input connected")
            return code
        code.line(f"# {title}")
        code.extend(update_input)
        code.call(function, outputs, output_data)
        return code

    def generate_code(self, auto_gen_enabled=False):
        """Generate Python code for this node.
        This method should be overridden in child classes.
        Returns a list of code lines (strings).
        
        Default implementation generates basic VTK object creation and property setting.
        """
        code = []
        code.append(f"# Label: {utility.py_comment(self.label if hasattr(self, 'label') and self.label else self.name)}")
        
        var_name = self.get_var_name()
        vtk_class_name = self.bl_label if hasattr(self, 'bl_label') else self.__class__.__name__
        
        # Create VTK object
        code.append(f"# VTK Node: {vtk_class_name}")
        if not auto_gen_enabled:
            code.append(f"{var_name} = vtk.{vtk_class_name}()")
        
        # Set input connections ("VTK Input N" is input port N, "VTK Output N" is output port N)
        if hasattr(self, 'm_connections'):
            inputs, outputs, extra_inputs, extra_outputs = self.m_connections()
            for i, input_socket_name in enumerate(inputs):
                socket_in = self.inputs.get(input_socket_name)
                # Repeatable ports (REPEATABLE_INPUTS) take several links: AddInputConnection()
                for k, (node, socket) in enumerate(utility.link_sources(socket_in) if socket_in else []):
                    output_port = source_var(node, socket)
                    if k > 0:
                        code.append(f"{var_name}.AddInputConnection({i}, {output_port})")
                    elif len(inputs) > 1:
                        code.append(f"{var_name}.SetInputConnection({i}, {output_port})")
                    else:
                        code.append(f"{var_name}.SetInputConnection({output_port})")
            # Extra inputs take VTK objects: SetClipFunction(plane), SetTransform(t), ...
            for input_socket_name in extra_inputs:
                node, socket = self.get_input_source(input_socket_name)
                if node is not None:
                    code.append(f"{var_name}.Set{input_socket_name}({object_var(node, socket)})")
        
        # Set properties from m_properties
        if hasattr(self, 'm_properties') and hasattr(self, 'b_properties'):
            m_properties = self.m_properties()
            for i, prop_name in enumerate(m_properties):
                # Only process visible properties
                if self.b_properties[i]:
                    inputval = getattr(self, prop_name, None)
                    if inputval is None or len(str(inputval)) == 0:
                        continue
                    
                    # SetXFileName(Y) only if attribute is a string
                    if "FileName" in prop_name and isinstance(inputval, str):
                        # Only paths relative to the .blend file ("//") are made
                        # absolute; others are kept as they are, e.g. paths on
                        # the cluster where the generated script runs
                        value = bpy.path.abspath(inputval)
                        # repr() gives an escaped literal (quotes/backslashes in the path are safe)
                        code.append(f"{var_name}.Set{prop_name[2:]}({repr(value)})")
                    # SetXToY()
                    elif prop_name.startswith("e_"):
                        code.append(f"{var_name}.Set{prop_name[2:]}To{inputval}()")
                    # SetX(value)
                    else:
                        # Convert Blender property arrays to lists
                        if hasattr(inputval, '__len__') and not isinstance(inputval, str):
                            try:
                                inputval = list(inputval)
                            except:
                                pass
                        # Get the property value
                        code.append(f"{var_name}.Set{prop_name[2:]}({repr(inputval)})")
        

        # Run the algorithm (other VTK objects, e.g. vtkPlane, have no Update())
        if is_algorithm(self):
            code.append(f"{var_name}.Update()")

        return code
    

    def m_properties(self):
        """Return list of node specific property names.
        Implement this for each node class.
        """
        return []

    def m_connections(self):
        """Return lists of node specific connection names:
        input socket names, output socket names, extra inputs, and extra outputs.
        Implement this for each node class.
        """
        return ([], [], [], [])


    def init(self, context):
        """Create and initialize a new PBVTK node.
        """
        # Node properties
        self.width = 200

        # Create sockets to node
        inputs, outputs, extra_inputs, extra_outputs = self.m_connections()
        inputs.extend(extra_inputs)
        outputs.extend(extra_outputs)
        for x in inputs:
            socket = self.inputs.new("PBVTK_NodeSocketType", x)
            if self.bl_label in REPEATABLE_INPUTS and x.startswith("VTK Input"):
                socket.link_limit = 4095
        for x in outputs:
            self.outputs.new("PBVTK_NodeSocketType", x)


    def draw_buttons(self, context, layout):
        """Show properties in the node. General implementation for both VTK
        and special nodes. Special nodes may provide draw_buttons_special()
        to show custom content in node.
        """


        # Main content
        if hasattr(self, "draw_buttons_special"):
            self.draw_buttons_special(context, layout)
        else:
            # Get properties and show visible ones
            m_properties = self.m_properties()
            for i in range(len(m_properties)):
                if not hasattr(self, "b_properties") or self.b_properties[i]:
                    layout.prop(self, m_properties[i])


    def get_b(self):
        """Get list of booleans to show/hide boolean properties.
        """
        # b_properties removed - return all True (show all properties by default)
        if hasattr(self, 'b_properties'):
            return [True] * len(self.b_properties)
        return []

    def set_b(self, value):
        """Set boolean property list and update boolean properties file.
        """
        # b_properties removed - no-op
        pass


# -----------------------------------------------------------------------------
# Registering
# -----------------------------------------------------------------------------

CLASSES = {}  # dictionary of classes is used to allow class overriding
UI_CLASSES = []


def add_class(obj):
    CLASSES[obj.bl_idname] = obj

def add_ui_class(obj):
    UI_CLASSES.append(obj)


# -----------------------------------------------------------------------------
# VTK Node Category
# -----------------------------------------------------------------------------


class PBVTK_NodeCategory(NodeCategory):
    @classmethod
    def poll(cls, context):
        return context.space_data.tree_type == VTK_TREE_IDNAME


CATEGORIES = []


# -----------------------------------------------------------------------------
# VTK Extended Filters
# -----------------------------------------------------------------------------
from .gen_VTKFilters1 import VTKContourFilter

class PBVTK_PG_ValueSettings(bpy.types.PropertyGroup):
    """Property Group for float array of variable size"""

    value: bpy.props.FloatProperty(default=0) # type: ignore

add_ui_class(PBVTK_PG_ValueSettings)

class VTKContourFilterExtend(VTKContourFilter):
    """Manually modified version of VTK Contour Filter"""

    m_Values: bpy.props.CollectionProperty(type=PBVTK_PG_ValueSettings) # type: ignore

    def update_values_count(self, context):
        """Update m_Values collection size based on m_NumberOfContours"""
        current_count = len(self.m_Values)
        target_count = self.m_NumberOfContours
        
        # Add items if we need more
        while len(self.m_Values) < target_count:
            self.m_Values.add()
        
        # Remove items if we have too many
        while len(self.m_Values) > target_count:
            self.m_Values.remove(len(self.m_Values) - 1)
    
    m_NumberOfContours: bpy.props.IntProperty(
        name='NumberOfContours', 
        default=1, 
        min=0,
        update=update_values_count
    ) # type: ignore

    def init(self, context):
        """Initialize node and ensure m_Values has correct size"""
        # Call parent init
        super().init(context)
        # Initialize values collection
        self.update_values_count(context)

    def draw_buttons_special(self, context, layout):

        # Get properties and show visible ones
        m_properties = self.m_properties()
        for i in range(len(m_properties)):
            if not hasattr(self, "b_properties") or self.b_properties[i]:
                layout.prop(self, m_properties[i])
        
        # Display value inputs (only if collection is properly sized)
        if self.m_NumberOfContours > 0 and len(self.m_Values) == self.m_NumberOfContours:
            box = layout.box()
            box.label(text="Contour Values:")
            for i, item in enumerate(self.m_Values):
                row = box.row(align=True)
                row.prop(item, "value", text=f"Value {i}")
        elif len(self.m_Values) != self.m_NumberOfContours:
            # Show a message if collection size doesn't match
            box = layout.box()
            box.label(text="Note: Click on another node and back to refresh values", icon='INFO')
    
    def generate_code(self, auto_gen_enabled=False):
        """Generate code for VTKContourFilter with dynamic values"""
        # Get base code from parent
        code = super().generate_code(auto_gen_enabled)
        
        var_name = self.get_var_name()
        
        # Remove the Update() call if it's at the end (we'll add it back after SetValue calls)
        if code and code[-1] == f"{var_name}.Update()":
            code.pop()
        
        # Add SetValue calls for each contour value (before Update)
        if self.m_NumberOfContours > 0 and len(self.m_Values) > 0:
            code.append(f"# Set contour values")
            for i, item in enumerate(self.m_Values):
                if i < self.m_NumberOfContours:
                    code.append(f"{var_name}.SetValue({i}, {item.value})")
        
        # Add Update() back at the end
        code.append(f"{var_name}.Update()")

        return code


from .gen_VTKTransform import VTKTransform


class VTKTransformExtend(VTKTransform):
    """vtkTransform with a translation, a rotation and a scale (the generated
    node has no properties: the transform was the identity)"""

    translate: bpy.props.FloatVectorProperty(name='Translate', default=(0.0, 0.0, 0.0), size=3)  # type: ignore
    rotate: bpy.props.FloatVectorProperty(  # type: ignore
        name='Rotate', default=(0.0, 0.0, 0.0), size=3,
        description="Rotation about the X, Y and Z axes in degrees (X first)")
    scale: bpy.props.FloatVectorProperty(name='Scale', default=(1.0, 1.0, 1.0), size=3)  # type: ignore

    def draw_buttons_special(self, context, layout):
        for name in ('translate', 'rotate', 'scale'):
            layout.prop(self, name)

    def generate_code(self, auto_gen_enabled=False):
        code = super().generate_code(auto_gen_enabled)
        var_name = self.get_var_name()
        # Points are scaled, rotated about X, Y, Z and translated (PreMultiply: the last call applies first)
        if any(self.translate):
            code.append(f"{var_name}.Translate({', '.join(utility.py_float(v) for v in self.translate)})")
        for axis, angle in reversed(list(zip('XYZ', self.rotate))):
            if angle:
                code.append(f"{var_name}.Rotate{axis}({utility.py_float(angle)})")
        if tuple(self.scale) != (1.0, 1.0, 1.0):
            code.append(f"{var_name}.Scale({', '.join(utility.py_float(v) for v in self.scale)})")
        return code


from .gen_VTKFilters1 import VTKArrayCalculator


class VTKArrayCalculatorExtend(VTKArrayCalculator):
    """vtkArrayCalculator with the variables of the ParaView Calculator: the
    point coordinates (coordsX, coordsY, coordsZ, coords) and the arrays of the
    input by their names (without variables the function cannot use them)"""

    def generate_code(self, auto_gen_enabled=False):
        code = super().generate_code(auto_gen_enabled)
        var_name = self.get_var_name()
        if code and code[-1] == f"{var_name}.Update()":
            code.pop()
        cell_data = self.e_AttributeType == 'CellData'
        code.append("# Variables: the coordinates and the arrays of the input")
        if not cell_data:
            for i, axis in enumerate('XYZ'):
                code.append(f"{var_name}.AddCoordinateScalarVariable('coords{axis}', {i})")
            code.append(f"{var_name}.AddCoordinateVectorVariable('coords')")
        update_input, data = self.get_input_data("VTK Input")
        if data is not None:
            code.extend(update_input)
            arrays = f"{var_name}_arrays"
            code.append(f"{arrays} = {data}.{'GetCellData' if cell_data else 'GetPointData'}()")
            code.append(f"for {var_name}_i in range({arrays}.GetNumberOfArrays()):")
            code.append(f"    {var_name}_a = {arrays}.GetArray({var_name}_i)")
            code.append(f"    if {var_name}_a is not None and ({var_name}_a.GetName() or '').isidentifier():")
            code.append(f"        if {var_name}_a.GetNumberOfComponents() == 1:")
            code.append(f"            {var_name}.AddScalarArrayName({var_name}_a.GetName())")
            code.append(f"        elif {var_name}_a.GetNumberOfComponents() == 3:")
            code.append(f"            {var_name}.AddVectorArrayName({var_name}_a.GetName())")
        code.append(f"{var_name}.Update()")
        return code

# -----------------------------------------------------------------------------
# VTK to Numpy Converter Nodes
# -----------------------------------------------------------------------------

class VTKPolyDataToNumpyNode(Node, PBVTK_Node):
    """Convert VTK PolyData to Numpy arrays"""
    bl_idname = "VTKPolyDataToNumpyType"
    bl_label = "VTK PolyData to Numpy"
    bl_icon = "MESH_DATA"

    def m_properties(self):
        return []

    def m_connections(self):
        return (["VTK Input"], [], [], [])

    def init(self, context):
        # Call parent init
        PBVTK_Node.init(self, context)
        # Add numpy output sockets
        self.outputs.new("PYNARINumpyArraySocket", "NP Vertices")
        self.outputs.new("PYNARINumpyArraySocket", "NP Indices")
        self.outputs.new("PYNARINumpyArraySocket", "NP Normals")
        # Active point scalars (e.g. NP Attribute 0 for an Image1D Sampler), active cell scalars per triangle
        self.outputs.new("PYNARINumpyArraySocket", "NP Scalars")
        self.outputs.new("PYNARINumpyArraySocket", "NP Cell Scalars")

    def generate_code(self, auto_gen_enabled=False):
        return self.converter_code('Convert VTK PolyData to Numpy', 'vtk_polydata_to_numpy',
                                   [self.get_var_name('NP Vertices'),
                                    self.get_var_name('NP Indices'),
                                    self.get_var_name('NP Normals'),
                                    self.get_var_name('NP Scalars'),
                                    self.get_var_name('NP Cell Scalars')])


class VTKPolyLinesToNumpyNode(Node, PBVTK_Node):
    """Convert the lines of VTK PolyData (e.g. stream lines) to Numpy arrays for the Curve Geometry"""
    bl_idname = "VTKPolyLinesToNumpyType"
    bl_label = "VTK PolyData Lines to Numpy"
    bl_icon = "CURVE_DATA"

    def m_properties(self):
        return []

    def m_connections(self):
        return (["VTK Input"], [], [], [])

    def init(self, context):
        PBVTK_Node.init(self, context)
        self.outputs.new("PYNARINumpyArraySocket", "NP Vertices")
        self.outputs.new("PYNARINumpyArraySocket", "NP Indices")
        self.outputs.new("PYNARINumpyArraySocket", "NP Scalars")

    def generate_code(self, auto_gen_enabled=False):
        return self.converter_code('Convert VTK PolyData Lines to Numpy', 'vtk_polylines_to_numpy',
                                   [self.get_var_name('NP Vertices'),
                                    self.get_var_name('NP Indices'),
                                    self.get_var_name('NP Scalars')])


class VTKStructuredGridToNumpyNode(Node, PBVTK_Node):
    """Convert VTK Structured Grid to Numpy arrays"""
    bl_idname = "VTKStructuredGridToNumpyType"
    bl_label = "VTK Structured Grid to Numpy"
    bl_icon = "MESH_GRID"

    def m_properties(self):
        return []

    def m_connections(self):
        return (["VTK Input"], [], [], [])

    def init(self, context):
        PBVTK_Node.init(self, context)
        self.outputs.new("PYNARINumpyArraySocket", "NP Points")
        self.outputs.new("PYNARINumpyArraySocket", "NP Dimensions")
        self.outputs.new("PYNARINumpyArraySocket", "NP Scalars")

    def generate_code(self, auto_gen_enabled=False):
        return self.converter_code('Convert VTK Structured Grid to Numpy', 'vtk_structured_grid_to_numpy',
                                   [self.get_var_name('NP Points'),
                                    self.get_var_name('NP Dimensions'),
                                    self.get_var_name('NP Scalars')])


class VTKUnstructuredGridToNumpyNode(Node, PBVTK_Node):
    """Convert VTK Unstructured Grid to Numpy arrays"""
    bl_idname = "VTKUnstructuredGridToNumpyType"
    bl_label = "VTK Unstructured Grid to Numpy"
    bl_icon = "MESH_DATA"

    def m_properties(self):
        return []

    def m_connections(self):
        return (["VTK Input"], [], [], [])

    def init(self, context):
        PBVTK_Node.init(self, context)
        self.outputs.new("PYNARINumpyArraySocket", "NP Points")
        self.outputs.new("PYNARINumpyArraySocket", "NP Cells")
        self.outputs.new("PYNARINumpyArraySocket", "NP Cell Types")
        self.outputs.new("PYNARINumpyArraySocket", "NP Scalars")
        # The cells in the layout of the Unstructured Field (NP Cells is the legacy VTK layout)
        self.outputs.new("PYNARINumpyArraySocket", "NP Cells Indexes")
        self.outputs.new("PYNARINumpyArraySocket", "NP Cells Index First")

    def generate_code(self, auto_gen_enabled=False):
        return self.converter_code('Convert VTK Unstructured Grid to Numpy', 'vtk_unstructured_grid_to_numpy',
                                   [self.get_var_name('NP Points'),
                                    self.get_var_name('NP Cells'),
                                    self.get_var_name('NP Cell Types'),
                                    self.get_var_name('NP Scalars'),
                                    self.get_var_name('NP Cells Indexes'),
                                    self.get_var_name('NP Cells Index First')])


class VTKImageDataToNumpyNode(Node, PBVTK_Node):
    """Convert VTK Image Data (Volume) to Numpy array"""
    bl_idname = "VTKImageDataToNumpyType"
    bl_label = "VTK Image Data to Numpy"
    bl_icon = "VOLUME_DATA"

    def m_properties(self):
        return []

    def m_connections(self):
        return (["VTK Input"], [], [], [])

    def init(self, context):
        PBVTK_Node.init(self, context)
        self.outputs.new("PYNARINumpyArraySocket", "NP Volume")
        self.outputs.new("PYNARINumpyArraySocket", "NP Dimensions")
        self.outputs.new("PYNARINumpyArraySocket", "NP Spacing")
        self.outputs.new("PYNARINumpyArraySocket", "NP Origin")

    def generate_code(self, auto_gen_enabled=False):
        return self.converter_code('Convert VTK Image Data to Numpy', 'vtk_image_data_to_numpy',
                                   [self.get_var_name('NP Volume'),
                                    self.get_var_name('NP Dimensions'),
                                    self.get_var_name('NP Spacing'),
                                    self.get_var_name('NP Origin')])


# Add converter nodes to CLASSES
add_class(VTKPolyDataToNumpyNode)
add_class(VTKPolyLinesToNumpyNode)
add_class(VTKStructuredGridToNumpyNode)
add_class(VTKUnstructuredGridToNumpyNode)
add_class(VTKImageDataToNumpyNode)

# -----------------------------------------------------------------------------
# Registration Functions
# -----------------------------------------------------------------------------


def register():
    """Register all VTK nodes and create VTK category"""

    from . import gen_VTKFilters
    from . import gen_VTKFilters1
    from . import gen_VTKFilters2
    from . import gen_VTKImplicitFunc
    from . import gen_VTKIntegrator
    from . import gen_VTKParametricFunc
    from . import gen_VTKReaders
    from . import gen_VTKSources
    from . import gen_VTKTransform
    from . import gen_VTKWriters

    bpy.utils.register_class(PBVTK_NodeTree)
    bpy.utils.register_class(PBVTK_NodeSocket)

    # Register UI classes if any
    for cls in UI_CLASSES:
        bpy.utils.register_class(cls)

    # Extend
    add_class(VTKContourFilterExtend)
    add_class(VTKTransformExtend)
    add_class(VTKArrayCalculatorExtend)

    # Register socket and converter nodes. bpy.types.Node comes before
    # PBVTK_Node in the bases of the node classes, so its poll() is set here.
    for cls in CLASSES.values():
        if "poll" not in cls.__dict__:
            cls.poll = PBVTK_Node.__dict__["poll"]
        bpy.utils.register_class(cls)
    
    # Add menu of the VTK editor: one sub-menu per VTK class group
    groups = [
        ("VTK_SOURCES", "Sources", gen_VTKSources.TYPENAMES),
        ("VTK_READERS", "Readers", gen_VTKReaders.TYPENAMES),
        ("VTK_WRITERS", "Writers", gen_VTKWriters.TYPENAMES),
        ("VTK_FILTERS1", "Filters (1 input)", gen_VTKFilters1.TYPENAMES),
        ("VTK_FILTERS2", "Filters (2 inputs)", gen_VTKFilters2.TYPENAMES),
        ("VTK_FILTERS", "Filters (multiple ports)", gen_VTKFilters.TYPENAMES),
        ("VTK_TRANSFORM", "Transforms", gen_VTKTransform.TYPENAMES),
        ("VTK_IMPLICIT", "Implicit Functions", gen_VTKImplicitFunc.TYPENAMES),
        ("VTK_PARAMETRIC", "Parametric Functions", gen_VTKParametricFunc.TYPENAMES),
        ("VTK_INTEGRATOR", "Integrators", gen_VTKIntegrator.TYPENAMES),
    ]
    listed = set()
    node_categories = []
    for identifier, label, typenames in groups:
        names = [n for n in typenames if n in CLASSES]
        listed.update(names)
        node_categories.append(PBVTK_NodeCategory(identifier, label, items=[NodeItem(n) for n in names]))
    converters = [n for n in CLASSES if n not in listed]
    node_categories.append(PBVTK_NodeCategory("VTK_CONVERTERS", "To Numpy", items=[NodeItem(n) for n in converters]))
    node_categories.append(PBVTK_NodeCategory("VTK_GROUP", "Group", items=[
        NodeItem("NodeGroupInput"), NodeItem("NodeGroupOutput")]))
    node_categories.append(PBVTK_NodeCategory("VTK_LAYOUT", "Layout", items=[
        NodeItem("NodeFrame"), NodeItem("NodeReroute")]))

    try:
        nodeitems_utils.register_node_categories('PBVTK_NODES', node_categories)
    except:
        pass        

def unregister():
    """Unregister all VTK nodes and category"""

    from . import gen_VTKFilters
    from . import gen_VTKFilters1
    from . import gen_VTKFilters2
    from . import gen_VTKImplicitFunc
    from . import gen_VTKIntegrator
    from . import gen_VTKParametricFunc
    from . import gen_VTKReaders
    from . import gen_VTKSources
    from . import gen_VTKTransform
    from . import gen_VTKWriters

    try:
        nodeitems_utils.unregister_node_categories('PBVTK_NODES')
    except:
        pass

    bpy.utils.unregister_class(PBVTK_NodeSocket)
    bpy.utils.unregister_class(PBVTK_NodeTree)

    # Unregister socket and converter nodes
    for cls in CLASSES.values():
        bpy.utils.unregister_class(cls)
    
    # Unregister UI classes if any
    for cls in UI_CLASSES:
        bpy.utils.unregister_class(cls)