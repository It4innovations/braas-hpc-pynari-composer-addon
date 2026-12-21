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
"""Composing the Python code that the nodes generate.

Nodes write their code as readable blocks instead of one append() per line:

    code = Code()
    code.comment(f"Label: {self.label}")
    code.add('''
        # Sphere Geometry
        $geometry = device.newGeometry('sphere')
        ''', geometry=var)
    code.array_parameter(var, 'vertex.position', 'FLOAT32_VEC3', array_var, source_var)
    return code

- A block is dedented and split into lines; leading and trailing empty lines
  are dropped, empty lines inside are kept.
- $name placeholders are replaced by the given values (string.Template), so
  braces of the generated code (dicts, f-strings) need no escaping. A missing
  value raises KeyError; write $$ for a literal $.
- Values are inserted as they are. Text from the user (labels, file names,
  strings) must be made safe first: utility.py_str() for string literals,
  comment() / utility.py_comment() for comments.
- Larger static parts of the generated script are real Python files in
  templates/ (see Code.template()).

The work of a node is a function in its own file templates/nodes/<function>.py.
The node only calls it with its inputs; the definitions of the functions used
are written once into the generated script (see Code.call(), definitions()):

    code.call('make_sphere_geometry', geometry, 'device',
              vertices=vertices_var, radius=1.0)
    # -> sphere_geometry = make_sphere_geometry(device, vertices=points_np, radius=1.0)
"""

import hashlib
import os
import string
import textwrap

from . import utility

TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "templates")
NODE_TEMPLATE_DIR = os.path.join(TEMPLATE_DIR, "nodes")

# Calls longer than this are written with one argument per line
MAX_CALL_LENGTH = 100

# Templates start after this line (the lines before it, e.g. the license
# header of the template file, are not copied into the generated script).
TEMPLATE_START = "# --- template start ---"


def block(text, **values):
    """Return the lines of a dedented code block with $placeholders replaced"""
    text = textwrap.dedent(text).strip("\n")
    if values:
        text = string.Template(text).substitute({k: str(v) for k, v in values.items()})
    return text.split("\n")


def template(name, **values):
    """Return the lines of templates/<name> (after TEMPLATE_START)"""
    with open(os.path.join(TEMPLATE_DIR, name), encoding="utf-8") as f:
        text = f.read().replace("\r\n", "\n")
    start = text.find(TEMPLATE_START)
    if start >= 0:
        text = text[text.index("\n", start) + 1:]
    text = text.strip("\n")
    if values:
        text = string.Template(text).substitute({k: str(v) for k, v in values.items()})
    return text.split("\n")


def node_functions():
    """Names of the node functions (files templates/nodes/<function>.py)"""
    try:
        files = os.listdir(NODE_TEMPLATE_DIR)
    except OSError:
        return []
    return sorted(f[:-3] for f in files if f.endswith(".py") and not f.startswith("_"))


def node_function_version(function):
    """Short hash of the code of a node function: it changes when the template changes"""
    source = "\n".join(template(os.path.join("nodes", function + ".py")))
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:12]


def format_value(value):
    """Literal of a value given to a node function: str values are expressions
    (inserted as they are); floats and tuples of numbers (Blender properties)
    without the float32 noise"""
    if isinstance(value, str):
        return value
    if isinstance(value, float):
        return utility.py_float(value)
    if isinstance(value, tuple):
        items = [format_value(v) for v in value]
        return "(" + ", ".join(items) + ("," if len(items) == 1 else "") + ")"
    return str(value)


def format_call(function, targets, args, kwargs):
    """Lines of 'targets = function(args, key=value)'.

    targets is a variable name, a sequence of names (unpacked) or None.
    Values that are str are expressions and are inserted as they are, other
    values as literals (see format_value()).
    """
    if isinstance(targets, (list, tuple)):
        targets = ", ".join(targets)
    parts = [format_value(v) for v in args]
    parts += [f"{k}={format_value(v)}" for k, v in kwargs.items()]
    start = f"{targets} = {function}(" if targets else f"{function}("
    line = start + ", ".join(parts) + ")"
    if len(line) <= MAX_CALL_LENGTH or not parts:
        return [line]
    return [start] + [f"    {p}," for p in parts] + [")"]


class Code(list):
    """List of generated code lines with helpers for adding code.

    functions are the node functions (templates/nodes/) the code calls, in
    the order of their first use; they are kept when Code is extended with
    another Code.
    """

    def __init__(self, *args):
        super().__init__(*args)
        self.functions = list(getattr(args[0], "functions", [])) if args else []

    def extend(self, lines):
        self.require(*getattr(lines, "functions", []))
        super().extend(lines)

    def __iadd__(self, lines):
        self.extend(lines)
        return self

    def require(self, *functions):
        """Mark node functions as used by this code"""
        for function in functions:
            if function not in self.functions:
                self.functions.append(function)
        return self

    def call(self, function, targets, *args, **kwargs):
        """Add a call of the node function templates/nodes/<function>.py.

        Arguments with the value None are left out (the function default is
        used). See format_call().
        """
        self.require(function)
        kwargs = {k: v for k, v in kwargs.items() if v is not None}
        super().extend(format_call(function, targets, args, kwargs))
        return self

    def call_plain(self, function, *args, **kwargs):
        """Add a call of a function of the generated script that is not a node function"""
        super().extend(format_call(function, None, args, kwargs))
        return self

    def definitions(self):
        """Code of the definitions of the node functions used by this code"""
        lines = Code()
        for function in self.functions:
            if lines:
                lines.extend(["", ""])
            lines.template(os.path.join("nodes", function + ".py"))
        return lines

    def add(self, text, **values):
        """Add a code block (see block())"""
        self.extend(block(text, **values))
        return self

    def line(self, text=""):
        """Add one line"""
        self.append(text)
        return self

    def comment(self, text):
        """Add a comment line; the text may come from the user"""
        self.append("# " + utility.py_comment(text))
        return self

    def separator(self):
        """Add the separator between the parts of the script (two '#' lines and an empty line)"""
        self.extend(["#" * 100, "#" * 100, ""])
        return self

    def template(self, name, **values):
        """Add the code of a template file (see template())"""
        self.extend(template(name, **values))
        return self

    def indented(self, lines, level=1):
        """Add lines indented by level * 4 spaces"""
        prefix = "    " * level
        self.require(*getattr(lines, "functions", []))
        self.extend(prefix + l if l else l for l in lines)
        return self

    def array_parameter(self, obj, param, array_type, array_var, source):
        """Add a 1D array made from source and set it as an object parameter"""
        return self.add('''
            $array = device.newArray1D(pynari.$array_type, $source)
            $obj.setParameter('$param', pynari.ARRAY1D, $array)
            ''', array=array_var, array_type=array_type, source=source, obj=obj, param=param)
