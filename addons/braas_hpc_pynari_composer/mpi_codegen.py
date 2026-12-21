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
"""MPI data parallel rendering of the generated script.

The output nodes (PIL Image, BRaaS-HPC) have the option "MPI (data parallel)"
(MPIOutputSettings). With it the generated script is run by several MPI ranks
(srun / mpiexec); each rank makes the whole scene but only its part of the data,
and barney renders the parts of all ranks together (one data group per rank):

- device_code(): mpi4py, the communicator and the data group of the rank are
  given to the device (subtype 'mpi' of barney, built with BARNEY_MPI=ON);
- partition_code(): templates/mpi_data_parallel.py and the wrapping of the node
  functions that make fields and geometries (each rank keeps its part: slabs
  of structured fields, parts of the primitives of geometries) and of
  render_to_image_file() (rank 0 saves the image);
- job_script(): an example job script that runs the script on the ranks, for
  Slurm (sbatch, srun) or PBS Pro (qsub, mpiexec; e.g. ALCF Polaris and
  Aurora), selected by the Scheduler of the output node.

The interactive BRaaS-HPC render loop (templates/braas_hpc_render_loop.py)
talks to the client on rank 0 and shares the camera with the other ranks
(mpi_share() of the template).
"""

import re
import shlex

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty

from . import utility
from .codegen import Code

MPI_TEMPLATE = "mpi_data_parallel.py"

# Node functions that are wrapped in MPI mode: function -> wrapper call
PARTITIONED_FUNCTIONS = {
    'make_structured_regular_field': "mpi_partition_structured_field(make_structured_regular_field)",
    'make_unstructured_field': "mpi_partition_unstructured_field(make_unstructured_field)",
    'make_block_structured_field': "mpi_partition_block_structured_field(make_block_structured_field)",
    'make_sphere_geometry': "mpi_partition_geometry(make_sphere_geometry, 'sphere')",
    'make_triangle_geometry': "mpi_partition_geometry(make_triangle_geometry, 'triangle')",
    'make_quad_geometry': "mpi_partition_geometry(make_quad_geometry, 'quad')",
    'make_cylinder_geometry': "mpi_partition_geometry(make_cylinder_geometry, 'cylinder')",
    'make_cone_geometry': "mpi_partition_geometry(make_cone_geometry, 'cone')",
    'make_curve_geometry': "mpi_partition_geometry(make_curve_geometry, 'curve')",
    'render_to_image_file': "mpi_rank0_image_file(render_to_image_file)",
}

# Node functions whose data cannot be split: every rank has all of it
REPLICATED_FUNCTIONS = {
    'make_nanovdb_field': "NanoVDB fields are not split: every rank renders the whole grid",
}

# Names of the generated script in MPI mode that node names must not hide
utility.RESERVED_NAMES |= {
    'MPI', 'mpi_comm', 'mpi_rank', 'mpi_size', 'mpi_geometry_split', 'mpi_part_range', 'mpi_select',
    'mpi_share', 'mpi_share_ctypes', 'mpi_structured_slab', 'mpi_partition_structured_field',
    'mpi_partition_geometry', 'mpi_partition_unstructured_field', 'mpi_partition_block_structured_field',
    'mpi_rank0_image_file', 'MPI_GEOMETRY_KINDS', 'mpi_abort_on_error',
}

SCHEDULER_ITEMS = [
    ('SLURM', "Slurm", "Slurm job script (sbatch, srun)"),
    ('PBS', "PBS", "PBS Pro job script (qsub, mpiexec), e.g. for ALCF Polaris and Aurora"),
]

GEOMETRY_SPLIT_ITEMS = [
    ('spatial', "Spatial", "Primitives sorted along the longest axis of their bounds, then split in equal parts "
                           "(compact part per rank)"),
    ('chunk', "Chunks", "Equal parts of the primitives in the order of the arrays"),
    ('round_robin', "Round Robin", "Primitive i belongs to rank i % ranks (balanced, but every part spans the "
                                   "whole geometry)"),
]


