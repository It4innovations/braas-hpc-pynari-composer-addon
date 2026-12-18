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
"""Python requirements of the generated script and the remote commands that
install them (no bpy: tested outside Blender).

A requirement is (spec, module, install):
    spec     the pip requirement, e.g. 'vtk>=9', 'scikit-image'
    module   the module the script imports ('skimage'); used by the check
    install  False for modules of the cluster environment (pynari, the
             BRaaS-HPC render engine, mpi4py): they are only checked, pip
             must not replace them

The modules are installed on the login node of the cluster into a venv made
with --system-site-packages (the packages of the cluster environment stay
visible); the generated script adds the venv like an activated venv
(templates/python_environment.py) and checks the modules first.

The remote commands are one line (they also work when the login shell is
not bash, they are run by 'bash -c') and always end with 0; the result is
the line 'PYNARI_MODULES_STATUS=<code>' (see STATUS_MESSAGES).
"""

import re
import shlex
from collections import namedtuple

from . import codegen


Requirement = namedtuple("Requirement", ["spec", "module", "install"])

# Name of the venv in the user directory of the project (see default_venv_path())
DEFAULT_VENV_NAME = "pynari-venv"

# Template with check_python_modules() (start of the generated script)
ENVIRONMENT_TEMPLATE = "python_environment.py"

_OPERATOR = r"(?:===|==|!=|~=|>=|<=|>|<)"
_VERSION = r"[A-Za-z0-9.*+!_-]+"
_REQUIREMENT_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)"
    r"(?:\[[A-Za-z0-9._-]+(?:,[A-Za-z0-9._-]+)*\])?"
    rf"(?:{_OPERATOR}{_VERSION}(?:,{_OPERATOR}{_VERSION})*)?$")
_MODULE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# Remote directories: '~/...' or absolute, plain characters only
_REMOTE_PATH_RE = re.compile(r"^~?(/[A-Za-z0-9_.+@%-]+)+/?$")

# Modules of packages whose import name is not the package name
IMPORT_NAMES = {
    "scikit-image": "skimage",
    "scikit-learn": "sklearn",
    "pillow": "PIL",
    "opencv-python": "cv2",
    "opencv-python-headless": "cv2",
    "pyyaml": "yaml",
    "beautifulsoup4": "bs4",
    "python-dateutil": "dateutil",
    "openvdb": "openvdb",
    "netcdf4": "netCDF4",
}

STATUS_MESSAGES = {
    0: "OK",
    2: "the venv could not be created",
    3: "pip install failed",
    4: "modules are missing after the installation",
    5: "the venv directory could not be created",
    7: "the environment script was not found",
}


def requirement_name(spec):
    """Package name of a requirement ('vtk>=9' -> 'vtk')"""
    return re.match(r"[A-Za-z0-9._-]+", spec).group(0)


def module_of(spec):
    """Module imported for a requirement: IMPORT_NAMES or the package name
    with '-' and '.' replaced by '_'"""
    name = requirement_name(spec)
    module = IMPORT_NAMES.get(name.lower().replace("_", "-"))
    return module or re.sub(r"[-.]", "_", name)


def make_requirement(value, install=True):
    """Requirement from a node declaration: a spec ('vtk>=9'), a tuple
    (spec, module) / (spec, module, install) or a Requirement"""
    if isinstance(value, Requirement):
        return check_requirement(value)
    if isinstance(value, str):
        value = (value,)
    spec = normalize_spec(value[0])
    module = value[1] if len(value) > 1 and value[1] else module_of(spec)
    if len(value) > 2:
        install = bool(value[2])
    return check_requirement(Requirement(spec, module, install))


def check_requirement(req):
    if not _REQUIREMENT_RE.match(req.spec):
        raise ValueError(f"Invalid Python requirement {req.spec!r} (use e.g. 'vtk', 'vtk>=9.3', 'scikit-image')")
    if not _MODULE_RE.match(req.module):
        raise ValueError(f"Invalid module name {req.module!r} of the requirement {req.spec!r}")
    return req


def normalize_spec(spec):
    """Requirement without spaces ('vtk >= 9' -> 'vtk>=9')"""
    return re.sub(r"\s+", "", str(spec))


