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

import keyword
import os
import re
import struct
import unicodedata

def str_to_var_name(text):
    """Convert a string into a valid variable name."""
    
    # Letters with accents become plain letters ("Světlo" -> "Svetlo")
    text = unicodedata.normalize('NFKD', text)
    text = ''.join(c for c in text if not unicodedata.combining(c))

    # Convert to lowercase
    text = text.lower()

    # Replace spaces and hyphens with underscores
    text = text.replace(' ', '_').replace('-', '_')

    # Remove all invalid characters (keep only a-z, 0-9, _)
    text = re.sub(r'[^a-z0-9_]', '', text)

    # If it starts with a digit, prepend an underscore
    if text and text[0].isdigit():
        text = '_' + text

    # If the resulting string is empty, return a default name
    if not text:
        text = 'var'

    # Python keywords ("for", "class") are not valid names
    if keyword.iskeyword(text):
        text += '_'

    return text


def safe_var_name(name):
    """Return a complete variable name that does not hide a name of the
    generated script (a node named "vtk" or "np" gets "vtk_", "np_")"""
    return name + '_' if name in RESERVED_NAMES else name


# Modules and objects of the generated script that node names must not hide
RESERVED_NAMES = {
    'np', 'vtk', 'pynari', 'device', 'math', 'sys', 'os', 'time', 'ctypes',
    'json', 'struct', 'image', 'mpi', 'pv', 'sitk', 'vtk_to_numpy', 'mathutils',
    # templates/braas_hpc_scene.py and braas_hpc_render_loop.py
    'gc', 'hashlib', 'importlib', 'inspect', 'linecache', 'traceback', 'scene_server',
    'render_loop', 'mul_vec', 'mul_point',
}
# ... and the node functions (templates/nodes/<function>.py)
_NODE_TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "templates", "nodes")
if os.path.isdir(_NODE_TEMPLATE_DIR):
    RESERVED_NAMES |= {f[:-3] for f in os.listdir(_NODE_TEMPLATE_DIR) if f.endswith(".py")}


def write_text_block(name, text):
    """Write text into a text block (created if needed). Unchanged text is not
    written again (keeps the cursor and does not mark the file as modified)."""
    import bpy
    block = bpy.data.texts.get(name) or bpy.data.texts.new(name)
    if block.as_string() != text:
        # one call: the render thread of the BRaaS-HPC client never reads a half written text
        block.from_string(text)
    return block


def link_sources(socket):
    """(node, output socket) of each link into an input socket.

    Reroute nodes are skipped; muted links and reroutes with nothing
    linked to them give no source.
    """
    sources = []
    for link in socket.links:
        while link is not None and not link.is_muted and link.from_node.bl_idname == 'NodeReroute':
            reroute_input = link.from_node.inputs[0]
            link = reroute_input.links[0] if reroute_input.is_linked else None
        if link is not None and not link.is_muted:
            sources.append((link.from_node, link.from_socket))
    return sources


def output_var(node, socket):
    """Variable (expression) of the value of an output socket in the generated code"""
    get_output_var = getattr(node, 'get_output_var', None)
    if get_output_var is not None:
        return get_output_var(socket)
    return node.get_var_name(socket.name)


def check_link_types(node, socket, from_node, from_socket):
    """Raise ValueError when an output is linked to an input of another
    PYNARI/VTK socket type (Blender only draws such a link in red)"""
    custom = ('PYNARI', 'PBVTK')
    from_type, to_type = from_socket.bl_idname, socket.bl_idname
    if from_type != to_type and (from_type.startswith(custom) or to_type.startswith(custom)):
        raise ValueError(f"Node '{node.name}': input '{socket.name}' ({to_type}) is linked to "
                         f"'{from_node.name}' output '{from_socket.name}' ({from_type})")


def py_float(value):
    """Shortest Python literal of a float. Values of Blender float properties
    (float32) are written without the float32 noise (0.800000011920929 -> 0.8):
    the literal gives the same float32 value."""
    text = repr(value)
    try:
        f32 = struct.unpack('f', struct.pack('f', value))[0]
    except (OverflowError, struct.error):
        return text
    if f32 != value or value != value or value in (float('inf'), float('-inf')):
        return text  # not a float32 value (or inf/nan)
    for digits in range(1, 10):
        short = float(f"{value:.{digits}g}")
        if struct.unpack('f', struct.pack('f', short))[0] == f32:
            return repr(short)
    return text


def py_str(value):
    """Return ``value`` as a Python string literal for generated code.

    User-provided strings (file paths, names, ...) must not be pasted between
    quotes directly: a quote or a trailing backslash would break the generated
    script or inject code into it. repr() always yields a valid, escaped literal.
    """
    return repr(str(value))


def py_comment(value):
    """Return ``value`` made safe for a single-line ``# ...`` comment in generated code."""
    return str(value).replace('\r', ' ').replace('\n', ' ')


# Windows path: drive letter ("C:\...", "C:/...") or UNC ("\\server\share")
_WINDOWS_PATH_RE = re.compile(r'^(?:[A-Za-z]:[\\/]|\\\\)')


def windows_paths(code_text):
    """Windows paths in the string literals of generated code.

    The generated scripts run with the Python of the cluster (Linux), where a
    path of the workstation (e.g. a local file of a reader node when Remote
    Access is off) does not exist. Returns the paths in the order of their
    first use; [] when the code cannot be parsed.
    """
    import ast
    try:
        tree = ast.parse(code_text)
    except (SyntaxError, ValueError):
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and _WINDOWS_PATH_RE.match(node.value) and node.value not in found:
            found.append(node.value)
    return found


def windows_path_comment(paths):
    """Comment lines put at the start of a generated script with Windows paths"""
    if not paths:
        return []
    lines = ["# WARNING: this script uses paths of the Windows workstation; they do not exist",
             "# on the cluster (Linux), where the script runs:"]
    lines += [f"#   {py_comment(p)}" for p in paths]
    lines += ["# Enable Remote Access (PYNARI Composer add-on preferences) and select the files",
              "# on the cluster, or copy the data to the cluster and use the paths there.",
              ""]
    return lines
