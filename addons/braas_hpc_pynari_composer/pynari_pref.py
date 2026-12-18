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

        # Remote access settings
        boxR = layout.box()
        boxR.label(text='Remote Access (Required BRaaS-HPC addon):')
        boxR.prop(self, "braas_hpc_pynari_composer_remote")

        # pynari with Barney on a cluster
        boxI = layout.box()
        boxI.label(text='pynari on the Cluster (Required BRaaS-HPC addon):')
        pynari_install.draw_settings(boxI, context, width=100)

        # MCP server (LLM control)
        mcp_server.draw_preferences(self, layout)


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