def parse_requirements(text):
    """Requirements of a text written by the user: separated by commas,
    semicolons, spaces or new lines ('vtk>=9, scikit-image h5py'); a comma
    before a version operator belongs to the requirement ('numpy>=1.24,<3').
    '# ...' comments are ignored. Raises ValueError for invalid items (pip
    options, URLs, environment markers are not allowed)."""
    lines = [line.split("#", 1)[0] for line in str(text).splitlines()]
    text = " ".join(lines)
    text = re.sub(rf"\s*({_OPERATOR})\s*", r"\1", text)
    text = re.sub(rf"\s*,\s*(?={_OPERATOR})", ",", text)
    items = [item for item in re.split(rf"[\s;]+|,(?!{_OPERATOR})", text) if item]
    bad = [item for item in items if not _REQUIREMENT_RE.match(item)]
    if bad:
        raise ValueError("Invalid Python requirements: " + ", ".join(repr(b) for b in bad)
                         + " (use e.g. 'vtk', 'vtk>=9.3', 'scikit-image'; no pip options or URLs)")
    return [make_requirement(item) for item in items]


def merge_requirements(requirements):
    """Requirements without duplicates (same package name: the specs are
    joined, 'vtk' + 'vtk>=9' -> 'vtk>=9'); installed ones win over check-only
    ones of the same name; order of first use"""
    merged = {}
    for req in requirements:
        key = requirement_name(req.spec).lower().replace("_", "-").replace(".", "-")
        old = merged.get(key)
        if old is None:
            merged[key] = req
            continue
        specs = [s for s in (old.spec[len(requirement_name(old.spec)):], req.spec[len(requirement_name(req.spec)):]) if s]
        constraints = []
        for s in specs:
            for c in s.split(","):
                if c and c not in constraints:
                    constraints.append(c)
        spec = requirement_name(old.spec) + ",".join(constraints)
        merged[key] = Requirement(spec, old.module, old.install or req.install)
    return list(merged.values())


def requirements_txt(requirements, header=None):
    """Text of requirements.txt: the installed requirements; the modules of
    the cluster environment as comments"""
    lines = []
    if header:
        lines += ["# " + line for line in header.splitlines()]
    lines += [req.spec for req in requirements if req.install]
    env = [req.spec for req in requirements if not req.install]
    if env:
        lines.append("# Provided by the cluster environment (checked, not installed): " + ", ".join(env))
    return "\n".join(lines) + "\n"


def script_preamble(venv, requirements):
    """Lines at the start of the generated script: check_python_modules()
    and its call with the venv and the requirements"""
    code = codegen.Code()
    code.line("# Python modules of the nodes: venv made by the PYNARI Composer (Python Modules > Install)")
    code.template(ENVIRONMENT_TEMPLATE)
    code.line()
    code.line()
    code.extend(_check_call(venv, requirements))
    code.line()
    code.separator()
    return code


def _check_call(venv, requirements, **kwargs):
    items = [f"    ({req.spec!r}, {req.module!r}, {bool(req.install)})," for req in requirements]
    args = "".join(f", {k}={v!r}" for k, v in kwargs.items())
    if not items:
        return [f"check_python_modules({str(venv or '')!r}, []{args})"]
    return [f"check_python_modules({str(venv or '')!r}, ["] + items + [f"]{args})"]


def check_source(venv, requirements):
    """Python source run on the cluster after the installation (and by the
    Check operator): prints the modules; exit code 4 when an installed
    requirement is missing"""
    code = codegen.Code()
    code.template(ENVIRONMENT_TEMPLATE)
    code.line("import sys")
    code.line("print('python', sys.version.split()[0], sys.executable, flush=True)")
    code.extend(["missing = " + _check_call(venv, requirements, verbose=True, exit_on_missing=False)[0]]
                + _check_call(venv, requirements, verbose=True, exit_on_missing=False)[1:])
    code.line("sys.exit(4 if any(install for _, _, install in missing) else 0)")
    return "\n".join(code) + "\n"


##################################
# Remote paths and commands
##################################

def check_remote_path(path, what="venv path"):
    """Return the remote directory (without a trailing '/') or raise ValueError"""
    path = str(path or "").strip().replace("\\", "/")
    if not _REMOTE_PATH_RE.match(path) or ".." in path.split("/"):
        raise ValueError(f"Invalid remote {what} {path!r}: use an absolute path or '~/...' "
                         "with letters, digits and . _ - + @ % only")
    path = path.rstrip("/")
    if path in ("", "~"):
        raise ValueError(f"The remote {what} must not be the home or root directory")
    return path


