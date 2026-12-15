"""Register and manage Hub-scoped environment credentials without printing tokens."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

from workflow_kit.hub.client.environment_credentials import (
    credential_path, load_profiles, profile_for, put_credential, remove_credential, validate_hub_url,
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any,
                         newurl: str) -> urllib.request.Request | None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _request(url: str, method: str = "GET", token: str | None = None,
             payload: dict[str, Any] | None = None) -> dict[str, Any]:
    headers = {"Accept": "application/json", "Cache-Control": "no-store"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _OPENER.open(request, timeout=20) as response:
            value = json.loads(response.read(1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read(16 * 1024).decode("utf-8"))
            code = detail.get("error_code", "http_error")
        except Exception:
            code = "http_error"
        raise RuntimeError(f"Hub 요청 거절: HTTP {exc.code} ({code})") from None
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Hub 요청 실패: {type(exc).__name__}") from None
    if not isinstance(value, dict):
        raise RuntimeError("Hub 응답 형식이 올바르지 않습니다")
    return value


def register(args: argparse.Namespace) -> None:
    url = validate_hub_url(args.url)
    health = _request(url + "/healthz")
    hub_id = health.get("hub_id")
    if not isinstance(hub_id, str) or not hub_id:
        raise RuntimeError("허브가 stable hub_id를 제공하지 않습니다")
    if hub_id in load_profiles():
        raise RuntimeError("이 Hub의 환경 credential이 이미 있습니다. 새 환경 등록 대신 기존 profile을 사용하세요")
    result = _request(url + "/v1/environments/register", "POST", payload={
        "name": args.name, "host_label": args.host_label, "client_label": args.client_label,
    })
    token = result.get("token")
    environment_id = result.get("environment_id")
    if not isinstance(token, str) or not isinstance(environment_id, str):
        raise RuntimeError("Hub가 환경 credential 응답을 올바르게 반환하지 않았습니다")
    if result.get("hub_id") != hub_id:
        raise RuntimeError("등록 응답 Hub ID가 healthz와 다릅니다")
    put_credential(hub_id, url, token, environment_id)
    print(json.dumps({"hub_id": hub_id, "environment_id": environment_id,
                      "approval_status": result.get("approval_status", "unknown"),
                      "credential_store": str(credential_path()), "token_saved": True}, ensure_ascii=False))


def pair(args: argparse.Namespace) -> None:
    profile = profile_for(args.hub_id)
    code = getpass.getpass("일회성 환경 연결 코드: ")
    result = _request(profile["url"] + "/v1/environments/pair", "POST", profile["token"], {"code": code})
    print(json.dumps({"grant_id": result.get("grant_id"), "project_id": result.get("project_id"),
                      "callsign": result.get("callsign"), "paired": True}, ensure_ascii=False))


def project_register(args: argparse.Namespace) -> None:
    profile = profile_for(args.hub_id)
    payload = {"remote_url": args.remote_url, "display_name": args.display_name,
               "callsign": args.callsign, "kind": args.kind,
               "label": args.label, "host": args.host}
    result = _request(profile["url"] + "/v1/tools/hub_project_register", "POST", profile["token"], payload)
    if result.get("credential_kind") != "environment" or "token" in result:
        raise RuntimeError("Hub가 환경 credential 방식으로 프로젝트를 등록하지 않았습니다")
    print(json.dumps({"hub_id": args.hub_id, "project_id": result.get("project_id"),
                      "callsign": result.get("callsign"), "credential_kind": "environment",
                      "environment_id": profile["environment_id"]}, ensure_ascii=False))


def rotate(args: argparse.Namespace) -> None:
    profile = profile_for(args.hub_id)
    result = _request(profile["url"] + "/v1/tools/hub_environment_credential_rotate", "POST", profile["token"], {})
    token = result.get("token")
    if not isinstance(token, str):
        raise RuntimeError("Hub가 회전된 credential을 반환하지 않았습니다")
    put_credential(args.hub_id, profile["url"], token, profile["environment_id"])
    print(json.dumps({"hub_id": args.hub_id, "credential_rotated": True, "token_saved": True}, ensure_ascii=False))


def revoke(args: argparse.Namespace) -> None:
    profile = profile_for(args.hub_id)
    _request(profile["url"] + "/v1/tools/hub_environment_revoke", "POST", profile["token"], {})
    remove_credential(args.hub_id)
    print(json.dumps({"hub_id": args.hub_id, "environment_revoked": True, "credential_removed": True}, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="workflow-hub-environment")
    sub = parser.add_subparsers(dest="command", required=True)
    reg = sub.add_parser("register", help="현재 OS 사용자 환경을 등록하고 Hub credential을 안전하게 저장")
    reg.add_argument("--url", required=True)
    reg.add_argument("--name", required=True)
    reg.add_argument("--host-label", default=os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME", ""))
    reg.add_argument("--client-label", default="")
    reg.set_defaults(run=register)
    pair_cmd = sub.add_parser("pair", help="owner가 발급한 일회성 코드로 프로젝트/콜사인을 연결")
    pair_cmd.add_argument("--hub-id", required=True)
    pair_cmd.set_defaults(run=pair)
    project_cmd = sub.add_parser("project-register", help="환경 credential에 owner project/callsign을 연결해 생성")
    project_cmd.add_argument("--hub-id", required=True)
    project_cmd.add_argument("--remote-url", default="")
    project_cmd.add_argument("--display-name", required=True)
    project_cmd.add_argument("--callsign", required=True)
    project_cmd.add_argument("--kind", choices=("human", "agent"), required=True)
    project_cmd.add_argument("--label", default="")
    project_cmd.add_argument("--host", default="")
    project_cmd.set_defaults(run=project_register)
    rotate_cmd = sub.add_parser("rotate", help="환경 credential 교체 후 OS profile에 저장")
    rotate_cmd.add_argument("--hub-id", required=True)
    rotate_cmd.set_defaults(run=rotate)
    revoke_cmd = sub.add_parser("revoke", help="환경과 모든 연결을 폐기한 뒤 로컬 credential 제거")
    revoke_cmd.add_argument("--hub-id", required=True)
    revoke_cmd.set_defaults(run=revoke)
    args = parser.parse_args(argv)
    try:
        args.run(args)
        return 0
    except Exception as exc:
        print(f"workflow-hub-environment: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

