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
"""MCP server of the PYNARI Composer: lets an LLM (MCP client) edit the node tree.

- Transport: MCP Streamable HTTP, JSON-RPC 2.0 over HTTP POST at
  http://127.0.0.1:<port>/mcp (plain JSON responses, no SSE stream; GET answers
  405 as the specification allows). Methods: initialize,
  notifications/initialized, ping, tools/list, tools/call.
- Security: bound to 127.0.0.1 only; every request needs the header
  "Authorization: Bearer <token>" (token in the add-on preferences); requests
  with a foreign Host or Origin header (DNS rebinding) are refused.
- Threads: the HTTP server runs in its own threads; bpy is not thread-safe, so
  the tools run on Blender's main thread: requests are queued and the queue is
  drained by a bpy.app.timers timer (or by process_pending() / serve_until()
  in background mode, where timers do not run while a script runs).
- Standard library only (Blender's Python has no mcp package).
"""

import atexit
import hmac
import json
import queue
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import bpy

from . import mcp_tools

SERVER_NAME = "braas-hpc-pynari-composer"
SERVER_VERSION = "5.2.0"
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
HOST = "127.0.0.1"
ENDPOINT = "/mcp"
DEFAULT_PORT = 9876
MAX_BODY = 4 * 1024 * 1024
TIMER_INTERVAL = 0.05

INSTRUCTIONS = (
    "Controls the PYNARI Composer node editor in Blender (pynari/ANARI scenes rendered locally or on an HPC "
    "cluster). Typical workflow: get_tree -> create_scene -> load_dataset(path) -> frame_view or set_camera -> "
    "set_material / set_property -> auto_layout -> apply -> get_frame_image. With a running BRaaS-HPC server use "
    "apply_scene instead of apply; when a result has server_restart_required, tell the user why. "
    "Use node names from get_tree, property names from get_node and node types from list_node_types. "
    "Errors explain what to change."
)

_jobs = queue.Queue()
_lock = threading.Lock()
_server = None
_thread = None
_status = {"running": False, "url": "", "requests": 0, "last_tool": "", "last_error": "", "port": 0}


###########################################################################
# Main-thread queue
###########################################################################

class _Job:
    __slots__ = ("function", "event", "result", "error", "cancelled")

    def __init__(self, function):
        self.function = function
        self.event = threading.Event()
        self.result = None
        self.error = None
        self.cancelled = False


def call_on_main_thread(function, timeout):
    """Run function on Blender's main thread (queued); raises TimeoutError"""
    job = _Job(function)
    _jobs.put(job)
    if not job.event.wait(timeout):
        job.cancelled = True
        raise TimeoutError("Blender did not run the request in time (busy or modal operation)")
    if job.error is not None:
        raise job.error
    return job.result


def process_pending(max_seconds=0.2):
    """Run the queued requests (main thread). Returns the number run.
    Called by the timer; tests and headless use call it in their own loop."""
    count = 0
    start = time.monotonic()
    while time.monotonic() - start < max_seconds:
        try:
            job = _jobs.get_nowait()
        except queue.Empty:
            break
        if job.cancelled:
            continue
        try:
            job.result = job.function()
        except BaseException as e:  # passed to the HTTP thread
            job.error = e
        finally:
            job.event.set()
        count += 1
    return count


def _fail_pending(message):
    while True:
        try:
            job = _jobs.get_nowait()
        except queue.Empty:
            return
        job.error = RuntimeError(message)
        job.event.set()


def _timer():
    if _server is None:
        return None
    process_pending()
    return TIMER_INTERVAL


def serve_until(stop, timeout=None, interval=0.01):
    """Process requests until stop() is true or timeout (background mode, tests)"""
    end = None if timeout is None else time.monotonic() + timeout
    while not stop():
        if end is not None and time.monotonic() > end:
            return False
        if not process_pending():
            time.sleep(interval)
    return True


###########################################################################
# JSON-RPC / MCP
###########################################################################

