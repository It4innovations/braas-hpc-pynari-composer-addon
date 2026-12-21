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
"""Replacing the scene of a running BRaaS-HPC server (Apply Scene).

The script of the BRAAS HPC Output node (<tree>_code_tree.py) runs on the
cluster and renders. "Apply Scene" writes the code of the whole scene, without
the device and the render loop, into the text block <tree>_code_scene.py and
selects it as the Command Script of the BRaaS-HPC-RenderEngine add-on, which
sends it to the server whenever it changes. The server
(templates/braas_hpc_scene.py) makes the new scene and replaces the current
one, so any nodes and links can be added, removed or changed.

The first line of the text is a header (JSON) with the hash of the code; the
server ignores a text that is not complete.

Some settings (SERVER_SETTINGS) are used only when the server starts.
restart_reasons() compares them with the script the server was started with
(known from the BRaaS-HPC-Interactive add-on).
"""

import ast
import functools
import hashlib
import json
import re
import textwrap
import time

import bpy
from bpy.props import BoolProperty, FloatProperty, IntProperty, PointerProperty

from . import mpi_codegen, utility
from .codegen import Code, node_function_version

OUTPUT_IDNAME = 'PYNARIOutputBRAASHPCNode'
SCENE_TEMPLATE = "braas_hpc_scene.py"
SCENE_MARK = "# braas-hpc-scene "  # as SceneServer.MARK of the template

# Node functions whose result is always made again (a new scene gets a frame of its own)
NOT_CACHED = ('make_frame',)

TIMER_INTERVAL = 0.5

# Settings of the output node that are used at the start of the server: key of the header -> label
SERVER_SETTINGS = {
    'library': "Library Name",
    'device': "Device Name",
    'port': "Port",
    'use_gpujpeg': "Use GPUJPEG",
    'mpi': "MPI (data parallel)",
}

# State of the automatic update: name of the tree -> (text, time when it was first seen)
_seen = {}
# Last message of a tree for the panel: name -> (message, is an error)
_messages = {}


##################################
# Code
##################################

def output_node(tree):
    """BRAAS HPC Output node of the tree; raises ValueError without it"""
    for node in tree.nodes:
        if node.bl_idname == OUTPUT_IDNAME:
            return node
    raise ValueError("The scene of a running server needs the BRAAS HPC Output node.")


def cache_code(node, functions):
    """Code that lets the node functions reuse the results of the current scene"""
    code = Code()
    code.line("# Nodes with unchanged inputs reuse their results (see SceneServer)")
    for function in functions:
        if function in NOT_CACHED:
            continue
        version = node_function_version(function)
        if mpi_codegen.enabled(node) and function in mpi_codegen.PARTITIONED_FUNCTIONS:
            version += f"-{node.mpi_geometry_split}"
        code.line(f"{function} = scene_server.cached({function!r}, {version!r}, {function})")
    return code


def server_settings(node):
    """Settings of the output node that are used at the start of the server (SERVER_SETTINGS)"""
    return {
        'library': node.lib_name,
        'device': node.dev_name,
        'port': int(node.get_port()),
        'use_gpujpeg': bool(node.use_gpujpeg),
        'mpi': mpi_codegen.enabled(node),
    }


def scene_header(tree, node, code_text):
    """Header of the scene (settings that the server compares)"""
    settings = tree.pynari_scene_update
    return {
        'sha256': hashlib.sha256(code_text.strip().encode('utf-8')).hexdigest(),
        'reload': settings.reload,
        'release_first': settings.release_first,
        **server_settings(node),
    }


def _scene(tree, node, body):
    """(header, code) of the scene whose nodes have the code body (tree.scene_code())"""
    code = Code()
    code.add('''
        import pynari
        import numpy as np
        ''')
    code.extend(tree.vtk_imports())
    code.line()
    code.line("# Functions of the nodes")
    code.line()
    code.extend(body.definitions())
    code.line()
    code.separator()
    if mpi_codegen.enabled(node):
        # mpi_data_parallel.py is in the script of the server and reads its global variable
        code.line(f"scene_server.globals['mpi_geometry_split'] = {utility.py_str(node.mpi_geometry_split)}")
        code.extend(mpi_codegen.wrapping_code(body.functions))
    code.extend(cache_code(node, body.functions))
    code.line()
    code.separator()
    code.extend(body)
    text = "\n".join(code) + "\n"
    return scene_header(tree, node, text), text


