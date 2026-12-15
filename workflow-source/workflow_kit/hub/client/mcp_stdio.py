"""Minimal stdio MCP-to-HTTP bridge using a Hub-scoped OS-user credential profile."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

from workflow_kit.hub.client.environment_credentials import profile_for

MAX_FRAME_BYTES = 16 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any,
                         newurl: str) -> urllib.request.Request | None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _configuration() -> tuple[str, str, str, str, str]:
    hub_id = os.environ.get("WORKFLOW_HUB_ID", "").strip()
    url = os.environ.get("WORKFLOW_HUB_URL", "").strip().rstrip("/")
    project = os.environ.get("WORKFLOW_HUB_PROJECT", "").strip()
    callsign = os.environ.get("WORKFLOW_HUB_CALLSIGN", "").strip()
    if not hub_id or not url or not project or not callsign:
        raise RuntimeError("WORKFLOW_HUB_ID · URL · PROJECT · CALLSIGN 설정이 필요합니다")
    profile = profile_for(hub_id)
    if profile.get("url", "").rstrip("/") != url:
        raise RuntimeError("선택한 Hub ID와 URL이 credential profile과 일치하지 않습니다")
    token = profile["token"]
    return url + "/mcp", hub_id, project, callsign, token


def _remote(message: dict[str, Any], endpoint: str, project: str, callsign: str, token: str,
            protocol_version: str | None) -> dict[str, Any] | None:
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "X-Hub-Project": project,
        "X-Hub-Callsign": callsign,
        "X-Hub-Client": "workflow-hub-environment-bridge/1",
        "X-Hub-Contract": "hub/1",
    }
    protocol = message.get("params", {}).get("protocolVersion") if isinstance(message.get("params"), dict) else None
    protocol = protocol or protocol_version
    if protocol:
        headers["MCP-Protocol-Version"] = str(protocol)
    request = urllib.request.Request(endpoint, data=json.dumps(message, ensure_ascii=False).encode("utf-8"),
                                     headers=headers, method="POST")
    try:
        with _OPENER.open(request, timeout=60) as response:
            raw = response.read(16 * 1024 * 1024 + 1)
            if len(raw) > 16 * 1024 * 1024:
                raise RuntimeError("Hub MCP 응답 크기 제한을 넘었습니다")
            content_type = response.headers.get("content-type", "")
    except urllib.error.HTTPError as exc:
        raw = exc.read(64 * 1024 + 1)
        if len(raw) > 64 * 1024:
            raw = raw[:64 * 1024]
        raise RuntimeError(f"Hub MCP HTTP 오류 {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Hub MCP 연결 실패: {type(exc).__name__}") from None
    if not raw:
        return None
    if "text/event-stream" in content_type:
        frames = [line[6:].strip() for line in raw.decode("utf-8").splitlines() if line.startswith("data: ")]
        if not frames:
            return None
        raw = frames[-1].encode("utf-8")
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Hub MCP 응답이 JSON이 아닙니다") from exc
    if not isinstance(value, dict):
        raise RuntimeError("Hub MCP 응답 형식이 올바르지 않습니다")
    return value


def _error(message: dict[str, Any], code: int, text: str) -> dict[str, Any] | None:
    if "id" not in message:
        return None
    return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": code, "message": text}}


def main() -> int:
    argparse.ArgumentParser(prog="workflow-hub-mcp-bridge",
                            description="OS 사용자 credential profile을 사용하는 Hub stdio MCP bridge").parse_args()
    try:
        endpoint, _hub_id, project, callsign, token = _configuration()
    except Exception as exc:
        print(f"workflow-hub bridge: {exc}", file=sys.stderr)
        return 2
    protocol_version: str | None = None
    while True:
        line = sys.stdin.buffer.readline(MAX_FRAME_BYTES + 1)
        if not line:
            break
        if len(line) > MAX_FRAME_BYTES:
            while line and not line.endswith(b"\n"):
                line = sys.stdin.buffer.readline(MAX_FRAME_BYTES + 1)
            too_large = {"jsonrpc": "2.0", "id": None,
                         "error": {"code": -32000, "message": "MCP 요청이 너무 큽니다"}}
            sys.stdout.write(json.dumps(too_large, separators=(",", ":")) + "\n")
            sys.stdout.flush()
            continue
        message: dict[str, Any] = {}
        try:
            message = json.loads(line.decode("utf-8"))
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                raise ValueError("JSON-RPC 2.0 object가 필요합니다")
            method = message.get("method")
            if method == "initialize" and isinstance(message.get("params"), dict):
                candidate = message["params"].get("protocolVersion")
                protocol_version = candidate if isinstance(candidate, str) else None
            if method not in {"initialize", "notifications/initialized", "tools/list", "tools/call"}:
                response = _error(message, -32601, "bridge는 initialize와 tools만 지원합니다")
            else:
                response = _remote(message, endpoint, project, callsign, token, protocol_version)
            if response is not None:
                sys.stdout.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
                sys.stdout.flush()
        except Exception as exc:
            response = _error(message, -32000, f"Hub bridge 오류: {type(exc).__name__}")
            print(f"workflow-hub bridge: {type(exc).__name__}", file=sys.stderr)
            if response is not None:
                sys.stdout.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
                sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

