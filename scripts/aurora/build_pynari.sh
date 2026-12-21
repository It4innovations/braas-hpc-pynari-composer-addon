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

# Super build of pynari with Barney, CyclesPhi and Photon on Aurora (ALCF; x86_64, Intel Xeon Max,
# Intel Data Center GPU Max 1550):
#   ANARI-SDK -> Barney (CPU/Embree renderer, ANARI device "barney_cpu"; with MPI)
#             -> CyclesPhi (ANARI device "cycles": Embree on the CPUs, SYCL/oneAPI
#                on the Intel GPUs)
#             -> Photon (Kokkos; ANARI devices "photon": Embree on the CPUs, "photon_sycl":
#                SYCL on the Intel GPUs)
#             -> pynari (Python module)
#             -> BRaaS-HPC RenderEngine (Python module braas_hpc_renderengine_dll)
# and <dir>/env.sh, which sets up everything the scripts of the PYNARI Composer
# need. The pynari server of BRaaS-HPC-Interactive (run_pynari_server_gpu.sh)
# and the Python Modules panel of the PYNARI Composer source this file.
#
# usage: build_pynari.sh [options] <dir> [stage...]
#   <dir>      install directory, outside of the home directory, e.g.
#              /lus/flare/projects/<project>/<user>/braas-hpc-interactive-sw
#              (the pynari server finds it next to the braas-hpc-interactive
#              scripts under the name braas-hpc-interactive-sw)
#   stages     sources anari barney cyclesphi pynari renderengine env photon test (default: all)
#   --update   update the sources that are already in <dir>/src (git, fast forward)
#   --clean    compile everything again
#   --link <path>  also make the symbolic link <path> -> <dir> (for a <dir> that
#              is not next to the braas-hpc-interactive scripts)
#   --detach   build in the background, output in <dir>/build.log
#   -j <n>     parallel build jobs (default 16)
#   -h         this help
#
# Started by the PYNARI Composer add-on (Python Modules > Install pynari), or by
# hand on a login node (the sources are downloaded from GitHub, the libraries of
# CyclesPhi from projects.blender.org, Python modules from PyPI). It can be run
# again at any time: finished parts are not built again. The stage "test" renders
# with SYCL only on a node with Intel GPUs: run it again in a job.
#
# Environment of env.sh:
#   ANARI_LIBRARY         barney_cpu (default), cycles, photon or photon_sycl
#   CYCLES_ANARI_USE_GPU  device of "cycles": ONEAPI (default; the CPU when the
#                         node has no Intel GPU) or CPU
#
# Repositories and branches can be changed in the environment: ANARI_REPO,
# ANARI_BRANCH, BARNEY_REPO, BARNEY_BRANCH, CYCLESPHI_REPO, CYCLESPHI_BRANCH,
# PHOTON_REPO, PHOTON_BRANCH, KOKKOS_REPO, KOKKOS_BRANCH, PYNARI_REPO, PYNARI_BRANCH,
# RENDERENGINE_REPO, RENDERENGINE_BRANCH; the modules with AURORA_MODULES and
# AURORA_BUILD_MODULES (e.g. another oneapi version).
#
# <dir>/build.status holds the state: running|done|failed <stage> <host> <pid> <time>.

set -eo pipefail

#####################################################################################################################
# Aurora

CLUSTER=AURORA
ARCH=x86_64
GPU_ARCH=12.60.7   # Data Center GPU Max (PVC), see "ocloc ids pvc"

# Run time (also in env.sh): the default modules of Aurora (GNU compilers, oneAPI, MPICH for
# Barney MPI and mpi4py) and Python. The Python module has neither pip nor numpy: numpy, Pillow
# (PILImage node) and mpi4py are installed into <dir>/install/python (stage pynari).
MODULES=${AURORA_MODULES:-"gcc oneapi mpich python"}
BUILD_MODULES=${AURORA_BUILD_MODULES:-"cmake"}

#####################################################################################################################
# Sources

