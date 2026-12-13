"""MCP stdio transport. Only the peer in homelab-mcp has cluster credentials."""

import json
import socket
import ssl
import sys

HOST = "diagnostics.homelab-mcp.svc"
TLS = "/run/homelab-mcp"


def exchange(line):
    context = ssl.create_default_context(cafile=f"{TLS}/ca.crt")
    context.load_cert_chain(f"{TLS}/tls.crt", f"{TLS}/tls.key")
    with socket.create_connection((HOST, 8443), timeout=15) as sock:
        with context.wrap_socket(sock, server_hostname=HOST) as peer:
            peer.sendall(line)
            with peer.makefile("rb") as stream:
                return json.loads(stream.readline(65536))


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        request = json.loads(line)
        # The remote handler is stateless and never initiates client calls.
        if "id" not in request:
            continue
        try:
            response = exchange(line)
        except (OSError, ValueError):
            response = {"jsonrpc": "2.0", "id": request["id"],
                        "error": {"code": -32603, "message": "Diagnostics unavailable"}}
        print(json.dumps(response), flush=True)
