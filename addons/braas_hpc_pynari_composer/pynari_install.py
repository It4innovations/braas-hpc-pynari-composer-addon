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
"""Installation of pynari with Barney on a cluster (sidebar PYNARI > pynari on the
Cluster and the add-on preferences).

The cluster is one of the presets of the BRaaS-HPC add-on, the install directory
is set for each preset. Install starts the super build script of the cluster on
its login node (pynari_build.py); the state, the stage and the errors of the
build are read from the cluster: by a timer while a build runs, and by Check
Installation.
"""

import textwrap
import zlib

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, StringProperty

from . import pynari_build as pb
from . import utility

NO_PRESET = 'NONE'
POLL_INTERVAL = 20.0  # seconds between the status commands while a build runs

# State of this Blender session: preset key -> (pynari_build.Status, install directory)
_states = {}
_poll = {"key": None, "message": ""}
_preset_items = []  # Blender needs a reference to the strings of a dynamic enum


##################################
# Cluster presets of BRaaS-HPC
##################################

def preset_key(preset):
    """Name of a preset that does not depend on its position in the list"""
    return "|".join((preset.cluster_name, preset.allocation_name, preset.raas_da_username))


def _presets():
    """(index, preset) of the enabled cluster presets of BRaaS-HPC"""
    from .base_nodes import _braas_hpc
    try:
        presets = _braas_hpc().raas_pref.preferences().cluster_presets
    except (ImportError, AttributeError, KeyError):
        return []
    return [(i, p) for i, p in enumerate(presets) if p.is_enabled]


def _preset_enum_items(self, context):
    # number 0 is the value of a new setting: the cluster has to be selected
    items = [(NO_PRESET, "Select a cluster", "Clusters are the enabled presets of the BRaaS-HPC add-on", 0)]
    keys = set()
    for _, preset in _presets():
        key = preset_key(preset)
        if key in keys:
            continue
        keys.add(key)
        details = ", ".join(v for v in (preset.allocation_name, preset.raas_da_username) if v)
        name = preset.cluster_name + (f" ({details})" if details else "")
        description = f"Project Dir: {preset.working_dir or 'not set'}"
        if not pb.is_supported(preset.cluster_name):
            name += " - not available yet"
        # the number is stored in the preferences: it must not change with the order of the presets
        items.append((key, name, description, zlib.crc32(key.encode("utf-8")) & 0x7fffffff))
    _preset_items[:] = items
    return _preset_items


def preset_target(context, key):
    """ClusterTarget of the preset with the key; raises ValueError"""
    from . import python_modules
    presets = _presets()
    for index, preset in presets:
        if preset_key(preset) == key:
            return python_modules.cluster_target(context, index)
    raise ValueError("Select a cluster" if presets else
                     "No cluster: enable the BRaaS-HPC add-on and add a cluster preset in its preferences")


##################################
# Settings (add-on preferences)
##################################

def _changed(self, context):
    context.preferences.is_dirty = True


class PYNARICOMPOSER_PG_install_dir(bpy.types.PropertyGroup):
    """Install directory of one cluster preset (name: preset_key())"""
    path: StringProperty(name="Install Directory")  # type: ignore


def _get_path(self):
    entry = self.directories.get(self.preset)
    return entry.path if entry is not None else ""


def _set_path(self, value):
    if self.preset in ("", NO_PRESET):
        return
    entry = self.directories.get(self.preset)
    if entry is None:
        entry = self.directories.add()
        entry.name = self.preset
    entry.path = value.strip().replace("\\", "/")


class PYNARICOMPOSER_PG_install(bpy.types.PropertyGroup):
    """Settings of the pynari installation (part of the add-on preferences)"""

    preset: EnumProperty(  # type: ignore
        name="Cluster",
        description="Cluster preset of the BRaaS-HPC add-on: where pynari is installed",
        items=_preset_enum_items,
        update=_changed,
    )
    directories: CollectionProperty(type=PYNARICOMPOSER_PG_install_dir)  # type: ignore
    path: StringProperty(  # type: ignore
        name="Install Directory",
        description="Directory on the selected cluster for pynari, Barney and env.sh (about 1.5 GB), not in the "
                    "home directory. Empty: braas-hpc-interactive-sw next to the BRaaS-HPC-Interactive scripts, "
                    "or in <Project Dir of the preset>/<user> when the scripts are in the home directory",
        get=_get_path,
        set=_set_path,
        update=_changed,
    )