ANARI_REPO=${ANARI_REPO:-https://github.com/jar091/ANARI-SDK.git}
ANARI_BRANCH=${ANARI_BRANCH:-mjar/devel}
BARNEY_REPO=${BARNEY_REPO:-https://github.com/jar091/barney.git}
BARNEY_BRANCH=${BARNEY_BRANCH:-mjar/devel}
CYCLESPHI_REPO=${CYCLESPHI_REPO:-https://github.com/It4innovations/cyclesphi-anari.git}
CYCLESPHI_BRANCH=${CYCLESPHI_BRANCH:-cyclesphi_dev}
PHOTON_REPO=${PHOTON_REPO:-https://github.com/jar091/photon.git}
PHOTON_BRANCH=${PHOTON_BRANCH:-mjar/devel}
KOKKOS_REPO=${KOKKOS_REPO:-https://github.com/kokkos/kokkos.git}
KOKKOS_BRANCH=${KOKKOS_BRANCH:-5.2.2}
PYNARI_REPO=${PYNARI_REPO:-https://github.com/jar091/pynari.git}
PYNARI_BRANCH=${PYNARI_BRANCH:-mjar/devel}
RENDERENGINE_REPO=${RENDERENGINE_REPO:-https://github.com/It4innovations/braas-hpc-renderengine.git}
RENDERENGINE_BRANCH=${RENDERENGINE_BRANCH:-main}
# Precompiled libraries of Blender for CyclesPhi (Embree, DPC++, OpenImageIO, ...); the revision is
# the one of the submodule lib/linux_x64 of CyclesPhi
CYCLESPHI_LIBS_REPO=${CYCLESPHI_LIBS_REPO:-https://projects.blender.org/blender/lib-linux_x64.git}
# not needed by the ANARI device (1 GB)
CYCLESPHI_LIBS_EXCLUDE="llvm,python,osl,shaderc,usd,ffmpeg"
GIT_LFS_VERSION=3.7.1
GIT_LFS_SHA256=1c0b6ee5200ca708c5cebebb18fdeb0e1c98f1af5c1a9cba205a4c0ab5a5ec08

# photon after env: pynari can be used with the other devices even when Photon cannot be built
ALL_STAGES="sources anari barney cyclesphi pynari renderengine env photon test"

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
[ "$(uname -m)" = "${ARCH}" ] || die "this is a $(uname -m) machine; the build for ${CLUSTER} needs ${ARCH} (a login node of Aurora)"

# Never into the home directory (small quota); links like ~/project are resolved first
check_path() { # <path>: prints the absolute path
  local path; path=$(realpath -m -- "$1")
  case "${path}/" in
    "$(realpath -m -- "${HOME}")/"*|"${HOME}/"*)
      die "${path} is in the home directory: use a directory of the project, e.g. /lus/flare/projects/<project>/${USER}/braas-hpc-interactive-sw" ;;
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
unset PYTHONPATH
# do not ask for a password when a repository is not public
export GIT_TERMINAL_PROMPT=0

type module >/dev/null 2>&1 || . /etc/profile >/dev/null 2>&1 || true
type module >/dev/null 2>&1 || die "the module command is not available"
# shellcheck disable=SC2086
module load ${MODULES} ${BUILD_MODULES} || die "cannot load the modules: ${MODULES} ${BUILD_MODULES}"
# The modules of oneAPI add the headers and libraries of TBB, MKL, Level Zero... to the search paths
# of the compiler and of CMake: they would be used instead of the ones of the sources
unset CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH INCLUDE LIBRARY_PATH CMAKE_PREFIX_PATH
for c in git cmake gcc g++ python3 mpicc mpicxx ocloc; do
  command -v ${c} >/dev/null || die "${c} not found (modules: ${MODULES} ${BUILD_MODULES})"
done
CC_BIN=$(command -v gcc); CXX_BIN=$(command -v g++)
[ "$(gcc -dumpversion | cut -d. -f1)" -ge 12 ] || die "gcc $(gcc -dumpversion) is older than 12 (modules: ${MODULES})"
# the scripts of the PYNARI Composer need Python 3.8 or newer (importlib.metadata), numpy 3.11
python3 -c "import sys; sys.exit(sys.version_info < (3, 11))" \
  || die "python3 ($(command -v python3), $(python3 --version 2>&1)) is older than 3.11 (modules: ${MODULES})"
echo "${CXX_BIN} $(${CXX_BIN} -dumpfullversion), $(cmake --version | head -n 1), $(python3 --version) ($(command -v python3))"
# ocloc query also writes its answer into a file in the current directory
mkdir -p "${SW}/build"
echo "ocloc (Intel GPU compiler) $(cd "${SW}/build" && ocloc query OCL_DRIVER_VERSION 2>/dev/null | tr -d '\0' | head -n 1)"

# MPICH: its wrappers call the Intel compilers by default
export MPICH_CC=${CC_BIN} MPICH_CXX=${CXX_BIN}
MPI_OPTIONS=(-DMPI_C_COMPILER="$(command -v mpicc)" -DMPI_CXX_COMPILER="$(command -v mpicxx)")
echo "MPI: $(command -v mpicc)"

P=${SW}/install
PY=$(command -v python3)
CMAKE_COMMON=(
  -DCMAKE_BUILD_TYPE=Release
  -DCMAKE_INSTALL_PREFIX="${P}" -DCMAKE_PREFIX_PATH="${P}" -DCMAKE_INSTALL_LIBDIR=lib64
  -DCMAKE_C_COMPILER="${CC_BIN}" -DCMAKE_CXX_COMPILER="${CXX_BIN}"
  -DCMAKE_EXPORT_NO_PACKAGE_REGISTRY=ON -DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF
  -DPython3_EXECUTABLE="${PY}" -DPython_EXECUTABLE="${PY}"
)

echo "######## pynari with Barney (CPU/Embree), CyclesPhi and Photon (CPU, SYCL ${GPU_ARCH}) for ${CLUSTER} in ${SW}"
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

build() { # <name>[:<variant>] [cmake options...]: configure, build and install
  # a variant is another build of the same sources, in <dir>/build/<name>-<variant>
  local name=${1%%:*} dir=${SW}/build/${1/:/-}; shift
  [ -d "${SW}/src/${name}" ] || die "${SW}/src/${name} not found: run the stage 'sources' first"
  local fresh=()
  [ ${CLEAN} -eq 0 ] || fresh=(--clean-first)
  cmake -S "${SW}/src/${name}" -B "${dir}" "${CMAKE_COMMON[@]}" "$@"
  cmake --build "${dir}" -j "${J}" "${fresh[@]}"
  cmake --install "${dir}" > "${dir}/install.log"
}

find_git_lfs() { # a "git lfs" of the user, or the official binary in <dir>/build/tools
  if git lfs version >/dev/null 2>&1; then return; fi
  local tools=${SW}/build/tools name=git-lfs-linux-amd64-v${GIT_LFS_VERSION}.tar.gz
  if [ ! -x "${tools}/git-lfs" ]; then
    echo "download git-lfs ${GIT_LFS_VERSION}"
    mkdir -p "${tools}"
    curl -sSfL -o "${tools}/${name}" "https://github.com/git-lfs/git-lfs/releases/download/v${GIT_LFS_VERSION}/${name}"
    echo "${GIT_LFS_SHA256}  ${tools}/${name}" | sha256sum -c --quiet || die "${name}: wrong checksum"
    tar -xzf "${tools}/${name}" -C "${tools}" --strip-components=1 "git-lfs-${GIT_LFS_VERSION}/git-lfs"
    rm "${tools}/${name}"
  fi
  export PATH=${tools}:${PATH}
}

get_cyclesphi_libs() {
  local dir=${SW}/src/cyclesphi-libs rev
  # from the index: also right in the middle of a merge
  rev=$(git -C "${SW}/src/cyclesphi-anari/cyclesphi" rev-parse :lib/linux_x64)
  if [ "$(cat "${dir}/.complete" 2>/dev/null)" != "${rev}" ]; then
    echo "download ${CYCLESPHI_LIBS_REPO} (${rev:0:12}, about 1.2 GB)"
    find_git_lfs
    export GIT_LFS_SKIP_SMUDGE=1
    [ -d "${dir}/.git" ] || { git init -q "${dir}"; git -C "${dir}" remote add origin "${CYCLESPHI_LIBS_REPO}"; }
    rm -f "${dir}/.complete"
    # only in the configuration of this repository, not in ~/.gitconfig
    git -C "${dir}" lfs install --local --skip-smudge >/dev/null
    git -C "${dir}" fetch -q --depth 1 origin "${rev}"
    git -C "${dir}" checkout -q -f --detach "${rev}"
    git -C "${dir}" lfs pull --include="" --exclude="${CYCLESPHI_LIBS_EXCLUDE}"
    # the files are checked out: the second copy is not needed
    rm -rf "${dir}/.git/lfs/objects"
    echo "${rev}" > "${dir}/.complete"
  fi
  echo "cyclesphi-libs: ${rev:0:12}"
}

stage_sources() {
  mkdir -p "${SW}/src"
  get_source ANARI-SDK "${ANARI_REPO}" "${ANARI_BRANCH}"
  get_source barney "${BARNEY_REPO}" "${BARNEY_BRANCH}"
  get_source cyclesphi-anari "${CYCLESPHI_REPO}" "${CYCLESPHI_BRANCH}"
  get_cyclesphi_libs
  get_source kokkos "${KOKKOS_REPO}" "${KOKKOS_BRANCH}"
  get_source photon "${PHOTON_REPO}" "${PHOTON_BRANCH}"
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

stage_cyclesphi() {
  # Cycles is built with the libraries of Blender, its SYCL kernels with their DPC++ (the version
  # that CyclesPhi and their Embree are made for). The kernels are compiled ahead of time for the
  # GPUs of Aurora with the ocloc of the system: it belongs to the installed GPU driver, the newer
  # one of Blender does not. WITH_CYCLES_ONEAPI_SOFTWARE_TEXTURING: these GPUs have no texture
  # units, the kernels sample the images in software.
  local name=cyclesphi-anari libs=${SW}/src/cyclesphi-libs
  local kernel=libcycles_kernel_oneapi_aot.so
  [ -f "${libs}/.complete" ] || die "${libs} is not complete: run the stage 'sources' first"
  # DPC++ takes the C++ library of the gcc module; soname: without it the ANARI device would
  # keep the path of the kernel library in the build directory
  local sycl_flags
  sycl_flags="--gcc-install-dir=$(dirname "$("${CXX_BIN}" -print-libgcc-file-name)");-Wl,-soname,${kernel}"
  build ${name} -DWITH_LIBS_PRECOMPILED=ON -DCYCLES_LIB_DIR="${libs}" \
    -DANARI_CYCLES_USE_OPTIX=OFF -DANARI_CYCLES_USE_OIDN=ON -DANARI_CYCLES_BUILD_TEST=OFF \
    -DWITH_CYCLES_EMBREE=ON -DWITH_CYCLES_OPENSUBDIV=ON \
    -DWITH_CYCLES_DEVICE_ONEAPI=ON -DWITH_CYCLES_ONEAPI_BINARIES=ON \
    -DWITH_CYCLES_ONEAPI_SOFTWARE_TEXTURING=ON -DCYCLES_ONEAPI_SYCL_TARGETS=spir64_gen \
    -DCYCLES_ONEAPI_INTEL_BINARIES_ARCH="${GPU_ARCH}" -DSYCL_OFFLINE_COMPILER_PARALLEL_JOBS="${J}" \
    -DOCLOC_INSTALL_DIR="$(dirname "$(dirname "$(command -v ocloc)")")" -DIGC_INSTALL_DIR=/usr \
    -DSYCL_CPP_FLAGS="${sycl_flags}"
  # CMake only switches the oneAPI device off when something is missing
  local built
  built=$(find "${SW}/build/${name}" -name "${kernel}" | head -n 1)
  [ -n "${built}" ] || die "${kernel} was not built: no SYCL device (see the output of CMake)"
  cp "${built}" "${P}/lib64/"

  # The libraries of Blender that the device needs, in a directory of their own (LD_LIBRARY_PATH in
  # env.sh): the linked ones, and the ones that DPC++ and OpenImageDenoise load at run time.
  # Also the Level Zero loader (it loads the GPU driver of the system) and its tracing layer: the
  # loader of Aurora (1.24) is too old for this DPC++, SYCL finds no GPU with it. The tracing layer
  # must have the same version, the modules of Aurora switch it on (ZE_ENABLE_API_TRACING).
  local deps=${P}/lib64/cycles_deps search file
  search=$(find "${libs}" -mindepth 2 -maxdepth 2 -name lib -not -path "*/level-zero/*" -printf '%p:')
  rm -rf "${deps}"; mkdir -p "${deps}"
  local loaded=("${libs}"/dpcpp/lib/libur_adapter_level_zero*.so.0
                "${libs}"/level-zero/lib/libze_{loader,tracing_layer}.so.1
                "${libs}"/openimagedenoise/lib/libOpenImageDenoise_core.so.*
                "${libs}"/openimagedenoise/lib/libOpenImageDenoise_device_cpu.so.*)
  for file in "${loaded[@]}"; do cp -L "${file}" "${deps}/"; done
  LD_LIBRARY_PATH=${P}/lib64:${search}${LD_LIBRARY_PATH} \
    ldd "${P}/lib64/libanari_library_cycles.so" "${P}/lib64/${kernel}" "${loaded[@]}" \
    | awk -v libs="${libs}/" 'index($3, libs) == 1 { print $1, $3 }' | sort -u > "${SW}/build/${name}/deps.txt"
  while read -r soname file; do cp -L "${file}" "${deps}/${soname}"; done < "${SW}/build/${name}/deps.txt"
  echo "libraries of Blender: $(ls "${deps}" | tr '\n' ' ')"
}

stage_photon() {
  # Two builds: Kokkos has one GPU backend per build, and Photon with Embree always traces the rays
  # on the CPU.
  local libs=${SW}/src/cyclesphi-libs deps=${P}/lib64/cycles_deps
  [ -f "${libs}/.complete" ] || die "${libs} is not complete: run the stage 'sources' first"
  [ -d "${deps}" ] || die "${deps} not found: run the stage 'cyclesphi' first"
  grep -qs PHOTON_LIBRARY_NAME "${SW}/src/photon/src/CMakeLists.txt" \
    || die "${SW}/src/photon is missing or too old for photon_sycl: run the stage 'sources' with --update"
  # Kokkos is linked statically, it is not needed at run time
  local kokkos=${SW}/build/kokkos-install
  local kokkos_options=(-DBUILD_SHARED_LIBS=OFF -DKokkos_ENABLE_SERIAL=ON
    -DKokkos_ENABLE_POSITION_INDEPENDENT_CODE=ON -DKokkos_ENABLE_MDSPAN=OFF
    -DKokkos_ENABLE_TESTS=OFF -DKokkos_ENABLE_EXAMPLES=OFF -DCMAKE_CXX_STANDARD=20)
  local photon_options=(-DOPENCODE_ENABLE_CUDA=OFF -DPHOTON_FETCH_ANARI=OFF
    -DPHOTON_ENABLE_OIDN=OFF -DPHOTON_ENABLE_PBRT=OFF
    -DPHOTON_BUILD_TESTS=OFF -DPHOTON_BUILD_APPS=OFF -DPHOTON_BUILD_TOOLS=OFF)

  # CPU: OpenMP, rays with the Embree of CyclesPhi
  local embree
  embree=$(find "${libs}/embree" -name embree-config.cmake -printf '%h\n' | head -n 1)
  [ -n "${embree}" ] || die "Embree not found in ${libs}"
  build kokkos:cpu "${kokkos_options[@]}" -DKokkos_ENABLE_OPENMP=ON -DCMAKE_INSTALL_PREFIX="${kokkos}/cpu"
  build photon:cpu "${photon_options[@]}" -DKokkos_DIR="${kokkos}/cpu/lib64/cmake/Kokkos" \
    -DPHOTON_LIBRARY_NAME=photon -DPHOTON_ENABLE_EMBREE=ON -Dembree_DIR="${embree}"
  # CMake only leaves the Embree backend out when something is missing
  grep -q '^PHOTON_EMBREE_READY:INTERNAL=TRUE' "${SW}/build/photon-cpu/CMakeCache.txt" \
    || die "Photon was built without Embree (see the output of CMake)"

  # GPU: compiled like the kernels of CyclesPhi, with the DPC++ of Blender and the ocloc of the
  # system (Kokkos_ARCH_INTEL_PVC: ahead of time for 12.60.7). At run time it needs the same SYCL
  # libraries, the ones of the oneAPI module do not match the adapters in cycles_deps.
  local sycl_options=(-DCMAKE_CXX_COMPILER="${libs}/dpcpp/bin/clang++"
    -DCMAKE_CXX_FLAGS="--gcc-install-dir=$(dirname "$("${CXX_BIN}" -print-libgcc-file-name)")")
  (
    export LD_LIBRARY_PATH=${libs}/dpcpp/lib${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}
    build kokkos:sycl "${kokkos_options[@]}" "${sycl_options[@]}" -DKokkos_ENABLE_SYCL=ON \
      -DKokkos_ARCH_INTEL_PVC=ON -DKokkos_ENABLE_ONEDPL=OFF -DCMAKE_INSTALL_PREFIX="${kokkos}/sycl"
    build photon:sycl "${photon_options[@]}" "${sycl_options[@]}" \
      -DKokkos_DIR="${kokkos}/sycl/lib64/cmake/Kokkos" \
      -DPHOTON_LIBRARY_NAME=photon_sycl -DPHOTON_ENABLE_EMBREE=OFF
  )

  # the login nodes have no Intel GPU to test photon_sycl: at least all its libraries must be there
  local library missing
  for library in photon photon_sycl; do
    missing=$(LD_LIBRARY_PATH=${P}/lib64:${deps}${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}} \
      ldd "${P}/lib64/libanari_library_${library}.so" | awk '/not found/ { print $1 }')
    [ -z "${missing}" ] || die "libanari_library_${library}.so: libraries not found: ${missing//$'\n'/ }"
  done
}

stage_pynari() {
  build pynari -DPYNARI_ENABLE_CUDA=OFF
  # Python modules that the Python of Aurora does not have, next to pynari (in PYTHONPATH of env.sh)
  local missing=() module
  for module in numpy PIL mpi4py; do
    PYTHONPATH=${P}/python python3 -c "import ${module}" 2>/dev/null || missing+=("${module/PIL/Pillow}")
  done
  if [ ${#missing[@]} -gt 0 ]; then
    echo "pip: ${missing[*]}"
    # pip comes from a virtual environment in the build directory
    [ -x "${SW}/build/venv/bin/pip" ] || python3 -m venv "${SW}/build/venv"
    # mpi4py is compiled with the MPICH of Aurora
    MPICC=$(command -v mpicc) "${SW}/build/venv/bin/python3" -m pip install --upgrade \
      --no-binary mpi4py --target "${P}/python" "${missing[@]}"
  fi
}

stage_renderengine() {
  # no GPUJPEG and no CUDA codecs (no NVIDIA GPU); no OpenGL on the cluster (EPOXY)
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
  mkdir -p "${SW}/cache/neo" "${SW}/cache/sycl"
  cat > "${SW}/env.sh.tmp" <<ENV
# Environment of pynari with Barney, CyclesPhi and Photon on ${CLUSTER} (written by build_pynari.sh)
# /etc/profile and module load do not end with 0 everywhere: without set -e here
case \$- in *e*) _braas_hpc_errexit=1; set +e ;; *) _braas_hpc_errexit= ;; esac
type module >/dev/null 2>&1 || . /etc/profile >/dev/null 2>&1
module load ${MODULES} >/dev/null 2>&1
export BRAAS_HPC_INTERACTIVE_SW=${SW}
export PATH=${P}/bin:\${PATH}
# cycles_deps before the modules: the oneAPI modules have other versions of the same libraries
export LD_LIBRARY_PATH=${P}/lib64:${P}/lib:${P}/lib64/cycles_deps\${LD_LIBRARY_PATH:+:\${LD_LIBRARY_PATH}}
export PYTHONPATH=${P}/python:${P}/lib64\${PYTHONPATH:+:\${PYTHONPATH}}
# barney_cpu, cycles, photon (CPU) or photon_sycl (Intel GPU)
export ANARI_LIBRARY=\${ANARI_LIBRARY:-barney_cpu}
# device of cycles: ONEAPI (Intel GPU; the CPU when there is none) or CPU
export CYCLES_ANARI_USE_GPU=\${CYCLES_ANARI_USE_GPU:-ONEAPI}
# Cycles refuses the GPU driver of Aurora (25.18.33578) as older than the compiler of Blender's
# kernels; the kernels here are compiled with the ocloc of this driver
export CYCLES_ONEAPI_ALL_DEVICES=1
# the new Level Zero adapter of DPC++ cannot make a context of several GPUs with this driver
# (ZE_FLAT_DEVICE_HIERARCHY=COMPOSITE, the default of Aurora): use the previous one
export SYCL_UR_USE_LEVEL_ZERO_V2=0
# not in the home directory (~/.cache/libsycl_cache)
export SYCL_CACHE_DIR=${SW}/cache/sycl
[ -z "\${_braas_hpc_errexit}" ] || set -e; unset _braas_hpc_errexit
# compiled GPU kernels: not in the home directory (default ~/.cache/neo_compiler_cache)
export NEO_CACHE_DIR=\${NEO_CACHE_DIR:-${SW}/cache/neo}
ENV
  mv "${SW}/env.sh.tmp" "${SW}/env.sh"
  echo "written ${SW}/env.sh"
  if [ -n "${LINK}" ] && [ "$(realpath -m -- "${LINK}")" != "${SW}" ]; then
    # an existing file or directory is kept, only a link is replaced
    if [ -e "${LINK}" ] && [ ! -L "${LINK}" ]; then
      die "${LINK} exists and is not a link: the pynari server would use it instead of ${SW}"
    fi
    mkdir -p "$(dirname "${LINK}")"
    ln -sfn "${SW}" "${LINK}"
    echo "link ${LINK} -> ${SW}"
  fi
}

has_gpu_max() { grep -qi '^0x0bd' /sys/class/drm/card*/device/device 2>/dev/null; } # PCI IDs of PVC: 0x0bd*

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
if sys.argv[3:]:  # the compute device of Cycles: it renders on the CPU when the GPU is not usable
    compute_device = device.getProperty("computeDevice", anari.STRING)
    print("compute device", compute_device)
    assert compute_device == sys.argv[3], f"not rendered with {sys.argv[3]}"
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
  # like the pynari server (ssh to the node of the job): a new shell with the default
  # environment of the system (/etc/profile) and env.sh only
  local tests="barney_cpu:CPU:strict cycles:CPU:loose:cpu" test library gpu check compute
  # not when only the older stages were built
  [ ! -f "${P}/lib64/libanari_library_photon.so" ] || tests+=" photon:CPU:strict"
  # GPUs of the compute nodes (the login nodes have a graphics card in /dev/dri, too)
  if has_gpu_max; then
    tests+=" cycles:ONEAPI:loose:oneapi"
    [ ! -f "${P}/lib64/libanari_library_photon_sycl.so" ] || tests+=" photon_sycl:ONEAPI:strict"
  else echo "no Intel GPU Max on this node: SYCL is not tested, run the stage 'test' again in a job"; fi
  for test in ${tests}; do
    IFS=: read -r library gpu check compute <<< "${test}"
    echo "######## test: ANARI device ${library} ${compute:+(${compute})}"
    env -i HOME="${HOME}" USER="${USER}" LOGNAME="${LOGNAME:-${USER}}" PATH=/usr/local/bin:/usr/bin:/bin \
      PYTHONDONTWRITEBYTECODE=1 ANARI_LIBRARY="${library}" CYCLES_ANARI_USE_GPU="${gpu}" PHOTON_VERBOSE=1 \
      bash -c "set -e; source '${SW}/env.sh'; python3 '${SW}/build/test_pynari.py' render ${check} ${compute}"
  done
}

#####################################################################################################################

# "exit" in the same command: bash does not read on in a script that was replaced meanwhile
for STAGE in ${STAGES}; do
  set_status running
  echo "######## ${STAGE} $(date +%H:%M:%S)"
  "stage_${STAGE}"
done; exit 0
