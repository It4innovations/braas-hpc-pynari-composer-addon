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
"""Tools of the MCP server (mcp_server.py): high-level operations on the
PYNARI Composer node tree for LLMs (also small local models).

Every tool is a function taking keyword arguments (validated against its JSON
schema by call_tool()) and returning a JSON-serialisable dict, or a list of
MCP content items (images). Errors meant for the model raise ToolError with a
message that says what to do instead. The tools use bpy and must run on the
main thread of Blender (mcp_server runs them there).
"""

import base64
import difflib
import json
import math
import os
import re
import tempfile

import bpy

from . import node_layout

TREE_TYPE = 'PYNARIComposerNodeTree'
DEFAULT_TREE_NAME = "PYNARI Composer"


class ToolError(Exception):
    """Error reported to the model (isError result), not a protocol error"""


TOOLS = {}


def tool(name, description, properties=None, required=(), modifies=False, timeout=30.0):
    """Register a tool: its JSON schema and its handler"""
    def decorator(function):
        TOOLS[name] = {
            "name": name,
            "description": description,
            "inputSchema": {
                "type": "object",
                "properties": properties or {},
                "required": list(required),
                "additionalProperties": False,
            },
            "handler": function,
            "modifies": modifies,
            "timeout": timeout,
        }
        return function
    return decorator


def tool_list():
    """Tools for tools/list (without the handlers)"""
    return [{k: t[k] for k in ("name", "description", "inputSchema")} for t in TOOLS.values()]


# JSON schema helpers
def S(type_, description, **extra):
    return dict(type=type_, description=description, **extra)


def S_VEC(description, size=3):
    return {"type": "array", "items": {"type": "number"}, "minItems": size, "maxItems": size,
            "description": description}


S_TREE = S("string", "Name of the PYNARI Composer node tree (optional; default: the tree shown in the editor)")
S_VALUE = {"type": ["number", "string", "boolean", "array"], "items": {"type": "number"},
           "description": "New value: number, true/false, text, a list like [1, 0.5, 0] for vectors/colors, "
                          "or a color name/hex '#ff8800'"}


###########################################################################
# Argument validation (lenient: strings that small models send for numbers,
# booleans and lists are converted)
###########################################################################

def _coerce(value, schema, path):
    types = schema.get("type")
    if types is None:
        return value
    if isinstance(types, str):
        types = [types]
    errors = []
    for t in types:
        try:
            return _coerce_type(value, t, schema, path)
        except ToolError as e:
            errors.append(str(e))
    raise ToolError(errors[0] if len(errors) == 1 else f"'{path}': expected one of {types}, got {value!r}")


