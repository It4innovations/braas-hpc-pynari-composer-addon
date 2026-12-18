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
"""Python modules of the generated script: requirements of the nodes and their
installation on the cluster (sidebar PYNARI > Python Modules).

Requirements of a node (see python_requirements.make_requirement()):
    - class attribute python_requirements, e.g.
          python_requirements = ("vtk>=9", ("scikit-image", "skimage"))
      (a tuple (spec, module, False) is only checked: a module of the
      cluster environment, pip must not replace it),
    - else NODE_REQUIREMENTS[bl_idname] (the nodes of base_nodes.py),
    - a method get_python_requirements() for requirements that depend on
      the node settings,
    - the property 'Python Requirements' of the script nodes (text),
    - the Extra Requirements of the tree (PYNARICOMPOSER_PG_python_modules).
Only the nodes the script uses (linked to the output node) count.

When the tree code is generated, the script starts with the venv and the
check of the modules (python_requirements.script_preamble()) and the text
block <tree>_requirements.txt is written next to <tree>_code_tree.py.

Install (PYNARICOMPOSER_OT_install_python_modules) runs pip on the login node
of the cluster of the active BRaaS-HPC cluster preset (its SSH connection)
into a venv made with --system-site-packages, after the confirmation of the
packages and the path in a dialog. The default venv is
<preset Project Dir>/<working group or user name>/pynari-venv.

Containers (LUMI): many packages in a venv on Lustre make Python start slowly
on many nodes. LUMI recommends lumi-container-wrapper / cotainr for large
environments; they are not used by the add-on, because the container has its
own Python (the job script would have to run the script with its bin/python3)
and pynari of the cluster environment must be visible inside it. By hand:
    module load LUMI lumi-container-wrapper
    pip-containerize new --prefix <dir> <tree>_requirements.txt
then put <dir>/bin first in PATH in the job script (or use the venv: the
default, fine for a few packages such as vtk, pyvista, scikit-image).
"""

import bpy
from bpy.props import BoolProperty, PointerProperty, StringProperty

from . import python_requirements as pr
from . import utility

Requirement = pr.Requirement

# Always used by the script; from the cluster environment (never installed)
BASE_REQUIREMENTS = (
    Requirement("pynari", "pynari", False),
    Requirement("numpy", "numpy", False),
)

VTK_REQUIREMENT = ("vtk>=9", "vtk")

# Requirements of the nodes of base_nodes.py (a class attribute
# python_requirements of a node class takes precedence)
NODE_REQUIREMENTS = {
    'PYNARIReadPyVistaPolyDataNode': ("pyvista",),
    'PYNARIReadPyVistaUnstructuredDataNode': ("pyvista",),
    'PYNARIReadPyVistaVolumeDataNode': ("pyvista",),
    'PYNARIReadCZIVolumeDataNode': ("czifile",),
    'PYNARIReadSKImageVolumeDataNode': (("scikit-image", "skimage"),),
    'PYNARIReadPILVolumeDataNode': (("pillow", "PIL"),),
    'PYNARIReadSimpleITKVolumeDataNode': ("SimpleITK",),
    # The OpenVDB Python bindings are not on PyPI for every platform: checked only
    'PYNARIReadOpenVDBVolumeDataNode': (("openvdb", "openvdb", False),),
    'PYNARIOutputPILImageNode': (("pillow", "PIL"),),
    'PYNARIOutputBRAASHPCNode': (("braas_hpc_renderengine_dll", "braas_hpc_renderengine_dll", False),),
    'PYNARIVTKTreeNode': (VTK_REQUIREMENT,),
}

# Script nodes get the property 'Python Requirements' (SCRIPT_REQUIREMENTS_PROP)
SCRIPT_NODE_IDNAMES = ('PYNARIObjectScriptNode', 'PYNARINumpyArrayScriptNode')
SCRIPT_REQUIREMENTS_PROP = "pynari_requirements"

