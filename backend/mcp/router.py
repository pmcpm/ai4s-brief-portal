from __future__ import annotations

import json
import re
import time
from datetime import datetime
from urllib.parse import urlsplit
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal, get_db
from ..security import require_admin
from .models import McpAuditLog, McpSetting, McpToken
from .readonly_db import SqlValidationError, readonly_session
from .security import (
    generate_mcp_token,
    hash_passcode,
    hash_token,
    passcode_fail_limiter,
    token_rate_limiter,
    verify_passcode,
)
from .tools import (
    APP_RW_TOOLS,
    PROMPT_DEFINITIONS,
    RESOURCE_DEFINITIONS,
    TOKEN_AWARE_TOOLS,
    TOOL_DEFINITIONS,
    TOOL_HANDLERS,
    read_resource,
    read_ui_resource,
    render_prompt,
)

SUPPORTED_PROTOCOL_VERSIONS = {"2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"}
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

mcp_router = APIRouter(tags=["mcp"])
self_service_router = APIRouter(prefix="/api/mcp/self-service", tags=["mcp-self-service"])
admin_router = APIRouter(prefix="/api/admin/mcp", tags=["mcp-admin"])


def _client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return ""


def _get_or_create_setting(db: Session) -> McpSetting:
    setting = db.get(McpSetting, 1)
    if setting is None:
        setting = McpSetting(
            id=1,
            self_service_enabled=True,
            passcode_hash="",
            rate_limit_per_min=60,
            public_endpoint_url=settings.mcp_public_endpoint_url,
        )
        db.add(setting)
        db.commit()
        db.refresh(setting)
    return setting


def _extract_bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    alt = request.headers.get("x-mcp-token", "").strip()
    return alt


def _record_audit(
    *,
    token_id: Optional[int],
    owner_name: str,
    method: str,
    tool_name: str,
    args_summary: str,
    status: str,
    duration_ms: int,
    client_ip: str,
    error_message: str = "",
) -> None:
    try:
        with SessionLocal() as db:
            db.add(
                McpAuditLog(
                    token_id=token_id,
                    owner_name=owner_name[:128],
                    method=method[:64],
                    tool_name=tool_name[:128],
                    args_summary=args_summary[:1000],
                    status=status[:24],
                    duration_ms=duration_ms,
                    client_ip=client_ip[:64],
                    error_message=error_message[:1000],
                )
            )
            if token_id is not None and status == "ok":
                tok = db.get(McpToken, token_id)
                if tok is not None:
                    tok.call_count = int(tok.call_count or 0) + 1
                    tok.last_used_at = datetime.utcnow()
            db.commit()
    except Exception:
        # Audit failures must never break read-only MCP calls
        pass