class MPIOutputSettings:
    """Properties of the output nodes for MPI data parallel rendering (mixin of the node classes)"""

    use_mpi: BoolProperty(  # type: ignore
        name="MPI (data parallel)",
        default=False,
        description="The script is run by several MPI ranks (mpi4py; barney built with BARNEY_MPI=ON): each rank "
                    "makes its part of the fields and geometries, barney renders the parts together and rank 0 "
                    "saves the image (BRaaS-HPC: talks to the client)",
    )
    mpi_geometry_split: EnumProperty(  # type: ignore
        name="Partitioning",
        items=GEOMETRY_SPLIT_ITEMS,
        default='spatial',
        description="How the primitives of geometries (and the cells of unstructured fields and the blocks of "
                    "AMR fields) are split among the ranks; structured fields are split into slabs along their "
                    "longest axis",
    )
    mpi_scheduler: EnumProperty(  # type: ignore
        name="Scheduler",
        items=SCHEDULER_ITEMS,
        default='SLURM',
        description="Batch scheduler of the cluster: the example job script is written for it",
    )
    mpi_ranks: IntProperty(  # type: ignore
        name="Ranks",
        default=4,
        min=1,
        description="Number of MPI ranks of the example job script",
    )
    mpi_nodes: IntProperty(  # type: ignore
        name="Nodes",
        default=2,
        min=1,
        description="Number of nodes of the example job script",
    )
    mpi_cpus_per_rank: IntProperty(  # type: ignore
        name="CPUs per Rank",
        default=0,
        min=0,
        description="CPU cores per rank of the example job script (0: not set)",
    )
    mpi_walltime: IntProperty(  # type: ignore
        name="Walltime [min]",
        default=30,
        min=1,
        description="Walltime of the example job script in minutes",
    )
    mpi_account: StringProperty(  # type: ignore
        name="Account",
        default="",
        description="Project (account) charged for the job (Slurm --account, PBS -A); empty: given at the "
                    "submission, e.g. sbatch -A <project> or qsub -A <project>",
    )
    mpi_queue: StringProperty(  # type: ignore
        name="Queue",
        default="",
        description="Partition (Slurm --partition) or queue (PBS -q) of the job; empty: given at the submission",
    )
    mpi_job_setup: StringProperty(  # type: ignore
        name="Environment",
        default="",
        description="Command that sets up the environment of the job (pynari, barney with MPI, mpi4py), e.g. "
                    "'source <dir>/env.sh'; written into the example job script",
    )

    def draw_mpi(self, layout):
        """Draw the MPI properties"""
        layout.prop(self, "use_mpi")
        if self.use_mpi:
            box = layout.box()
            box.prop(self, "mpi_geometry_split")
            box.prop(self, "mpi_scheduler")
            row = box.row(align=True)
            row.prop(self, "mpi_ranks")
            row.prop(self, "mpi_nodes")
            box.prop(self, "mpi_cpus_per_rank")
            box.prop(self, "mpi_walltime")
            row = box.row(align=True)
            row.prop(self, "mpi_account")
            row.prop(self, "mpi_queue")
            box.prop(self, "mpi_job_setup")


def enabled(output_node):
    """Whether the script of the output node is rendered MPI data parallel"""
    return bool(getattr(output_node, 'use_mpi', False))


def scheduler(output_node):
    """Batch scheduler of the job script: 'SLURM' or 'PBS'"""
    return 'PBS' if getattr(output_node, 'mpi_scheduler', 'SLURM') == 'PBS' else 'SLURM'


def launcher(output_node):
    """Command that starts the ranks (example for the comments)"""
    return "mpiexec -n" if scheduler(output_node) == 'PBS' else "srun -n"


def device_code(output_node):
    """Code of the device initialization in MPI mode"""
    dev_name = output_node.dev_name if output_node.dev_name not in ("", "default") else "mpi"
    return Code().add('''
        # Device initialization: MPI data parallel rendering, one data group per rank
        # (run by several ranks, e.g. ${launcher} ${ranks} python3 <script>; see the job script ${tree}_mpi_job.sh)
        from mpi4py import MPI
        mpi_comm = MPI.COMM_WORLD
        mpi_rank, mpi_size = mpi_comm.Get_rank(), mpi_comm.Get_size()
        device = pynari.newDevice($lib, $dev)
        device.setParameter('pointer_to_mpi_communicator', pynari.UINT64, MPI._addressof(mpi_comm))
        device.setParameter('dataGroupID', pynari.INT32, mpi_rank)
        device.commitParameters()
        if mpi_rank == 0:
            print(f"@mpi: data parallel rendering on {mpi_size} ranks")
        ''', lib=utility.py_str(output_node.lib_name), dev=utility.py_str(dev_name),
        tree=utility.py_comment(output_node.id_data.name), launcher=launcher(output_node),
        ranks=output_node.mpi_ranks)


def partition_code(output_node, functions):
    """Code after the node functions in MPI mode: the template and the wrapping
    of the used node functions (functions: names of the node functions)"""
    code = Code()
    code.template(MPI_TEMPLATE)
    code.line()
    code.line()
    code.line(f"mpi_geometry_split = {utility.py_str(output_node.mpi_geometry_split)}")
    code.extend(wrapping_code(functions))
    return code


def wrapping_code(functions):
    """Code that wraps the node functions: each rank makes its part (the
    functions of the template must be defined)"""
    code = Code()
    code.line("# The node functions make the part of this rank")
    for function in functions:
        if function in PARTITIONED_FUNCTIONS:
            code.line(f"{function} = {PARTITIONED_FUNCTIONS[function]}")
        elif function in REPLICATED_FUNCTIONS:
            code.comment(f"{function}: {REPLICATED_FUNCTIONS[function]}")
    code.line()
    return code