OUTPUT_NODE_IDNAMES = ('PYNARIOutputPILImageNode', 'PYNARIOutputBRAASHPCNode')


##################################
# Requirements of a tree
##################################

def node_requirements(node):
    """Requirements of one node"""
    declared = getattr(type(node), 'python_requirements', None)
    if declared is None:
        declared = NODE_REQUIREMENTS.get(node.bl_idname, ())
    if isinstance(declared, (str, Requirement)):
        declared = (declared,)
    reqs = [pr.make_requirement(d) for d in declared]
    if node.bl_idname.startswith('VTK'):
        reqs.append(pr.make_requirement(VTK_REQUIREMENT))
    get = getattr(node, 'get_python_requirements', None)
    if callable(get):
        reqs += [pr.make_requirement(d) for d in get()]
    if getattr(node, 'use_mpi', False):
        # mpi4py must be built with the MPI of the cluster: checked only
        reqs.append(Requirement("mpi4py", "mpi4py", False))
    text = getattr(node, SCRIPT_REQUIREMENTS_PROP, "")
    if text:
        try:
            reqs += pr.parse_requirements(text)
        except ValueError as e:
            raise ValueError(f"Node '{node.name}': {e}")
    return reqs


def used_nodes(tree):
    """Nodes the generated script uses: the output node and the nodes linked
    to it (reroutes skipped, muted ones left out); all nodes when the tree
    has no output node"""
    output = next((n for n in tree.nodes if n.bl_idname in OUTPUT_NODE_IDNAMES), None)
    if output is None:
        return [n for n in tree.nodes if not n.mute]
    seen, order, stack = set(), [], [output]
    while stack:
        node = stack.pop()
        if node.name in seen:
            continue
        seen.add(node.name)
        order.append(node)
        for socket in node.inputs:
            for from_node, _ in utility.link_sources(socket):
                if not from_node.mute:
                    stack.append(from_node)
    return order


def tree_requirements(tree):
    """Requirements of the script of a tree (merged, base requirements last).
    Raises ValueError for invalid requirements."""
    reqs = []
    for node in used_nodes(tree):
        reqs += node_requirements(node)
    # The script imports vtk when the tree has any VTK node (base_nodes.generate_python_code)
    if any(n.bl_idname.startswith('VTK') or n.bl_idname == 'PYNARIVTKTreeNode' for n in tree.nodes):
        reqs.append(pr.make_requirement(VTK_REQUIREMENT))
    settings = getattr(tree, 'pynari_python_modules', None)
    if settings is not None and settings.extra_requirements.strip():
        try:
            reqs += pr.parse_requirements(settings.extra_requirements)
        except ValueError as e:
            raise ValueError(f"Extra Requirements: {e}")
    return pr.merge_requirements(reqs + list(BASE_REQUIREMENTS))


##################################
# BRaaS-HPC cluster preset
##################################

class ClusterTarget:
    """Login node, preset and paths of the installation"""
    def __init__(self, braas_hpc, preset, server, user_dir, interactive_dir):
        self.braas_hpc = braas_hpc
        self.preset = preset
        self.server = server
        self.user_dir = user_dir
        self.interactive_dir = interactive_dir

    @property
    def project_dir(self):
        return str(getattr(self.preset, 'working_dir', '') or '')

    def default_venv(self):
        return pr.default_venv_path(self.project_dir, self.user_dir)

    def pynari_dir(self):
        """Install directory of pynari of this preset ('' when not known)"""
        from . import pynari_install
        return pynari_install.install_dir(self)

    def search_dirs(self):
        """Directories with braas-hpc-interactive-sw (see run_pynari_server_*.sh)"""
        dirs = []
        if self.interactive_dir:
            parent = self.interactive_dir.rstrip('/').rsplit('/', 1)[0]
            if parent:
                dirs.append(parent)
        if self.project_dir:
            dirs.append(self.project_dir.rstrip('/') + ('/' + self.user_dir if self.user_dir else ''))
            dirs.append(self.project_dir)
        return dirs

    def run(self, command):
        """Run a command on the login node (BRaaS-HPC SSH connection of the preset)"""
        return self.braas_hpc.raas_connection.ssh_command_sync(self.server, command, self.preset)


