####################################################################################################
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
####################################################################################################
# Start of the generated script (python_modules.py): the venv made by the
# add-on (sidebar PYNARI > Python Modules > Install) is added to sys.path and
# the Python modules of the nodes are checked before anything is imported.
# The same function checks the venv after the installation on the cluster.
# --- template start ---
def check_python_modules(venv, requirements, verbose=False, exit_on_missing=True):
    """Use the venv of the Python modules of the scene and check the modules.

    venv: directory of the venv (made with --system-site-packages) or ''.
    Its site-packages is added like in the activated venv: after PYTHONPATH
    (e.g. pynari of the cluster environment), before the site-packages of
    the system. A venv that does not exist is skipped.
    requirements: (requirement, module, installed by the add-on) of the nodes.
    Returns the missing requirements; when a module is missing and
    exit_on_missing, prints them and exits.
    """
    import glob
    import importlib.metadata
    import importlib.util
    import os
    import re
    import site
    import sys

    if venv:
        venv = os.path.expanduser(venv)
        version = f"python{sys.version_info[0]}.{sys.version_info[1]}"
        site_packages = os.path.join(venv, "lib", version, "site-packages")
        if os.path.isdir(site_packages):
            if site_packages not in sys.path:
                before = list(sys.path)
                site.addsitedir(site_packages)  # also the .pth files of the packages
                added = [p for p in sys.path if p not in before]
                index = next((i for i, p in enumerate(before)
                              if os.path.basename(p.rstrip("/\\")) in ("site-packages", "dist-packages")), len(before))
                sys.path[:] = before[:index] + added + before[index:]
            if verbose:
                print(f"Python modules venv: {site_packages}")
        elif os.path.isdir(venv):
            other = sorted(os.path.basename(p) for p in glob.glob(os.path.join(venv, "lib", "python*")))
            print(f"Warning: the venv {venv} was made for {', '.join(other) or 'another Python'}, "
                  f"not {version}: install the Python modules again (Recreate venv)", flush=True)

    def installed(requirement, module):
        if module:
            if module in sys.modules:
                return True
            try:
                if importlib.util.find_spec(module) is not None:
                    return True
            except (ImportError, ValueError):
                pass
        name = re.match(r"[A-Za-z0-9._-]+", requirement).group(0)
        try:
            importlib.metadata.distribution(name)
            return True
        except importlib.metadata.PackageNotFoundError:
            return False

    missing = []
    for requirement, module, install in requirements:
        ok = installed(requirement, module)
        if not ok:
            missing.append((requirement, module, install))
        if verbose:
            print(f"  {'OK     ' if ok else 'MISSING'} {requirement}"
                  + ("" if install else "  (cluster environment)"), flush=True)

    if missing and exit_on_missing:
        print("ERROR: Python modules of the scene are missing:", file=sys.stderr)
        for requirement, module, install in missing:
            where = "" if install else "  (provided by the cluster environment, e.g. its env.sh)"
            print(f"  {requirement} (import {module}){where}", file=sys.stderr)
        if any(install for _, _, install in missing):
            print(f"Install them in Blender: PYNARI Composer sidebar > PYNARI > Python Modules > Install "
                  f"(venv: {venv or 'not set'})", file=sys.stderr)
        sys.stderr.flush()
        sys.exit(1)
    return missing