def quote_path(path):
    """A remote path for the POSIX shell; a leading '~/' stays unquoted (expanded)"""
    if path.startswith("~/"):
        return "~/" + shlex.quote(path[2:])
    return shlex.quote(path)


def default_venv_path(project_dir, user_dir=""):
    """<project dir>/<user dir>/pynari-venv (the directory of the BRaaS-HPC
    cluster preset and the working group / user name); '' when the project
    dir is not known"""
    project_dir = str(project_dir or "").strip().rstrip("/")
    if not project_dir:
        return ""
    parts = [project_dir]
    if user_dir and re.match(r"^[A-Za-z0-9_.+@%-]+$", user_dir) and user_dir not in (".", ".."):
        parts.append(user_dir)
    parts.append(DEFAULT_VENV_NAME)
    return "/".join(parts)


def env_script_candidates(env_script="", search_dirs=(), install_dir=""):
    """Environment scripts sourced before python is used (the first that
    exists): env_script, else env.sh of install_dir (pynari installed by the
    add-on, see pynari_install.py), of $BRAAS_HPC_INTERACTIVE_SW and of the
    directories braas-hpc-interactive-sw in search_dirs (like the
    run_pynari_server_*.sh scripts of braas-hpc-interactive)"""
    if env_script:
        return [check_remote_path(env_script, "environment script")]
    candidates = ["$BRAAS_HPC_INTERACTIVE_SW/env.sh"]
    if install_dir:
        candidates.insert(0, check_remote_path(install_dir, "install directory") + "/env.sh")
    for d in search_dirs:
        try:
            d = check_remote_path(d, "directory")
        except ValueError:
            continue
        c = d + "/braas-hpc-interactive-sw/env.sh"
        if c not in candidates:
            candidates.append(c)
    if "~/braas-hpc-interactive-sw/env.sh" not in candidates:
        candidates.append("~/braas-hpc-interactive-sw/env.sh")
    return candidates


def _env_snippet(candidates, required):
    words = ['"${BRAAS_HPC_INTERACTIVE_SW:-/nonexistent}/env.sh"' if c.startswith("$BRAAS_HPC_INTERACTIVE_SW/")
             else quote_path(c) for c in candidates]
    missing = ("echo 'ERROR: environment script not found: " + " ".join(candidates).replace("'", "") + "'; exit 7"
               if required else "echo 'Warning: no environment script found, python from PATH is used'")
    return ("ENV_SH=; for f in " + " ".join(words) + "; do if [ -f \"$f\" ]; then ENV_SH=$f; break; fi; done; "
            "if [ -n \"$ENV_SH\" ]; then echo \"source $ENV_SH\"; . \"$ENV_SH\"; else " + missing + "; fi")


def _python_word(python):
    if not re.match(r"^[A-Za-z0-9_./+-]+$", python or ""):
        raise ValueError(f"Invalid python command {python!r}")
    return python


# Run by the cluster python (not the venv one) before pip: prints name==version of every
# distribution the system already provides (cray-python, PYTHONPATH), except pip tools and
# the packages named in argv. Used as pip constraints, so installing e.g. vtk does not pull a
# newer numpy into the venv that would shadow the cluster numpy (and break scipy & co.).
_CONSTRAINTS_SOURCE = '''import re, sys
try:
    import importlib.metadata as md
except ImportError:
    sys.exit(0)
norm = lambda n: re.sub(r"[-_.]+", "-", n).lower()
skip = set(norm(a) for a in sys.argv[1:]) | {"pip", "setuptools", "wheel"}
pins = {}
for d in md.distributions():
    name, ver = d.metadata["Name"], d.version
    if not name or not ver or norm(name) in skip or norm(name) in pins:
        continue
    if re.match(r"^[0-9][0-9A-Za-z.!+-]*$", ver):
        pins[norm(name)] = name + "==" + ver
print("\\n".join(sorted(pins.values())))
'''