def _addon_module(name):
    import sys
    for module_name, module in list(sys.modules.items()):
        if module_name == name or module_name.endswith('.' + name):
            return module
    return None


def cluster_target(context, index=None):
    """ClusterTarget of a BRaaS-HPC cluster preset (index in the preferences of
    BRaaS-HPC, default: the active one); raises ValueError"""
    from .base_nodes import _braas_hpc
    try:
        braas_hpc = _braas_hpc()
    except ImportError:
        raise ValueError("The BRaaS-HPC add-on is not enabled (it provides the SSH connection to the cluster)")
    try:
        prefs = braas_hpc.raas_pref.preferences()
        if index is None:
            index = context.scene.raas_cluster_presets_index
        preset = prefs.cluster_presets[index]
    except (AttributeError, IndexError, KeyError):
        raise ValueError("No BRaaS-HPC cluster preset selected")
    cluster = preset.cluster_name.upper()
    functions = getattr(context.scene, 'raas_config_functions', None)
    if functions is not None and hasattr(functions, 'call_get_server_from_type'):
        server = functions.call_get_server_from_type(cluster)
    else:
        server = braas_hpc.raas_config.GetServerFromType(cluster)
    if not server:
        raise ValueError(f"Unknown login node of the cluster {preset.cluster_name}")
    # Same user directory as BRaaS-HPC jobs (raas_connection.get_project_group(), without changing the preferences)
    user_dir = str(getattr(prefs, 'raas_project_group', '') or preset.raas_da_username or '')
    interactive = _addon_module('braas_hpc_interactive')
    interactive_dir = ''
    if interactive is not None:
        try:
            interactive_pref = interactive.raas_pref
            if hasattr(interactive_pref, 'scripts_path_for_preset'):
                # the scripts directory of this cluster preset (else the common one)
                interactive_dir = interactive_pref.scripts_path_for_preset(preset)
            else:
                interactive_dir = interactive_pref.preferences().raas_interactive_scripts_remote_path
        except Exception:
            interactive_dir = ''
    return ClusterTarget(braas_hpc, preset, server, user_dir, interactive_dir)


def venv_path(tree, context=None, target=None):
    """Remote venv of a tree: the venv path of its settings, else the default
    of the cluster preset; '' when not known"""
    settings = getattr(tree, 'pynari_python_modules', None)
    if settings is not None and settings.venv_path.strip():
        # remote (Linux) path: '/' also when typed with '\\' (as check_remote_path())
        return settings.venv_path.strip().replace("\\", "/")
    if target is None:
        try:
            target = cluster_target(context or bpy.context)
        except Exception:
            return ''
    return target.default_venv()


##################################
# Generated script
##################################

def script_preamble(tree):
    """Lines at the start of the generated script (venv + check of the modules)"""
    settings = getattr(tree, 'pynari_python_modules', None)
    if settings is not None and not settings.check_modules:
        return []
    venv = venv_path(tree) if settings is None or settings.use_venv else ''
    return pr.script_preamble(venv, tree_requirements(tree))


def requirements_text_name(tree):
    return f"{tree.name}_requirements.txt"


def write_requirements_text(tree):
    """Write the text block <tree>_requirements.txt (next to <tree>_code_tree.py)"""
    venv = venv_path(tree)
    header = (f"Python requirements of the PYNARI Composer tree '{utility.py_comment(tree.name)}'\n"
              f"Installed on the cluster by Python Modules > Install into the venv {venv or '(not set)'}")
    name = requirements_text_name(tree)
    utility.write_text_block(name, pr.requirements_txt(tree_requirements(tree), header))
    return name


##################################
# Properties
##################################