def scene_text(tree):
    """Text of <tree>_code_scene.py: the header and the code of the whole scene.
    Raises ValueError when the tree is not complete."""
    node = output_node(tree)
    header, code = _scene(tree, node, tree.scene_code(node))
    return f"{SCENE_MARK}{json.dumps(header)}\n{code}"


def server_code(tree, node, body):
    """Code of the scene in the script of the server: the SceneServer and the
    code of the nodes, which becomes its first scene"""
    header, _ = _scene(tree, node, body)
    code = Code()
    code.template(SCENE_TEMPLATE)
    code.line()
    code.line()
    code.line(f"scene_server = SceneServer(device{', mpi_comm' if mpi_codegen.enabled(node) else ''})")
    code.extend(cache_code(node, body.functions))
    code.line()
    code.separator()
    code.line(f"scene_server.begin(globals(), {header!r})")
    code.line()
    code.extend(body)
    code.line("scene_server.end()")
    code.line()
    code.separator()
    return code


##################################
# Restart of the server
##################################

def running_script():
    """Script of the server that BRaaS-HPC-Interactive runs now; None when none runs or it is not known"""
    session = getattr(bpy.types.Scene, 'raas_interactive_session', None)
    try:
        if session is not None and session.is_running():
            script = getattr(session, 'command_text', None)
            return script if script and 'import pynari' in script else None  # (not a hayStack command)
    except Exception:
        pass
    return None


@functools.lru_cache(maxsize=8)
def _script_header(script):
    """Header of the first scene in the script of a server ({}: the script cannot replace its scene)"""
    match = re.search(r"^scene_server\.begin\(globals\(\), (\{.*\})\)$", script, re.MULTILINE)
    try:
        return ast.literal_eval(match.group(1)) if match else {}
    except (ValueError, SyntaxError):
        return {}


def restart_reasons(node):
    """Why the server must be started again to use the settings of the output node; [] when it need not.

    The settings are compared with the script of the running server, or, when
    it was not started by BRaaS-HPC-Interactive, with the script generated last
    (<tree>_code_tree.py).
    """
    script = running_script()
    if script is None:
        block = bpy.data.texts.get(f"{node.id_data.name}_code_tree.py")
        if block is None:
            return []
        script = block.as_string()
    header = _script_header(script)
    if not header:
        return ["The script of the server cannot replace its scene (made by an older version of the add-on "
                "or for another output)"]
    settings = server_settings(node)
    return [f"{label}: {header[key]!r} -> {settings[key]!r}" for key, label in SERVER_SETTINGS.items()
            if key in header and header[key] != settings[key]]


def restart_info(node):
    """restart_reasons() for the MCP tools: {} when no restart is needed"""
    reasons = restart_reasons(node)
    if not reasons:
        return {}
    return {
        "server_restart_required": True,
        "restart_reasons": reasons,
        "restart_compared_with": "running server" if running_script() is not None else
                                 "script generated last (a server started by BRaaS-HPC-Interactive is not running)",
        "restart_note": "These settings are used only when the server starts. No tool can restart it: call apply, "
                        "then ask the user to start the server again in Blender (BRaaS-HPC-Interactive).",
    }


def draw_restart(layout, node, short=False):
    """Show that the server must be started again (nothing when it need not)"""
    reasons = restart_reasons(node)
    if not reasons:
        return
    if short:
        row = layout.row()
        row.alert = True
        row.label(text="Restart server", icon='ERROR')
        return
    box = layout.box()
    col = box.column(align=True)
    col.alert = True
    col.label(text="Restart server", icon='ERROR')
    for reason in reasons:
        for line in textwrap.wrap(reason, 42):
            col.label(text=line)
    col = box.column(align=True)
    if running_script() is None:
        col.label(text="(vs. the last generated script)")
    col.label(text="Generate Tree Code, then")
    col.label(text="start the server again")