def build_install_command(venv_path, requirements, env_script="", search_dirs=(), python="python3",
                          recreate=False, upgrade_pip=True, log_lines=40, install_dir=""):
    """Remote command (one line) that installs the requirements into the venv:

    - sources the environment script (env_script_candidates()),
    - makes the venv with --system-site-packages (again with recreate),
    - writes <venv>/requirements.txt and runs pip install -r on it, with
      <venv>/constraints.txt pinning the packages the cluster already
      provides (except the requested ones), so they are not upgraded in the venv,
    - checks the modules with the venv python (check_source()).

    The output goes into <venv>.install.log (next to the venv: --clear
    empties the venv directory); the command prints its last
    log_lines lines and 'PYNARI_MODULES_STATUS=<code>' (0 = OK).
    """
    venv = check_remote_path(venv_path)
    requirements = [check_requirement(r) for r in requirements]
    install = [r.spec for r in requirements if r.install]
    py = _python_word(python)
    qv = quote_path(venv)
    log = quote_path(venv + ".install.log")
    candidates = env_script_candidates(env_script, search_dirs, install_dir)
    pip_req = "printf '%s\\n' " + " ".join(shlex.quote(s) for s in install) + " > " + qv + "/requirements.txt" \
        if install else ": > " + qv + "/requirements.txt"
    venv_cmd = py + " -m venv --system-site-packages" + (" --clear" if recreate else "") + " " + qv
    steps = [
        "echo \"== $(date) $(hostname)\"",
        _env_snippet(candidates, required=bool(env_script)),
        "echo \"python: $(command -v " + py + ") $(" + py + " -V 2>&1)\"",
        # a new venv (or recreate): python -m venv; -x test keeps an existing one
        ("" if recreate else "if [ -x " + qv + "/bin/python ]; then echo 'venv exists'; else ")
        + venv_cmd + " || exit 2"
        + ("; " + qv + "/bin/python -m pip install --no-cache-dir --upgrade pip || true" if upgrade_pip else "")
        + ("" if recreate else "; fi"),
        pip_req,
        "echo 'requirements:'; cat " + qv + "/requirements.txt",
        (py + " -c " + shlex.quote(_CONSTRAINTS_SOURCE) + " "
         + " ".join(shlex.quote(n) for n in (requirement_name(s) for s in install) if n)
         + " > " + qv + "/constraints.txt 2>/dev/null || : > " + qv + "/constraints.txt; "
         + "echo \"constraints: $(wc -l < " + qv + "/constraints.txt) packages of the cluster kept\"") if install else "",
        ("PIP_DISABLE_PIP_VERSION_CHECK=1 " + qv + "/bin/python -m pip install --no-cache-dir -c "
         + qv + "/constraints.txt -r " + qv + "/requirements.txt || { echo 'pip failed; if a requirement needs a newer "
         "version of a package the cluster provides, add that package with the version to the requirements "
         "(named packages are not pinned)'; exit 3; }") if install else "echo 'nothing to install'",
        qv + "/bin/python -c " + shlex.quote("exec(" + repr(check_source(venv, requirements)) + ")"),
    ]
    inner = "; ".join(s for s in steps if s)
    script = ("mkdir -p " + qv + " || { echo PYNARI_MODULES_STATUS=5; exit 0; }; "
              "( " + inner + " ) > " + log + " 2>&1; RC=$?; "
              "tail -n " + str(int(log_lines)) + " " + log + "; "
              "echo PYNARI_MODULES_STATUS=$RC; exit 0")
    return "bash -c " + shlex.quote(script)


def build_check_command(venv_path, requirements, env_script="", search_dirs=(), python="python3", install_dir=""):
    """Remote command (one line, changes nothing) that checks the modules
    with the venv python (or python of the environment when there is no
    venv); prints the result and 'PYNARI_MODULES_STATUS=<code>'"""
    venv = check_remote_path(venv_path)
    requirements = [check_requirement(r) for r in requirements]
    py = _python_word(python)
    qv = quote_path(venv)
    source = shlex.quote("exec(" + repr(check_source(venv, requirements)) + ")")
    inner = "; ".join([
        _env_snippet(env_script_candidates(env_script, search_dirs, install_dir), required=bool(env_script)),
        "if [ -x " + qv + "/bin/python ]; then PY=" + qv + "/bin/python; else echo 'venv not found: " + venv
        + "'; PY=" + py + "; fi",
        "$PY -c " + source,
    ])
    script = "( " + inner + " ) 2>&1; echo PYNARI_MODULES_STATUS=$?; exit 0"
    return "bash -c " + shlex.quote(script)


def parse_status(output):
    """(status code, output without the status line) of a remote command;
    code None when the status line is missing"""
    output = output or ""
    match = None
    for match in re.finditer(r"^PYNARI_MODULES_STATUS=(\d+)\s*$", output, re.M):
        pass
    if match is None:
        return None, output
    return int(match.group(1)), output[:match.start()].rstrip()


def status_message(code):
    if code is None:
        return "no result from the cluster"
    return STATUS_MESSAGES.get(code, f"error {code}")
