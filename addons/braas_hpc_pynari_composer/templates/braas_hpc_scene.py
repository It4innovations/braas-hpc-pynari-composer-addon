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
# Template of the scene updates of the BRaaS-HPC output node (PYNARIOutputBRAASHPCNode, scene_update.py).
#
# The code below the start line is copied into the generated script after the
# functions of the nodes. The node functions are then wrapped by
# scene_server.cached(), and the code of the nodes stands between
# scene_server.begin() and scene_server.end(). A new version of the whole scene
# (text block <tree>_code_scene.py, "Apply Scene") is sent by the client while
# the script runs; SceneServer.update() builds it next to the current one and
# replaces the current one only when the new one works.
import numpy as np

# --- template start ---
# Scene of the render loop (can be replaced while the server runs)
####################################################################################################
import gc
import hashlib
import importlib
import inspect
import json
import linecache
import os
import time
import traceback


class SceneServer:
    """The scene that is rendered: its frame, camera and world and the variables of its nodes.

    The results of the node functions are kept (cached()): a node of a new
    scene with the same inputs as a node of the current scene gets the result
    that exists already (cached_code() does the same for VTK nodes), so only the
    changed part of the tree (and what depends on it) is made again and unchanged
    data files are not read again.
    What the new scene does not use is released.
    """

    MARK = "# braas-hpc-scene "  # first line of a scene, followed by its header (JSON)
    HASH_LIMIT = 1 << 30  # arrays that do not come from a cached function are compared up to this size (bytes)

    class NotCacheable(Exception):
        """The result of the call cannot be reused (an argument cannot be compared)"""

    def __init__(self, device, comm=None):
        self.device = device
        self.comm = comm  # MPI communicator (all ranks update together) or None
        self.frame = self.camera = self.world = None
        self.header = {}
        self.code = ""  # code of the nodes of the current scene
        self.globals = self.base = {}  # the script; its names without those of the scene
        self.variables = {}  # variables of the nodes of the current scene
        self.results = {}  # key -> result of the node functions of the current scene
        self.new_results = {}  # the same of the scene that is being made
        self.origins = {}  # id(object) -> (object, key) of the results
        self.repeated = {}  # key -> number of the calls with it in the scene that is being made
        self.reused = 0
        self.changed = False  # code of single nodes changed the objects after they were made
        self.made = None

    # Results of the node functions -----------------------------------------------------------------

    def cached(self, name, version, function):
        """The node function that reuses its results; version changes with its code"""
        def call(*args, existing=None, **kwargs):
            if existing is not None:
                return function(*args, existing=existing, **kwargs)
            try:
                key = self.call_key(name, version, args, kwargs)
            except self.NotCacheable:
                return function(*args, **kwargs)
            return self.reuse(key, lambda: function(*args, **kwargs))
        return call

    def cached_code(self, name, version, function, *inputs):
        """Result of the code of a node (a VTK node; a function without arguments). It runs again when
        the code (version), an input or a file whose path is in the code changes."""
        try:
            parts = [name, version] + [self.value_key(v) for v in inputs]
            parts += [self.value_key(v, reads_files=True) for v in function.__code__.co_consts if isinstance(v, str)]
        except self.NotCacheable:
            return self.run_vtk(name, function)
        return self.reuse(self.digest(parts), lambda: self.run_vtk(name, function))

    @staticmethod
    def run_vtk(name, function):
        """Run the code of a VTK node; an error that VTK only prints becomes an exception. Without it the
        next filter gets no data (e.g. of a missing file), which can crash the whole server."""
        from vtkmodules.vtkCommonCore import vtkOutputWindow
        errors = []

        def on_error(window, event, text):
            errors.append(text)

        on_error.CallDataType = 'string0'
        window = vtkOutputWindow.GetInstance()
        tag = window.AddObserver('ErrorEvent', on_error)
        try:
            result = function()
        finally:
            window.RemoveObserver(tag)
        if errors:
            lines = [line.strip() for line in errors[0].splitlines()[:2]]  # where in VTK, message
            missing = [v for v in function.__code__.co_consts
                       if isinstance(v, str) and ('/' in v or '\\' in v) and not os.path.exists(v)]
            missing = f" (not found: {', '.join(missing)})" if missing else ""
            raise RuntimeError(f"VTK node {name}: {lines[-1]}{missing}")
        return result

    def reuse(self, key, make):
        """The result with the key: of the current scene, else made now"""
        if key in self.new_results:
            return self.new_results[key]
        if key in self.results:
            result = self.results[key]
            self.reused += 1
        else:
            result = make()
        self.new_results[key] = result
        self.add_origins(key, result)
        return result

    @staticmethod
    def digest(parts):
        return hashlib.sha256("\n".join(parts).encode('utf-8', 'surrogatepass')).hexdigest()

    def call_key(self, name, version, args, kwargs):
        reads_files = name.startswith('read_')
        parts = [name, version]
        parts += [self.value_key(v, reads_files) for v in args]
        parts += [f"{k}={self.value_key(v, reads_files)}" for k, v in sorted(kwargs.items())]
        key = self.digest(parts)
        if not reads_files:
            # Equal nodes keep objects of their own (each can be changed later); files are read once
            self.repeated[key] = number = self.repeated.get(key, 0) + 1
            key = f"{key}-{number}"
        return key

    def value_key(self, value, reads_files=False):
        """Text that identifies the value of an argument"""
        if value is self.device:
            return "device"
        if isinstance(value, str) and reads_files:
            try:
                info = os.stat(os.path.expanduser(value))
                return f"{value!r} {info.st_mtime_ns} {info.st_size}"  # read again when the file changed
            except (OSError, ValueError):
                return repr(value)
        if value is None or isinstance(value, (bool, int, float, str, bytes)):
            return f"{type(value).__name__} {value!r}"
        origin = self.origins.get(id(value))
        if origin is not None and origin[0] is value:
            return f"result {origin[1]}"
        if isinstance(value, (tuple, list)):
            return f"{type(value).__name__}({', '.join(self.value_key(v, reads_files) for v in value)})"
        if isinstance(value, np.ndarray) and not value.dtype.hasobject and value.nbytes <= self.HASH_LIMIT:
            data = np.ascontiguousarray(value).reshape(-1).view(np.uint8) if value.size else b""
            return f"array {value.dtype.str} {value.shape} {hashlib.blake2b(data).hexdigest()}"
        if isinstance(value, np.generic) and not value.dtype.hasobject:
            return f"{value.dtype.str} {value.item()!r}"
        if hasattr(value, 'GetProducer') and hasattr(value, 'GetIndex'):  # output port of a VTK algorithm
            return f"port {value.GetIndex()} of {self.value_key(value.GetProducer())}"
        raise self.NotCacheable

    def add_origins(self, key, result):
        self.origins[id(result)] = (result, key)
        if isinstance(result, (tuple, list)):
            for i, value in enumerate(result):
                if isinstance(value, np.ndarray) or self.is_anari(value):
                    self.origins[id(value)] = (value, f"{key}[{i}]")

    @classmethod
    def is_anari(cls, result):
        """Whether a result is (or has) an ANARI object, not only data in the main memory"""
        if isinstance(result, (tuple, list)):
            return any(cls.is_anari(value) for value in result)
        return hasattr(result, 'commitParameters')

    def keep_data(self):
        """Forget the ANARI objects of the current scene; the data that was read is kept"""
        self.results = {k: r for k, r in self.results.items() if not self.is_anari(r)}

    def start_results(self):
        self.new_results, self.origins, self.repeated, self.reused = {}, {}, {}, 0

    # The first scene: the code of the script between begin() and end() -----------------------------

    def begin(self, script_globals, header):
        self.globals = script_globals
        self.base = dict(script_globals)
        self.header = header
        self.first_line = inspect.currentframe().f_back.f_lineno
        self.start_results()

    def end(self):
        """Take over the variables of the nodes from the script (they would never be released there)"""
        caller = inspect.currentframe().f_back
        lines = linecache.getlines(caller.f_code.co_filename, self.globals)
        self.code = "".join(lines[self.first_line:caller.f_lineno - 1])
        variables = dict(self.globals)
        for name in list(self.globals):
            if name not in self.base:
                del self.globals[name]
        self.use(variables, self.made, self.code, self.header)

    def scene(self, frame, camera, world):
        """Last line of the code of a scene: its main objects"""
        self.made = (frame, camera, world)

    def use(self, variables, made, code, header):
        """Make a complete scene the current one and release the previous one"""
        previous, self.variables = self.variables, variables
        self.frame, self.camera, self.world = made
        self.made = None
        for name, value in zip(('frame', 'camera', 'world'), made):
            variables.setdefault(name, value)  # names for the code of the client (see run())
        self.code, self.header = code, header
        self.results, self.changed = self.new_results, False
        self.start_results()
        previous.clear()
        gc.collect()

    # Updates while the server runs -----------------------------------------------------------------

    def handle(self, text, prepare):
        """Text of the client: a new scene or code that changes the current one.
        prepare(frame, camera, world) gets the scene ready for rendering. An error
        never ends the server: the current scene is kept."""
        try:
            if text.startswith(self.MARK):
                self.update(text, prepare)
            else:
                self.run(text, prepare)
        except (Exception, SystemExit) as e:
            if self.frame is None:
                raise
            print(f"@scene: error, the current scene is kept: {e}")
            traceback.print_exc()
        gc.collect()  # objects of a scene with an error (after the traceback, which refers to them)

    def run(self, text, prepare):
        """Run code of the client (e.g. of single nodes, "Generate Node Code") on the current scene"""
        self.changed = True
        try:
            exec(compile(text, "<client code>", 'exec'), self.variables)
        finally:
            prepare(self.frame, self.camera, self.world)

    def update(self, text, prepare):
        """Replace the scene by the one of the text (<tree>_code_scene.py)"""
        first, _, code = text.partition("\n")
        try:
            header = json.loads(first[len(self.MARK):])
        except ValueError:
            header = {}
        if header.get('sha256') != hashlib.sha256(code.strip().encode('utf-8')).hexdigest():
            print("@scene: ignored, the text is incomplete or was edited by hand (use Apply Scene)")
            return
        same = all(header.get(k) == self.header.get(k) for k in ('sha256', 'reload', 'mpi'))
        if same and not self.changed:
            return  # e.g. sent again by a client that connected again
        if bool(header.get('mpi')) != bool(self.header.get('mpi')):
            print("@scene: ignored, MPI was switched on or off: start the server again")
            return
        for name in ('library', 'device', 'port', 'use_gpujpeg'):
            if header.get(name) != self.header.get(name):
                print(f"@scene: '{name}' of the output node changed: used after the server is started again")

        start = time.perf_counter()
        importlib.invalidate_caches()  # modules installed after the start
        split = self.globals.get('mpi_geometry_split')
        results = dict(self.results)
        if header.get('reload') != self.header.get('reload'):
            self.results = {}
        elif self.changed:
            self.keep_data()
        release_first = bool(header.get('release_first'))
        if release_first:
            self.frame = self.camera = self.world = None
            self.keep_data()
            results = self.results
            self.variables.clear()
            gc.collect()
        try:
            variables, made = self.make(code, prepare)
        except (Exception, SystemExit) as e:
            # Data that was read for the new scene is kept: the corrected scene does not read it again
            data = {k: r for k, r in self.new_results.items() if not self.is_anari(r)}
            self.results = {**results, **data}
            self.start_results()
            if split is not None:
                self.globals['mpi_geometry_split'] = split
            if release_first:
                e.__traceback__ = None  # it refers to the objects of the new scene
                gc.collect()
                print(f"@scene: error: {e}; making the previous scene again")
                variables, made = self.make(self.code, prepare)
                self.use(variables, made, self.code, self.header)
            raise
        reused, count = self.reused, len(self.new_results)
        self.use(variables, made, code, header)
        print(f"@scene: applied in {time.perf_counter() - start:.2f} s "
              f"({reused} of {count} node results reused)")

    def make(self, code, prepare):
        """Run the code of a scene and render it once: (variables, (frame, camera, world))"""
        self.start_results()
        self.made = None
        variables = dict(self.base)
        error = None
        try:
            exec(compile(code, "<scene>", 'exec'), variables)
            if self.made is None:
                raise RuntimeError("the code has no scene (scene_server.scene())")
        except (Exception, SystemExit) as e:
            error = e
        self.agree(error)
        made, self.made = self.made, None
        try:
            prepare(*made)
        except (Exception, SystemExit) as e:
            error = e
        self.agree(error)
        return variables, made

    def agree(self, error):
        """Raise the error; with MPI on all ranks when one of them has an error"""
        errors = [error] if self.comm is None else self.comm.allgather(None if error is None else str(error))
        if error is not None:
            raise error
        for rank, message in enumerate(errors):
            if message is not None:
                raise RuntimeError(f"error on rank {rank}: {message}")