##################################
# Apply
##################################

def scene_text_name(tree):
    return f"{tree.name}_code_scene.py"


def apply_scene(tree, context=None):
    """Write the scene of the tree into its text block and select it as the Command
    Script. Returns (name of the text block, whether the Command Script was set)."""
    return _send(tree, scene_text(tree), context or bpy.context)


def _send(tree, text, context):
    name = scene_text_name(tree)
    block = utility.write_text_block(name, text)
    engine = getattr(context.scene, "braas_hpc_renderengine", None)
    if engine is None:
        return name, False
    if engine.server_settings.command_script != block:
        engine.server_settings.command_script = block
    return name, True


def _is_command_script(block, context):
    engine = getattr(context.scene, "braas_hpc_renderengine", None)
    return engine is None or engine.server_settings.command_script == block


def scene_warnings(text):
    """Windows paths in the code of the scene (it runs on the Linux cluster)"""
    from . import base_nodes
    return base_nodes.path_warnings(utility.windows_paths(text))


def _set_message(tree, message, error=False):
    if _messages.get(tree.name) == (message, error):
        return
    _messages[tree.name] = (message, error)
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'NODE_EDITOR':
                area.tag_redraw()


def _auto_trees():
    return [tree for tree in bpy.data.node_groups
            if getattr(tree, 'pynari_scene_update', None) is not None and tree.pynari_scene_update.auto_apply]


def auto_apply_timer():
    """Apply the scene of the tree with Auto Apply when it did not change for the delay"""
    trees = _auto_trees()
    if not trees:
        _seen.clear()
        return None
    for tree in trees:
        try:
            text = scene_text(tree)
            seen = _seen.get(tree.name)
            if seen is None or seen[0] != text:
                _seen[tree.name] = (text, time.monotonic())
                continue
            block = bpy.data.texts.get(scene_text_name(tree))
            if block is not None and block.as_string() == text and _is_command_script(block, bpy.context):
                continue
            if time.monotonic() - seen[1] >= tree.pynari_scene_update.delay:
                _, sent = _send(tree, text, bpy.context)
                _set_message(tree, f"{'Sent' if sent else 'Written'} {time.strftime('%H:%M:%S')}")
        except Exception as e:
            # e.g. a link is missing while the tree is edited: the server keeps its scene
            _set_message(tree, str(e), error=True)
    return TIMER_INTERVAL


def _start_timer():
    if _auto_trees() and not bpy.app.timers.is_registered(auto_apply_timer):
        bpy.app.timers.register(auto_apply_timer, first_interval=TIMER_INTERVAL, persistent=True)


@bpy.app.handlers.persistent
def _load_post(*args):
    _seen.clear()
    _messages.clear()
    _start_timer()


##################################
# Properties, operators and panel
##################################

def _auto_apply_changed(self, context):
    if self.auto_apply:
        # There is one Command Script: one tree is applied automatically
        for tree in _auto_trees():
            if tree != self.id_data:
                tree.pynari_scene_update.auto_apply = False
    _start_timer()


class PYNARICOMPOSER_PG_scene_update(bpy.types.PropertyGroup):
    """Scene updates of a PYNARI Composer tree"""

    auto_apply: BoolProperty(  # type: ignore
        name="Auto Apply",
        description="Apply the scene automatically after the tree changed",
        default=False,
        update=_auto_apply_changed,
    )
    delay: FloatProperty(  # type: ignore
        name="Delay",
        description="Auto Apply waits until the tree has not changed for this time (seconds)",
        default=1.0,
        min=0.0,
        max=60.0,
    )
    release_first: BoolProperty(  # type: ignore
        name="Release Old Scene First",
        description="The server releases the objects of the current scene before it makes the new one. Needs less "
                    "(GPU) memory, but every object is made again (data files are not read again)",
        default=False,
    )
    # Increased by Reload Data: the server reads the data files again
    reload: IntProperty(default=0, options={'HIDDEN'})  # type: ignore


