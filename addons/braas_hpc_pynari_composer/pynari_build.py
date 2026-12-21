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
"""Remote commands that install pynari with Barney on a cluster (no bpy: tested
outside Blender).

The super build script of the cluster (scripts/<cluster>/build_pynari.sh) is sent
with the command, so the cluster gets the script of this version of the add-on.
It is written into the install directory and started in the background
(--detach) on the login node: the build takes some minutes and does not depend
on the SSH connection. The status command reads <dir>/build.status.

A new cluster needs its directory in scripts/ and an entry in CLUSTER_SCRIPTS.

The commands are one line, run by 'bash -c', write nothing to stderr and end
with 0; the result is the line 'PYNARI_INSTALL=<state> ...' (see parse_status()).
"""

import base64
import gzip
import os
import re
import shlex
from collections import namedtuple

from . import python_requirements as pr

# cluster_name of the BRaaS-HPC preset -> directory in scripts/
CLUSTER_SCRIPTS = {
    "JUPITER": "jupiter",
    "POLARIS": "polaris",
    "LUMI": "lumi",
    "AURORA": "aurora",
}
SCRIPT_NAME = "build_pynari.sh"

# Name the pynari server of BRaaS-HPC-Interactive looks for next to its scripts
DEFAULT_DIR_NAME = "braas-hpc-interactive-sw"

STATES = {
    "none": "not installed",
    "installed": "installed",
    "running": "the build is running",
    "done": "installed and tested",
    "failed": "the installation failed",
    "interrupted": "the build was interrupted",
    "refused": "the build was not started",
}

# Stages of the build script
STAGES = {
    "sources": "download from GitHub",
    "anari": "ANARI-SDK",
    "barney": "Barney",
    "cyclesphi": "CyclesPhi (ANARI device cycles: CPU, SYCL)",
    "visionaray": "Visionaray (ANARI devices visionaray, visionaray_hip)",
    "photon": "Photon (ANARI devices photon, photon_sycl)",
    "pynari": "pynari",
    "renderengine": "BRaaS-HPC RenderEngine",
    "env": "env.sh",
    "test": "test rendering",
}

# errors: the first error lines of the stage that failed
Status = namedtuple("Status", ["state", "stage", "time", "errors", "log"])

# Error lines of the compiler, cmake, git, the module command, Python and the script
_ERROR_PATTERN = (r"(^|[ :])(fatal )?error( [A-Za-z0-9]+)?:|^ERROR|CMake Error|^fatal:|undefined reference|"
                  r"^make.*\*\*\*|Lmod has detected|^[A-Za-z_.]*(Error|Exception)\b|Killed|No space left|quota exceeded")


def is_supported(cluster_name):
    return str(cluster_name).upper() in CLUSTER_SCRIPTS


def script_path(cluster_name):
    """Local path of the super build script: in the add-on (release zip) or in
    the repository (add-on used from the sources)"""
    directory = CLUSTER_SCRIPTS.get(str(cluster_name).upper())
    if directory is None:
        raise ValueError(f"pynari cannot be installed on {cluster_name} yet (available: {', '.join(CLUSTER_SCRIPTS)})")
    addon_dir = os.path.dirname(os.path.realpath(__file__))
    for root in (addon_dir, os.path.dirname(os.path.dirname(addon_dir))):
        path = os.path.join(root, "scripts", directory, SCRIPT_NAME)
        if os.path.isfile(path):
            return path
    raise ValueError(f"scripts/{directory}/{SCRIPT_NAME} is missing in the add-on")


def check_install_dir(path):
    """Return the install directory (without a trailing '/') or raise ValueError.
    Nothing is installed into the home directory."""
    path = str(path or "").strip()
    if not path:
        raise ValueError("Set the install directory of pynari (or the Project Dir of the BRaaS-HPC preset)")
    if path.startswith("~"):
        raise ValueError(f"pynari is not installed into the home directory ({path}): use a directory of the project")
    return pr.check_remote_path(path, "install directory")


def default_install_dir(project_dir, user_dir="", scripts_dir=""):
    """Next to the scripts of BRaaS-HPC-Interactive, where its pynari server looks
    for it, unless they are in the home directory; else
    <project dir>/<user dir>/braas-hpc-interactive-sw. '' when not known."""
    scripts_dir = str(scripts_dir or "").strip().rstrip("/")
    if scripts_dir.startswith("/") and scripts_dir.count("/") > 1:
        return scripts_dir.rsplit("/", 1)[0] + "/" + DEFAULT_DIR_NAME
    venv = pr.default_venv_path(project_dir, user_dir)  # same parent directory
    return venv.rsplit("/", 1)[0] + "/" + DEFAULT_DIR_NAME if venv else ""


