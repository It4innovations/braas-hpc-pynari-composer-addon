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

"""BRaaS-HPC PYNARI Composer: node editor that composes PYNARI (Python ANARI) scenes.

The node tree is translated into a stand-alone Python script (pynari, numpy and
optionally vtk/pyvista/...) that is run outside Blender, locally or on an HPC
cluster. Blender itself does not need pynari or vtk installed.

Modules:
    pynari_pref - add-on preferences (remote access switch, pynari installation)
    pynari_install - installation of pynari with Barney on a cluster (user interface)
    pynari_build   - its remote commands; the build scripts are in scripts/<cluster>
    base_nodes  - node tree, sockets, PYNARI nodes, operators and panels
    bvtk_nodes  - VTK editor (PYNARI VTK node tree) and VTK nodes generated from
                  the BVtkNodes project (core + gen_VTK*, see generators/bvtk_nodes)
    vtk_tree    - VTK Tree node: uses a VTK tree inside a PYNARI Composer tree
    scene_update - replaces the scene of a running BRaaS-HPC server (Apply Scene)
    utility     - helpers for generating valid Python identifiers/literals
"""

bl_info = {
    "name": "BRaaS-HPC-PYNARIComposer",
    "author": "Milan Jaros, Petr Strakos, Lubomir Riha",
    "description": "Node editor that composes PYNARI (ANARI) scenes and generates Python code",
    "blender": (5, 2, 0),
    "version": (5, 2, 1),
    "location": "Node Editor > PYNARI Composer",
    "warning": "",
    "category": "Render"
}
#####################################################################################################################

def register():
    from . import pynari_pref
    from . import base_nodes
    from .bvtk_nodes import core as BVTK_Node
    from . import vtk_tree
    from . import mcp_server
    from . import node_layout
    from . import python_modules
    from . import pynari_install
    from . import scene_update

    mcp_server.register_settings()  # type of the MCP settings in the preferences
    pynari_install.register_settings()
    pynari_pref.register()
    base_nodes.register()
    BVTK_Node.register()
    vtk_tree.register()
    python_modules.register()  # after base_nodes (properties of its tree and script nodes)
    pynari_install.register()
    scene_update.register()
    node_layout.register()
    mcp_server.register()


def unregister():
    from . import pynari_pref
    from . import base_nodes
    from .bvtk_nodes import core as BVTK_Node
    from . import vtk_tree
    from . import mcp_server
    from . import node_layout
    from . import python_modules
    from . import pynari_install
    from . import scene_update

    # Unregister in reverse order of registration; a failing part does not
    # keep the others registered (that would make enabling fail again).
    # mcp_server.unregister() also stops the MCP server.
    for module in (mcp_server, node_layout, scene_update, pynari_install, python_modules, vtk_tree, BVTK_Node, base_nodes, pynari_pref):
        try:
            module.unregister()
        except Exception as e:
            print(f"braas_hpc_pynari_composer: unregister {module.__name__}: {e}")
    for module in (pynari_install, mcp_server):
        try:
            module.unregister_settings()
        except Exception as e:
            print(f"braas_hpc_pynari_composer: unregister settings of {module.__name__}: {e}")