def _coerce_type(value, t, schema, path):
    if t == "string":
        if isinstance(value, (dict, list)):
            raise ToolError(f"'{path}' must be a string, got {value!r}")
        value = value if isinstance(value, str) else json.dumps(value) if isinstance(value, bool) else str(value)
        if "enum" in schema:
            for option in schema["enum"]:
                if value.lower() == option.lower():
                    return option
            raise ToolError(f"'{path}' must be one of {schema['enum']}, got {value!r}")
        return value
    if t in ("number", "integer"):
        if isinstance(value, bool):
            raise ToolError(f"'{path}' must be a number, got {value!r}")
        if isinstance(value, str):
            try:
                value = float(value.strip())
            except ValueError:
                raise ToolError(f"'{path}' must be a number, got {value!r}")
        if not isinstance(value, (int, float)) or value != value:
            raise ToolError(f"'{path}' must be a number, got {value!r}")
        if t == "integer":
            if float(value) != int(value):
                raise ToolError(f"'{path}' must be an integer, got {value!r}")
            value = int(value)
        if "minimum" in schema and value < schema["minimum"]:
            raise ToolError(f"'{path}' must be >= {schema['minimum']}, got {value}")
        if "maximum" in schema and value > schema["maximum"]:
            raise ToolError(f"'{path}' must be <= {schema['maximum']}, got {value}")
        return value
    if t == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false", "yes", "no", "1", "0"):
            return value.strip().lower() in ("true", "yes", "1")
        if isinstance(value, (int, float)) and value in (0, 1):
            return bool(value)
        raise ToolError(f"'{path}' must be true or false, got {value!r}")
    if t == "array":
        if isinstance(value, str):
            text = value.strip()
            try:
                value = json.loads(text if text.startswith("[") else f"[{text}]")
            except ValueError:
                raise ToolError(f"'{path}' must be a list like [1, 2, 3], got {value!r}")
        if isinstance(value, tuple):
            value = list(value)
        if not isinstance(value, list):
            raise ToolError(f"'{path}' must be a list, got {value!r}")
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise ToolError(f"'{path}' needs {schema['minItems']} items, got {len(value)}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise ToolError(f"'{path}' takes at most {schema['maxItems']} items, got {len(value)}")
        items = schema.get("items")
        if items:
            value = [_coerce(v, items, f"{path}[{i}]") for i, v in enumerate(value)]
        return value
    if t == "object":
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                raise ToolError(f"'{path}' must be an object like {{\"name\": value}}, got {value!r}")
        if not isinstance(value, dict):
            raise ToolError(f"'{path}' must be an object, got {value!r}")
        return value
    if t == "null":
        if value is None:
            return None
        raise ToolError(f"'{path}' must be null")
    return value


def validate_arguments(spec, arguments):
    """Validated (and converted) arguments of a tool; ToolError when invalid"""
    schema = spec["inputSchema"]
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ToolError("Arguments must be a JSON object")
    properties = schema["properties"]
    unknown = [k for k in arguments if k not in properties]
    if unknown:
        raise ToolError(f"Unknown argument(s) {unknown} for tool '{spec['name']}'. "
                        f"Valid arguments: {sorted(properties)}")
    missing = [k for k in schema["required"] if arguments.get(k) in (None, "")]
    if missing:
        raise ToolError(f"Missing required argument(s) {missing} for tool '{spec['name']}'")
    result = {}
    for key, value in arguments.items():
        if value is None:
            continue
        result[key] = _coerce(value, properties[key], key)
    return result


def call_tool(name, arguments):
    """Run a tool (main thread). Returns (content list, is_error)."""
    spec = TOOLS[name]
    try:
        kwargs = validate_arguments(spec, arguments)
        result = spec["handler"](**kwargs)
    except ToolError as e:
        return [{"type": "text", "text": f"Error: {e}"}], True
    except Exception as e:  # bug or Blender error: reported to the model, details in the console
        import traceback
        traceback.print_exc()
        return [{"type": "text", "text": f"Error ({type(e).__name__}): {e}"}], True
    if spec["modifies"]:
        _after_change(name)
    if isinstance(result, list):
        return result, False
    return [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], False


def _after_change(name):
    """Redraw the node editors and add an undo step"""
    try:
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == 'NODE_EDITOR':
                    area.tag_redraw()
    except AttributeError:
        pass
    if not bpy.app.background:
        try:
            bpy.ops.ed.undo_push(message=f"MCP {name}")
        except RuntimeError:
            pass


###########################################################################
# Trees, nodes, sockets
###########################################################################

_state = {"tree": None}


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def composer_trees():
    return [g for g in bpy.data.node_groups if g.bl_idname == TREE_TYPE]


def _editor_spaces():
    try:
        windows = bpy.context.window_manager.windows
    except AttributeError:
        return
    for window in windows:
        for area in window.screen.areas:
            if area.type == 'NODE_EDITOR':
                space = area.spaces.active
                if space.tree_type == TREE_TYPE:
                    yield space


def _editor_tree():
    for space in _editor_spaces():
        if space.edit_tree is not None and space.edit_tree.bl_idname == TREE_TYPE:
            return space.edit_tree
    return None


def _show_tree(tree):
    """Show the tree in a PYNARI Composer editor that shows no tree"""
    for space in _editor_spaces():
        if space.node_tree is None:
            space.node_tree = tree
            return


def resolve_tree(name=None, create=False):
    """The tree to work on: by name, else the one in the editor, else the last used, else the only one"""
    if name:
        tree = bpy.data.node_groups.get(name)
        if tree is None or tree.bl_idname != TREE_TYPE:
            names = [t.name for t in composer_trees()]
            raise ToolError(f"No PYNARI Composer tree named '{name}'. Trees: {names or 'none (use create_tree)'}")
        _state["tree"] = tree.name
        return tree
    tree = _editor_tree()
    if tree is None and _state["tree"]:
        tree = bpy.data.node_groups.get(_state["tree"])
        if tree is not None and tree.bl_idname != TREE_TYPE:
            tree = None
    if tree is None:
        trees = composer_trees()
        if trees:
            tree = trees[0]
    if tree is None:
        if not create:
            raise ToolError("There is no PYNARI Composer tree yet. Call create_tree or create_scene first.")
        tree = bpy.data.node_groups.new(DEFAULT_TREE_NAME, TREE_TYPE)
        _show_tree(tree)
    _state["tree"] = tree.name
    return tree


def find_node(tree, name, what="node"):
    if not name:
        raise ToolError(f"Give the name of the {what}")
    node = tree.nodes.get(name)
    if node is not None:
        return node
    key = _norm(name)
    matches = [n for n in tree.nodes if _norm(n.name) == key or (n.label and _norm(n.label) == key)]
    if len(matches) == 1:
        return matches[0]
    names = [n.name for n in tree.nodes if n.bl_idname != 'NodeFrame']
    if len(matches) > 1:
        raise ToolError(f"Several nodes match '{name}': {[n.name for n in matches]}. Use the exact name.")
    close = difflib.get_close_matches(name, names, n=3, cutoff=0.5)
    hint = f" Did you mean {close}?" if close else ""
    raise ToolError(f"No node named '{name}' in tree '{tree.name}'.{hint} Nodes: {names[:60]}")


def _enabled(socket):
    return getattr(socket, 'enabled', True)


def find_socket(sockets, name, node, direction):
    sockets = [s for s in sockets if _enabled(s)]
    for s in sockets:
        if s.name == name or s.identifier == name:
            return s
    key = _norm(name)
    matches = [s for s in sockets if _norm(s.name) == key]
    if not matches:
        # "vertices" -> "NP Vertices"
        matches = [s for s in sockets if _norm(s.name).endswith(key) or _norm(s.name.replace("NP ", "")) == key]
    if len(matches) == 1:
        return matches[0]
    raise ToolError(f"Node '{node.name}' has no {direction} socket '{name}'. "
                    f"{direction.capitalize()}s: {[s.name for s in sockets]}")


def socket_kind(socket):
    idname = socket.bl_idname
    if idname.startswith('PYNARI'):
        return idname[6:].replace('Socket', '').lower()
    for prefix, kind in (('NodeSocketFloat', 'float'), ('NodeSocketInt', 'int'), ('NodeSocketBool', 'bool'),
                         ('NodeSocketString', 'string'), ('NodeSocketColor', 'color'),
                         ('NodeSocketVector', 'vector')):
        if idname.startswith(prefix):
            if kind == 'vector' and hasattr(socket, 'default_value'):
                return f"vector{len(socket.default_value)}"
            return kind
    return idname


def json_value(value):
    if isinstance(value, float):
        return round(value, 5)
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    if isinstance(value, bpy.types.ID):
        return value.name
    if isinstance(value, set):
        return sorted(value)
    try:
        return [json_value(v) for v in value]
    except TypeError:
        return str(value)


def link_text(link, from_side=True):
    if from_side:
        return f"{link.from_node.name}.{link.from_socket.name}"
    return f"{link.to_node.name}.{link.to_socket.name}"


###########################################################################
# Node types
###########################################################################

_ALIAS_FIX = [('BRAASHPC', 'BraasHpc'), ('PyVista', 'Pyvista'), ('PolyData', 'Polydata'), ('NVisii', 'Nvisii'),
              ('NanoVDB', 'Nanovdb'), ('OpenVDB', 'Openvdb'), ('SKImage', 'Skimage'), ('SimpleITK', 'Simpleitk'),
              ('HDRI', 'Hdri'), ('PIL', 'Pil'), ('CZI', 'Czi'), ('RAW', 'Raw'), ('IsoSurface', 'Isosurface'),
              ('VTK', 'Vtk'), ('1D', '1d'), ('2D', '2d'), ('3D', '3d')]

SYNONYMS = {
    'camera': 'perspective_camera', 'light': 'directional_light', 'sun': 'directional_light',
    'material': 'matte_material', 'output': 'output_pil_image', 'image_output': 'output_pil_image',
    'braas_hpc': 'output_braas_hpc', 'volume': 'transfer_function1d_volume',
    'transfer_function': 'transfer_function1d_volume', 'field': 'structured_regular_field',
    'colormap': 'color_ramp', 'sphere': 'sphere_geometry', 'mesh': 'triangle_geometry',
    'triangle': 'triangle_geometry', 'pbr': 'physically_based_material', 'principled': 'physically_based_material',
    'glass': 'glass_material', 'matte': 'matte_material',
}


def type_alias(idname):
    if idname == 'NodeReroute':
        return 'reroute'
    s = idname
    if s.startswith('PYNARI'):
        s = s[6:]
    if s.endswith('Node'):
        s = s[:-4]
    for a, b in _ALIAS_FIX:
        s = s.replace(a, b)
    return re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', s).lower()


def node_class(idname):
    """Class of a node type (Python nodes are not attributes of bpy.types)"""
    return bpy.types.Node.bl_rna_get_subclass_py(idname) or getattr(bpy.types, idname, None)


def node_catalog():
    """[(category, idname)] of the node types of the PYNARI Composer (add menu)"""
    from . import base_nodes
    modules = [base_nodes]
    try:
        from . import vtk_tree
        modules.append(vtk_tree)
    except ImportError:
        pass
    result = []
    seen = set()
    for module in modules:
        for category in getattr(module, 'node_categories', []):
            try:
                items = list(category.items(None))
            except TypeError:
                continue
            for item in items:
                idname = getattr(item, 'nodetype', None)
                if idname and idname not in seen and node_class(idname) is not None:
                    seen.add(idname)
                    result.append((category.name, idname))
    result.append(("Layout", 'NodeReroute'))
    return result


def resolve_type(name):
    catalog = node_catalog()
    key = _norm(SYNONYMS.get(str(name).strip().lower(), name))
    for _, idname in catalog:
        cls = node_class(idname)
        label = getattr(cls, 'bl_label', '')
        if key in (_norm(idname), _norm(type_alias(idname)), _norm(label),
                   _norm(idname.replace('PYNARI', '', 1)[:-4] if idname.endswith('Node') else idname)):
            return idname
    aliases = [type_alias(i) for _, i in catalog]
    close = difflib.get_close_matches(str(name).lower(), aliases, n=4, cutoff=0.4)
    hint = f" Did you mean {close}?" if close else ""
    raise ToolError(f"Unknown node type '{name}'.{hint} Call list_node_types for the types.")


###########################################################################
# Node descriptions and values
###########################################################################

_BASE_PROPS = None


def _base_props():
    global _BASE_PROPS
    if _BASE_PROPS is None:
        _BASE_PROPS = {p.identifier for p in bpy.types.Node.bl_rna.properties} | {'rna_type'}
    return _BASE_PROPS


def node_properties(node):
    return [p for p in node.bl_rna.properties
            if p.identifier not in _base_props() and not p.is_readonly and p.type != 'COLLECTION'
            and (p.type != 'POINTER' or _id_collection(p.fixed_type.identifier) is not None)]


def _prop_info(node, p):
    info = {"name": p.identifier, "value": json_value(getattr(node, p.identifier))}
    if p.name and p.name != p.identifier:
        info["label"] = p.name
    if p.type == 'ENUM':
        info["type"] = "enum"
        info["options"] = [item.identifier for item in p.enum_items]
    elif p.type == 'POINTER':
        info["type"] = f"name of a {p.fixed_type.identifier}"
    elif p.type in ('INT', 'FLOAT'):
        info["type"] = ("float" if p.type == 'FLOAT' else "int") + (f"[{p.array_length}]" if p.array_length else "")
        if p.hard_min > -1e30:
            info["min"] = json_value(p.hard_min)
        if p.hard_max < 1e30:
            info["max"] = json_value(p.hard_max)
    else:
        info["type"] = p.type.lower()
    if p.description:
        info["description"] = p.description[:160]
    return info


def describe_node(node, detail=False):
    info = {"name": node.name, "type": type_alias(node.bl_idname)}
    if node.label:
        info["label"] = node.label
    inputs = {}
    for socket in node.inputs:
        if not _enabled(socket):
            continue
        if socket.is_linked:
            inputs[socket.name] = "<- " + ", ".join(link_text(l) for l in socket.links)
        elif hasattr(socket, 'default_value') and (detail or not socket.hide):
            inputs[socket.name] = json_value(socket.default_value)
        elif detail:
            inputs[socket.name] = f"(not linked, {socket_kind(socket)})"
    if inputs:
        info["inputs"] = inputs
    if detail:
        info["bl_idname"] = node.bl_idname
        info["location"] = [round(v) for v in node_layout._get_location(node)]
        info["input_kinds"] = {s.name: socket_kind(s) for s in node.inputs if _enabled(s)}
        info["outputs"] = {s.name: {"kind": socket_kind(s), "linked_to": [link_text(l, False) for l in s.links]}
                           for s in node.outputs if _enabled(s)}
        info["properties"] = [_prop_info(node, p) for p in node_properties(node)]
        doc = (type(node).__doc__ or "").strip().split("\n")[0]
        if doc:
            info["description"] = doc
    else:
        outs = [s.name for s in node.outputs if _enabled(s)]
        if outs:
            info["outputs"] = outs
    return info


_COLOR_NAMES = {
    'red': (1, 0, 0), 'green': (0, 1, 0), 'blue': (0, 0, 1), 'white': (1, 1, 1), 'black': (0, 0, 0),
    'gray': (0.5, 0.5, 0.5), 'grey': (0.5, 0.5, 0.5), 'yellow': (1, 1, 0), 'orange': (1, 0.5, 0),
    'cyan': (0, 1, 1), 'magenta': (1, 0, 1), 'purple': (0.5, 0, 0.5), 'pink': (1, 0.6, 0.7),
    'brown': (0.45, 0.25, 0.1), 'gold': (1.0, 0.77, 0.34), 'silver': (0.8, 0.8, 0.85),
}


def to_numbers(value, size, what, color=False):
    """List of size floats from a list, 'x, y, z', a single number (repeated), a color name or hex"""
    if isinstance(value, str):
        text = value.strip().lower()
        if color and text in _COLOR_NAMES:
            value = list(_COLOR_NAMES[text])
        elif color and re.fullmatch(r"#?[0-9a-f]{6}([0-9a-f]{2})?", text):
            text = text.lstrip('#')
            value = [int(text[i:i + 2], 16) / 255.0 for i in range(0, len(text), 2)]
        else:
            try:
                value = json.loads(text if text.startswith('[') else f"[{text}]")
            except ValueError:
                raise ToolError(f"{what}: expected {size} numbers like [1, 0.5, 0], got {value!r}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = [value] * size
    if not isinstance(value, (list, tuple)):
        raise ToolError(f"{what}: expected {size} numbers, got {value!r}")
    try:
        value = [float(v) for v in value]
    except (TypeError, ValueError):
        raise ToolError(f"{what}: expected numbers, got {value!r}")
    if color and size == 4 and len(value) == 3:
        value.append(1.0)
    if len(value) != size:
        raise ToolError(f"{what}: expected {size} numbers, got {len(value)}")
    return value


def _to_bool(value, what):
    try:
        return _coerce_type(value, "boolean", {}, what)
    except ToolError as e:
        raise ToolError(str(e))


def _id_collection(type_name):
    return {'Object': bpy.data.objects, 'Material': bpy.data.materials, 'Text': bpy.data.texts,
            'Image': bpy.data.images, 'NodeTree': bpy.data.node_groups, 'Camera': bpy.data.cameras,
            'Collection': bpy.data.collections}.get(type_name)


def set_rna_property(node, p, value):
    what = f"{node.name}.{p.identifier}"
    if p.type == 'BOOLEAN' and not p.array_length:
        setattr(node, p.identifier, _to_bool(value, what))
    elif p.type in ('INT', 'FLOAT'):
        is_color = p.subtype in ('COLOR', 'COLOR_GAMMA')
        if p.array_length:
            values = to_numbers(value, p.array_length, what, color=is_color)
        else:
            try:
                values = [float(value)]
            except (TypeError, ValueError):
                raise ToolError(f"{what} must be a number, got {value!r}")
        for v in values:
            if v < p.hard_min or v > p.hard_max:
                raise ToolError(f"{what} must be in [{json_value(p.hard_min)}, {json_value(p.hard_max)}], got {v}")
        if p.type == 'INT':
            if any(v != int(v) for v in values):
                raise ToolError(f"{what} must be an integer, got {value!r}")
            values = [int(v) for v in values]
        setattr(node, p.identifier, values if p.array_length else values[0])
    elif p.type == 'STRING':
        setattr(node, p.identifier, str(value))
    elif p.type == 'ENUM':
        options = [(i.identifier, i.name) for i in p.enum_items]
        wanted = value if isinstance(value, list) and p.is_enum_flag else [value]
        chosen = []
        for w in wanted:
            for identifier, name in options:
                if _norm(w) in (_norm(identifier), _norm(name)):
                    chosen.append(identifier)
                    break
            else:
                raise ToolError(f"{what} must be one of {[o[0] for o in options]}, got {w!r}")
        setattr(node, p.identifier, set(chosen) if p.is_enum_flag else chosen[0])
    elif p.type == 'POINTER':
        collection = _id_collection(p.fixed_type.identifier)
        if collection is None:
            raise ToolError(f"{what} cannot be set by the MCP tools")
        if value in ("", None, False):
            setattr(node, p.identifier, None)
        else:
            block = collection.get(str(value))
            if block is None:
                raise ToolError(f"{what}: no {p.fixed_type.identifier} named '{value}'. "
                                f"Available: {[b.name for b in collection][:40]}")
            setattr(node, p.identifier, block)
    else:
        raise ToolError(f"{what} cannot be set")
    return json_value(getattr(node, p.identifier))


def set_socket_value(node, socket, value):
    what = f"{node.name}.{socket.name}"
    if not hasattr(socket, 'default_value'):
        raise ToolError(f"Input '{socket.name}' of '{node.name}' ({socket_kind(socket)}) takes a link, not a value. "
                        f"Use connect.")
    current = socket.default_value
    kind = socket_kind(socket)
    if isinstance(current, bool):
        socket.default_value = _to_bool(value, what)
    elif isinstance(current, int):
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise ToolError(f"{what} must be an integer, got {value!r}")
        if v != int(v):
            raise ToolError(f"{what} must be an integer, got {value!r}")
        socket.default_value = int(v)
    elif isinstance(current, float):
        try:
            socket.default_value = float(value)
        except (TypeError, ValueError):
            raise ToolError(f"{what} must be a number, got {value!r}")
    elif isinstance(current, str):
        socket.default_value = str(value)
    else:
        socket.default_value = to_numbers(value, len(current), what, color=(kind == 'color'))
    return json_value(socket.default_value)


def set_node_value(node, name, value):
    """Set a node property or the value of an input socket; returns (key, new value)"""
    key = _norm(name)
    if key == 'label':
        node.label = str(value)
        return 'label', node.label
    if key in ('name', 'nodename'):
        node.name = str(value)
        return 'name', node.name
    props = node_properties(node)
    for p in props:
        if p.identifier == name:
            return p.identifier, set_rna_property(node, p, value)
    sockets = [s for s in node.inputs if _enabled(s) and hasattr(s, 'default_value')]
    for s in sockets:
        if s.name == name or s.identifier == name or _norm(s.name) == key:
            return s.name, set_socket_value(node, s, value)
    for p in props:
        if _norm(p.identifier) == key or _norm(p.name) == key:
            return p.identifier, set_rna_property(node, p, value)
    choices = [p.identifier for p in props] + [s.name for s in sockets] + ['label', 'name']
    close = difflib.get_close_matches(name, choices, n=3, cutoff=0.5)
    hint = f" Did you mean {close}?" if close else ""
    raise ToolError(f"Node '{node.name}' ({type_alias(node.bl_idname)}) has no property or input value '{name}'.{hint} "
                    f"Settable: {choices}")


###########################################################################
# Links
###########################################################################

def _custom(socket):
    return socket.bl_idname.startswith(('PYNARI', 'PBVTK'))


def compatible(out, inp, strict=True):
    if out.bl_idname == inp.bl_idname:
        return True
    if strict:
        return False
    return not _custom(out) and not _custom(inp)


def _limit(socket):
    return getattr(socket, 'link_limit', 1)


def link_sockets(tree, out, inp):
    """Link; returns the texts of links that were replaced"""
    replaced = []
    for link in inp.links:
        if link.from_socket == out:
            return replaced  # already linked
    if inp.is_linked and _limit(inp) <= len(inp.links):
        for link in list(inp.links):
            replaced.append(f"{link_text(link)} -> {link_text(link, False)}")
            tree.links.remove(link)
    tree.links.new(out, inp)
    return replaced


def connect_nodes(tree, from_node, to_node, from_socket=None, to_socket=None):
    """Link from_node to to_node; sockets chosen by type when not given. Returns a dict."""
    if from_node == to_node:
        raise ToolError("A node cannot be linked to itself")
    outs = [s for s in from_node.outputs if _enabled(s)]
    ins = [s for s in to_node.inputs if _enabled(s)]
    if from_socket:
        outs = [find_socket(from_node.outputs, from_socket, from_node, "output")]
    if to_socket:
        ins = [find_socket(to_node.inputs, to_socket, to_node, "input")]
    pairs = [(o, i) for o in outs for i in ins if compatible(o, i)]
    warning = None
    if not pairs and from_socket and to_socket and compatible(outs[0], ins[0], strict=False):
        pairs = [(outs[0], ins[0])]
        warning = f"socket types differ ({socket_kind(outs[0])} -> {socket_kind(ins[0])})"
    if not pairs:
        raise ToolError(
            f"No compatible sockets from '{from_node.name}' to '{to_node.name}'. "
            f"Outputs: {[f'{s.name} ({socket_kind(s)})' for s in outs]}; "
            f"inputs: {[f'{s.name} ({socket_kind(s)})' for s in ins]}. Links need the same kind.")
    if len(pairs) > 1:
        same_name = [(o, i) for o, i in pairs if _norm(o.name) == _norm(i.name)]
        if not from_socket and not to_socket and len(same_name) > 1:
            pairs = same_name  # e.g. reader -> geometry: all arrays of the same name
        elif len(same_name) == 1:
            pairs = same_name
        else:
            free = [(o, i) for o, i in pairs if not i.is_linked or _limit(i) > 1]
            if len({i.as_pointer() for _, i in free}) == 1 and len({o.as_pointer() for o, _ in free}) == 1:
                pairs = free[:1]
            elif len(pairs) > 1:
                raise ToolError(
                    f"Several sockets fit, give from_socket and/or to_socket: "
                    f"{[f'{o.name} -> {i.name}' for o, i in pairs][:20]}")
    linked, replaced = [], []
    used = set()
    for o, i in pairs:
        if i.as_pointer() in used:
            continue
        used.add(i.as_pointer())
        replaced += link_sockets(tree, o, i)
        linked.append(f"{from_node.name}.{o.name} -> {to_node.name}.{i.name}")
    result = {"linked": linked}
    if replaced:
        result["replaced"] = replaced
    if warning:
        result["warning"] = warning
    return result


def new_node(tree, idname, name=None, location=None):
    node = tree.nodes.new(idname)
    if name:
        node.name = name
    if location is None:
        others = [n for n in tree.nodes if n != node and n.bl_idname != 'NodeFrame']
        if others:
            x = min(node_layout._get_location(n)[0] for n in others) - node.width - 80
            y = max(node_layout._get_location(n)[1] for n in others)
            location = (x, y)
        else:
            location = (0, 0)
    node_layout._set_location(node, *location)
    return node


def nodes_of(tree, *idnames):
    return [n for n in tree.nodes if n.bl_idname in idnames]


def first_linked(socket):
    from . import utility
    sources = utility.link_sources(socket)
    return sources[0][0] if sources else None


OUTPUT_TYPES = ('PYNARIOutputPILImageNode', 'PYNARIOutputBRAASHPCNode')
CAMERA_TYPES = {'perspective': 'PYNARIPerspectiveCameraNode', 'orthographic': 'PYNARIOrthographicCameraNode',
                'omnidirectional': 'PYNARIOmnidirectionalCameraNode', 'blender': 'PYNARIBlenderCameraNode'}


def scene_nodes(tree):
    """dict output/frame/camera/world/renderer (None when missing), following the links from the output"""
    result = dict.fromkeys(("output", "frame", "camera", "world", "renderer"))
    outputs = nodes_of(tree, *OUTPUT_TYPES)
    result["output"] = outputs[0] if outputs else None
    frame = None
    if result["output"] is not None and "Frame" in result["output"].inputs:
        frame = first_linked(result["output"].inputs["Frame"])
    if frame is None or frame.bl_idname != 'PYNARIFrameNode':
        frames = nodes_of(tree, 'PYNARIFrameNode')
        frame = frames[0] if frames else None
    result["frame"] = frame
    if frame is not None:
        for key, socket in (("camera", "Camera"), ("world", "World"), ("renderer", "Renderer")):
            result[key] = first_linked(frame.inputs[socket])
    if result["world"] is None:
        worlds = nodes_of(tree, 'PYNARIWorldNode')
        result["world"] = worlds[0] if worlds else None
    if result["camera"] is None:
        cameras = nodes_of(tree, *CAMERA_TYPES.values())
        result["camera"] = cameras[0] if cameras else None
    if result["renderer"] is None:
        renderers = nodes_of(tree, 'PYNARIRendererNode')
        result["renderer"] = renderers[0] if renderers else None
    return result


def server_restart_info(tree):
    """{} or, when a changed setting of the BRAAS HPC Output node needs a restart of the server, what
    changed (server_restart_required, restart_reasons, ...)"""
    from . import scene_update
    for node in tree.nodes:
        if node.bl_idname == scene_update.OUTPUT_IDNAME:
            return scene_update.restart_info(node)
    return {}


def tree_issues(tree):
    """Problems that keep the code from being generated or the scene from rendering"""
    from . import utility
    issues = []
    scene = scene_nodes(tree)
    if scene["output"] is None:
        issues.append("No output node (output_pil_image or output_braas_hpc): use create_scene.")
    elif not scene["output"].inputs["Frame"].is_linked:
        issues.append(f"Output '{scene['output'].name}' has no Frame linked.")
    if scene["frame"] is not None:
        for socket in ("Camera", "World", "Renderer"):
            if not scene["frame"].inputs[socket].is_linked:
                issues.append(f"Frame '{scene['frame'].name}' has no {socket} linked.")
    if scene["world"] is not None and not any(s.is_linked for s in scene["world"].inputs):
        issues.append(f"World '{scene['world'].name}' is empty: link surfaces, volumes or lights (load_dataset).")
    required = {'PYNARISurfaceNode': ("Geometry",), 'PYNARITransferFunction1DVolumeNode': ("Field",),
                'PYNARIPrincipledVolumeNode': ("Field",), 'PYNARIStructuredRegularFieldNode': ("NP Volume Data",),
                'PYNARIInstanceNode': ("Group",), 'PYNARINanoVDBFieldNode': ("NP NanoVDB Data",)}
    for node in tree.nodes:
        for name in required.get(node.bl_idname, ()):
            socket = node.inputs.get(name)
            if socket is not None and not socket.is_linked:
                issues.append(f"Node '{node.name}': input '{name}' is not linked.")
        if hasattr(node, 'file_path') and hasattr(node, 'get_file_path'):
            try:
                if not node.get_file_path().strip():
                    issues.append(f"Node '{node.name}': no file path set.")
            except Exception:
                pass
        for socket in node.inputs:
            for from_node, from_socket in utility.link_sources(socket):
                try:
                    utility.check_link_types(node, socket, from_node, from_socket)
                except ValueError as e:
                    issues.append(str(e))
    return issues


###########################################################################
# Tools: reading
###########################################################################

@tool("get_tree",
      "Describe the PYNARI Composer node tree: nodes (name, type, linked and set inputs), "
      "other trees, and problems to fix. Call this first.",
      {"tree": S_TREE})
def t_get_tree(tree=None):
    trees = composer_trees()
    if not trees and not tree:
        return {"tree": None, "trees": [], "nodes": [],
                "issues": ["No PYNARI Composer tree exists: call create_scene (or create_tree)."]}
    t = resolve_tree(tree)
    nodes = [describe_node(n) for n in t.nodes if n.bl_idname != 'NodeFrame']
    return {"tree": t.name, "trees": [x.name for x in trees], "node_count": len(nodes), "nodes": nodes,
            "issues": tree_issues(t), **server_restart_info(t)}


@tool("get_node",
      "Details of one node: all input sockets with values and kinds, outputs with links, "
      "and its properties (names, types, options) for set_property.",
      {"node": S("string", "Node name"), "tree": S_TREE}, required=["node"])
def t_get_node(node, tree=None):
    t = resolve_tree(tree)
    return describe_node(find_node(t, node), detail=True)


@tool("list_node_types",
      "List the node types for add_node. Without category: types per category. "
      "With category (e.g. 'Volumes'): also their inputs and outputs.",
      {"category": S("string", "Category name, e.g. Output, Scene, Cameras, Geometry, Materials, Lights, "
                                "Volumes, Read Input (optional)")})
def t_list_node_types(category=None):
    catalog = node_catalog()
    if not category:
        result = {}
        for cat, idname in catalog:
            result.setdefault(cat, []).append(type_alias(idname))
        return {"categories": result, "hint": "Pass category to see inputs/outputs of its types."}
    key = _norm(category)
    cats = sorted({c for c, _ in catalog})
    match = [c for c in cats if _norm(c) == key] or [c for c in cats if key in _norm(c)]
    if not match:
        raise ToolError(f"Unknown category '{category}'. Categories: {cats}")
    temp = bpy.data.node_groups.new("__mcp_types__", TREE_TYPE)
    try:
        types = []
        for cat, idname in catalog:
            if cat not in match:
                continue
            cls = node_class(idname)
            entry = {"type": type_alias(idname), "label": getattr(cls, 'bl_label', idname)}
            doc = (cls.__doc__ or "").strip().split("\n")[0]
            if doc:
                entry["description"] = doc
            try:
                n = temp.nodes.new(idname)
                entry["inputs"] = [f"{s.name} ({socket_kind(s)})" for s in n.inputs if _enabled(s)]
                entry["outputs"] = [f"{s.name} ({socket_kind(s)})" for s in n.outputs if _enabled(s)]
                props = [p.identifier for p in node_properties(n)]
                if props:
                    entry["properties"] = props
            except RuntimeError:
                pass
            types.append(entry)
        return {"category": match, "types": types}
    finally:
        bpy.data.node_groups.remove(temp)


###########################################################################
# Tools: editing
###########################################################################

@tool("create_tree", "Create a new empty PYNARI Composer node tree and make it the current tree.",
      {"name": S("string", "Name of the new tree")}, required=["name"], modifies=True)
def t_create_tree(name):
    tree = bpy.data.node_groups.new(name, TREE_TYPE)
    _state["tree"] = tree.name
    _show_tree(tree)
    for space in _editor_spaces():
        space.node_tree = tree
        break
    return {"tree": tree.name}


@tool("create_scene",
      "Create the base of a scene (missing parts only): output, frame, perspective camera, renderer, world, "
      "all linked. Creates a tree when there is none.",
      {"tree": S_TREE,
       "output": S("string", "Output: 'image' (render to a PNG file) or 'braas_hpc' (interactive BRaaS-HPC "
                             "render loop)", enum=["image", "braas_hpc"]),
       "width": S("integer", "Image width in pixels", minimum=16, maximum=16384),
       "height": S("integer", "Image height in pixels", minimum=16, maximum=16384),
       "light": S("boolean", "Also add a directional light when the world has no light (default false)")},
      modifies=True)
def t_create_scene(tree=None, output=None, width=None, height=None, light=False):
    t = resolve_tree(tree, create=True)
    return ensure_scene(t, output, width, height, light)


def ensure_scene(t, output=None, width=None, height=None, light=False, layout=True):
    created = []
    scene = scene_nodes(t)
    out_type = {'image': 'PYNARIOutputPILImageNode', 'braas_hpc': 'PYNARIOutputBRAASHPCNode'}
    if scene["output"] is None:
        scene["output"] = new_node(t, out_type[output or 'image'])
        created.append(scene["output"].name)
    elif output and scene["output"].bl_idname != out_type[output]:
        raise ToolError(f"The tree has the output '{scene['output'].name}' "
                        f"({type_alias(scene['output'].bl_idname)}); remove it first to use '{output}'.")
    if scene["frame"] is None:
        scene["frame"] = new_node(t, 'PYNARIFrameNode')
        created.append(scene["frame"].name)
    frame = scene["frame"]
    if not scene["output"].inputs["Frame"].is_linked:
        link_sockets(t, frame.outputs["Frame"], scene["output"].inputs["Frame"])
    if width:
        frame.inputs["Width"].default_value = width
    if height:
        frame.inputs["Height"].default_value = height
    for key, idname, socket in (("camera", 'PYNARIPerspectiveCameraNode', "Camera"),
                                ("world", 'PYNARIWorldNode', "World"),
                                ("renderer", 'PYNARIRendererNode', "Renderer")):
        if scene[key] is None:
            scene[key] = new_node(t, idname)
            created.append(scene[key].name)
            if key == "camera":
                cam = scene[key]
                cam.inputs["Position"].default_value = (0.0, 0.0, 5.0)
                cam.inputs["Direction"].default_value = (0.0, 0.0, -1.0)
        if not frame.inputs[socket].is_linked:
            out = [s for s in scene[key].outputs if s.bl_idname == frame.inputs[socket].bl_idname]
            if out:
                link_sockets(t, out[0], frame.inputs[socket])
    cam = scene["camera"]
    if "Aspect" in cam.inputs and not cam.inputs["Aspect"].is_linked:
        w = frame.inputs["Width"].default_value
        h = frame.inputs["Height"].default_value
        if h > 0:
            cam.inputs["Aspect"].default_value = w / h
    if light and not scene["world"].inputs["Lights"].is_linked:
        sun = new_node(t, 'PYNARIDirectionalLightNode')
        sun.inputs["Direction"].default_value = (-0.5, -1.0, -0.7)
        link_sockets(t, sun.outputs["Light"], scene["world"].inputs["Lights"])
        created.append(sun.name)
    if created and layout:
        node_layout.auto_layout(t)
    return {"tree": t.name, "created": created,
            "scene": {k: (v.name if v is not None else None) for k, v in scene.items()}}


@tool("add_node",
      "Add a node. type is from list_node_types (e.g. 'sphere_geometry', 'matte_material', 'point_light'). "
      "Optionally set values and link its output to another node.",
      {"type": S("string", "Node type, e.g. 'surface', 'matte_material', 'directional_light'"),
       "name": S("string", "Node name (optional)"),
       "label": S("string", "Label shown in the editor (optional)"),
       "values": S("object", "Properties/input values to set, e.g. {\"Radius\": 0.5}"),
       "link_to": S("string", "Name of a node to link the new node's output into (optional)"),
       "location": S_VEC("Editor location [x, y] (optional)", 2),
       "tree": S_TREE},
      required=["type"], modifies=True)
def t_add_node(type, name=None, label=None, values=None, link_to=None, location=None, tree=None):
    t = resolve_tree(tree, create=True)
    idname = resolve_type(type)
    target = find_node(t, link_to) if link_to else None
    node = new_node(t, idname, name, location)
    try:
        if label:
            node.label = label
        set_values = {}
        for key, value in (values or {}).items():
            k, v = set_node_value(node, key, value)
            set_values[k] = v
        result = {"node": node.name, "type": type_alias(idname)}
        if set_values:
            result["set"] = set_values
        if target is not None:
            result.update(connect_nodes(t, node, target))
    except ToolError:
        t.nodes.remove(node)
        raise
    result["details"] = describe_node(node)
    return result


@tool("remove_node", "Remove a node (and its links).",
      {"node": S("string", "Node name"), "tree": S_TREE}, required=["node"], modifies=True)
def t_remove_node(node, tree=None):
    t = resolve_tree(tree)
    n = find_node(t, node)
    name = n.name
    t.nodes.remove(n)
    return {"removed": name}


@tool("connect",
      "Link an output of from_node to an input of to_node. Sockets are picked by kind when not given "
      "(e.g. camera -> frame, surface -> world).",
      {"from_node": S("string", "Name of the node giving the value"),
       "to_node": S("string", "Name of the node receiving it"),
       "from_socket": S("string", "Output socket name (optional)"),
       "to_socket": S("string", "Input socket name (optional)"),
       "tree": S_TREE},
      required=["from_node", "to_node"], modifies=True)
def t_connect(from_node, to_node, from_socket=None, to_socket=None, tree=None):
    t = resolve_tree(tree)
    return connect_nodes(t, find_node(t, from_node), find_node(t, to_node), from_socket, to_socket)


@tool("disconnect",
      "Remove the links into an input of a node (all its inputs when to_socket is not given; "
      "only those from from_node when given).",
      {"to_node": S("string", "Node whose input links are removed"),
       "to_socket": S("string", "Input socket name (optional)"),
       "from_node": S("string", "Only links from this node (optional)"),
       "tree": S_TREE},
      required=["to_node"], modifies=True)
def t_disconnect(to_node, to_socket=None, from_node=None, tree=None):
    t = resolve_tree(tree)
    target = find_node(t, to_node)
    source = find_node(t, from_node) if from_node else None
    sockets = [find_socket(target.inputs, to_socket, target, "input")] if to_socket else list(target.inputs)
    removed = []
    for socket in sockets:
        for link in list(socket.links):
            if source is None or link.from_node == source:
                removed.append(f"{link_text(link)} -> {link_text(link, False)}")
                t.links.remove(link)
    if not removed:
        raise ToolError(f"No matching links into '{target.name}'")
    return {"removed": removed}


@tool("set_property",
      "Set a node property or an input value, e.g. node='Perspective Camera', name='Fovy', value=0.8; "
      "name='Color', value=[1, 0, 0]; name='renderer_subtype', value='pathtracer'. "
      "See get_node for the names. Use values to set several at once.",
      {"node": S("string", "Node name"),
       "name": S("string", "Property or input socket name"),
       "value": S_VALUE,
       "values": S("object", "Several name: value pairs (instead of name/value)"),
       "tree": S_TREE},
      required=["node"], modifies=True)
def t_set_property(node, name=None, value=None, values=None, tree=None):
    t = resolve_tree(tree)
    n = find_node(t, node)
    pairs = dict(values or {})
    if name is not None:
        if value is None:
            raise ToolError("Give value (or values)")
        pairs[name] = value
    if not pairs:
        raise ToolError("Give name and value, or values")
    result = {}
    for key, v in pairs.items():
        k, new = set_node_value(n, key, v)
        result[k] = new
    output = n.bl_idname == 'PYNARIOutputBRAASHPCNode'
    return {"node": n.name, "set": result, **(server_restart_info(t) if output else {})}


@tool("write_script",
      "Write Python code into the text block of a script node (numpy_array_script: the body of a function "
      "that returns a numpy array, e.g. 'import numpy as np\\nreturn np.random.rand(100, 3).astype(np.float32)'). "
      "The code runs only in the generated script, not in Blender.",
      {"node": S("string", "Name of a script node"), "code": S("string", "Python code"), "tree": S_TREE},
      required=["node", "code"], modifies=True)
def t_write_script(node, code, tree=None):
    t = resolve_tree(tree)
    n = find_node(t, node)
    if not hasattr(n, 'script'):
        raise ToolError(f"Node '{n.name}' is not a script node (types: numpy_array_script, object_script)")
    try:
        compile(code if n.bl_idname != 'PYNARINumpyArrayScriptNode'
                else "def f():\n" + "\n".join("    " + l for l in code.split("\n")), n.name, "exec")
    except SyntaxError as e:
        raise ToolError(f"Syntax error in the code: {e}")
    text = n.script or bpy.data.texts.new(f"{n.name}.py")
    text.clear()
    text.write(code)
    n.script = text
    return {"node": n.name, "text_block": text.name, "lines": len(code.split("\n"))}


###########################################################################
# Tools: datasets, materials, camera
###########################################################################

READERS = [
    # (extensions, reader idname, kind)
    ((".vti", ".vtr", ".vts", ".vtk"), 'PYNARIReadPyVistaVolumeDataNode', 'volume'),
    ((".vtu",), 'PYNARIReadPyVistaUnstructuredDataNode', 'unstructured'),
    ((".obj", ".stl", ".ply", ".vtp", ".gltf", ".glb", ".off"), 'PYNARIReadPyVistaPolyDataNode', 'mesh'),
    ((".czi",), 'PYNARIReadCZIVolumeDataNode', 'volume'),
    ((".tif", ".tiff"), 'PYNARIReadSKImageVolumeDataNode', 'volume'),
    ((".nii", ".nii.gz", ".nrrd", ".nhdr", ".mha", ".mhd", ".dcm"), 'PYNARIReadSimpleITKVolumeDataNode', 'volume'),
    ((".raw", ".bin", ".dat"), 'PYNARIReadRAWVolumeDataNode', 'volume'),
    ((".vdb",), 'PYNARIReadOpenVDBVolumeDataNode', 'volume'),
    ((".nvdb",), 'PYNARIReadNanoVDBDataNode', 'nanovdb'),
]
KIND_READER = {'mesh': 'PYNARIReadPyVistaPolyDataNode', 'unstructured': 'PYNARIReadPyVistaUnstructuredDataNode',
               'volume': 'PYNARIReadPyVistaVolumeDataNode', 'nanovdb': 'PYNARIReadNanoVDBDataNode'}

COLORMAPS = {
    'viridis': [(0.267, 0.005, 0.329), (0.229, 0.322, 0.546), (0.128, 0.567, 0.551), (0.369, 0.789, 0.383),
                (0.993, 0.906, 0.144)],
    'grayscale': [(0, 0, 0), (0.25, 0.25, 0.25), (0.5, 0.5, 0.5), (0.75, 0.75, 0.75), (1, 1, 1)],
    'coolwarm': [(0.23, 0.299, 0.754), (0.552, 0.69, 0.996), (0.866, 0.866, 0.866), (0.958, 0.604, 0.482),
                 (0.706, 0.016, 0.15)],
    'hot': [(0, 0, 0), (0.6, 0, 0), (1, 0.4, 0), (1, 0.9, 0.2), (1, 1, 1)],
    'jet': [(0, 0, 0.5), (0, 0.5, 1), (0.5, 1, 0.5), (1, 0.5, 0), (0.5, 0, 0)],
}


def _remote_enabled():
    from . import pynari_pref
    try:
        return bool(pynari_pref.preferences().braas_hpc_pynari_composer_remote)
    except (KeyError, AttributeError):
        return False


def reader_for(path, kind):
    lower = path.lower()
    for extensions, idname, k in READERS:
        if lower.endswith(extensions):
            if kind in (None, 'auto') or kind == k:
                return idname, k
            break
    if kind in (None, 'auto'):
        raise ToolError(f"Unknown file type of '{path}'. Give kind ('volume', 'unstructured', 'mesh', 'nanovdb') "
                        f"or reader (a read_* node type). Known extensions: "
                        f"{sorted(e for ext, _, _ in READERS for e in ext)}")
    return KIND_READER[kind], kind


@tool("load_dataset",
      "Load a data file and build the whole chain into the world: volume (reader -> field -> transfer function "
      "volume with a colormap), unstructured grid, mesh (reader -> triangle geometry -> surface with matte "
      "material) or NanoVDB. Creates the scene (output, frame, camera, world) when missing. "
      "The file is read later by the generated script (local path, or cluster path when remote access is on).",
      {"path": S("string", "File path (on the cluster when remote access is enabled)"),
       "kind": S("string", "Data kind; default from the file extension",
                 enum=["auto", "volume", "unstructured", "mesh", "nanovdb"]),
       "reader": S("string", "Reader node type to use instead of the one chosen by extension (optional)"),
       "scalar_field": S("string", "Name of the data array to use (optional)"),
       "dimensions": S_VEC("Grid size [x, y, z]; required for .raw files", 3),
       "data_type": S("string", "Element type of .raw files",
                      enum=["int8", "uint8", "int16", "uint16", "int32", "uint32", "float32", "float64"]),
       "colormap": S("string", "Colors of the volume", enum=sorted(COLORMAPS)),
       "opacity": S("number", "Opacity of the volume (default 1)", minimum=0),
       "name": S("string", "Label of the created nodes (optional)"),
       "layout": S("boolean", "Arrange the tree afterwards with auto_layout (default true)"),
       "tree": S_TREE},
      required=["path"], modifies=True)
def t_load_dataset(path, kind="auto", reader=None, scalar_field=None, dimensions=None, data_type=None,
                   colormap="viridis", opacity=None, name=None, layout=True, tree=None):
    t = resolve_tree(tree, create=True)
    path = path.strip()
    if reader:
        reader_id = resolve_type(reader)
        if not reader_id.startswith('PYNARIRead'):
            raise ToolError(f"'{reader}' is not a reader node type (read_*)")
        kind_map = {v: k for k, v in KIND_READER.items()}
        kind = kind_map.get(reader_id, 'volume') if kind in (None, 'auto') else kind
    else:
        reader_id, kind = reader_for(path, kind)
    if reader_id == 'PYNARIReadRAWVolumeDataNode' and not dimensions:
        raise ToolError("RAW files need dimensions [x, y, z] (and data_type, default uint16)")
    remote = _remote_enabled()
    if not remote and not os.path.exists(bpy.path.abspath(path)):
        note = f"The local file '{path}' does not exist (yet); the script reads it when it runs."
    else:
        note = None

    scene = ensure_scene(t, layout=False)
    world = t.nodes[scene["scene"]["world"]]
    created = list(scene["created"])

    def make(idname):
        n = new_node(t, idname)
        if name:
            n.label = f"{name} {n.bl_label}"[:60]
        created.append(n.name)
        return n

    rd = make(reader_id)
    setattr(rd, "file_path_remote" if remote else "file_path", path)
    if scalar_field and hasattr(rd, 'scalar_field'):
        rd.scalar_field = scalar_field
    elif scalar_field and hasattr(rd, 'grid_name'):
        rd.grid_name = scalar_field
    if reader_id == 'PYNARIReadRAWVolumeDataNode':
        rd.inputs["Dimension"].default_value = [float(int(v)) for v in dimensions]
        if data_type:
            rd.data_type = data_type

    links = []

    def link(a, out, b, inp):
        link_sockets(t, a.outputs[out], b.inputs[inp])
        links.append(f"{a.name}.{out} -> {b.name}.{inp}")

    if kind == 'mesh':
        geo = make('PYNARITriangleGeometryNode')
        for s in ("NP Indices", "NP Vertices", "NP Normals", "NP Colors", "NP Tex Coords"):
            if s in rd.outputs and s in geo.inputs:
                link(rd, s, geo, s)
        srf = make('PYNARISurfaceNode')
        mat = make('PYNARIMatteMaterialNode')
        link(geo, "Geometry", srf, "Geometry")
        link(mat, "Material", srf, "Material")
        link(srf, "Surface", world, "Surfaces")
        if not world.inputs["Lights"].is_linked:
            sun = make('PYNARIDirectionalLightNode')
            sun.inputs["Direction"].default_value = (-0.5, -1.0, -0.7)
            link(sun, "Light", world, "Lights")
        main = srf
    else:
        if kind == 'nanovdb':
            field = make('PYNARINanoVDBFieldNode')
            link(rd, "NP NanoVDB Data", field, "NP NanoVDB Data")
            data = None
        elif kind == 'unstructured':
            field = make('PYNARIUnstructuredFieldNode')
            for s in rd.outputs:
                if s.name in field.inputs:
                    link(rd, s.name, field, s.name)
            data = "NP Vertex Data"
        else:
            field = make('PYNARIStructuredRegularFieldNode')
            link(rd, "NP Volume Data", field, "NP Volume Data")
            if "Origin" in rd.outputs and "Spacing" in rd.outputs:
                link(rd, "Origin", field, "Origin")
                link(rd, "Spacing", field, "Spacing")
            else:
                spacing = make('PYNARIDimensionToSpacingNode')
                link(rd, "Dimension", spacing, "Dimension")
                link(spacing, "Spacing", field, "Spacing")
                # The volume fills [-1, 1]^3
                field.inputs["Origin"].default_value = (-1.0, -1.0, -1.0)
            data = "NP Volume Data"
        volume = make('PYNARITransferFunction1DVolumeNode')
        link(field, "Field", volume, "Field")
        ramp = make('PYNARIColorRampNode')
        for i, color in enumerate(COLORMAPS[colormap or 'viridis']):
            if hasattr(ramp, f"color_{i}"):
                setattr(ramp, f"color_{i}", tuple(color) + (1.0,))
                setattr(ramp, f"position_{i}", i / 4.0)
        link(ramp, "NP Colors", volume, "NP Colors")
        if data:
            minmax = make('PYNARIFindMinMaxNode')
            link(rd, data, minmax, "NP Data")
            link(minmax, "Range", volume, "Range")
        if opacity is not None:
            volume.inputs["Opacity"].default_value = opacity
        link(volume, "Volume", world, "Volumes")
        main = volume
    if layout:
        node_layout.auto_layout(t)
    result = {"tree": t.name, "kind": kind, "reader": rd.name, "main_node": main.name,
              "path_property": "file_path_remote" if remote else "file_path",
              "created": created, "links": links,
              "next": "Use frame_view or set_camera, then apply."}
    if note:
        result["note"] = note
    return result


MATERIALS = {'matte': 'PYNARIMatteMaterialNode', 'pbr': 'PYNARIPhysicallyBasedMaterialNode',
             'glass': 'PYNARIGlassMaterialNode', 'nvisii': 'PYNARINVisiiMaterialNode'}


@tool("set_material",
      "Set the material of a surface (creates or replaces the material node linked to it). "
      "material: matte, pbr, glass or nvisii.",
      {"surface": S("string", "Surface node name (optional when the tree has one surface)"),
       "material": S("string", "Material type", enum=sorted(MATERIALS)),
       "color": S_VALUE | {"description": "Color: [r, g, b] 0..1, a name like 'red' or hex '#ff8800'"},
       "opacity": S("number", "0..1", minimum=0, maximum=1),
       "roughness": S("number", "0..1 (pbr)", minimum=0, maximum=1),
       "metallic": S("number", "0..1 (pbr)", minimum=0, maximum=1),
       "ior": S("number", "Index of refraction (pbr, glass)", minimum=1),
       "values": S("object", "Other input values of the material node"),
       "tree": S_TREE},
      modifies=True)
def t_set_material(surface=None, material=None, color=None, opacity=None, roughness=None, metallic=None,
                   ior=None, values=None, tree=None):
    t = resolve_tree(tree)
    if surface:
        srf = find_node(t, surface)
        if srf.bl_idname != 'PYNARISurfaceNode':
            consumers = [l.to_node for s in srf.outputs for l in s.links if l.to_node.bl_idname == 'PYNARISurfaceNode']
            if len(consumers) != 1:
                raise ToolError(f"'{srf.name}' is not a Surface node")
            srf = consumers[0]
    else:
        surfaces = nodes_of(t, 'PYNARISurfaceNode')
        if not surfaces:
            raise ToolError("The tree has no Surface node: load a mesh with load_dataset or add_node 'surface'.")
        if len(surfaces) > 1:
            raise ToolError(f"Several surfaces, give surface: {[s.name for s in surfaces]}")
        srf = surfaces[0]
    current = first_linked(srf.inputs["Material"])
    idname = MATERIALS[material] if material else (current.bl_idname if current is not None else MATERIALS['matte'])
    replaced = None
    if current is not None and current.bl_idname == idname:
        mat = current
    else:
        mat = new_node(t, idname)
        if current is not None:
            location = node_layout._get_location(current)
            node_layout._set_location(mat, *location)
            others = [l for s in current.outputs for l in s.links if l.to_node != srf]
            replaced = current.name
        link_sockets(t, mat.outputs["Material"], srf.inputs["Material"])
        if current is not None and not others:
            t.nodes.remove(current)
    pairs = dict(values or {})
    if color is not None:
        pairs["Color" if "Color" in mat.inputs else "Base Color"] = color
    for key, value in (("Opacity", opacity), ("Roughness", roughness), ("Metallic", metallic), ("IOR", ior)):
        if value is not None:
            if key not in mat.inputs:
                raise ToolError(f"Material '{type_alias(idname)}' has no {key.lower()}; "
                                f"inputs: {[s.name for s in mat.inputs]}")
            pairs[key] = value
    if color is not None and not any(k in mat.inputs for k in ("Color", "Base Color")):
        raise ToolError(f"Material '{type_alias(idname)}' has no color input")
    set_values = {}
    for key, value in pairs.items():
        k, v = set_node_value(mat, key, value)
        set_values[k] = v
    result = {"surface": srf.name, "material": mat.name, "type": type_alias(idname), "set": set_values}
    if replaced:
        result["replaced"] = replaced
    return result


def _vec_sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _normalize(v, what):
    length = math.sqrt(sum(x * x for x in v))
    if length < 1e-9:
        raise ToolError(f"{what} must not be zero")
    return [x / length for x in v]


def _camera(t, camera_type=None):
    """The camera linked to the frame (replaced when another type is asked for)"""
    scene = scene_nodes(t)
    frame = scene["frame"]
    if frame is None:
        ensure_scene(t)
        scene = scene_nodes(t)
        frame = scene["frame"]
    cam = first_linked(frame.inputs["Camera"])
    wanted = CAMERA_TYPES[camera_type] if camera_type else None
    if cam is not None and (wanted is None or cam.bl_idname == wanted):
        return cam, frame
    new = new_node(t, wanted or CAMERA_TYPES['perspective'])
    if cam is not None:
        node_layout._set_location(new, *node_layout._get_location(cam))
        for s in ("Position", "Direction", "Up"):
            if s in cam.inputs and s in new.inputs:
                new.inputs[s].default_value = cam.inputs[s].default_value
    link_sockets(t, new.outputs["Camera"], frame.inputs["Camera"])
    if cam is not None and not any(l.to_node != frame for s in cam.outputs for l in s.links):
        t.nodes.remove(cam)
    return new, frame


def _camera_values(cam):
    return {s.name: json_value(s.default_value) for s in cam.inputs if hasattr(s, 'default_value')}


@tool("set_camera",
      "Set the camera of the frame: position and look_at (or direction), up, field of view. "
      "type changes the camera kind. Unset values are kept.",
      {"position": S_VEC("Camera position [x, y, z]"),
       "look_at": S_VEC("Point to look at [x, y, z]"),
       "direction": S_VEC("View direction [x, y, z] (instead of look_at)"),
       "up": S_VEC("Up vector, default [0, 1, 0]"),
       "fov_degrees": S("number", "Vertical field of view in degrees (perspective)", minimum=1, maximum=179),
       "height": S("number", "Height of the view (orthographic)", minimum=0),
       "type": S("string", "Camera type", enum=sorted(CAMERA_TYPES)),
       "tree": S_TREE},
      modifies=True)
def t_set_camera(position=None, look_at=None, direction=None, up=None, fov_degrees=None, height=None,
                 type=None, tree=None):
    t = resolve_tree(tree)
    cam, frame = _camera(t, type)
    if cam.bl_idname == CAMERA_TYPES['blender']:
        if any(v is not None for v in (position, look_at, direction, up, fov_degrees, height)):
            raise ToolError("The Blender camera uses the active camera of the scene; "
                            "use type 'perspective' to set the camera here.")
        return {"camera": cam.name, "type": "blender"}
    if look_at is not None and direction is not None:
        raise ToolError("Give look_at or direction, not both")
    if position is not None:
        cam.inputs["Position"].default_value = position
    if look_at is not None:
        pos = list(cam.inputs["Position"].default_value)
        cam.inputs["Direction"].default_value = _normalize(_vec_sub(look_at, pos), "look_at - position")
    if direction is not None:
        cam.inputs["Direction"].default_value = _normalize(direction, "direction")
    if up is not None:
        cam.inputs["Up"].default_value = _normalize(up, "up")
    if fov_degrees is not None:
        if "Fovy" not in cam.inputs:
            raise ToolError(f"Camera '{cam.name}' has no field of view (type {type_alias(cam.bl_idname)})")
        cam.inputs["Fovy"].default_value = math.radians(fov_degrees)
    if height is not None:
        if "Height" not in cam.inputs:
            raise ToolError(f"Camera '{cam.name}' has no height (only orthographic cameras)")
        cam.inputs["Height"].default_value = height
    if "Aspect" in cam.inputs and not cam.inputs["Aspect"].is_linked:
        h = frame.inputs["Height"].default_value
        if h > 0:
            cam.inputs["Aspect"].default_value = frame.inputs["Width"].default_value / h
    return {"camera": cam.name, "type": type_alias(cam.bl_idname), "values": _camera_values(cam)}


VIEWS = {
    'front': ((0, 0, -1), (0, 1, 0)), 'back': ((0, 0, 1), (0, 1, 0)),
    'left': ((1, 0, 0), (0, 1, 0)), 'right': ((-1, 0, 0), (0, 1, 0)),
    'top': ((0, -1, 0), (0, 0, -1)), 'bottom': ((0, 1, 0), (0, 0, 1)),
    'iso': ((-1, -1, -1), (0, 1, 0)),
}


def estimate_bounds(t):
    """Bounds of the data known in the tree (volumes made by load_dataset fill [-1, 1]^3), or None"""
    boxes = []
    for node in nodes_of(t, 'PYNARIStructuredRegularFieldNode'):
        origin, spacing = node.inputs["Origin"], node.inputs["Spacing"]
        if origin.is_linked:
            continue
        o = list(origin.default_value)
        src = first_linked(spacing) if spacing.is_linked else None
        if src is not None and src.bl_idname == 'PYNARIDimensionToSpacingNode':
            boxes.append((o, [v + 2.0 for v in o]))
        elif not spacing.is_linked:
            reader = first_linked(node.inputs["NP Volume Data"])
            dims = None
            if reader is not None and reader.bl_idname == 'PYNARIReadRAWVolumeDataNode':
                dims = list(reader.inputs["Dimension"].default_value)
            if dims and all(d > 1 for d in dims):
                s = list(spacing.default_value)
                boxes.append((o, [o[i] + s[i] * (dims[i] - 1) for i in range(3)]))
    if not boxes:
        return None
    return ([min(b[0][i] for b in boxes) for i in range(3)], [max(b[1][i] for b in boxes) for i in range(3)])


@tool("frame_view",
      "Point the camera at the data so that it fills the image. Bounds are taken from the volumes of "
      "load_dataset; give bounds_min/bounds_max for other data (e.g. meshes).",
      {"view": S("string", "Viewing direction", enum=sorted(VIEWS)),
       "bounds_min": S_VEC("Minimum corner [x, y, z] of the data"),
       "bounds_max": S_VEC("Maximum corner [x, y, z] of the data"),
       "margin": S("number", "Extra space around the data (1 = tight, default 1.2)", minimum=0.5, maximum=10),
       "tree": S_TREE},
      modifies=True)
def t_frame_view(view="iso", bounds_min=None, bounds_max=None, margin=1.2, tree=None):
    t = resolve_tree(tree)
    if (bounds_min is None) != (bounds_max is None):
        raise ToolError("Give both bounds_min and bounds_max")
    if bounds_min is None:
        bounds = estimate_bounds(t)
        if bounds is None:
            raise ToolError("The size of the data is not known in Blender (files are read by the generated "
                            "script). Give bounds_min and bounds_max, e.g. [-1, -1, -1] and [1, 1, 1].")
        bounds_min, bounds_max = bounds
        source = "estimated from the tree"
    else:
        source = "given"
    if any(bounds_max[i] < bounds_min[i] for i in range(3)):
        raise ToolError("bounds_max must be >= bounds_min")
    cam, frame = _camera(t)
    if cam.bl_idname == CAMERA_TYPES['blender']:
        raise ToolError("The Blender camera is set in the 3D scene; use set_camera type 'perspective' first.")
    center = [(bounds_min[i] + bounds_max[i]) / 2 for i in range(3)]
    radius = max(math.sqrt(sum((bounds_max[i] - bounds_min[i]) ** 2 for i in range(3))) / 2, 1e-6)
    direction, up = VIEWS[view or 'iso']
    direction = _normalize(direction, "direction")
    w, h = frame.inputs["Width"].default_value, frame.inputs["Height"].default_value
    aspect = w / h if h > 0 else 1.0
    if "Fovy" in cam.inputs:
        fovy = cam.inputs["Fovy"].default_value
        fovx = 2 * math.atan(math.tan(fovy / 2) * aspect)
        distance = radius * margin / math.sin(min(fovy, fovx) / 2)
    else:
        distance = radius * 3
        if "Height" in cam.inputs:
            cam.inputs["Height"].default_value = 2 * radius * margin / min(1.0, aspect)
    position = [center[i] - direction[i] * distance for i in range(3)]
    cam.inputs["Position"].default_value = position
    cam.inputs["Direction"].default_value = direction
    cam.inputs["Up"].default_value = up
    if "Aspect" in cam.inputs and not cam.inputs["Aspect"].is_linked:
        cam.inputs["Aspect"].default_value = aspect
    return {"camera": cam.name, "bounds": {"min": json_value(bounds_min), "max": json_value(bounds_max),
                                           "source": source},
            "values": _camera_values(cam)}


###########################################################################
# Tools: layout, code, images, remote files
###########################################################################

@tool("auto_layout",
      "Arrange the nodes neatly: columns by dependency, branches (surfaces, volumes, lights) in frames.",
      {"frames": S("boolean", "Group branches in frames (default true)"),
       "spacing_x": S("number", "Space between columns (default 80)", minimum=10, maximum=1000),
       "spacing_y": S("number", "Space between nodes in a column (default 40)", minimum=10, maximum=1000),
       "tree": S_TREE},
      modifies=True)
def t_auto_layout(frames=True, spacing_x=80.0, spacing_y=40.0, tree=None):
    t = resolve_tree(tree)
    result = node_layout.auto_layout(t, frames, spacing_x, spacing_y)
    result["tree"] = t.name
    return result


@tool("apply",
      "Generate the Python (pynari) code of the tree into its text block and check it. "
      "Errors tell which node or link to fix.",
      {"show_code": S("boolean", "Return the first lines of the code (default false)"),
       "max_lines": S("integer", "Lines returned with show_code (default 60)", minimum=1, maximum=100000),
       "tree": S_TREE},
      modifies=True)
def t_apply(show_code=False, max_lines=60, tree=None):
    t = resolve_tree(tree)
    try:
        text_name = t.generate_python_code()
    except (ValueError, KeyError, AttributeError) as e:
        issues = tree_issues(t)
        raise ToolError(f"Code generation failed: {e}" + (f" Problems: {issues}" if issues else ""))
    code = bpy.data.texts[text_name].as_string()
    result = {"tree": t.name, "text_block": text_name, "lines": code.count("\n") + 1}
    try:
        compile(code, text_name, "exec")
        result["syntax_ok"] = True
    except SyntaxError as e:
        result["syntax_ok"] = False
        result["syntax_error"] = f"line {e.lineno}: {e.msg}"
    issues = tree_issues(t)
    if issues:
        result["issues"] = issues
    from . import base_nodes
    warnings = base_nodes.code_warnings(t)
    if warnings:
        result["warnings"] = warnings
    result.update(server_restart_info(t))
    if show_code:
        result["code"] = "\n".join(code.split("\n")[:max_lines])
    return result


@tool("apply_scene",
      "Send the whole scene of the tree to the running BRaaS-HPC server, which replaces its scene (nodes and links "
      "may be added, removed and changed). Needs the BRAAS HPC Output node. Errors of the server are in its log. "
      "server_restart_required in the result: a changed library, device, port, GPUJPEG or MPI setting is used only "
      "after the user starts the server again.",
      {"reload_data": S("boolean", "Read all data files again (default false: only changed nodes are made again)"),
       "tree": S_TREE},
      modifies=True)
def t_apply_scene(reload_data=False, tree=None):
    from . import scene_update
    t = resolve_tree(tree)
    if reload_data:
        t.pynari_scene_update.reload += 1
    try:
        name, sent = scene_update.apply_scene(t)
    except (ValueError, KeyError, AttributeError) as e:
        issues = tree_issues(t)
        raise ToolError(f"Code generation failed: {e}" + (f" Problems: {issues}" if issues else ""))
    result = {"tree": t.name, "text_block": name, "sent": sent}
    if not sent:
        result["next"] = "Enable the BRaaS-HPC-RenderEngine add-on: it sends the scene to the server."
    result.update(server_restart_info(t))
    warnings = scene_update.scene_warnings(bpy.data.texts[name].as_string())
    if warnings:
        result["warnings"] = warnings
    return result


def _png_from_file(path, max_size):
    """(png bytes, width, height) of an image file, scaled down to max_size"""
    image = bpy.data.images.load(path, check_existing=False)
    try:
        width, height = image.size
        if width == 0 or height == 0:
            raise ToolError(f"Cannot read the image '{path}'")
        if path.lower().endswith(".png") and max(width, height) <= max_size:
            with open(path, "rb") as f:
                return f.read(), width, height
        if max(width, height) > max_size:
            scale = max_size / max(width, height)
            width, height = max(1, int(width * scale)), max(1, int(height * scale))
            image.scale(width, height)
        fd, temp = tempfile.mkstemp(suffix=".png", prefix="pynari_mcp_")
        os.close(fd)
        try:
            image.filepath_raw = temp
            image.file_format = 'PNG'
            image.save()
            with open(temp, "rb") as f:
                return f.read(), width, height
        finally:
            os.remove(temp)
    finally:
        bpy.data.images.remove(image)


def _output_file(t):
    for node in nodes_of(t, 'PYNARIOutputPILImageNode'):
        if _remote_enabled():
            continue
        directory = bpy.path.abspath(node.dir_path) if node.dir_path else ""
        path = os.path.join(directory, node.image_file_name) if directory else node.image_file_name
        candidates = [path]
        if not os.path.isabs(path):
            candidates.append(bpy.path.abspath("//" + path))
        for p in candidates:
            if p and os.path.isfile(p):
                return p
    return None


def _viewport_screenshot(temp, rendered_only=True):
    """Screenshot of a 3D viewport: one in rendered shading (BRaaS-HPC interactive render), else (not
    rendered_only) the largest one; True when taken"""
    try:
        windows = list(bpy.context.window_manager.windows)
    except AttributeError:
        return False
    views = [(window, area) for window in windows for area in window.screen.areas if area.type == 'VIEW_3D']
    rendered = [v for v in views if v[1].spaces.active.shading.type == 'RENDERED']
    if rendered:
        views = rendered
    elif rendered_only:
        return False
    if not views:
        return False
    window, area = max(views, key=lambda v: v[1].width * v[1].height)
    regions = [r for r in area.regions if r.type == 'WINDOW']
    with bpy.context.temp_override(window=window, screen=window.screen, area=area,
                                   region=regions[0] if regions else None):
        bpy.ops.screen.screenshot_area(filepath=temp)
    return os.path.isfile(temp)


@tool("get_frame_image",
      "Get the latest rendered image as PNG: the 3D viewport in rendered shading (interactive BRaaS-HPC), "
      "the Blender Render Result, or the file written by the image output node. source 'viewport' also "
      "takes a 3D viewport in solid or material shading.",
      {"source": S("string", "Where to take the image from (default auto: first available)",
                   enum=["auto", "viewport", "render_result", "output_file", "file"]),
       "path": S("string", "Image file (source 'file')"),
       "max_size": S("integer", "Longest side in pixels (default 512)", minimum=16, maximum=4096),
       "tree": S_TREE},
      timeout=60.0)
def t_get_frame_image(source="auto", path=None, max_size=512, tree=None):
    source = source or "auto"
    fd, temp = tempfile.mkstemp(suffix=".png", prefix="pynari_mcp_")
    os.close(fd)
    os.remove(temp)
    used, file = None, None
    try:
        if source == "file":
            if not path:
                raise ToolError("Give path for source 'file'")
            file = bpy.path.abspath(path)
            if not os.path.isfile(file):
                raise ToolError(f"No file '{path}'")
            used = "file"
        if file is None and source in ("auto", "viewport"):
            try:
                if _viewport_screenshot(temp, rendered_only=(source == "auto")):
                    file, used = temp, "viewport"
            except RuntimeError as e:
                if source == "viewport":
                    raise ToolError(f"Viewport screenshot failed: {e}")
            if file is None and source == "viewport":
                raise ToolError("No 3D viewport is open")
        if file is None and source in ("auto", "render_result"):
            image = bpy.data.images.get("Render Result")
            if image is not None:
                try:
                    image.save_render(temp)
                    if os.path.isfile(temp):
                        file, used = temp, "render_result"
                except RuntimeError:
                    pass
            if file is None and source == "render_result":
                raise ToolError("There is no Render Result (render with F12 first)")
        if file is None and source in ("auto", "output_file"):
            t = resolve_tree(tree)
            found = _output_file(t)
            if found:
                file, used = found, "output_file"
            elif source == "output_file":
                raise ToolError("The image of the output node does not exist (yet): run the generated script "
                                "locally, or use the BRaaS-HPC render. Remote images are not fetched.")
        if file is None:
            raise ToolError("No image available: no 3D viewport in rendered shading, no Render Result and no "
                            "output image file. Run the generated script first.")
        data, width, height = _png_from_file(file, max_size)
    finally:
        if os.path.isfile(temp):
            os.remove(temp)
    return [{"type": "image", "data": base64.b64encode(data).decode("ascii"), "mimeType": "image/png"},
            {"type": "text", "text": json.dumps({"source": used, "width": width, "height": height,
                                                 "file": file if used in ("file", "output_file") else None})}]


@tool("inspect_remote_file",
      "Look at a file or folder on the HPC cluster (BRaaS-HPC connection): type, size, folder listing and "
      "the first bytes (e.g. the header of a VTK file with its dimensions).",
      {"path": S("string", "Path on the cluster"),
       "max_bytes": S("integer", "Bytes of the header to show (default 512)", minimum=0, maximum=8192)},
      required=["path"], timeout=120.0)
def t_inspect_remote_file(path, max_bytes=512):
    from . import base_nodes
    try:
        braas_hpc = base_nodes._braas_hpc()
    except ImportError:
        raise ToolError("No cluster connection: the BRaaS-HPC add-on is not installed or not enabled.")
    try:
        raas_prefs = braas_hpc.raas_pref.preferences()
        preset = raas_prefs.cluster_presets[bpy.context.scene.raas_cluster_presets_index]
        server = braas_hpc.raas_config.GetServerFromType(preset.cluster_name.upper())
    except (AttributeError, IndexError, KeyError) as e:
        raise ToolError(f"No cluster connection: select a cluster preset in the BRaaS-HPC add-on ({e}).")
    q = base_nodes._remote_shell_quote(path)
    n = int(max_bytes)
    command = (f"echo @@STAT; stat -L -c '%F|%s|%y' {q} 2>&1; "
               f"if [ -d {q} ]; then echo @@LIST; ls -p {q} 2>&1 | head -n 200; "
               f"else echo @@TYPE; file -b {q} 2>/dev/null; echo @@HEAD; "
               f"head -c {n} {q} 2>/dev/null | tr -c '[:print:]\\n\\t' '.'; "
               f"case {q} in *.npz|*.NPZ) echo; echo @@ARRAYS; unzip -l {q} 2>/dev/null | "
               f"awk '$4 ~ /\\.npy$/ {{print $4, $1}}' | head -n 100;; esac; fi")
    try:
        output = braas_hpc.raas_connection.ssh_command_sync(server, command, preset)
    except Exception as e:
        raise ToolError(f"SSH command on '{server}' failed: {e}")
    sections, current = {}, None
    for line in (output or "").split("\n"):
        if line.startswith("@@") and line[2:].strip() in ("STAT", "LIST", "TYPE", "HEAD", "ARRAYS"):
            current = line[2:].strip()
            sections[current] = []
        elif current:
            sections[current].append(line)
    stat = "\n".join(sections.get("STAT", [])).strip()
    result = {"path": path, "server": server}
    if "|" in stat:
        kind, size, mtime = (stat.split("|") + ["", ""])[:3]
        result.update(kind=kind, size=int(size) if size.isdigit() else size, modified=mtime)
    else:
        raise ToolError(f"Cannot read '{path}' on the cluster: {stat or output}")
    if "LIST" in sections:
        result["entries"] = [l for l in sections["LIST"] if l]
    if "TYPE" in sections:
        result["file_type"] = "\n".join(sections["TYPE"]).strip()
        result["header"] = "\n".join(sections.get("HEAD", []))
        if "ARRAYS" in sections:
            # numpy .npz: the arrays (name, bytes of the .npy)
            result["arrays"] = {l.split()[0][:-4]: int(l.split()[1]) for l in sections["ARRAYS"]
                                if len(l.split()) == 2 and l.split()[1].isdigit()}
        if path.lower().endswith((".npz", ".npy")):
            result["suggested"] = {"reader": "numpy_array_script",
                                   "hint": "write_script with: import numpy as np\n"
                                           "return np.load(<path>)[<array name>]  (.npy: np.load(<path>))"}
        else:
            try:
                reader, kind = reader_for(path, "auto")
                result["suggested"] = {"kind": kind, "reader": type_alias(reader)}
            except ToolError:
                pass
    return result