class PYNARICOMPOSER_PG_python_modules(bpy.types.PropertyGroup):
    """Python modules settings of a PYNARI Composer tree"""

    extra_requirements: StringProperty(  # type: ignore
        name="Extra Requirements",
        description="Additional pip requirements of the script, e.g. 'h5py, scipy>=1.10' "
                    "(separated by commas or spaces; no pip options or URLs)",
        default="",
    )
    venv_path: StringProperty(  # type: ignore
        name="Venv Path",
        description="Remote directory of the venv (empty: <Project Dir of the BRaaS-HPC preset>/<user>/"
                    + pr.DEFAULT_VENV_NAME + ")",
        default="",
    )
    env_script: StringProperty(  # type: ignore
        name="Environment Script",
        description="Remote script sourced before python is used (modules of the cluster, pynari). "
                    "Empty: env.sh of pynari installed by the add-on (panel pynari on the Cluster), else of "
                    "braas-hpc-interactive-sw ($BRAAS_HPC_INTERACTIVE_SW, next to "
                    "the braas-hpc-interactive scripts, in the project or home directory)",
        default="",
    )
    python: StringProperty(  # type: ignore
        name="Python",
        description="Python command of the cluster that makes the venv (the Python the scripts run with)",
        default="python3",
    )
    use_venv: BoolProperty(  # type: ignore
        name="Use Venv in Script",
        description="The generated script adds the site-packages of the venv (like an activated venv)",
        default=True,
    )
    check_modules: BoolProperty(  # type: ignore
        name="Check Modules in Script",
        description="The generated script starts with the venv and the check of the Python modules "
                    "(prints the missing modules and exits)",
        default=True,
    )


##################################
# Operators
##################################

def _tree(context):
    space = context.space_data
    if space is None or space.type != 'NODE_EDITOR' or space.tree_type != 'PYNARIComposerNodeTree':
        return None
    return space.edit_tree


class InstallPlan:
    """What an installation does (shown in the confirmation dialog)"""
    def __init__(self, tree, context):
        self.requirements = tree_requirements(tree)
        self.target = cluster_target(context)
        settings = tree.pynari_python_modules
        self.venv = pr.check_remote_path(venv_path(tree, target=self.target))
        self.env_script = settings.env_script.strip()
        self.python = settings.python.strip() or "python3"
        self.pynari_dir = self.target.pynari_dir()
        self.env_candidates = pr.env_script_candidates(self.env_script, self.target.search_dirs(), self.pynari_dir)

    @property
    def install(self):
        return [r for r in self.requirements if r.install]

    @property
    def check_only(self):
        return [r for r in self.requirements if not r.install]

    def install_command(self, recreate=False):
        return pr.build_install_command(self.venv, self.requirements, self.env_script,
                                        self.target.search_dirs(), self.python, recreate=recreate,
                                        install_dir=self.pynari_dir)

    def check_command(self):
        return pr.build_check_command(self.venv, self.requirements, self.env_script,
                                      self.target.search_dirs(), self.python, install_dir=self.pynari_dir)


def _plan_or_error(operator, context):
    tree = _tree(context)
    if tree is None:
        operator.report({'ERROR'}, "No PYNARI Composer tree")
        return None
    try:
        return InstallPlan(tree, context)
    except ValueError as e:
        operator.report({'ERROR'}, str(e))
        return None


def _run(operator, context, plan, command, title):
    """Run a remote command, write its output into the text block
    <tree>_python_modules.log and report the result"""
    tree = _tree(context)
    window = context.window
    if window is not None:
        window.cursor_set('WAIT')
    try:
        output = plan.target.run(command)
    except Exception as e:
        operator.report({'ERROR'}, f"{title}: {e}")
        return {'CANCELLED'}
    finally:
        if window is not None:
            window.cursor_set('DEFAULT')
    code, text = pr.parse_status(output)
    log_name = f"{tree.name}_python_modules.log"
    utility.write_text_block(log_name, f"{title}: {plan.target.server}:{plan.venv}\n\n{text}\n\n"
                                       f"Result: {pr.status_message(code)}\n")
    print(f"PYNARI Composer {title} ({plan.target.server}:{plan.venv}):\n{text}")
    if code == 0:
        operator.report({'INFO'}, f"{title}: OK (log in text block '{log_name}')")
        return {'FINISHED'}
    operator.report({'ERROR'}, f"{title}: {pr.status_message(code)} (log in text block '{log_name}')")
    return {'CANCELLED'}