def server_dir(scripts_dir):
    """Directory where the pynari server of BRaaS-HPC-Interactive looks for pynari
    (next to its scripts); '' when the scripts are in the home directory"""
    return default_install_dir("", "", scripts_dir)


def _bash(script):
    return "bash -c " + shlex.quote(script)


def build_install_command(cluster_name, install_dir, link="", update=False, clean=False):
    """Remote command that writes the super build script into install_dir and
    starts it in the background. link: also make this symbolic link to
    install_dir (server_dir(), when the install directory is another one)."""
    install_dir = check_install_dir(install_dir)
    with open(script_path(cluster_name), "rb") as f:
        source = f.read().replace(b"\r\n", b"\n")
    data = base64.b64encode(gzip.compress(source, mtime=0)).decode("ascii")
    options = ["--detach"]
    if update:
        options.append("--update")
    if clean:
        options.append("--clean")
    if link and link != install_dir:
        options += ["--link", shlex.quote(check_install_dir(link))]
    q = shlex.quote(install_dir)
    script = (
        f"D={q}; "
        # before anything is written: not in the home directory (also through a link)
        'case "$(realpath -m -- "$D")/" in "$(realpath -m -- "$HOME")"/*) '
        'echo "ERROR: $D is in the home directory"; echo PYNARI_INSTALL=refused; exit 0;; esac; '
        # a new file: a running build keeps reading the old one
        f'{{ mkdir -p "$D" && echo {data} | base64 -d | gzip -d > "$D/{SCRIPT_NAME}.tmp" '
        f'&& mv -f "$D/{SCRIPT_NAME}.tmp" "$D/{SCRIPT_NAME}" '
        f'&& bash "$D/{SCRIPT_NAME}" {" ".join(options)} "$D"; }} 2>&1 '
        "&& echo PYNARI_INSTALL=running start || echo PYNARI_INSTALL=refused; exit 0")
    return _bash(script)


def build_status_command(install_dir, log_lines=40, error_lines=6):
    """Remote command (changes nothing) that prints the state, the first error
    lines of a failed build (they may be far above the end of the log of a
    parallel build) and the end of the log of the build in install_dir"""
    q = shlex.quote(check_install_dir(install_dir))
    script = (
        f"D={q}; S=none; G=; T=; "
        'if [ -f "$D/build.status" ]; then '
        'read -r S G H P T < "$D/build.status"; '
        'if [ "$S" = running ]; then '
        # the login name of a cluster has several nodes: the process can be checked only on its own
        'if [ "$H" = "$(hostname -s)" ]; then kill -0 "$P" 2>/dev/null || S=interrupted; '
        'elif [ -z "$(find "$D/build.log" -mmin -30 2>/dev/null)" ]; then S=interrupted; fi; fi; '
        f'tail -n {int(log_lines)} "$D/build.log" 2>/dev/null; '
        'if [ "$S" = failed ]; then echo; sed -n "/^######## $G /,\\$p" "$D/build.log" 2>/dev/null '
        f'| grep -E -i {shlex.quote(_ERROR_PATTERN)} | grep -v "^######## " | head -n {int(error_lines)} '
        "| cut -c1-400 | sed 's/^/PYNARI_ERROR=/'; fi; "
        'elif [ -f "$D/env.sh" ]; then S=installed; fi; '
        'echo; echo "PYNARI_INSTALL=$S $G $T"; exit 0')
    return _bash(script)


def parse_status(output):
    """Status of the output of a remote command (state None: no result)"""
    log, errors, result = [], [], None
    for line in (output or "").splitlines():
        match = re.match(r"PYNARI_INSTALL=(\w+)[ \t]*(\S*)[ \t]*(\S*)\s*$", line)
        if match:
            result = match
        elif line.startswith("PYNARI_ERROR="):
            errors.append(line.split("=", 1)[1].strip())
        else:
            log.append(line)
    log = "\n".join(log).strip()
    if result is None:
        return Status(None, "", "", errors, log)
    state = result.group(1)
    if state == "refused":  # the messages of the script
        errors = [line for line in log.splitlines() if line.startswith("ERROR")] or log.splitlines()[-3:]
    if state == "failed" and not errors:
        errors = [line for line in log.splitlines() if line.strip() and not line.startswith("######## ")][-3:]
    return Status(state, result.group(2), result.group(3), errors, log)


def status_message(status):
    if status is None or status.state is None:
        return "no result from the cluster"
    text = STATES.get(status.state, status.state)
    if status.stage and status.state in ("running", "failed", "interrupted"):
        text += f" in the stage '{status.stage}' ({STAGES.get(status.stage, 'start of the build')})"
    return text