def _jsonrpc_ok(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_err(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _authenticate_mcp_request(request: Request) -> tuple[McpToken, McpSetting]:
    plain = _extract_bearer(request)
    if not plain:
        raise HTTPException(
            status_code=401,
            detail="缺少鉴权 Token，请在请求头携带 Authorization: Bearer <your_token>",
        )
    digest = hash_token(plain)
    with SessionLocal() as db:
        setting = _get_or_create_setting(db)
        tok = db.scalar(select(McpToken).where(McpToken.token_hash == digest))
        if tok is None or tok.status != "active":
            _record_audit(
                token_id=tok.id if tok else None,
                owner_name=tok.owner_name if tok else "",
                method="auth",
                tool_name="",
                args_summary="",
                status="denied",
                duration_ms=0,
                client_ip=_client_ip(request),
                error_message="无效或已吊销的 Token",
            )
            raise HTTPException(status_code=401, detail="Token 无效或已被吊销")

        limit = int(setting.rate_limit_per_min or 60)
        if not token_rate_limiter.check_and_record(f"tok:{tok.id}", limit, 60):
            raise HTTPException(status_code=429, detail=f"调用频率超过限制（每分钟最多 {limit} 次）")
        return tok, setting


@mcp_router.get("/mcp")
def mcp_get_info():
    return Response(
        content=json.dumps(
            {
                "name": "ai4s-brief-dataip-mcp",
                "transport": "streamable-http",
                "message": "请使用 POST /mcp 发送 JSON-RPC 2.0 请求，并携带 Authorization: Bearer <token>",
            },
            ensure_ascii=False,
        ),
        status_code=405,
        media_type="application/json",
        headers={"Allow": "POST, DELETE"},
    )


@mcp_router.delete("/mcp")
def mcp_delete_session():
    return Response(status_code=200)


@mcp_router.post("/mcp")
async def mcp_streamable_http(request: Request):
    tok, _ = _authenticate_mcp_request(request)
    ip = _client_ip(request)
    t0 = time.monotonic()

    try:
        payload = await request.json()
    except Exception:
        return _jsonrpc_err(None, -32700, "无效的 JSON 请求体")

    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
        return _jsonrpc_err(None, -32600, "无效的 JSON-RPC 2.0 请求")

    method = str(payload.get("method") or "")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    has_id = "id" in payload
    req_id = payload.get("id")

    # Notifications (no id)
    if not has_id:
        return Response(status_code=202)

    if method == "initialize":
        client_ver = str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION)
        proto_ver = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        return _jsonrpc_ok(
            req_id,
            {
                "protocolVersion": proto_ver,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": {
                    "name": "ai4s-brief-dataip-mcp",
                    "version": "2.0.0",
                },
            },
        )

    if method == "ping":
        return _jsonrpc_ok(req_id, {})

    if method == "tools/list":
        return _jsonrpc_ok(req_id, {"tools": TOOL_DEFINITIONS})

    if method == "resources/list":
        return _jsonrpc_ok(req_id, {"resources": RESOURCE_DEFINITIONS})

    if method == "prompts/list":
        return _jsonrpc_ok(req_id, {"prompts": PROMPT_DEFINITIONS})

    if method == "prompts/get":
        p_name = str(params.get("name") or "")
        p_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        rendered = render_prompt(p_name, p_args)
        duration_ms = int((time.monotonic() - t0) * 1000)
        if rendered is None:
            _record_audit(
                token_id=tok.id,
                owner_name=tok.owner_name,
                method=method,
                tool_name=p_name,
                args_summary=json.dumps(p_args, ensure_ascii=False)[:400],
                status="error",
                duration_ms=duration_ms,
                client_ip=ip,
                error_message="未知 Prompt",
            )
            return _jsonrpc_err(req_id, -32602, f"未找到 Prompt：{p_name}")
        _record_audit(
            token_id=tok.id,
            owner_name=tok.owner_name,
            method=method,
            tool_name=p_name,
            args_summary=json.dumps(p_args, ensure_ascii=False)[:400],
            status="ok",
            duration_ms=duration_ms,
            client_ip=ip,
        )
        return _jsonrpc_ok(req_id, rendered)

    if method == "resources/read":
        uri = str(params.get("uri") or "")
        try:
            if uri.startswith("ui://"):
                res = read_ui_resource(uri)
            else:
                with readonly_session() as ro_db:
                    res = read_resource(ro_db, uri)
            duration_ms = int((time.monotonic() - t0) * 1000)
            if res is None:
                return _jsonrpc_err(req_id, -32602, f"未找到资源：{uri}")
            _record_audit(
                token_id=tok.id,
                owner_name=tok.owner_name,
                method=method,
                tool_name=uri,
                args_summary="",
                status="ok",
                duration_ms=duration_ms,
                client_ip=ip,
            )
            return _jsonrpc_ok(req_id, {"contents": [res]})
        except Exception as exc:
            duration_ms = int((time.monotonic() - t0) * 1000)
            _record_audit(
                token_id=tok.id,
                owner_name=tok.owner_name,
                method=method,
                tool_name=uri,
                args_summary="",
                status="error",
                duration_ms=duration_ms,
                client_ip=ip,
                error_message=str(exc),
            )
            return _jsonrpc_err(req_id, -32603, f"读取资源失败：{exc}")

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        handler = TOOL_HANDLERS.get(tool_name)
        if handler is None:
            return _jsonrpc_err(req_id, -32602, f"未知工具：{tool_name}")

        args_summary = json.dumps(tool_args, ensure_ascii=False)[:800]
        try:
            if tool_name in APP_RW_TOOLS:
                with SessionLocal() as rw_db:
                    try:
                        data = handler(rw_db, tool_args, token_id=tok.id)
                    except Exception:
                        rw_db.rollback()
                        raise
            elif tool_name in TOKEN_AWARE_TOOLS:
                with readonly_session() as ro_db:
                    data = handler(ro_db, tool_args, token_id=tok.id, owner_name=tok.owner_name)
            else:
                with readonly_session() as ro_db:
                    data = handler(ro_db, tool_args)
            duration_ms = int((time.monotonic() - t0) * 1000)
            is_err = isinstance(data, dict) and bool(data.get("error"))
            _record_audit(
                token_id=tok.id,
                owner_name=tok.owner_name,
                method=method,
                tool_name=tool_name,
                args_summary=args_summary,
                status="error" if is_err else "ok",
                duration_ms=duration_ms,
                client_ip=ip,
                error_message=str(data.get("error") or "") if is_err else "",
            )
            structured = {"_tool": tool_name, **data} if isinstance(data, dict) else {"_tool": tool_name, "data": data}
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                        }
                    ],
                    "structuredContent": structured,
                    "isError": is_err,
                },
            )
        except SqlValidationError as exc:
            duration_ms = int((time.monotonic() - t0) * 1000)
            _record_audit(
                token_id=tok.id,
                owner_name=tok.owner_name,
                method=method,
                tool_name=tool_name,
                args_summary=args_summary,
                status="denied",
                duration_ms=duration_ms,
                client_ip=ip,
                error_message=str(exc),
            )
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            )
        except Exception as exc:
            duration_ms = int((time.monotonic() - t0) * 1000)
            _record_audit(
                token_id=tok.id,
                owner_name=tok.owner_name,
                method=method,
                tool_name=tool_name,
                args_summary=args_summary,
                status="error",
                duration_ms=duration_ms,
                client_ip=ip,
                error_message=str(exc),
            )
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps({"error": f"查询执行失败：{exc}"}, ensure_ascii=False)}],
                    "isError": True,
                },
            )

    return _jsonrpc_err(req_id, -32601, f"不支持的方法：{method}")