class PYNARICOMPOSER_OT_install_python_modules(bpy.types.Operator):
    """Install the Python modules of the nodes on the cluster of the active BRaaS-HPC preset
    (login node, pip) into a venv made with --system-site-packages. The packages and the
    path are confirmed in a dialog first"""
    bl_idname = "pynari_composer.install_python_modules"
    bl_label = "Install Python Modules"
    bl_options = {'REGISTER'}

    recreate: BoolProperty(  # type: ignore
        name="Recreate Venv",
        description="Make the venv again (python -m venv --clear): removes the installed packages, "
                    "e.g. after the Python of the cluster changed",
        default=False,
        options={'SKIP_SAVE'},
    )

    @classmethod
    def poll(cls, context):
        return _tree(context) is not None

    def invoke(self, context, event):
        plan = _plan_or_error(self, context)
        if plan is None:
            return {'CANCELLED'}
        self._plan = plan
        return context.window_manager.invoke_props_dialog(
            self, width=560, title="Install Python Modules on the Cluster", confirm_text="Install")

    def draw(self, context):
        layout = self.layout
        plan = getattr(self, '_plan', None) or InstallPlan(_tree(context), context)
        col = layout.column(align=True)
        col.label(text=f"Cluster: {plan.target.server}  (BRaaS-HPC preset {plan.target.preset.cluster_name})",
                  icon='NETWORK_DRIVE')
        col.label(text=f"Venv: {plan.venv}", icon='FILE_FOLDER')
        col.label(text=f"Python: {plan.python} after sourcing the first of:")
        for c in plan.env_candidates:
            col.label(text=f"    {c}")
        box = layout.box()
        if plan.install:
            box.label(text="pip install (with --system-site-packages):", icon='IMPORT')
            for r in plan.install:
                box.label(text=f"    {r.spec}")
        else:
            box.label(text="No packages to install (only the venv is made and checked)", icon='INFO')
        if plan.check_only:
            box.label(text="Checked only (cluster environment): " + ", ".join(r.spec for r in plan.check_only))
        layout.prop(self, "recreate")
        layout.label(text="Runs on the login node; Blender waits until pip finishes.", icon='TIME')

    def execute(self, context):
        # Never without the confirmation dialog (e.g. from a script or the MCP server)
        if not self.options.is_invoke:
            self.report({'ERROR'}, "Install Python Modules must be confirmed in its dialog (run it from the UI)")
            return {'CANCELLED'}
        plan = getattr(self, '_plan', None) or _plan_or_error(self, context)
        if plan is None:
            return {'CANCELLED'}
        try:
            command = plan.install_command(self.recreate)
        except ValueError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        return _run(self, context, plan, command, "Install Python Modules")


class PYNARICOMPOSER_OT_check_python_modules(bpy.types.Operator):
    """Check the Python modules of the nodes in the venv on the cluster (changes nothing)"""
    bl_idname = "pynari_composer.check_python_modules"
    bl_label = "Check Python Modules"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return _tree(context) is not None

    def execute(self, context):
        plan = _plan_or_error(self, context)
        if plan is None:
            return {'CANCELLED'}
        try:
            command = plan.check_command()
        except ValueError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        return _run(self, context, plan, command, "Check Python Modules")


