# SPDX-License-Identifier: MIT
"""Minimal PEP 3333 WSGI bridge for Zeal's stdlib ThreadingHTTPServer host.

Mounts WSGI sub-applications (zeal_sdtm, diff_workbench, protocol_tracker)
in-process under Zeal's HTTP server with zero external dependencies while
preserving Zeal's single sign-on identity in ``environ["zeal.user"]``.
"""
from __future__ import annotations

import io
import sys
from typing import Any, Callable, Iterable
from urllib.parse import urlparse


def build_environ(
    handler: Any,
    *,
    method: str,
    script_name: str,
    path_info: str,
    query_string: str,
    body: bytes,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a PEP 3333 WSGI environ dict from a BaseHTTPRequestHandler."""
    server_name = "127.0.0.1"
    server_port = "8765"
    if getattr(handler, "server", None) is not None:
        addr = getattr(handler.server, "server_address", None)
        if isinstance(addr, tuple) and len(addr) >= 2:
            server_name = str(addr[0] or "127.0.0.1")
            server_port = str(addr[1])
    host_hdr = handler.headers.get("Host") or f"{server_name}:{server_port}"
    ctype = handler.headers.get("Content-Type") or ""
    clen = str(len(body)) if body else (handler.headers.get("Content-Length") or "")
    client_addr = getattr(handler, "client_address", ("127.0.0.1", 0))
    scheme = "https" if getattr(handler.server, "is_tls", False) else "http"

    env: dict[str, Any] = {
        "REQUEST_METHOD": method.upper(),
        "SCRIPT_NAME": script_name.rstrip("/"),
        "PATH_INFO": path_info if path_info.startswith("/") else "/" + path_info,
        "QUERY_STRING": query_string,
        "CONTENT_TYPE": ctype,
        "CONTENT_LENGTH": clen,
        "SERVER_NAME": server_name,
        "SERVER_PORT": server_port,
        "SERVER_PROTOCOL": getattr(handler, "protocol_version", "HTTP/1.1"),
        "REMOTE_ADDR": str(client_addr[0]) if client_addr else "127.0.0.1",
        "HTTP_HOST": host_hdr,
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": scheme,
        "wsgi.input": io.BytesIO(body),
        "wsgi.errors": sys.stderr,
        "wsgi.multithread": True,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
    }
    for k, v in handler.headers.items():
        key = k.upper().replace("-", "_")
        if key in ("CONTENT_TYPE", "CONTENT_LENGTH"):
            continue
        env["HTTP_" + key] = v
    if extra:
        env.update(extra)
    return env


def run_wsgi(
    handler: Any,
    app: Callable[[dict[str, Any], Callable[..., Any]], Iterable[bytes]],
    *,
    method: str,
    script_name: str,
    path_info: str,
    body: bytes = b"",
    extra_environ: dict[str, Any] | None = None,
) -> None:
    """Invoke a WSGI callable and write its response to a BaseHTTPRequestHandler."""
    parsed = urlparse(handler.path)
    env = build_environ(
        handler,
        method=method,
        script_name=script_name,
        path_info=path_info,
        query_string=parsed.query,
        body=body,
        extra=extra_environ,
    )
    status_box: list[Any] = [200, "OK", []]

    def start_response(status: str, response_headers: list[tuple[str, str]], exc_info=None):
        parts = status.split(" ", 1)
        status_box[0] = int(parts[0])
        status_box[1] = parts[1] if len(parts) > 1 else "OK"
        status_box[2] = list(response_headers)
        return lambda _data: None

    result = app(env, start_response)
    try:
        chunks = [bytes(c) for c in result if c]
    finally:
        close = getattr(result, "close", None)
        if callable(close):
            close()
    payload = b"".join(chunks)
    status_code: int = status_box[0]
    headers: list[tuple[str, str]] = status_box[2]
    handler._status = status_code

    lower_keys = {k.lower() for k, _ in headers}
    handler.send_response(status_code)
    for k, v in headers:
        if k.lower() == "content-length":
            continue
        handler.send_header(k, v)
    handler.send_header("Content-Length", str(len(payload)))
    if "x-content-type-options" not in lower_keys:
        handler.send_header("X-Content-Type-Options", "nosniff")
    try:
        handler.end_headers()
        if method.upper() != "HEAD":
            handler.wfile.write(payload)
    except (BrokenPipeError, ConnectionResetError):
        handler.close_connection = True