def settings():
    from . import pynari_pref
    return pynari_pref.preferences().pynari_install


def default_dir(target):
    return pb.default_install_dir(target.project_dir, target.user_dir, target.interactive_dir)


def install_dir(target):
    """Install directory of a ClusterTarget: the setting, else the default"""
    try:
        entry = settings().directories.get(preset_key(target.preset))
    except (AttributeError, KeyError):
        entry = None
    return (entry.path if entry is not None else "") or default_dir(target)


def server_note(target, directory):
    """Why the pynari server of BRaaS-HPC-Interactive does not find the directory ('' when it does)"""
    if not target.interactive_dir:
        return ""
    if pb.server_dir(target.interactive_dir):
        return ""  # it is there, or the link is made there
    return (f"The pynari server does not find this directory: its scripts are in {target.interactive_dir}. "
            f"Set the Interactive Scripts Path of this cluster preset (BRaaS-HPC-Interactive) to "
            f"{directory.rsplit('/', 1)[0]}/braas-hpc-interactive "
            f"and install its scripts again")


##################################
# State of the installation
##################################

def _redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type in {'NODE_EDITOR', 'PREFERENCES'}:
                area.tag_redraw()


def log_name(target):
    return f"pynari_install_{target.preset.cluster_name.lower()}.log"


def _store(target, directory, status):
    """Keep the status for the panel and write the log into a text block"""
    _states[preset_key(target.preset)] = (status, directory)
    lines = [f"pynari: {target.server}:{directory}", f"Result: {pb.status_message(status)}"]
    if status.errors:
        lines += ["", "Errors:"] + ["  " + e for e in status.errors]
    utility.write_text_block(log_name(target), "\n".join(lines + ["", status.log, ""]))
    _redraw()


def read_status(target, directory):
    status = pb.parse_status(target.run(pb.build_status_command(directory)))
    _store(target, directory, status)
    return status


def _connected(target):
    """False when the status command would open a login dialog (password, one-time code)"""
    library = target.preset.raas_ssh_library
    if library not in {'PARAMIKO', 'ASYNCSSH'}:
        return True  # system ssh never asks
    return bpy.context.scene.raas_session.is_alive(target.server, library)


def _popup(title, lines, icon):
    def draw(self, context):
        for line in lines:
            self.layout.label(text=line)
    try:
        bpy.context.window_manager.popup_menu(draw, title=title, icon=icon)
    except Exception as e:  # no window (background mode)
        print(f"PYNARI Composer: {title}: {e}")


def _poll_timer():
    """Reads the status of the running build; ends with the build"""
    key = _poll["key"]
    if key is None:
        return None
    try:
        target = preset_target(bpy.context, key)
        directory = _states[key][1]
        if not _connected(target):
            raise ValueError("the SSH connection is closed")
        status = read_status(target, directory)
    except Exception as e:
        _poll.update(key=None, message=f"The state is not updated: {e}")
        _redraw()
        return None
    if status.state == "running":
        return POLL_INTERVAL
    _poll.update(key=None, message="")
    cluster = target.preset.cluster_name
    if status.state in ("done", "installed"):
        _popup(f"pynari on {cluster}: {pb.status_message(status)}", [directory], 'CHECKMARK')
    else:
        _popup(f"pynari on {cluster}: {pb.status_message(status)}",
               [e[:150] for e in status.errors] + [f"Log: text block '{log_name(target)}'"], 'ERROR')
    return None


def _start_polling(key):
    _poll.update(key=key, message="")
    if not bpy.app.timers.is_registered(_poll_timer):
        bpy.app.timers.register(_poll_timer, first_interval=POLL_INTERVAL / 2)


def _report(operator, target, status):
    """Report the status; the state 'running' starts the timer"""
    cluster = target.preset.cluster_name
    text = f"pynari on {cluster}: {pb.status_message(status)}"
    if status.state == "running":
        _start_polling(preset_key(target.preset))
    elif _poll["key"] == preset_key(target.preset):
        _poll["key"] = None
    if status.state in ("running", "done", "installed"):
        operator.report({'INFO'}, text)
        return {'FINISHED'}
    if status.state == "none":
        operator.report({'WARNING'}, text)
        return {'FINISHED'}
    if status.errors:
        text += ": " + status.errors[0]
    operator.report({'ERROR'}, text + f" (log in text block '{log_name(target)}')")
    return {'CANCELLED'}