class PYNARICOMPOSER_OT_write_requirements(bpy.types.Operator):
    """Write the requirements of the nodes into the text block <tree>_requirements.txt"""
    bl_idname = "pynari_composer.write_requirements"
    bl_label = "Write requirements.txt"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return _tree(context) is not None

    def execute(self, context):
        try:
            name = write_requirements_text(_tree(context))
        except ValueError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Requirements written into the text block '{name}'")
        return {'FINISHED'}


##################################
# Panel
##################################

class PYNARICOMPOSER_PT_python_modules(bpy.types.Panel):
    """Python modules of the generated script and their installation on the cluster"""
    bl_label = "Python Modules"
    bl_idname = "PYNARICOMPOSER_PT_python_modules"
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "PYNARI"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return _tree(context) is not None

    def draw(self, context):
        layout = self.layout
        tree = _tree(context)
        settings = tree.pynari_python_modules

        try:
            reqs = tree_requirements(tree)
        except ValueError as e:
            reqs = None
            layout.label(text=str(e), icon='ERROR')
        if reqs is not None:
            col = layout.column(align=True)
            col.label(text="Requirements of the nodes:")
            for r in reqs:
                col.label(text=r.spec if r.install else f"{r.spec} (cluster)",
                          icon='CHECKBOX_DEHLT' if r.install else 'LOCKED')

        layout.prop(settings, "extra_requirements")
        node = tree.nodes.active
        if node is not None and node.bl_idname in SCRIPT_NODE_IDNAMES and hasattr(node, SCRIPT_REQUIREMENTS_PROP):
            layout.prop(node, SCRIPT_REQUIREMENTS_PROP, text=f"{node.name}")

        col = layout.column(align=True)
        col.prop(settings, "venv_path")
        if not settings.venv_path.strip():
            default = venv_path(tree, context)
            col.label(text=f"Default: {default}" if default else
                      "Default: needs the BRaaS-HPC preset Project Dir", icon='INFO')
        col.prop(settings, "env_script")
        col.prop(settings, "python")
        col = layout.column(align=True)
        col.prop(settings, "check_modules")
        sub = col.row()
        sub.active = settings.check_modules
        sub.prop(settings, "use_venv")

        col = layout.column(align=True)
        col.operator(PYNARICOMPOSER_OT_install_python_modules.bl_idname, icon='IMPORT')
        col.operator(PYNARICOMPOSER_OT_check_python_modules.bl_idname, icon='VIEWZOOM')
        col.operator(PYNARICOMPOSER_OT_write_requirements.bl_idname, icon='TEXT')


##################################
# Registration
##################################

classes = (
    PYNARICOMPOSER_PG_python_modules,
    PYNARICOMPOSER_OT_install_python_modules,
    PYNARICOMPOSER_OT_check_python_modules,
    PYNARICOMPOSER_OT_write_requirements,
    PYNARICOMPOSER_PT_python_modules,
)


def _script_node_classes():
    from . import base_nodes
    return [getattr(base_nodes, name) for name in SCRIPT_NODE_IDNAMES if hasattr(base_nodes, name)]


def register():
    """Register after base_nodes (adds properties to its tree and script nodes)"""
    from . import base_nodes
    for cls in classes:
        bpy.utils.register_class(cls)
    base_nodes.PYNARIComposerNodeTree.pynari_python_modules = PointerProperty(
        type=PYNARICOMPOSER_PG_python_modules, name="Python Modules")
    for cls in _script_node_classes():
        setattr(cls, SCRIPT_REQUIREMENTS_PROP, StringProperty(
            name="Python Requirements",
            description="pip requirements of the script, e.g. 'scipy, h5py>=3' (installed by Python Modules > Install)",
            default=""))


def unregister():
    from . import base_nodes
    for cls in _script_node_classes():
        try:
            delattr(cls, SCRIPT_REQUIREMENTS_PROP)
        except AttributeError:
            pass
    try:
        del base_nodes.PYNARIComposerNodeTree.pynari_python_modules
    except AttributeError:
        pass
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
