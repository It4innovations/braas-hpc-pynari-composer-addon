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

"""Add-on preferences of the PYNARI Composer (remote access switch, pynari
installation on a cluster, MCP server).

The add-on needs no Python package inside Blender: pynari and the other modules
of the generated script are used where the script runs (see python_modules.py
for the modules and pynari_install.py for pynari on the cluster)."""

import bpy

# Module name of the add-on as Blender registered it ('braas_hpc_pynari_composer' as a
# legacy add-on, 'bl_ext.<repo>.braas_hpc_pynari_composer' when installed as an extension).
ADDON_NAME = __package__ or 'braas_hpc_pynari_composer'

from . import mcp_server  # MCP server settings (PYNARIMCPSettings, registered before the preferences)
from . import pynari_install  # settings of the pynari installation (PYNARICOMPOSER_PG_install, registered before)

class PYNARIComposerPreferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_NAME

    braas_hpc_pynari_composer_remote: bpy.props.BoolProperty(
        name="Enable Remote Access",
        description="Enable remote file access via SSH",
        default=False
    )  # type: ignore

    mcp: bpy.props.PointerProperty(type=mcp_server.PYNARIMCPSettings)  # type: ignore

    pynari_install: bpy.props.PointerProperty(type=pynari_install.PYNARICOMPOSER_PG_install)  # type: ignore

    def draw(self, context):
        layout = self.layout

        # pynari with Barney (and Visionaray) on a cluster
        body = _section(layout, "pynari_composer_install", "pynari on the Cluster", 'IMPORT')
        if body is not None:
            pynari_install.draw_settings(body, context, width=100)
            body.label(text="Clusters, logins and paths are set in the BRaaS-HPC add-on", icon='INFO')

        # Remote files through SSH
        body = _section(layout, "pynari_composer_remote", "Remote Access", 'NETWORK_DRIVE', default_closed=True)
        if body is not None:
            col = body.column()
            col.use_property_split = True
            col.use_property_decorate = False
            col.prop(self, "braas_hpc_pynari_composer_remote")
            body.label(text="Data paths of the nodes on the cluster are read through SSH (BRaaS-HPC login)", icon='INFO')

        # MCP server (LLM control)
        body = _section(layout, "pynari_composer_mcp", "MCP Server (LLM control, localhost only)", 'CONSOLE',
                        default_closed=True)
        if body is not None:
            mcp_server.draw_preferences(self, body)


def _section(layout, idname, title, icon='NONE', default_closed=False):
    """A collapsible section of the preferences; returns its layout, None when closed."""
    if hasattr(layout, 'panel'):
        header, body = layout.panel(idname, default_closed=default_closed)
        header.label(text=title, icon=icon)
        return body
    box = layout.box()
    box.label(text=title, icon=icon)
    return box


def ctx_preferences():
    try:
        return bpy.context.preferences
    except AttributeError:
        return bpy.context.user_preferences

def preferences() -> PYNARIComposerPreferences:
    return ctx_preferences().addons[ADDON_NAME].preferences

def register():
    bpy.utils.register_class(PYNARIComposerPreferences)

def unregister():
    bpy.utils.unregister_class(PYNARIComposerPreferences)