##################################
# Operators
##################################

class InstallPlan:
    """What the installation does (shown in the confirmation dialog)"""
    def __init__(self, context):
        self.target = preset_target(context, settings().preset)
        self.cluster = self.target.preset.cluster_name
        self.script = pb.script_path(self.cluster)  # ValueError when the cluster is not supported
        self.directory = pb.check_install_dir(install_dir(self.target))
        link = pb.server_dir(self.target.interactive_dir)
        self.link = link if link != self.directory else ""
        self.note = server_note(self.target, self.directory)

    def command(self, update, clean):
        return pb.build_install_command(self.cluster, self.directory, self.link, update, clean)


def _wait_cursor(context, function):
    window = context.window
    if window is not None:
        window.cursor_set('WAIT')
    try:
        return function()
    finally:
        if window is not None:
            window.cursor_set('DEFAULT')


class PYNARICOMPOSER_OT_install_pynari(bpy.types.Operator):
    """Download and build pynari with Barney on the selected cluster (login node). The cluster and
    the directory are confirmed in a dialog first; the build runs in the background"""
    bl_idname = "pynari_composer.install_pynari"
    bl_label = "Install pynari"
    bl_options = {'REGISTER'}

    update_sources: BoolProperty(  # type: ignore
        name="Update Sources",
        description="Download the newest versions of the sources that are already on the cluster",
        default=True,
        options={'SKIP_SAVE'},
    )
    clean: BoolProperty(  # type: ignore
        name="Clean Build",
        description="Compile everything again, e.g. after the modules of the cluster changed",
        default=False,
        options={'SKIP_SAVE'},
    )

    def invoke(self, context, event):
        try:
            self._plan = InstallPlan(context)
        except ValueError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(
            self, width=600, title="Install pynari on the Cluster", confirm_text="Install")

    def draw(self, context):
        layout = self.layout
        plan = self._plan
        col = layout.column(align=True)
        col.label(text=f"Cluster: {plan.cluster}  ({plan.target.server})", icon='NETWORK_DRIVE')
        col.label(text=f"Directory: {plan.directory}", icon='FILE_FOLDER')
        if plan.link:
            col.label(text=f"Link for the pynari server: {plan.link}", icon='LINKED')
        layout.label(text="ANARI-SDK, Barney, pynari and the BRaaS-HPC RenderEngine library are downloaded "
                          "from GitHub and built", icon='IMPORT')
        _wrapped(layout, plan.note, 'ERROR', 90)
        layout.prop(self, "update_sources")
        layout.prop(self, "clean")
        layout.label(text="Runs in the background on the login node (some minutes).", icon='TIME')

    def execute(self, context):
        # Never without the confirmation dialog (e.g. from a script or the MCP server)
        plan = getattr(self, '_plan', None)
        if not self.options.is_invoke or plan is None:
            self.report({'ERROR'}, "Install pynari must be confirmed in its dialog (run it from the UI)")
            return {'CANCELLED'}

        def run():
            status = pb.parse_status(plan.target.run(plan.command(self.update_sources, self.clean)))
            if status.state == "refused" and "already running" in status.log:
                return read_status(plan.target, plan.directory)
            _store(plan.target, plan.directory, status)
            return status
        try:
            status = _wait_cursor(context, run)
        except Exception as e:
            self.report({'ERROR'}, f"Install pynari: {e}")
            return {'CANCELLED'}
        return _report(self, plan.target, status)


class PYNARICOMPOSER_OT_check_pynari(bpy.types.Operator):
    """Read the state of the pynari installation from the selected cluster (changes nothing on the cluster)"""
    bl_idname = "pynari_composer.check_pynari"
    bl_label = "Check Installation"
    bl_options = {'REGISTER'}

    def execute(self, context):
        try:
            target = preset_target(context, settings().preset)
            directory = pb.check_install_dir(install_dir(target))
            status = _wait_cursor(context, lambda: read_status(target, directory))
        except Exception as e:
            self.report({'ERROR'}, f"Check Installation: {e}")
            return {'CANCELLED'}
        return _report(self, target, status)


