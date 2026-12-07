"""Newline-delimited JSON-RPC 2.0 server for MCP over stdio."""

from dataclasses import dataclass, field
import json
import sys
import traceback

from . import __version__
from .merkle import check_receipt
from .vault import read_json, read_key, seal, summarize_for_agent, verify, write_json


PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
DEFAULT_PROTOCOL = "2025-11-25"


def _seal(config, key_file, out):
    write_json(out, seal(read_json(config), read_key(key_file)))
    return {"path": out, "summary_for_agent":
            f"SEALED: Capsule written to {out}; keep key_file and capsule outside the candidate workspace."}


def _verify(workspace, capsule, key_file, timeout=5.0):
    return verify(workspace, read_json(capsule), read_key(key_file), timeout=timeout)


def _check(receipt, workspace):
    verdict = check_receipt(read_json(receipt), workspace)
    return {"verdict": verdict, "summary_for_agent": summarize_for_agent(verdict, source="check_receipt")}


TOOLS = {
    "blindgate_seal": (_seal, "Authenticate a private holdout capsule.", ("config", "key_file", "out")),
    "blindgate_verify": (_verify, "Verify a workspace against a sealed holdout.",
                         ("workspace", "capsule", "key_file")),
    "blindgate_check_receipt": (_check, "Check the verdict and freshness of a receipt.",
                                ("receipt", "workspace")),
}


class RpcError(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


def _list_tools():
    tools = []
    for name, (function, description, fields) in TOOLS.items():
        properties = {field: {"type": "string"} for field in fields}
        if function is _verify:
            properties["timeout"] = {"type": "number", "exclusiveMinimum": 0}
        tools.append({"name": name, "description": description,
                      "inputSchema": {"type": "object", "properties": properties,
                                      "required": list(fields), "additionalProperties": False}})
    return {"tools": tools}


def _call(params):
    name = params.get("name")
    if not isinstance(name, str) or name not in TOOLS:
        raise RpcError(-32602, "Unknown tool")
    function, _, fields = TOOLS[name]
    arguments = params.get("arguments", {})
    if not isinstance(arguments, dict) or not all(isinstance(arguments.get(field), str) for field in fields):
        raise RpcError(-32602, "Invalid tool arguments")
    optional = {"timeout"} if function is _verify else set()
    if arguments.keys() - fields - optional:
        raise RpcError(-32602, "Invalid tool arguments")
    if "timeout" in arguments:
        timeout = arguments["timeout"]
        if type(timeout) not in (int, float) or not 0 < timeout <= sys.float_info.max:
            raise RpcError(-32602, "Invalid tool arguments")
    try:
        result = function(**arguments)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError, AttributeError) as error:
        return {"content": [{"type": "text", "text": str(error)}], "isError": True}
    return {"content": [{"type": "text", "text": json.dumps(result, allow_nan=False)}]}


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


@dataclass
class _Session:
    version: str | None = None
    ready: bool = False
    seen: set = field(default_factory=set)


def _initialize(session, params):
    version = params.get("protocolVersion")
    client = params.get("clientInfo")
    if (not isinstance(version, str) or not version or not isinstance(params.get("capabilities"), dict)
            or not isinstance(client, dict)
            or any(not isinstance(client.get(key), str) or not client[key] for key in ("name", "version"))):
        raise RpcError(-32602, "Invalid initialize params")
    if session.version is not None:
        raise RpcError(-32600, "Session already initialized")
    session.version = version if version in PROTOCOLS else DEFAULT_PROTOCOL
    return {"protocolVersion": session.version, "capabilities": {"tools": {}},
            "serverInfo": {"name": "blindgate", "version": __version__}}


def _handle(request, session):
    if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
            or not isinstance(request.get("method"), str)
            or ("id" in request and type(request["id"]) not in {str, int})
            or ("params" in request and not isinstance(request["params"], (dict, list)))):
        return _error(None, -32600, "Invalid Request")
    method = request["method"]
    params = request.get("params", {})
    if "id" not in request:
        if method == "notifications/initialized" and session.version is not None and isinstance(params, dict):
            session.ready = True
        return None
    request_id = request["id"]
    if request_id in session.seen:
        return _error(request_id, -32600, "Duplicate request ID")
    session.seen.add(request_id)
    try:
        if not isinstance(params, dict):
            raise RpcError(-32602, "Invalid params")
        if method == "initialize":
            result = _initialize(session, params)
        elif method == "ping":
            result = {}
        elif method in {"tools/list", "tools/call"}:
            if not session.ready:
                raise RpcError(-32002, "Session is not initialized")
            result = _list_tools() if method == "tools/list" else _call(params)
        else:
            raise RpcError(-32601, "Method not found")
    except RpcError as error:
        return _error(request_id, error.code, error.message)
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return _error(request_id, -32603, "Internal error")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


MAX_FRAME = 1024 * 1024


def _invalid_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def _dispatch(request, session):
    if not isinstance(request, list):
        return _handle(request, session)
    if not request or session.version != "2025-03-26":
        return _error(None, -32600, "Invalid Request")
    responses = []
    for message in request:
        response = _handle(message, session)
        if response is not None:
            responses.append(response)
    return responses or None


def _read_response(source, line, session):
    if line.endswith(b"\n"):
        frame = line[:-1].removesuffix(b"\r")
        if len(frame) > MAX_FRAME:
            return _error(None, -32600, "Request frame too large")
        try:
            request = json.loads(frame.decode("utf-8"), parse_constant=_invalid_constant)
        except (ValueError, RecursionError):
            return _error(None, -32700, "Parse error")
        return _dispatch(request, session)
    if len(line.removesuffix(b"\r")) > MAX_FRAME:
        while line and not line.endswith(b"\n"):
            line = source.readline(MAX_FRAME + 2)
        return _error(None, -32600, "Request frame too large")
    return _error(None, -32700, "Parse error")


def serve(source, sink):
    session = _Session()
    while line := source.readline(MAX_FRAME + 2):
        response = _read_response(source, line, session)
        if response is not None:
            # ASCII escaping is unnecessary for normal Unicode and also makes
            # escaped lone surrogates representable in a response ID.
            encoded = json.dumps(response, separators=(",", ":"), ensure_ascii=False,
                                 allow_nan=False)
            sink.write(encoded.encode("utf-8", errors="backslashreplace") + b"\n")
            sink.flush()