def _result(id_, result):
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _error(id_, code, message):
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def handle_message(message):
    """Response to one JSON-RPC message (None for notifications and responses)"""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request")
    method = message.get("method")
    id_ = message.get("id")
    is_request = "id" in message and method is not None
    if method is None:
        return None  # a response from the client (not used)
    if not is_request:
        return None  # notifications: initialized, cancelled, ...
    params = message.get("params") or {}
    if method == "initialize":
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return _result(id_, {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "title": "BRaaS-HPC PYNARI Composer", "version": SERVER_VERSION},
            "instructions": INSTRUCTIONS,
        })
    if method == "ping":
        return _result(id_, {})
    if method == "tools/list":
        return _result(id_, {"tools": mcp_tools.tool_list()})
    if method == "tools/call":
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return _error(id_, -32602, "tools/call needs params.name")
        name = params["name"]
        spec = mcp_tools.TOOLS.get(name)
        if spec is None:
            return _error(id_, -32602, f"Unknown tool '{name}'. Tools: {sorted(mcp_tools.TOOLS)}")
        arguments = params.get("arguments") or {}
        _status["last_tool"] = name
        try:
            content, is_error = call_on_main_thread(lambda: mcp_tools.call_tool(name, arguments), spec["timeout"])
        except TimeoutError as e:
            content, is_error = [{"type": "text", "text": f"Error: {e}"}], True
        except Exception as e:
            content, is_error = [{"type": "text", "text": f"Error: {e}"}], True
        if is_error:
            _status["last_error"] = f"{name}: {content[0].get('text', '')[:200]}"
        return _result(id_, {"content": content, "isError": is_error})
    if method in ("resources/list", "prompts/list"):
        key = method.split("/")[0]
        return _result(id_, {key: []})
    return _error(id_, -32601, f"Method not found: {method}")


###########################################################################
# HTTP
###########################################################################

_LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]", "::1")


def _host_name(value):
    """Host name of a Host header or an Origin URL ('' when invalid)"""
    if not value:
        return ""
    if "://" in value:
        try:
            parts = urlsplit(value)
            host = parts.hostname or ""
        except ValueError:
            return ""
        return host
    if value.startswith("["):
        return value[:value.find("]") + 1] if "]" in value else ""
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


class _Handler(BaseHTTPRequestHandler):
    server_version = "PYNARIComposerMCP/" + SERVER_VERSION
    protocol_version = "HTTP/1.0"
    timeout = 60

    def log_message(self, format, *args):  # quiet (the Blender console shows tool errors)
        pass

    def _send(self, code, body=None, headers=None):
        data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _check(self):
        """Path, Host/Origin and token checks; False when a response was sent"""
        if urlsplit(self.path).path.rstrip("/") != ENDPOINT:
            self._send(404, _error(None, -32600, f"Not found; the MCP endpoint is {ENDPOINT}"))
            return False
        if _host_name(self.headers.get("Host", "")) not in _LOCAL_HOSTS:
            self._send(403, _error(None, -32600, "Forbidden host"))
            return False
        origin = self.headers.get("Origin")
        if origin is not None and _host_name(origin) not in _LOCAL_HOSTS:
            self._send(403, _error(None, -32600, "Forbidden origin"))
            return False
        token = self.server.token
        auth = self.headers.get("Authorization", "")
        given = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
        if not token or not hmac.compare_digest(given.encode("utf-8"), token.encode("utf-8")):
            self._send(401, _error(None, -32001, "Unauthorized: send 'Authorization: Bearer <token>' "
                                                 "(token in the add-on preferences)"),
                       {"WWW-Authenticate": 'Bearer realm="pynari-composer-mcp"'})
            return False
        return True

    def do_POST(self):
        if not self._check():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            self._send(413 if length > MAX_BODY else 400, _error(None, -32600, "Bad Content-Length"))
            return
        try:
            message = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send(400, _error(None, -32700, "Parse error"))
            return
        _status["requests"] += 1
        if isinstance(message, list):
            if not message:
                self._send(400, _error(None, -32600, "Empty batch"))
                return
            responses = [r for r in (handle_message(m) for m in message) if r is not None]
            body = responses or None
        else:
            body = handle_message(message)
        if body is None:
            self._send(202)
        else:
            self._send(200, body)

    def do_GET(self):
        if not self._check():
            return
        # No server-initiated messages: no SSE stream (allowed by the specification)
        self._send(405, None, {"Allow": "POST"})

    def do_DELETE(self):
        if not self._check():
            return
        self._send(405, None, {"Allow": "POST"})

    def do_OPTIONS(self):
        # No CORS: browsers are not clients of this server
        self._send(403, None)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = False  # on Windows SO_REUSEADDR would allow a second server on the port

    def __init__(self, port, token):
        self.token = token
        super().__init__((HOST, port), _Handler)


