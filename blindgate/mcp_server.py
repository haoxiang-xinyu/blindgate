"""Newline-delimited JSON-RPC 2.0 server for MCP over stdio."""

import json

from . import __version__
from .merkle import check_receipt
from .studio import render_studio
from .vault import read_json, read_key, seal, verify, write_json


PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
DEFAULT_PROTOCOL = "2025-11-25"


def _seal(config, key_file, out):
    write_json(out, seal(read_json(config), read_key(key_file)))
    return {"path": out}


def _verify(workspace, capsule, key_file):
    return verify(workspace, read_json(capsule), read_key(key_file))


def _check(receipt, workspace):
    return {"verdict": check_receipt(read_json(receipt), workspace)}


def _studio(report, out):
    render_studio(read_json(report), out)
    return {"path": out}


TOOLS = {
    "blindgate_seal": (_seal, "Authenticate a private holdout capsule.", ("config", "key_file", "out")),
    "blindgate_verify": (_verify, "Verify a workspace against a sealed holdout.",
                         ("workspace", "capsule", "key_file")),
    "blindgate_check_receipt": (_check, "Check the verdict and freshness of a receipt.",
                                ("receipt", "workspace")),
    "blindgate_studio": (_studio, "Render an offline HTML report.", ("report", "out")),
}


class RpcError(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


def _list_tools():
    return {"tools": [
        {"name": name, "description": description,
         "inputSchema": {"type": "object", "properties": {field: {"type": "string"} for field in fields},
                         "required": list(fields), "additionalProperties": False}}
        for name, (_, description, fields) in TOOLS.items()]}


def _call(params):
    name = params.get("name")
    if not isinstance(name, str) or name not in TOOLS:
        raise RpcError(-32602, "Unknown tool")
    function, _, fields = TOOLS[name]
    arguments = params.get("arguments", {})
    if not isinstance(arguments, dict) or arguments.keys() != set(fields) or not all(
            isinstance(value, str) for value in arguments.values()):
        raise RpcError(-32602, "Invalid tool arguments")
    try:
        result = function(**arguments)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError, AttributeError) as error:
        return {"content": [{"type": "text", "text": str(error)}], "isError": True}
    return {"content": [{"type": "text", "text": json.dumps(result)}]}


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _handle(request):
    if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
            or not isinstance(request.get("method"), str)
            or ("id" in request and type(request["id"]) not in {str, int, type(None)})):
        return _error(None, -32600, "Invalid Request")
    if "id" not in request:
        return None
    request_id = request["id"]
    method = request["method"]
    params = request.get("params", {})
    try:
        if not isinstance(params, dict):
            raise RpcError(-32602, "Invalid params")
        if method == "initialize":
            version = params.get("protocolVersion")
            result = {"protocolVersion": version if isinstance(version, str) and version in PROTOCOLS
                      else DEFAULT_PROTOCOL,
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "blindgate", "version": __version__}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = _list_tools()
        elif method == "tools/call":
            result = _call(params)
        else:
            raise RpcError(-32601, "Method not found")
    except RpcError as error:
        return _error(request_id, error.code, error.message)
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def serve(source, sink):
    for line in source:
        try:
            request = json.loads(line)
        except (ValueError, RecursionError):
            response = _error(None, -32700, "Parse error")
        else:
            response = _handle(request)
        if response is not None:
            sink.write(json.dumps(response, separators=(",", ":")) + "\n")
            sink.flush()