##################################
# User interface
##################################

def _wrapped(layout, text, icon='NONE', width=60):
    if not text:
        return
    col = layout.column(align=True)
    for i, line in enumerate(textwrap.wrap(text, width, break_long_words=True)):
        col.label(text=line, icon=icon if i == 0 else 'BLANK1')


_STATE_ICONS = {"done": 'CHECKMARK', "installed": 'CHECKMARK', "running": 'TIME', "none": 'INFO'}


def _draw_state(layout, target, key, directory, width):
    status, checked_dir = _states.get(key, (None, ""))
    if status is None or checked_dir != directory:
        layout.label(text="State: not checked", icon='QUESTION')
        return
    icon = _STATE_ICONS.get(status.state, 'ERROR')
    box = layout.box()
    col = box.column(align=True)
    col.alert = icon == 'ERROR'
    message = pb.status_message(status)
    _wrapped(col, message[0].upper() + message[1:], icon, width)
    if status.time:
        col.label(text=status.time.replace("T", " "), icon='BLANK1')
    for error in status.errors[:4]:
        _wrapped(col, error[:3 * width], 'DOT', width)
    if icon == 'ERROR':
        box.label(text=f"Log: text block '{log_name(target)}'", icon='TEXT')
    if _poll["message"]:
        _wrapped(box, _poll["message"], 'INFO', width)


def draw_settings(layout, context, width=60):
    """Cluster, install directory, state and buttons (sidebar and preferences)"""
    prefs = settings()
    layout.prop(prefs, "preset")
    try:
        target = preset_target(context, prefs.preset)
    except ValueError as e:
        _wrapped(layout, str(e), 'ERROR', width)
        return
    cluster = target.preset.cluster_name
    if not pb.is_supported(cluster):
        _wrapped(layout, f"pynari cannot be installed on {cluster} yet (available: {', '.join(pb.CLUSTER_SCRIPTS)})",
                 'ERROR', width)
        return
    layout.prop(prefs, "path")
    directory = install_dir(target)
    if not prefs.path:
        _wrapped(layout, f"Default: {directory}" if directory else
                 "Set the directory, or the Project Dir of the BRaaS-HPC preset", 'INFO' if directory else 'ERROR', width)
    try:
        directory = pb.check_install_dir(directory)
    except ValueError as e:
        if directory:
            _wrapped(layout, str(e), 'ERROR', width)
        return
    _wrapped(layout, server_note(target, directory), 'ERROR', width)
    _draw_state(layout, target, prefs.preset, directory, width)
    row = layout.row(align=True)
    row.operator(PYNARICOMPOSER_OT_install_pynari.bl_idname, icon='IMPORT')
    row.operator(PYNARICOMPOSER_OT_check_pynari.bl_idname, icon='FILE_REFRESH')


class PYNARICOMPOSER_PT_install_pynari(bpy.types.Panel):
    """Installation of pynari with Barney on a cluster"""
    bl_label = "pynari on the Cluster"
    bl_idname = "PYNARICOMPOSER_PT_install_pynari"
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "PYNARI"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return space is not None and space.type == 'NODE_EDITOR' and space.tree_type == 'PYNARIComposerNodeTree'

    def draw(self, context):
        draw_settings(self.layout, context, width=max(30, int(context.region.width / 8)))


##################################
# Registration
##################################

classes = (
    PYNARICOMPOSER_OT_install_pynari,
    PYNARICOMPOSER_OT_check_pynari,
    PYNARICOMPOSER_PT_install_pynari,
)


def register_settings():
    """Types of the settings: before the add-on preferences, which use them"""
    bpy.utils.register_class(PYNARICOMPOSER_PG_install_dir)
    bpy.utils.register_class(PYNARICOMPOSER_PG_install)


def unregister_settings():
    bpy.utils.unregister_class(PYNARICOMPOSER_PG_install)
    bpy.utils.unregister_class(PYNARICOMPOSER_PG_install_dir)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    _poll["key"] = None
    if bpy.app.timers.is_registered(_poll_timer):
        bpy.app.timers.unregister(_poll_timer)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
