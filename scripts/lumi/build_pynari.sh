#!/bin/bash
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

# Super build of pynari with Barney and Visionaray on LUMI-G (CSC; x86_64, AMD EPYC, AMD MI250X):
#   ANARI-SDK -> Barney (CPU/Embree renderer, ANARI device "barney_cpu"; with MPI)
#             -> Visionaray -> anari-visionaray (ANARI devices "visionaray" (CPU)
#                and "visionaray_hip" (AMD MI250X GPUs of LUMI-G, ROCm/HIP))
#             -> pynari (Python module)
#             -> BRaaS-HPC RenderEngine (Python module braas_hpc_renderengine_dll)
# and <dir>/env.sh, which sets up everything the scripts of the PYNARI Composer
# need. The pynari server of BRaaS-HPC-Interactive (run_pynari_server_*.sh)
# and the Python Modules panel of the PYNARI Composer source this file.
#
# usage: build_pynari.sh [options] <dir> [stage...]
#   <dir>      install directory, outside of the home directory, e.g.
#              /scratch/project_<number>/<user>/braas-hpc-interactive-sw
#              (the pynari server finds it next to the braas-hpc-interactive
#              scripts under the name braas-hpc-interactive-sw)
#   stages     sources anari barney visionaray pynari renderengine env test (default: all)
#   --update   update the sources that are already in <dir>/src (git, fast forward)
#   --clean    compile everything again
#   --link <path>  also make the symbolic link <path> -> <dir> (for a <dir> that
#              is not next to the braas-hpc-interactive scripts)
#   --detach   build in the background, output in <dir>/build.log
#   -j <n>     parallel build jobs (default 16)
#   -h         this help
#
# Started by the PYNARI Composer add-on (Python Modules > Install pynari), or by
# hand on a login node (the sources are downloaded from GitHub). It can be run
# again at any time: finished parts are not built again.
#
# Repositories and branches can be changed in the environment: ANARI_REPO,
# ANARI_BRANCH, BARNEY_REPO, BARNEY_BRANCH, VISIONARAY_REPO, VISIONARAY_BRANCH,
# ANARI_VISIONARAY_REPO, ANARI_VISIONARAY_BRANCH, PYNARI_REPO, PYNARI_BRANCH,
# RENDERENGINE_REPO, RENDERENGINE_BRANCH; the modules with LUMI_MODULES and
# LUMI_BUILD_MODULES (e.g. another LUMI software stack), ROCm with LUMI_HIP_MODULES.
#
# For the LUMI-G nodes: Barney renders on their CPUs (Barney has no AMD GPU
# backend), Visionaray also on their GPUs (visionaray_hip). The CPU devices run
# on LUMI-C nodes as well. The directory can be the one of
# scripts/lumi-slurm/sw/build_cpu.sh of BRaaS-HPC-Interactive: the sources are
# used again, its hsBlender (HayStack) stays.
#
# <dir>/build.status holds the state: running|done|failed <stage> <host> <pid> <time>.

set -eo pipefail

#####################################################################################################################
# LUMI

CLUSTER=LUMI
ARCH=x86_64

# Run time (also in env.sh). LUMI-G software stack with the GNU compilers and Cray MPICH
# (Barney MPI, mpi4py); cray-python has numpy and mpi4py. Pillow (PILImage node) and a
# missing mpi4py are installed with pip into <dir>/install/python (stage pynari).
# No "module purge": it removes the Cray PE.
MODULES=${LUMI_MODULES:-"LUMI/25.03 partition/G PrgEnv-gnu/8.6.0 cray-python/3.11.7"}
BUILD_MODULES=${LUMI_BUILD_MODULES:-"buildtools/25.03"}
# ROCm for the HIP device of Visionaray (the version of the LUMI/25.03 stack)
HIP_MODULES=${LUMI_HIP_MODULES:-"rocm/6.3.4"}
HIP_ARCH=gfx90a   # MI250X

