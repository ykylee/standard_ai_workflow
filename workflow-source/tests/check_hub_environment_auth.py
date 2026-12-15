#!/usr/bin/env python3
"""환경 credential 등록·pairing·scope·회전·폐기를 검증한다."""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

WATCHES = (
    "workflow-source/**",
    "hub-go/**",
)

from workflow_kit.hub import db as hubdb
from workflow_kit.hub import tools
from workflow_kit.hub.errors import HubError
from workflow_kit.hub.client.environment_credentials import (
    load_profiles, profile_for, put_credential, validate_hub_url,
)
from workflow_kit.hub.store import Ctx, Store


def main() -> int:
    now = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
    with tempfile.TemporaryDirectory(prefix="hub-environment-auth-") as temp:
        db_path = Path(temp) / "hub.sqlite"
        hubdb.open_db(db_path, now=now)
        store = Store(db_path)
        try:
            owner = store.register_project(Ctx(now=now, via="test"), "https://github.com/acme/environment-auth",
                                           "Environment Auth", "owner-human", "human")
            project_id, owner_token = owner["project_id"], owner["token"]
            registration = store.register_environment("developer laptop", "yklee-mac", "codex", now)
            env_id, token = registration["environment_id"], registration["token"]
            try:
                store.authenticate_request(token, now)
                raise AssertionError("pending environment credential was accepted")
            except HubError as exc:
                assert exc.code == "environment_pending_approval"
            admin = Ctx(now=now, via="test", principal=store.authenticate(
                store.issue_hub_token("admin", "reviewer", now), now))
            store.environment_approval_decide(admin, env_id, "approve")
            assert registration["hub_id"] == store.ensure_hub_id()
            profile_path = Path(temp) / "secure" / "workflow-hub" / "credentials.json"
            assert validate_hub_url("http://127.0.0.1:8770/workflow/") == "http://127.0.0.1:8770/workflow"
            try:
                validate_hub_url("http://hub.example")
                raise AssertionError("remote HTTP Hub URL was accepted")
            except RuntimeError:
                pass
            put_credential(registration["hub_id"], "https://hub.example", token, env_id, profile_path)
            assert profile_for(registration["hub_id"], profile_path)["token"] == token
            if os.name != "nt":
                assert stat.S_IMODE(profile_path.parent.stat().st_mode) == 0o700
                assert stat.S_IMODE(profile_path.stat().st_mode) == 0o600
            link = profile_path.with_name("credential-link.json")
            link.symlink_to(profile_path)
            try:
                load_profiles(link)
                raise AssertionError("credential symlink was accepted")
            except RuntimeError:
                pass
            fresh = store.register_environment("new laptop", "yklee-new", "codex", now)
            store.environment_approval_decide(admin, fresh["environment_id"], "approve")
            fresh_ctx = Ctx(now=now, via="mcp", principal=store.authenticate_request(fresh["token"], now))
            created_with_environment = store.register_project(
                fresh_ctx, "https://github.com/acme/environment-created-project", "Environment Created",
                "owner-new", "human")
            assert created_with_environment["credential_kind"] == "environment"
            assert "token" not in created_with_environment
            assert store.authenticate_request(fresh["token"], now,
                                              project_id=created_with_environment["project_id"],
                                              callsign="owner-new") is not None
            with store.read() as conn:
                saved_hash = conn.execute("SELECT token_hash FROM hub_environment_credential WHERE environment_id=?", (env_id,)).fetchone()[0]
                assert saved_hash == hashlib.sha256(token.encode()).hexdigest() and token not in saved_hash

            owner_ctx = Ctx(now=now, via="mcp", principal=store.authenticate(owner_token, now))
            pairing = store.environment_pairing_create(owner_ctx, "owner-human", 900)
            with store.read() as conn:
                stored_code = conn.execute("SELECT code_hash FROM hub_environment_pairing WHERE id=?", (pairing["pairing_id"],)).fetchone()[0]
                assert stored_code == hashlib.sha256(pairing["code"].encode()).hexdigest()
            env_ctx = Ctx(now=now, via="mcp", principal=store.authenticate_request(token, now))
            assert env_ctx.principal.kind == "environment"
            grant = store.environment_pair(env_ctx, pairing["code"])
            assert grant["project_id"] == project_id and grant["callsign"] == "owner-human"
            try:
                store.environment_pair(env_ctx, pairing["code"])
                raise AssertionError("pairing replay was accepted")
            except HubError as exc:
                assert exc.code in {"invalid_pairing_code", "pairing_consumed"}

            scoped = store.authenticate_request(token, now, project_id=project_id, callsign="owner-human")
            assert scoped is not None and scoped.environment_id == env_id and scoped.role == "owner"
            try:
                store.authenticate_request(token, now, project_id="P-other", callsign="owner-human")
                raise AssertionError("ungranted identity was accepted")
            except HubError as exc:
                assert exc.code == "environment_grant_required"

            owner_grants = store.environment_grant_list(owner_ctx)["grants"]
            assert len(owner_grants) == 1 and owner_grants[0]["grant_id"] == grant["grant_id"]
            store.environment_grant_revoke(owner_ctx, grant["grant_id"], owner_grants[0]["version"])
            try:
                store.authenticate_request(token, now, project_id=project_id, callsign="owner-human")
                raise AssertionError("owner-revoked grant was accepted")
            except HubError as exc:
                assert exc.code == "environment_grant_required"

            stale_pairing = store.environment_pairing_create(owner_ctx, "owner-human", 900)
            with store.write() as conn:
                conn.execute("UPDATE callsign SET revoked_at=? WHERE project_id=? AND id=?",
                             (now.isoformat(), project_id, "owner-human"))
            try:
                store.environment_pair(env_ctx, stale_pairing["code"])
                raise AssertionError("pairing from revoked owner was accepted")
            except HubError as exc:
                assert exc.code == "pairing_issuer_invalid"
            try:
                store.authenticate_request(token, now, project_id=project_id)
                raise AssertionError("partial identity selector was accepted")
            except HubError as exc:
                assert exc.code == "identity_required"

            assert store.environment_grant_list(env_ctx)["grants"] == []

            rotated = store.environment_credential_rotate(env_ctx)
            assert store.authenticate_request(token, now) is not None  # 10분 교체 유예
            try:
                store.authenticate_request(token, now + timedelta(minutes=11))
                raise AssertionError("old credential survived rotation grace")
            except HubError as exc:
                assert exc.code == "invalid_environment_credential"
            fresh = store.authenticate_request(rotated["token"], now)
            store.environment_revoke(Ctx(now=now + timedelta(seconds=1), via="mcp", principal=fresh))
            try:
                store.authenticate_request(rotated["token"], now + timedelta(seconds=1))
                raise AssertionError("revoked environment survived")
            except HubError as exc:
                assert exc.code == "invalid_environment_credential"

            visible = {spec.name for spec in tools.visible_tools("environment")}
            assert "hub_environment_pair" in visible and "hub_environment_grant_list" in visible
            assert "hub_environment_credential_rotate" not in visible and "hub_environment_revoke" not in visible
            owner_visible = {spec.name for spec in tools.visible_tools("callsign")}
            assert "hub_environment_grant_list" in owner_visible and "hub_environment_grant_revoke" in owner_visible
            print("Hub environment auth: PASS (register/hash, single-use pairing, request scope, grant revoke, rotate, environment revoke)")
            return 0
        finally:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