###########################################################################
# Start / stop
###########################################################################

def settings():
    """The MCP settings of the add-on preferences (None when not available)"""
    from . import pynari_pref
    try:
        return pynari_pref.preferences().mcp
    except (KeyError, AttributeError):
        return None


def new_token():
    return secrets.token_urlsafe(24)


def is_running():
    return _server is not None


def url(port=None):
    return f"http://{HOST}:{port or _status['port'] or DEFAULT_PORT}{ENDPOINT}"


def start(port=None, token=None, use_timer=True):
    """Start the server (main thread). Port and token default to the preferences;
    a missing token is generated and stored there. Returns the URL."""
    global _server, _thread
    with _lock:
        if _server is not None:
            return url()
        prefs = settings()
        if port is None:
            port = prefs.port if prefs is not None else DEFAULT_PORT
        if token is None:
            token = prefs.token if prefs is not None else ""
            if not token:
                token = new_token()
                if prefs is not None:
                    prefs.token = token
        server = _Server(int(port), token)  # OSError when the port is in use
        _server = server
        _thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2},
                                   name="pynari-composer-mcp", daemon=True)
        _thread.start()
        _status.update(running=True, port=int(port), url=url(port), last_error="")
    if use_timer and not bpy.app.timers.is_registered(_timer):
        bpy.app.timers.register(_timer, first_interval=TIMER_INTERVAL, persistent=True)
    print(f"PYNARI Composer MCP server: {_status['url']}")
    return _status["url"]


def stop():
    """Stop the server (safe to call when it is not running)"""
    global _server, _thread
    with _lock:
        server, thread = _server, _thread
        _server = _thread = None
        _status["running"] = False
    if server is None:
        return
    _fail_pending("The MCP server was stopped")
    try:
        server.shutdown()
        server.server_close()
    except Exception as e:
        print(f"PYNARI Composer MCP server: stop: {e}")
    if thread is not None:
        thread.join(timeout=2.0)
    try:
        if bpy.app.timers.is_registered(_timer):
            bpy.app.timers.unregister(_timer)
    except Exception:
        pass
    print("PYNARI Composer MCP server stopped")


def status():
    return dict(_status)


def client_config(kind="http"):
    """Client configuration (JSON text) with the URL and the token of the preferences"""
    prefs = settings()
    port = _status["port"] if is_running() else (prefs.port if prefs is not None else DEFAULT_PORT)
    token = (_server.token if _server is not None else "") or (prefs.token if prefs is not None else "")
    endpoint = url(port)
    if kind == "stdio":
        # Clients that only start stdio servers: the mcp-remote bridge (Node.js) connects to the HTTP server
        config = {"mcpServers": {"pynari-composer": {
            "command": "npx",
            "args": ["-y", "mcp-remote", endpoint, "--header", "Authorization:${AUTH_HEADER}"],
            "env": {"AUTH_HEADER": f"Bearer {token}"},
        }}}
    else:
        config = {"mcpServers": {"pynari-composer": {
            "type": "http",
            "url": endpoint,
            "headers": {"Authorization": f"Bearer {token}"},
        }}}
    return json.dumps(config, indent=2)


###########################################################################
# Preferences, operators and panel
###########################################################################

def _update_enabled(self, context):
    if not self.enabled:
        stop()