def _tree(context):
    space = context.space_data
    if space is None or space.type != 'NODE_EDITOR' or space.tree_type != 'PYNARIComposerNodeTree':
        return None
    return space.edit_tree


class PYNARICOMPOSER_OT_apply_scene(bpy.types.Operator):
    """Send the whole scene to the running BRaaS-HPC server, which replaces its scene by it
    (nodes and links can be added, removed and changed)"""
    bl_idname = "pynari_composer.apply_scene"
    bl_label = "Apply Scene"
    bl_options = {'REGISTER'}

    reload: BoolProperty(  # type: ignore
        name="Reload Data",
        description="Make the whole scene again and read all data files again",
        default=False,
        options={'SKIP_SAVE'},
    )

    @classmethod
    def poll(cls, context):
        return _tree(context) is not None

    def execute(self, context):
        tree = _tree(context)
        if self.reload:
            tree.pynari_scene_update.reload += 1
        try:
            name, sent = apply_scene(tree, context)
        except ValueError as e:
            _set_message(tree, str(e), error=True)
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        _set_message(tree, f"{'Sent' if sent else 'Written'} {time.strftime('%H:%M:%S')}")
        for warning in scene_warnings(bpy.data.texts[name].as_string()):
            self.report({'WARNING'}, warning)
        reasons = restart_reasons(output_node(tree))
        if reasons:
            self.report({'WARNING'}, f"Server restart needed: {'; '.join(reasons)}")
        if sent:
            self.report({'INFO'}, f"Scene '{name}' is the Command Script of BRaaS-HPC-RenderEngine; the running "
                                  "server gets it now, its messages are in command.log of the job")
        else:
            self.report({'WARNING'}, f"Scene written into the text block '{name}'. BRaaS-HPC-RenderEngine is not "
                                     "enabled: the scene was not sent")
        return {'FINISHED'}


class PYNARICOMPOSER_PT_scene_update(bpy.types.Panel):
    """Update of the scene of the running BRaaS-HPC server"""
    bl_label = "Running Server"
    bl_idname = "PYNARICOMPOSER_PT_scene_update"
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "PYNARI"

    @classmethod
    def poll(cls, context):
        tree = _tree(context)
        return tree is not None and any(node.bl_idname == OUTPUT_IDNAME for node in tree.nodes)

    def draw(self, context):
        layout = self.layout
        tree = _tree(context)
        settings = tree.pynari_scene_update
        col = layout.column(align=True)
        col.operator(PYNARICOMPOSER_OT_apply_scene.bl_idname, icon='PLAY')
        col.operator(PYNARICOMPOSER_OT_apply_scene.bl_idname, text="Reload Data", icon='FILE_REFRESH').reload = True
        row = layout.row()
        row.prop(settings, "auto_apply")
        sub = row.row()
        sub.active = settings.auto_apply
        sub.prop(settings, "delay")
        layout.prop(settings, "release_first")
        draw_restart(layout, output_node(tree))
        message, error = _messages.get(tree.name, ("", False))
        if message:
            layout.label(text=message, icon='ERROR' if error else 'CHECKMARK')


##################################
# Registration
##################################

classes = (
    PYNARICOMPOSER_PG_scene_update,
    PYNARICOMPOSER_OT_apply_scene,
    PYNARICOMPOSER_PT_scene_update,
)


def register():
    """Register after base_nodes (adds a property to its tree)"""
    from . import base_nodes
    for cls in classes:
        bpy.utils.register_class(cls)
    base_nodes.PYNARIComposerNodeTree.pynari_scene_update = PointerProperty(
        type=PYNARICOMPOSER_PG_scene_update, name="Scene Update")
    bpy.app.handlers.load_post.append(_load_post)


def unregister():
    from . import base_nodes
    if _load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_load_post)
    if bpy.app.timers.is_registered(auto_apply_timer):
        bpy.app.timers.unregister(auto_apply_timer)
    _seen.clear()
    _messages.clear()
    try:
        del base_nodes.PYNARIComposerNodeTree.pynari_scene_update
    except AttributeError:
        pass
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
