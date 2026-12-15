"""Hub-scoped environment credential storage with restrictive OS-user permissions."""

from __future__ import annotations

import csv
import json
import os
import stat
import subprocess
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any


def validate_hub_url(url: str) -> str:
    value = url.rstrip("/")
    parsed = urllib.parse.urlsplit(value)
    host = (parsed.hostname or "").lower()
    local_http = parsed.scheme == "http" and host in {"localhost", "127.0.0.1", "::1"}
    if (not host or parsed.username or parsed.password or parsed.query or parsed.fragment
            or (parsed.scheme != "https" and not local_http)):
        raise RuntimeError("Hub URL은 HTTPS여야 합니다 (로컬 loopback HTTP만 허용)")
    return value


def credential_path() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            raise RuntimeError("LOCALAPPDATA가 없어 환경 credential 저장소를 찾을 수 없습니다")
        return Path(base) / "WorkflowHub" / "credentials.json"
    if sys_platform() == "darwin":
        return Path.home() / "Library" / "Application Support" / "WorkflowHub" / "credentials.json"
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "workflow-hub" / "credentials.json"


def sys_platform() -> str:
    import sys

    return sys.platform


def _reject_reparse(path: Path) -> None:
    if path.is_symlink():
        raise RuntimeError(f"credential 경로가 symlink입니다: {path}")
    attrs = getattr(os.stat(path, follow_symlinks=False), "st_file_attributes", 0) if path.exists() else 0
    if attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        raise RuntimeError(f"credential 경로가 reparse point입니다: {path}")


def _windows_sid() -> str:
    result = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], check=True, capture_output=True,
                            text=True, encoding="utf-8", errors="strict")
    rows = list(csv.reader(result.stdout.splitlines()))
    sid = rows[0][-1].strip() if rows and rows[0] else ""
    if not sid.startswith("S-"):
        raise RuntimeError("현재 Windows 사용자 SID를 확인하지 못했습니다")
    return sid


def _secure_windows(path: Path, *, directory: bool) -> None:
    sid = _windows_sid()
    safe_path = str(path).replace("'", "''")
    inheritance = "[System.Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [System.Security.AccessControl.InheritanceFlags]::ObjectInherit" if directory else "[System.Security.AccessControl.InheritanceFlags]::None"
    script = (
        f"$p='{safe_path}'; $sid='{sid}'; $a=Get-Acl -LiteralPath $p; "
        "$a.SetAccessRuleProtection($true,$false); foreach($r in @($a.Access)){ $a.RemoveAccessRuleAll($r) }; "
        "$id=New-Object System.Security.Principal.SecurityIdentifier($sid); "
        f"$inh={inheritance}; "
        "$rule=New-Object System.Security.AccessControl.FileSystemAccessRule($id,[System.Security.AccessControl.FileSystemRights]::FullControl,$inh,[System.Security.AccessControl.PropagationFlags]::None,[System.Security.AccessControl.AccessControlType]::Allow); "
        "$a.SetAccessRule($rule); Set-Acl -LiteralPath $p -AclObject $a; "
        "$v=Get-Acl -LiteralPath $p; if(!$v.AreAccessRulesProtected -or $v.Access.Count -ne 1 -or "
        "$v.Access[0].IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value -ne $sid -or "
        "$v.Access[0].AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow){ exit 7 }"
    )
    try:
        subprocess.run(["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
                       check=True, capture_output=True, text=True, encoding="utf-8", errors="strict")
    except (OSError, subprocess.CalledProcessError):
        raise RuntimeError("Windows credential ACL을 현재 사용자 전용으로 고정하지 못했습니다")


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _reject_reparse(path.parent)
    if os.name == "nt":
        _secure_windows(path.parent, directory=True)
    else:
        os.chmod(path.parent, 0o700)
        mode = stat.S_IMODE(path.parent.stat().st_mode)
        if mode & 0o077:
            raise RuntimeError("credential 디렉터리 권한이 0700보다 넓습니다")


def _verify_file(path: Path) -> None:
    _reject_reparse(path)
    if os.name == "nt":
        _secure_windows(path, directory=False)
    else:
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & 0o077:
            raise RuntimeError("credential 파일 권한이 0600보다 넓습니다")


def load_profiles(path: Path | None = None) -> dict[str, dict[str, Any]]:
    target = path or credential_path()
    _ensure_parent(target)
    if not target.exists():
        return {}
    _verify_file(target)
    try:
        value = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("환경 credential 저장소를 읽을 수 없거나 손상됐습니다") from exc
    profiles = value.get("hubs") if isinstance(value, dict) else None
    if not isinstance(profiles, dict) or any(not isinstance(v, dict) for v in profiles.values()):
        raise RuntimeError("환경 credential 저장소 형식이 올바르지 않습니다")
    return profiles


def save_profiles(profiles: dict[str, dict[str, Any]], path: Path | None = None) -> None:
    target = path or credential_path()
    _ensure_parent(target)
    payload = json.dumps({"version": 1, "hubs": profiles}, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    fd, temp_name = tempfile.mkstemp(prefix=".credentials-", suffix=".tmp", dir=target.parent)
    temp = Path(temp_name)
    try:
        if os.name != "nt":
            os.chmod(temp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            _secure_windows(temp, directory=False)
        os.replace(temp, target)
        if os.name != "nt":
            os.chmod(target, 0o600)
        _verify_file(target)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def put_credential(hub_id: str, url: str, token: str, environment_id: str, path: Path | None = None) -> None:
    if not hub_id or not token.startswith("wfh_") or not environment_id:
        raise RuntimeError("Hub ID, environment ID 또는 credential 형식이 올바르지 않습니다")
    profiles = load_profiles(path)
    profiles[hub_id] = {"url": validate_hub_url(url), "token": token, "environment_id": environment_id}
    save_profiles(profiles, path)


def profile_for(hub_id: str, path: Path | None = None) -> dict[str, Any]:
    profiles = load_profiles(path)
    profile = profiles.get(hub_id)
    if not profile or not isinstance(profile.get("token"), str) or not profile["token"].startswith("wfh_"):
        raise RuntimeError(f"Hub {hub_id}의 환경 credential이 없습니다")
    profile["url"] = validate_hub_url(str(profile.get("url", "")))
    return profile


def remove_credential(hub_id: str, path: Path | None = None) -> None:
    profiles = load_profiles(path)
    profiles.pop(hub_id, None)
    save_profiles(profiles, path)