class PYNARIMCPSettings(bpy.types.PropertyGroup):
    """Settings of the MCP server (in the add-on preferences)"""
    enabled: bpy.props.BoolProperty(  # type: ignore
        name="Enable MCP Server",
        default=False,
        description="Allow LLM clients (MCP) to control the PYNARI Composer through a local server",
        update=_update_enabled,
    )
    port: bpy.props.IntProperty(  # type: ignore
        name="Port",
        default=DEFAULT_PORT,
        min=1024,
        max=65535,
        description="Port of the server on 127.0.0.1 (localhost only)",
    )
    token: bpy.props.StringProperty(  # type: ignore
        name="Token",
        default="",
        description="Secret the clients send as 'Authorization: Bearer <token>' (generated when empty)",
        subtype='PASSWORD',  # masked in the UI; use Copy Token to read it
    )
    autostart: bpy.props.BoolProperty(  # type: ignore
        name="Start Automatically",
        default=False,
        description="Start the server when Blender starts (not in background mode)",
    )


class PYNARICOMPOSER_OT_mcp_start(bpy.types.Operator):
    """Start the MCP server (localhost only)"""
    bl_idname = "pynari_composer.mcp_start"
    bl_label = "Start MCP Server"

    @classmethod
    def poll(cls, context):
        prefs = settings()
        return not is_running() and prefs is not None and prefs.enabled

    def execute(self, context):
        try:
            address = start()
        except OSError as e:
            self.report({'ERROR'}, f"MCP server could not start: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"MCP server: {address}")
        return {'FINISHED'}


class PYNARICOMPOSER_OT_mcp_stop(bpy.types.Operator):
    """Stop the MCP server"""
    bl_idname = "pynari_composer.mcp_stop"
    bl_label = "Stop MCP Server"

    @classmethod
    def poll(cls, context):
        return is_running()

    def execute(self, context):
        stop()
        return {'FINISHED'}


class PYNARICOMPOSER_OT_mcp_copy_config(bpy.types.Operator):
    """Copy the client configuration (JSON with the localhost URL and the token) to the clipboard"""
    bl_idname = "pynari_composer.mcp_copy_config"
    bl_label = "Copy Client Config"

    kind: bpy.props.EnumProperty(  # type: ignore
        items=[('http', "HTTP Clients", "MCP clients with Streamable HTTP"),
               ('stdio', "stdio Clients", "MCP clients that start stdio servers, through the mcp-remote bridge "
                                          "(needs Node.js)")],
        default='http',
    )

    def execute(self, context):
        prefs = settings()
        if prefs is not None and not prefs.token:
            prefs.token = new_token()
        context.window_manager.clipboard = client_config(self.kind)
        self.report({'INFO'}, "MCP client configuration copied to the clipboard")
        return {'FINISHED'}


class PYNARICOMPOSER_OT_mcp_copy_token(bpy.types.Operator):
    """Copy the token to the clipboard"""
    bl_idname = "pynari_composer.mcp_copy_token"
    bl_label = "Copy Token"

    def execute(self, context):
        prefs = settings()
        if prefs is None:
            return {'CANCELLED'}
        if not prefs.token:
            prefs.token = new_token()
        context.window_manager.clipboard = prefs.token
        self.report({'INFO'}, "Token copied to the clipboard")
        return {'FINISHED'}


class PYNARICOMPOSER_OT_mcp_new_token(bpy.types.Operator):
    """Generate a new token (clients must be configured again; a running server is restarted)"""
    bl_idname = "pynari_composer.mcp_new_token"
    bl_label = "New Token"

    def execute(self, context):
        prefs = settings()
        if prefs is None:
            return {'CANCELLED'}
        prefs.token = new_token()
        if is_running():
            stop()
            try:
                start()
            except OSError as e:
                self.report({'ERROR'}, f"MCP server could not start: {e}")
                return {'CANCELLED'}
        return {'FINISHED'}


def _draw_status(layout):
    if is_running():
        layout.label(text=f"Running: {_status['url']}", icon='CHECKMARK')
        layout.label(text=f"Requests: {_status['requests']}  Last tool: {_status['last_tool'] or '-'}")
        if _status["last_error"]:
            layout.label(text=_status["last_error"][:80], icon='ERROR')
        layout.operator(PYNARICOMPOSER_OT_mcp_stop.bl_idname, icon='PAUSE')
    else:
        layout.label(text="Stopped", icon='X')
        layout.operator(PYNARICOMPOSER_OT_mcp_start.bl_idname, icon='PLAY')


def draw_preferences(prefs, layout):
    """MCP part of the add-on preferences, drawn into ``layout`` (a section of pynari_pref)"""
    mcp = getattr(prefs, "mcp", None)
    if mcp is None:
        return
    layout.prop(mcp, "enabled")
    col = layout.column()
    col.enabled = mcp.enabled
    col.prop(mcp, "port")
    col.prop(mcp, "autostart")
    row = col.row(align=True)
    row.prop(mcp, "token")
    row.operator(PYNARICOMPOSER_OT_mcp_copy_token.bl_idname, text="", icon='COPYDOWN')
    row.operator(PYNARICOMPOSER_OT_mcp_new_token.bl_idname, text="", icon='FILE_REFRESH')
    _draw_status(col)
    row = col.row(align=True)
    row.operator(PYNARICOMPOSER_OT_mcp_copy_config.bl_idname, text="Copy Config (HTTP)").kind = 'http'
    row.operator(PYNARICOMPOSER_OT_mcp_copy_config.bl_idname, text="Copy Config (stdio)").kind = 'stdio'


class PYNARICOMPOSER_PT_mcp(bpy.types.Panel):
    """MCP server panel in the node editor sidebar"""
    bl_label = "MCP Server (LLM)"
    bl_idname = "PYNARICOMPOSER_PT_mcp"
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "PYNARI"

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return space is not None and space.type == 'NODE_EDITOR' and space.tree_type == mcp_tools.TREE_TYPE

    def draw(self, context):
        layout = self.layout
        prefs = settings()
        if prefs is None:
            layout.label(text="Preferences not available")
            return
        if not prefs.enabled:
            layout.label(text="Enable the MCP server in the add-on preferences", icon='INFO')
            layout.prop(prefs, "enabled")
            return
        _draw_status(layout)
        col = layout.column(align=True)
        col.operator(PYNARICOMPOSER_OT_mcp_copy_config.bl_idname, text="Copy Config (HTTP clients)",
                     icon='COPYDOWN').kind = 'http'
        col.operator(PYNARICOMPOSER_OT_mcp_copy_config.bl_idname, text="Copy Config (stdio clients)",
                     icon='COPYDOWN').kind = 'stdio'
        col.operator(PYNARICOMPOSER_OT_mcp_copy_token.bl_idname, icon='KEY_HLT')


classes = (
    PYNARICOMPOSER_OT_mcp_start,
    PYNARICOMPOSER_OT_mcp_stop,
    PYNARICOMPOSER_OT_mcp_copy_config,
    PYNARICOMPOSER_OT_mcp_copy_token,
    PYNARICOMPOSER_OT_mcp_new_token,
    PYNARICOMPOSER_PT_mcp,
)


def _autostart():
    prefs = settings()
    if prefs is not None and prefs.enabled and prefs.autostart and not is_running():
        try:
            start()
        except OSError as e:
            _status["last_error"] = f"start: {e}"
            print(f"PYNARI Composer MCP server could not start: {e}")
    return None


def register_settings():
    """Register the settings type (before the add-on preferences that use it)"""
    bpy.utils.register_class(PYNARIMCPSettings)


def unregister_settings():
    bpy.utils.unregister_class(PYNARIMCPSettings)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    if not bpy.app.background:
        bpy.app.timers.register(_autostart, first_interval=1.0)


def unregister():
    stop()
    try:
        if bpy.app.timers.is_registered(_autostart):
            bpy.app.timers.unregister(_autostart)
    except Exception:
        pass
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


def _close_at_exit():
    """Blender quits: close the socket (no bpy calls while Python shuts down)"""
    server = _server
    if server is not None:
        try:
            server.shutdown()
            server.server_close()
        except Exception:
            pass


atexit.register(_close_at_exit)