#####################################################################################################################
# Sources

ANARI_REPO=${ANARI_REPO:-https://github.com/jar091/ANARI-SDK.git}
ANARI_BRANCH=${ANARI_BRANCH:-mjar/devel}
BARNEY_REPO=${BARNEY_REPO:-https://github.com/jar091/barney.git}
BARNEY_BRANCH=${BARNEY_BRANCH:-mjar/devel}
VISIONARAY_REPO=${VISIONARAY_REPO:-https://github.com/jar091/visionaray.git}
VISIONARAY_BRANCH=${VISIONARAY_BRANCH:-mjar/devel}
ANARI_VISIONARAY_REPO=${ANARI_VISIONARAY_REPO:-https://github.com/jar091/anari-visionaray.git}
ANARI_VISIONARAY_BRANCH=${ANARI_VISIONARAY_BRANCH:-mjar/devel}
PYNARI_REPO=${PYNARI_REPO:-https://github.com/jar091/pynari.git}
PYNARI_BRANCH=${PYNARI_BRANCH:-mjar/devel}
RENDERENGINE_REPO=${RENDERENGINE_REPO:-https://github.com/It4innovations/braas-hpc-renderengine.git}
RENDERENGINE_BRANCH=${RENDERENGINE_BRANCH:-main}

ALL_STAGES="sources anari barney visionaray pynari renderengine env test"

#####################################################################################################################
# Arguments

usage() { sed -n '/^# Super build/,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }
die() { echo "ERROR: $*" >&2; exit 1; }

UPDATE=0; CLEAN=0; DETACH=0; LINK=; J=${J:-16}; ARGS=(); PASS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --update) UPDATE=1; PASS+=("$1") ;;
    --clean) CLEAN=1; PASS+=("$1") ;;
    --detach) DETACH=1 ;;
    --link) [ $# -ge 2 ] || die "--link needs a path"; LINK=$2; shift ;;
    -j) [ $# -ge 2 ] || die "-j needs a number"; J=$2; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) die "unknown option $1 (see -h)" ;;
    *) ARGS+=("$1") ;;
  esac
  shift
done
[ ${#ARGS[@]} -ge 1 ] || { usage >&2; exit 1; }
[[ "${J}" =~ ^[1-9][0-9]*$ ]] || die "-j ${J}: not a number"
STAGES=${ARGS[*]:1}; STAGES=${STAGES:-${ALL_STAGES}}
for s in ${STAGES}; do
  case " ${ALL_STAGES} " in *" ${s} "*) ;; *) die "unknown stage ${s} (${ALL_STAGES})" ;; esac
done
[ "$(uname -m)" = "${ARCH}" ] || die "this is a $(uname -m) machine; the build for ${CLUSTER} needs ${ARCH} (a login node of LUMI)"

# Never into the home directory (small quota); links like ~/project are resolved first
check_path() { # <path>: prints the absolute path
  local path; path=$(realpath -m -- "$1")
  case "${path}/" in
    "$(realpath -m -- "${HOME}")/"*|"${HOME}/"*)
      die "${path} is in the home directory: use a directory of the project, e.g. /scratch/project_<number>/${USER}/braas-hpc-interactive-sw" ;;
  esac
  [[ "${path}" =~ ^/[A-Za-z0-9_.+@%/-]+$ ]] || die "unsupported characters in the path ${path}"
  echo "${path}"
}
SW=$(check_path "${ARGS[0]}")
if [ -n "${LINK}" ]; then
  # only the directory is resolved, the link itself may exist already
  LINK=$(check_path "$(dirname -- "${LINK}")")/$(basename -- "${LINK}")
fi
mkdir -p "${SW}" || die "cannot create ${SW}"

#####################################################################################################################
# State: <dir>/build.status, one build at a time

STATUS=${SW}/build.status
STAGE=start
HOST=$(hostname -s)

if [ -f "${STATUS}" ]; then
  read -r o_state o_stage o_host o_pid _ < "${STATUS}" || true
  if [ "${o_state}" = running ]; then
    if [ "${o_host}" = "${HOST}" ]; then
      ! kill -0 "${o_pid}" 2>/dev/null || die "a build is already running in ${SW} (process ${o_pid}, stage ${o_stage})"
    elif [ -n "$(find "${SW}/build.log" -mmin -30 2>/dev/null)" ]; then
      die "a build is already running in ${SW} on ${o_host} (stage ${o_stage}); if it is not, remove ${STATUS}"
    fi
  fi
fi
if [ ${DETACH} -eq 1 ]; then
  LOG=${SW}/build.log
  [ -z "${LINK}" ] || PASS+=(--link "${LINK}")
  # shellcheck disable=SC2086
  nohup setsid bash "${BASH_SOURCE[0]}" -j "${J}" "${PASS[@]}" "${SW}" ${STAGES} > "${LOG}" 2>&1 < /dev/null &
  # wait until the build has written its state
  for _ in $(seq 100); do
    ! grep -q " $! " "${STATUS}" 2>/dev/null || { echo "build started on ${HOST} (process $!), log: ${LOG}"; exit 0; }
    kill -0 $! 2>/dev/null || break
    sleep 0.1
  done
  cat "${LOG}"
  die "the build did not start"
fi

set_status() { echo "$1 ${STAGE} ${HOST} $$ $(date +%Y-%m-%dT%H:%M:%S)" > "${STATUS}"; }
finish() {
  local rc=$?
  if [ ${rc} -eq 0 ]; then set_status "done"; echo "######## DONE"
  else set_status failed; echo "######## FAILED in the stage '${STAGE}' (exit code ${rc})"; fi
}
trap finish EXIT
trap 'exit 130' INT TERM HUP
set_status running

#####################################################################################################################
# Build environment: nothing is written into the home directory

export XDG_CACHE_HOME=${SW}/build/cache
export PIP_CACHE_DIR=${SW}/build/cache/pip
export PIP_DISABLE_PIP_VERSION_CHECK=1
export PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1
unset PYTHONPATH CMAKE_PREFIX_PATH CPATH
# do not ask for a password when a repository is not public
export GIT_TERMINAL_PROMPT=0

type module >/dev/null 2>&1 || . /etc/profile >/dev/null 2>&1 || true
type module >/dev/null 2>&1 || die "the module command is not available"
# shellcheck disable=SC2086
module load ${MODULES} ${BUILD_MODULES} || die "cannot load the modules: ${MODULES} ${BUILD_MODULES}"
# shellcheck disable=SC2086
module load ${HIP_MODULES} || die "cannot load ROCm (${HIP_MODULES}; see 'module spider rocm', set LUMI_HIP_MODULES)"
[ -n "${ROCM_PATH}" ] && [ -x "${ROCM_PATH}/llvm/bin/clang++" ] \
  || die "ROCm not found: ROCM_PATH='${ROCM_PATH}' has no llvm/bin/clang++ (modules: ${HIP_MODULES})"
echo "ROCm: ${ROCM_PATH}"
for c in git cmake python3; do
  command -v ${c} >/dev/null || die "${c} not found (modules: ${MODULES} ${BUILD_MODULES})"
done
# GNU compilers of the Cray PE (gcc-native): gcc-<version>; gcc may be the old one of the system
CC_BIN=; CXX_BIN=
for v in "" -14 -13 -12 -11; do
  if command -v "gcc${v}" >/dev/null && command -v "g++${v}" >/dev/null \
     && [ "$("gcc${v}" -dumpversion | cut -d. -f1)" -ge 11 ]; then
    CC_BIN=$(command -v "gcc${v}"); CXX_BIN=$(command -v "g++${v}"); break
  fi
done
[ -n "${CC_BIN}" ] || die "no gcc 11 or newer (gcc: $(gcc -dumpversion 2>/dev/null); modules: ${MODULES})"
python3 -c "import numpy" 2>/dev/null || die "python3 ($(command -v python3)) has no numpy (modules: ${MODULES})"
echo "${CXX_BIN} $(${CXX_BIN} -dumpfullversion), $(cmake --version | head -n 1), $(python3 --version) ($(command -v python3))"

# Cray MPICH for Barney MPI: its mpicc/mpicxx (in MPICH_DIR/bin) show CMake the flags of the GNU compilers
MPI_OPTIONS=()
[ -n "${MPICH_DIR}" ] || die "MPICH_DIR is not set: cray-mpich is not loaded (modules: ${MODULES})"
if [ -x "${MPICH_DIR}/bin/mpicxx" ]; then
  MPI_OPTIONS=(-DMPI_C_COMPILER="${MPICH_DIR}/bin/mpicc" -DMPI_CXX_COMPILER="${MPICH_DIR}/bin/mpicxx")
else
  MPI_OPTIONS=(-DMPI_HOME="${MPICH_DIR}")
fi
echo "MPI: ${MPICH_DIR}"

P=${SW}/install
PY=$(command -v python3)
CMAKE_COMMON=(
  -DCMAKE_BUILD_TYPE=Release
  -DCMAKE_INSTALL_PREFIX="${P}" -DCMAKE_PREFIX_PATH="${P}" -DCMAKE_INSTALL_LIBDIR=lib64
  -DCMAKE_C_COMPILER="${CC_BIN}" -DCMAKE_CXX_COMPILER="${CXX_BIN}"
  -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON
  -DCMAKE_EXPORT_NO_PACKAGE_REGISTRY=ON -DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF
  -DPython3_EXECUTABLE="${PY}" -DPython_EXECUTABLE="${PY}"
)

echo "######## pynari with Barney for ${CLUSTER} (CPU/Embree) in ${SW}"
echo "host: ${HOST}, jobs: ${J}, stages: ${STAGES}"
echo "modules: ${MODULES} ${BUILD_MODULES}"

#####################################################################################################################
# Stages

get_source() { # <name> <repository> <branch>
  local name=$1 repo=$2 branch=$3 dir=${SW}/src/$1
  if [ ! -d "${dir}" ]; then
    echo "clone ${repo} (${branch})"
    # under a temporary name: an interrupted clone is not taken for complete sources
    local tmp; tmp=$(mktemp -d "${SW}/src/.clone-XXXXXX")
    git clone -q -b "${branch}" "${repo}" "${tmp}/${name}"
    git -C "${tmp}/${name}" submodule update -q --init --recursive
    mv "${tmp}/${name}" "${dir}"
    rmdir "${tmp}"
  elif [ ${UPDATE} -eq 1 ]; then
    echo "update ${dir} (${branch})"
    git -C "${dir}" fetch -q "${repo}" "${branch}"
    git -C "${dir}" merge -q --ff-only FETCH_HEAD \
      || die "${dir} has other changes: update it by hand or move it away"
    git -C "${dir}" submodule sync -q --recursive
    git -C "${dir}" submodule update -q --init --recursive
  fi
  echo "${name}: $(git -C "${dir}" log -1 --format='%h %cs %s')"
}

build() { # <name> [cmake options...]: configure, build and install
  local name=$1; shift
  [ -d "${SW}/src/${name}" ] || die "${SW}/src/${name} not found: run the stage 'sources' first"
  local fresh=()
  [ ${CLEAN} -eq 0 ] || fresh=(--clean-first)
  cmake -S "${SW}/src/${name}" -B "${SW}/build/${name}" "${CMAKE_COMMON[@]}" "$@"
  cmake --build "${SW}/build/${name}" -j "${J}" "${fresh[@]}"
  cmake --install "${SW}/build/${name}" > "${SW}/build/${name}/install.log"
}

stage_sources() {
  mkdir -p "${SW}/src"
  get_source ANARI-SDK "${ANARI_REPO}" "${ANARI_BRANCH}"
  get_source barney "${BARNEY_REPO}" "${BARNEY_BRANCH}"
  get_source visionaray "${VISIONARAY_REPO}" "${VISIONARAY_BRANCH}"
  get_source anari-visionaray "${ANARI_VISIONARAY_REPO}" "${ANARI_VISIONARAY_BRANCH}"
  get_source pynari "${PYNARI_REPO}" "${PYNARI_BRANCH}"
  get_source braas-hpc-renderengine "${RENDERENGINE_REPO}" "${RENDERENGINE_BRANCH}"
}

stage_anari() {
  build ANARI-SDK -DBUILD_EXAMPLES=OFF -DBUILD_VIEWER=OFF -DBUILD_TESTING=OFF -DBUILD_CTS=OFF \
    -DBUILD_HELIDE_DEVICE=ON -DBUILD_REMOTE_DEVICE=OFF
}

stage_barney() {
  # multiple scattering: Principled Volume node, "Volume Multi Scatter" of the Renderer node
  build barney -DBARNEY_BACKEND_CPU=ON -DBARNEY_BACKEND_OPTIX=OFF -DBARNEY_BACKEND_CUDA=OFF \
    -DBARNEY_MPI=ON -DBARNEY_USE_MULTI_SCATTERING=ON "${MPI_OPTIONS[@]}"
}

stage_visionaray() {
  # Visionaray: header library (the HIP code is compiled in anari-visionaray)
  build visionaray -DVSNRAY_ENABLE_CUDA=OFF -DVSNRAY_ENABLE_HIP=OFF -DVSNRAY_ENABLE_COMMON=OFF \
    -DVSNRAY_ENABLE_VIEWER=OFF -DVSNRAY_ENABLE_EXAMPLES=OFF -DVSNRAY_ENABLE_UNITTESTS=OFF \
    -DVSNRAY_ENABLE_TBB=OFF -DVSNRAY_ENABLE_WARNINGS=OFF
  # ANARI devices: visionaray (CPU) and visionaray_hip (GPU, ROCm found through ROCM_PATH)
  # The HIP code is compiled with the headers of libstdc++ of gcc 13: ROCm 6.3 clang cannot
  # compile std::clamp & co. of gcc 14 in device code (__glibcxx_assert_fail is host only)
  local hip_flags=""
  if command -v g++-13 >/dev/null; then
    hip_flags="--gcc-install-dir=$(dirname "$(g++-13 -print-libgcc-file-name)")"
  fi
  build anari-visionaray -DCMAKE_PREFIX_PATH="${P};${ROCM_PATH}" \
    -DANARI_VISIONARAY_ENABLE_CUDA=OFF -DANARI_VISIONARAY_ENABLE_HIP=ON \
    -DCMAKE_HIP_COMPILER="${ROCM_PATH}/llvm/bin/clang++" -DCMAKE_HIP_ARCHITECTURES="${HIP_ARCH}" \
    -DCMAKE_HIP_FLAGS="${hip_flags}"
}

stage_pynari() {
  build pynari -DPYNARI_ENABLE_CUDA=OFF
  # Python modules that cray-python does not have, next to pynari (in PYTHONPATH of env.sh)
  local missing=()
  python3 -c "import PIL" 2>/dev/null || missing+=(Pillow)
  python3 -c "import mpi4py" 2>/dev/null || missing+=(mpi4py)
  if [ ${#missing[@]} -gt 0 ]; then
    echo "pip: ${missing[*]}"
    # mpi4py is compiled with Cray MPICH
    MPICC=cc python3 -m pip install --no-user --upgrade --target "${P}/python" "${missing[@]}"
  fi
}

stage_renderengine() {
  # CPU only: no GPUJPEG and no CUDA codecs; no OpenGL on the cluster (EPOXY)
  build braas-hpc-renderengine -DWITH_CLIENT_GPUJPEG=OFF -DWITH_CLIENT_HDR_BLOCK_CODEC=OFF \
    -DWITH_CLIENT_EPOXY=OFF -DWITH_CLIENT_LHC=OFF
  # the Python module loads the library next to it
  local module=${P}/python/braas_hpc_renderengine_dll
  mkdir -p "${module}"
  cp "${SW}/src/braas-hpc-renderengine/python/braas_hpc_renderengine_dll/__init__.py" "${module}/"
  local lib
  lib=$(find "${P}/lib64" "${P}/lib" "${SW}/build/braas-hpc-renderengine" -name libbraas_hpc_renderengine.so 2>/dev/null | head -n 1)
  [ -n "${lib}" ] || die "libbraas_hpc_renderengine.so was not built"
  cp "${lib}" "${module}/"
}

stage_env() {
  cat > "${SW}/env.sh.tmp" <<ENV
# Environment of pynari with Barney on ${CLUSTER} (written by build_pynari.sh)
# /etc/profile and module load do not end with 0 everywhere: without set -e here
case \$- in *e*) _braas_hpc_errexit=1; set +e ;; *) _braas_hpc_errexit= ;; esac
type module >/dev/null 2>&1 || . /etc/profile >/dev/null 2>&1
module load ${MODULES} >/dev/null 2>&1
# ROCm: the HIP device visionaray_hip
module load ${HIP_MODULES} >/dev/null 2>&1
export BRAAS_HPC_INTERACTIVE_SW=${SW}
export PATH=${P}/bin:\${PATH}
# CRAY_LD_LIBRARY_PATH: libraries of the Cray PE (MPICH) at run time
export LD_LIBRARY_PATH=${P}/lib64:${P}/lib\${CRAY_LD_LIBRARY_PATH:+:\${CRAY_LD_LIBRARY_PATH}}\${LD_LIBRARY_PATH:+:\${LD_LIBRARY_PATH}}
export PYTHONPATH=${P}/python:${P}/lib64\${PYTHONPATH:+:\${PYTHONPATH}}
export ANARI_LIBRARY=\${ANARI_LIBRARY:-barney_cpu}
[ -z "\${_braas_hpc_errexit}" ] || set -e; unset _braas_hpc_errexit
ENV
  mv "${SW}/env.sh.tmp" "${SW}/env.sh"
  echo "written ${SW}/env.sh"
  if [ -n "${LINK}" ] && [ "$(realpath -m -- "${LINK}")" != "${SW}" ]; then
    # an existing file or directory is kept, only a link is replaced
    if [ -e "${LINK}" ] && [ ! -L "${LINK}" ]; then
      # e.g. the software of scripts/lumi-slurm/sw/build_cpu.sh: it is kept
      echo "WARNING: ${LINK} exists and is not a link: the pynari server uses it, not ${SW}"
      echo "WARNING: rename it, or set BRAAS_HPC_INTERACTIVE_SW=${SW} for the server"
    else
      mkdir -p "$(dirname "${LINK}")"
      ln -sfn "${SW}" "${LINK}"
      echo "link ${LINK} -> ${SW}"
    fi
  fi
}

stage_test() {
  cat > "${SW}/build/test_pynari.py" <<'TEST'
"""Renders a triangle with the environment of env.sh and checks the image."""
import sys
import numpy as np
import PIL
import braas_hpc_renderengine_dll as dll
import mpi4py
import pynari as anari

print("python", sys.version.split()[0], "numpy", np.__version__, "pillow", PIL.__version__, "mpi4py", mpi4py.__version__)
print("pynari", anari.__file__)
print("render engine", dll.__file__, "features", dll.get_build_features())
if sys.argv[1:] == ["import"]:
    sys.exit(0)

size = 64
device = anari.newDevice("default")
camera = device.newCamera("perspective")
for name, value in (("position", (0., 0., 3.)), ("direction", (0., 0., -1.)), ("up", (0., 1., 0.))):
    camera.setParameter(name, anari.FLOAT32_VEC3, value)
camera.setParameter("aspect", anari.FLOAT32, 1.0)
camera.commitParameters()

geometry = device.newGeometry("triangle")
vertices = np.array([-1, -1, 0, 1, -1, 0, 0, 1, 0], dtype=np.float32)
geometry.setParameter("vertex.position", anari.ARRAY1D, device.newArray1D(anari.FLOAT32_VEC3, vertices))
geometry.commitParameters()
material = device.newMaterial("matte")
material.setParameter("color", anari.FLOAT32_VEC3, (1., 0., 0.))
material.commitParameters()
surface = device.newSurface()
surface.setParameter("geometry", anari.GEOMETRY, geometry)
surface.setParameter("material", anari.MATERIAL, material)
surface.commitParameters()
world = device.newWorld()
world.setParameterArray1D("surface", anari.SURFACE, [surface])
world.commitParameters()

renderer = device.newRenderer("default")
renderer.setParameter("ambientRadiance", anari.FLOAT32, 1.0)
renderer.setParameter("background", anari.FLOAT32_VEC4, (0., 0., 1., 1.))
renderer.setParameter("pixelSamples", anari.INT32, 16)
renderer.commitParameters()
frame = device.newFrame()
frame.setParameter("size", anari.uint2, [size, size])
frame.setParameter("channel.color", anari.DATA_TYPE, anari.FLOAT32_VEC4)
frame.setParameter("renderer", anari.RENDERER, renderer)
frame.setParameter("camera", anari.CAMERA, camera)
frame.setParameter("world", anari.WORLD, world)
frame.commitParameters()
frame.render()
image = np.array(frame.get("channel.color")).reshape(size, size, 4)
center, corner = image[size // 2, size // 2], image[2, 2]
print("center", center, "corner", corner)
assert corner[2] > 0.5 and corner[0] < 0.1, "the background is not blue"
if sys.argv[2:] == ["strict"]:
    assert center[0] > 0.1 and center[2] < 0.1, "the triangle is not red"
else:  # the lighting of the default renderer differs between the devices
    assert abs(center - corner).max() > 0.1, "no triangle in the image"
print("image OK")
TEST
  # like the pynari server: a new shell with the default environment of the system
  # (/etc/profile) and env.sh only; barney_cpu renders on the login node as well
  local device check
  for device in barney_cpu:strict visionaray:loose; do
    check=${device#*:}; device=${device%%:*}
    echo "######## test: ANARI device ${device}"
    env -i HOME="${HOME}" USER="${USER}" LOGNAME="${LOGNAME:-${USER}}" PATH=/usr/local/bin:/usr/bin:/bin \
      PYTHONDONTWRITEBYTECODE=1 ANARI_LIBRARY="${device}" \
      bash -c "set -e; source '${SW}/env.sh'; python3 '${SW}/build/test_pynari.py' render ${check}"
  done
  # the HIP device needs a GPU of LUMI-G: here only its libraries are checked
  local hip
  hip=$(find "${P}/lib64" "${P}/lib" -name 'libanari_library_visionaray_hip.so' 2>/dev/null | head -n 1)
  [ -n "${hip}" ] || die "libanari_library_visionaray_hip.so was not installed"
  if env -i HOME="${HOME}" PATH=/usr/bin:/bin bash -c "source '${SW}/env.sh'; ldd '${hip}'" | grep "not found"; then
    die "${hip}: libraries not found (above)"
  fi
  echo "visionaray_hip: ${hip} (runs on LUMI-G nodes)"
}

#####################################################################################################################

for STAGE in ${STAGES}; do
  set_status running
  echo "######## ${STAGE} $(date +%H:%M:%S)"
  "stage_${STAGE}"
done