# =====================================================================
# Self-Service Key Claim APIs (Public, Passcode + Rate-Limit Protected)
# =====================================================================

class ClaimTokenRequest(BaseModel):
    owner_name: str = Field(..., min_length=1, max_length=64)
    passcode: str = Field(..., min_length=1, max_length=128)
    note: str = Field(default="", max_length=200)


@self_service_router.get("/status")
def self_service_status(db: Session = Depends(get_db)):
    setting = _get_or_create_setting(db)
    return {
        "enabled": bool(setting.self_service_enabled and setting.passcode_hash),
        "passcode_configured": bool(setting.passcode_hash),
        "endpoint_url": setting.public_endpoint_url,
    }


@self_service_router.post("/claim")
def self_service_claim(
    body: ClaimTokenRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ip = _client_ip(request)
    setting = _get_or_create_setting(db)
    if not setting.self_service_enabled:
        raise HTTPException(403, "管理员当前已关闭自助领取，请联系管理员")
    if not setting.passcode_hash:
        raise HTTPException(403, "管理员尚未设置领取口令，请联系管理员在后台配置")

    if not passcode_fail_limiter.check_and_record(f"claim:{ip}", 8, 300):
        raise HTTPException(429, "领取次数过多，请 5 分钟后再试")
    if not verify_passcode(body.passcode.strip(), setting.passcode_hash):
        raise HTTPException(403, "领取口令错误")

    plain, digest, prefix = generate_mcp_token()
    tok = McpToken(
        token_hash=digest,
        token_prefix=prefix,
        owner_name=body.owner_name.strip(),
        note=body.note.strip(),
        source="self_service",
        status="active",
        created_ip=ip,
    )
    db.add(tok)
    db.commit()
    db.refresh(tok)

    return {
        "id": tok.id,
        "owner_name": tok.owner_name,
        "token_prefix": tok.token_prefix,
        "token": plain,
        "endpoint_url": setting.public_endpoint_url,
        "created_at": tok.created_at.isoformat(),
    }


# =====================================================================
# Admin MCP Management APIs (Protected by require_admin)
# =====================================================================

class UpdateMcpSettingsRequest(BaseModel):
    self_service_enabled: Optional[bool] = None
    new_passcode: Optional[str] = Field(default=None, max_length=128)
    rate_limit_per_min: Optional[int] = Field(default=None, ge=5, le=600)
    public_endpoint_url: Optional[str] = Field(default=None, max_length=500)


class AdminCreateTokenRequest(BaseModel):
    owner_name: str = Field(..., min_length=1, max_length=64)
    note: str = Field(default="", max_length=200)


@admin_router.get("/overview")
def admin_mcp_overview(
    _admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    setting = _get_or_create_setting(db)
    tokens = list(db.scalars(select(McpToken).order_by(desc(McpToken.id)).limit(200)))
    logs = list(db.scalars(select(McpAuditLog).order_by(desc(McpAuditLog.id)).limit(100)))
    return {
        "settings": {
            "self_service_enabled": bool(setting.self_service_enabled),
            "passcode_configured": bool(setting.passcode_hash),
            "rate_limit_per_min": int(setting.rate_limit_per_min or 60),
            "public_endpoint_url": setting.public_endpoint_url,
            "updated_at": setting.updated_at.isoformat() if setting.updated_at else None,
        },
        "tokens": [
            {
                "id": t.id,
                "token_prefix": t.token_prefix,
                "owner_name": t.owner_name,
                "note": t.note,
                "source": t.source,
                "status": t.status,
                "call_count": t.call_count,
                "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
                "created_ip": t.created_ip,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "revoked_at": t.revoked_at.isoformat() if t.revoked_at else None,
            }
            for t in tokens
        ],
        "audit_logs": [
            {
                "id": l.id,
                "token_id": l.token_id,
                "owner_name": l.owner_name,
                "method": l.method,
                "tool_name": l.tool_name,
                "args_summary": l.args_summary,
                "status": l.status,
                "duration_ms": l.duration_ms,
                "client_ip": l.client_ip,
                "error_message": l.error_message,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ],
    }


@admin_router.put("/settings")
def admin_update_mcp_settings(
    body: UpdateMcpSettingsRequest,
    _admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    setting = _get_or_create_setting(db)
    if body.self_service_enabled is not None:
        setting.self_service_enabled = bool(body.self_service_enabled)
    if body.new_passcode is not None and body.new_passcode.strip():
        if len(body.new_passcode.strip()) < 4:
            raise HTTPException(400, "领取口令长度至少为 4 位")
        setting.passcode_hash = hash_passcode(body.new_passcode.strip())
    if body.rate_limit_per_min is not None:
        setting.rate_limit_per_min = int(body.rate_limit_per_min)
    if body.public_endpoint_url is not None:
        endpoint = body.public_endpoint_url.strip()
        try:
            parsed = urlsplit(endpoint)
            if endpoint and (
                parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or not re.fullmatch(r"[A-Za-z0-9:/._~%\[\]-]+", endpoint)
            ):
                raise ValueError("invalid endpoint URL")
            _ = parsed.port
        except ValueError as exc:
            raise HTTPException(422, "请输入有效的 HTTP(S) MCP 服务地址") from exc
        setting.public_endpoint_url = endpoint or settings.mcp_public_endpoint_url
    setting.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(setting)
    return {
        "ok": True,
        "self_service_enabled": bool(setting.self_service_enabled),
        "passcode_configured": bool(setting.passcode_hash),
        "rate_limit_per_min": setting.rate_limit_per_min,
        "public_endpoint_url": setting.public_endpoint_url,
    }


@admin_router.post("/tokens")
def admin_create_token(
    body: AdminCreateTokenRequest,
    request: Request,
    _admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    setting = _get_or_create_setting(db)
    plain, digest, prefix = generate_mcp_token()
    tok = McpToken(
        token_hash=digest,
        token_prefix=prefix,
        owner_name=body.owner_name.strip(),
        note=body.note.strip(),
        source="admin",
        status="active",
        created_ip=_client_ip(request),
    )
    db.add(tok)
    db.commit()
    db.refresh(tok)
    return {
        "id": tok.id,
        "owner_name": tok.owner_name,
        "token_prefix": tok.token_prefix,
        "token": plain,
        "endpoint_url": setting.public_endpoint_url,
        "created_at": tok.created_at.isoformat(),
    }


@admin_router.post("/tokens/{token_id}/revoke")
def admin_revoke_token(
    token_id: int,
    _admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    tok = db.get(McpToken, token_id)
    if tok is None:
        raise HTTPException(404, "Token 不存在")
    tok.status = "revoked"
    tok.revoked_at = datetime.utcnow()
    db.commit()
    return {"ok": True, "id": tok.id, "status": tok.status}
