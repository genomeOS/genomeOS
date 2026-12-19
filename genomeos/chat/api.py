"""Database-free assistant read API; Atlas design §§5, 13, 16, and map assistant design §§7, 10.

Separate from genomeos.api so init_db, SQLAlchemy sessions, and scientific stores are unreachable.
GET returns admitted metadata. POST consumes a question and produces a response without
persistence. Signed browser credentials and session/address/day budgets isolate callers.

Every chat request leaves one JSON log line: status, latency, model, token counts and the
limiter's decision, and no question text, address, session id or view settings (design §6).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
from time import perf_counter
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from genomeos.chat.catalog import PublishedCatalog
from genomeos.chat.contracts import ChatRequest, ChatResponse
from genomeos.chat.limits import BudgetRefused, CallBudget, CallLimits
from genomeos.chat.monitoring import TokenCountReader
from genomeos.chat.provider import DEFAULT_MODEL, GeminiSelector, Selector, TokenUsage
from genomeos.chat.service import respond
from genomeos.chat.sessions import BrowserSessions, decode_secret

LOGGER = logging.getLogger("genomeos.chat")
#: Status to the word the log line uses for it; the limiter's own refusal is ``rate_limited``.
DECISIONS = {
    200: "served",
    401: "unauthenticated",
    403: "unauthenticated",
    409: "stale_catalog",
    413: "too_large",
    422: "invalid",
    429: "rate_limited",
    503: "unavailable",
}


def client_address(request: Request) -> str:
    """The rightmost ``X-Forwarded-For`` entry: the hop Cloud Run's own front end appends.

    Everything to its left is whatever the client sent, so uvicorn's ``--proxy-headers``, which
    takes the leftmost entry, must stay off (design §7.2).
    """
    hops = [hop.strip() for hop in (request.headers.get("x-forwarded-for") or "").split(",")]
    present = [hop for hop in hops if hop]
    if present:
        return present[-1]
    return request.client.host if request.client else "unknown"


def _log_event(payload: dict[str, Any]) -> None:
    """A budget event (a failed metric read) as its own line, with no request detail."""
    LOGGER.info(json.dumps(payload, separators=(",", ":")))


def _safety_label(identifier: str) -> str:
    """A truncated, salted hash of the session id: Google can tell visitors apart, not who they are."""
    return hashlib.sha256(f"atlas-chat-safety:{identifier}".encode()).hexdigest()[:16]


def log_request(status: int, started: float, model: str, usage: TokenUsage, spent: int) -> None:
    payload: dict[str, Any] = {
        "event": "chat_request",
        "status": status,
        "latency_ms": int((perf_counter() - started) * 1000),
        "model": model,
        "decision": DECISIONS.get(status, "refused"),
        "prompt_tokens": usage.prompt,
        "output_tokens": usage.output,
        "thinking_tokens": usage.thinking,
        "spent_today": spent,
    }
    LOGGER.info(json.dumps(payload, separators=(",", ":")))


def create_app(
    catalog: PublishedCatalog,
    selector: Selector,
    origins: list[str],
    *,
    session_secret: bytes,
    session_secure: bool = True,
    limits: CallLimits | None = None,
    budget_seed: Any = None,
    model: str | None = None,
    safety_identifier: bool = True,
) -> FastAPI:
    for origin in origins:
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Chat origins must be explicit HTTP(S) origins")
        if not session_secure and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Non-Secure chat cookies are allowed only for loopback development")
    sessions = BrowserSessions(session_secret)
    budget = CallBudget(limits or CallLimits(), seed=budget_seed, on_event=_log_event)
    model_name = model or getattr(selector, "model", "unknown")
    cookie_name = "__Host-genomeos-chat" if session_secure else "genomeos-chat-dev"
    app = FastAPI(title="genomeOS published-map assistant", docs_url=None, redoc_url=None)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )
    @app.middleware("http")
    async def bounded_body(request: Request, call_next):
        started = perf_counter()
        # Count actual bytes, including chunked bodies; do not trust Content-Length.
        if request.method == "POST":
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 24_000:
                    from starlette.responses import JSONResponse

                    if request.url.path == "/v1/atlas/chat":
                        log_request(413, started, model_name, TokenUsage(), budget.spent_today)
                    return JSONResponse({"detail": "Request is too large"}, status_code=413)
            request._body = bytes(body)
        response = await call_next(request)
        if request.url.path.startswith("/v1/atlas/chat"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def require_origin(request: Request) -> None:
        origin = request.headers.get("origin")
        # Same-origin GET fetches may omit Origin; POST always needs it.
        if origin is None and request.method == "GET":
            origin = f"{request.url.scheme}://{request.url.netloc}"
        if origin not in origins:
            raise HTTPException(403, "Chat request origin is not allowed")
        if not session_secure and request.url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise HTTPException(403, "Non-Secure session transport requires loopback")

    @app.get("/v1/atlas/chat/session")
    async def browser_session(request: Request, response: Response):
        require_origin(request)
        try:
            session = sessions.read(request.cookies.get(cookie_name))
        except ValueError:
            session = sessions.issue()
        # No Domain: browsers cannot share this cookie with another API host.
        response.set_cookie(
            cookie_name, session.cookie, httponly=True, secure=session_secure, samesite="lax", path="/"
        )
        response.headers["Vary"] = "Cookie, Origin"
        return {
            "session_id": session.identifier,
            "csrf_token": session.csrf_token,
            "expires_at": session.expires_at,
        }

    @app.get("/health")
    def health():
        return {"status": "ok", "database_access": False}

    @app.get("/v1/atlas/chat/catalog")
    def published_catalog():
        return {"revision": catalog.revision, "artifacts": catalog.metadata()}

    @app.post("/v1/atlas/chat", response_model=ChatResponse)
    async def chat(body: ChatRequest, request: Request):
        started = perf_counter()
        usage = TokenUsage()
        status = 200
        try:
            response = await serve(body, request)
        except HTTPException as exc:
            status = exc.status_code
            raise
        except BaseException:
            status = 500
            raise
        else:
            usage = response[1]
            return response[0]
        finally:
            log_request(status, started, model_name, usage, budget.spent_today)

    async def serve(body: ChatRequest, request: Request) -> tuple[ChatResponse, TokenUsage]:
        require_origin(request)
        try:
            session = sessions.read(request.cookies.get(cookie_name))
        except ValueError as exc:
            raise HTTPException(401, "Browser session missing or expired; reopen the assistant") from exc
        if not sessions.check_proof(session, request.headers.get("x-csrf-token")):
            raise HTTPException(403, "Browser session verification failed; reopen the assistant")
        if body.catalog_revision != catalog.revision:
            raise HTTPException(409, "Catalog changed; reload the assistant")
        try:
            catalog.entry(body.current_id, body.current_version)
            if any(len(question) > 2000 for question in body.previous_questions):
                raise ValueError("Previous question is too long")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        # The budget may read the token metric over HTTP, so it is charged off the event loop.
        try:
            await asyncio.to_thread(budget.admit, client_address(request), session.identifier)
        except BudgetRefused as exc:
            raise HTTPException(429, str(exc), headers={"Retry-After": "60"}) from exc
        label = _safety_label(session.identifier) if safety_identifier else None
        try:
            async with asyncio.timeout(30):
                decision = await selector.select(
                    body, catalog.prompt_metadata(), safety_identifier=label
                )
                return respond(body, decision.proposal, catalog), decision.usage
        except ValueError as exc:
            raise HTTPException(422, "Unsupported assistant proposal; map unchanged") from exc
        except HTTPException:
            raise
        except Exception as exc:
            # Never expose provider errors, access tokens or source prompts to clients/logs.
            raise HTTPException(503, "Assistant unavailable; map unchanged") from exc
        finally:
            budget.release()

    @app.exception_handler(RequestValidationError)
    async def over_the_contract(request: Request, exc: RequestValidationError):
        """A body the contract refuses (§7.1's byte cap included) is still one logged request."""
        if request.url.path == "/v1/atlas/chat":
            log_request(422, perf_counter(), model_name, TokenUsage(), budget.spent_today)
        return await request_validation_exception_handler(request, exc)

    return app


def configured_app() -> FastAPI:
    """Composition boundary: explicit catalog paths and server-side GCP settings."""
    catalog_path = os.environ.get("ATLAS_CHAT_CATALOG_PATH")
    allowlist_path = os.environ.get("ATLAS_CHAT_ALLOWLIST_PATH")
    project = os.environ.get("ATLAS_CHAT_GCP_PROJECT")
    session_secret = os.environ.get("ATLAS_CHAT_SESSION_SECRET")
    if not catalog_path or not allowlist_path or not project or not session_secret:
        raise RuntimeError(
            "Configure catalog/allowlist paths, ATLAS_CHAT_GCP_PROJECT and ATLAS_CHAT_SESSION_SECRET"
        )
    catalog = PublishedCatalog.load(Path(catalog_path), Path(allowlist_path))
    model = os.environ.get("ATLAS_CHAT_MODEL", DEFAULT_MODEL)
    selector = GeminiSelector(project, model)
    origins = os.environ.get("ATLAS_CHAT_ORIGINS", "http://localhost:4321").split(",")
    secure_setting = os.environ.get("ATLAS_CHAT_COOKIE_SECURE", "true")
    if secure_setting not in {"true", "false"}:
        raise ValueError("ATLAS_CHAT_COOKIE_SECURE must be true or false")
    secure = secure_setting == "true"
    # The day's budget is what holds the cap, so a restart must not start it again at zero (§7.7).
    seed_setting = os.environ.get("ATLAS_CHAT_BUDGET_SEED", "monitoring")
    if seed_setting not in {"monitoring", "off"}:
        raise ValueError("ATLAS_CHAT_BUDGET_SEED must be monitoring or off")
    if seed_setting == "off" and secure:
        raise ValueError("ATLAS_CHAT_BUDGET_SEED=off is for loopback development only")
    return create_app(
        catalog,
        selector,
        origins,
        session_secret=decode_secret(session_secret),
        session_secure=secure,
        budget_seed=TokenCountReader(project) if seed_setting == "monitoring" else None,
        model=model,
    )