def job_value(value):
    """Account or queue for a job directive: only the characters of such names
    (letters, digits and _ . : @ + -); anything else is left out"""
    return re.sub(r"[^\w.:@+\-]", "", str(value).strip())


def walltime(output_node):
    """Walltime of the job as HH:MM:SS"""
    minutes = max(1, int(getattr(output_node, 'mpi_walltime', 30)))
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def job_script(output_node, script_name):
    """Example job script (Slurm or PBS, see scheduler()) that runs the generated script on the MPI ranks"""
    setup = output_node.mpi_job_setup.strip() or \
        "# source <environment with pynari, barney built with BARNEY_MPI=ON and mpi4py>"
    if output_node.lib_name in ("", "default"):
        library = "export ANARI_LIBRARY=${ANARI_LIBRARY:-barney}  # e.g. barney_cpu on CPU nodes"
    else:
        library = f"# ANARI library of the script: {utility.py_comment(output_node.lib_name)}"
    interactive = output_node.bl_idname == 'PYNARIOutputBRAASHPCNode'
    account = job_value(getattr(output_node, 'mpi_account', ''))
    queue = job_value(getattr(output_node, 'mpi_queue', ''))
    ranks, nodes, cpus = output_node.mpi_ranks, output_node.mpi_nodes, output_node.mpi_cpus_per_rank
    pbs = scheduler(output_node) == 'PBS'
    if pbs:
        nodes = min(nodes, ranks)
        ranks_per_node = -(-ranks // nodes)  # ceil
        select = f"select={nodes}"
        if cpus > 0:
            select += f":ncpus={ranks_per_node * cpus}"
        select += f":mpiprocs={ranks_per_node}"
        lines = [
            "#!/bin/bash",
            f"# MPI data parallel rendering of {utility.py_comment(script_name)}",
            "# (generated by the BRaaS-HPC PYNARI Composer for PBS Pro;",
            "#  usage: qsub [options] [-v SCRIPT=<script>] <this file>)",
            "#PBS -N pynari_mpi",
            f"#PBS -l {select}",
            "#PBS -l place=scatter",
            f"#PBS -l walltime={walltime(output_node)}",
            "#PBS -j oe",
        ]
        if account:
            lines.append(f"#PBS -A {account}")
        if queue:
            lines.append(f"#PBS -q {queue}")
        if not account or not queue:
            lines.append("# account and queue of your project, e.g. qsub -A <project> -q <queue> ...")
        lines += [
            "# some clusters also need the file systems, e.g. qsub -l filesystems=<fs1>:<fs2> ...",
            "",
            'cd "${PBS_O_WORKDIR:-.}"',
            setup,
            library,
            "",
            f"SCRIPT=${{SCRIPT:-{shlex.quote(script_name)}}}",
        ]
    else:
        lines = [
            "#!/bin/bash",
            f"# MPI data parallel rendering of {utility.py_comment(script_name)}",
            "# (generated by the BRaaS-HPC PYNARI Composer; usage: sbatch [options] <this file> [script])",
            "#SBATCH --job-name=pynari_mpi",
            f"#SBATCH --nodes={nodes}",
            f"#SBATCH --ntasks={ranks}",
        ]
        if cpus > 0:
            lines.append(f"#SBATCH --cpus-per-task={cpus}")
        lines.append(f"#SBATCH --time={walltime(output_node)}")
        if account:
            lines.append(f"#SBATCH --account={account}")
        if queue:
            lines.append(f"#SBATCH --partition={queue}")
        if not account or not queue:
            lines.append("# account and partition of your project, e.g. sbatch -A <project> -p <partition> ...")
        lines += [
            "",
            setup,
            library,
            "",
            f"SCRIPT=${{1:-{shlex.quote(script_name)}}}",
        ]
    if interactive:
        lines += [
            "# Rank 0 (on the first node of the job) is the server of the BRaaS-HPC client;",
            "# the other ranks get the camera from it.",
        ]
    lines.append("# python3 -m mpi4py: an error on one rank ends all ranks")
    if pbs:
        bind = f" --depth={cpus} --cpu-bind depth" if cpus > 0 else ""
        lines.append(f'mpiexec -n {ranks} --ppn {ranks_per_node}{bind} python3 -m mpi4py "${{SCRIPT}}"')
    else:
        lines.append('srun --ntasks=${SLURM_NTASKS} --cpu-bind=cores python3 -m mpi4py "${SCRIPT}"')
    lines.append("")
    return "\n".join(lines)


def write_job_script(output_node, script_text_name):
    """Write the example job script into the text block <tree>_mpi_job.sh (MPI mode only)"""
    if not enabled(output_node):
        return None
    name = f"{output_node.id_data.name}_mpi_job.sh"
    utility.write_text_block(name, job_script(output_node, script_text_name))
    return name
