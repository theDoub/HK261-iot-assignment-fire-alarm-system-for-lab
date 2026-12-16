"""Local HTTP API for the T10 UI."""

from __future__ import annotations

import hmac
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from config import GatewayConfig
from pairing import Pairing, PairingConflict, snapshot, update
from state import GatewayState


def create_app(
    state: GatewayState,
    config: GatewayConfig,
    mute: Callable[[], dict[str, object]],
    unmute: Callable[[], dict[str, object] | None],
    dismiss: Callable[[], dict[str, object]],
    pairing: Pairing,
) -> FastAPI:
    app = FastAPI(title="Lab Fire Alarm Local IoT Gateway", version="1.0.0")
    token = config.api_token.encode()
    pairing_enabled = bool(config.api_token.strip())

    def pairing_response(status_code: int, content: dict[str, object]) -> JSONResponse:
        return JSONResponse(status_code=status_code, content=content, headers={"Cache-Control": "no-store"})

    def pairing_denied(request: Request) -> JSONResponse | None:
        if not pairing_enabled:
            return pairing_response(403, {"detail": "Pairing API disabled"})
        supplied = request.headers.get("x-gateway-token", "").encode("latin-1")
        if not hmac.compare_digest(supplied, token):
            return pairing_response(401, {"detail": "Invalid gateway token"})
        return None

    def is_pairing_path(request: Request) -> bool:
        path = request.url.path
        root_path = request.scope.get("root_path", "").rstrip("/")
        if root_path and path.startswith(root_path + "/"):
            path = path[len(root_path):]
        return path == "/api/pairing" or path.startswith("/api/pairing/")

    @app.middleware("http")
    async def require_json_and_token(request: Request, call_next):
        pairing_path = is_pairing_path(request)
        if pairing_path:
            denied = pairing_denied(request)
            if denied is not None:
                return denied
        if request.method == "POST":
            media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
            if media_type != "application/json":
                response = JSONResponse(status_code=415, content={"detail": "Expected application/json"})
                if pairing_path:
                    response.headers["Cache-Control"] = "no-store"
                return response
            supplied = request.headers.get("x-gateway-token", "").encode("latin-1")
            if token and not pairing_path and not hmac.compare_digest(supplied, token):
                return JSONResponse(status_code=401, content={"detail": "Invalid gateway token"})
        response = await call_next(request)
        if pairing_path:
            response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.api_cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Gateway-Token"],
    )

    @app.get("/api/health")
    def health() -> dict[str, object]:
        snap = state.snapshot()
        return {
            "status": "ok",
            "localMqttConnected": state.is_local_mqtt_connected(),
            "coreiotConnected": snap["coreiotConnected"],
            "node1Online": snap["node1"]["online"],
            "node2Online": snap["node2"]["online"],
        }

    @app.get("/api/state")
    def get_state() -> dict[str, object]:
        return state.snapshot()

    @app.get("/api/devices")
    def devices() -> list[dict[str, object]]:
        snap = state.snapshot()
        return [
            {"name": name, "role": role, "online": snap[node]["online"],
             "ip": snap[node]["ip"], "lastSeenAgoSec": snap[node]["lastSeenAgoSec"]}
            for name, role, node in (
                (config.sensor_device_name, "sensor", "node1"),
                (config.actuator_device_name, "actuator", "node2"),
            )
        ]

    @app.post("/api/ack")
    def acknowledge(body: dict) -> dict[str, object]:
        return state.acknowledge()

    @app.post("/api/mute")
    def mute_buzzer(body: dict) -> dict[str, object]:
        return mute()

    @app.post("/api/unmute")
    def unmute_buzzer(body: dict):
        result = unmute()
        if result is None:
            return JSONResponse(status_code=409, content={"detail": "No confirmed muted alarm to unmute"})
        return result

    @app.post("/api/dismiss")
    def dismiss_alarm(body: dict) -> dict[str, object]:
        return dismiss()

    @app.get("/api/pairing")
    def get_pairing(request: Request):
        denied = pairing_denied(request)
        if denied is not None:
            return denied
        try:
            return pairing_response(200, snapshot(pairing.root))
        except PairingConflict as exc:
            return pairing_response(409, {"detail": str(exc)})
        except (OSError, KeyError, TypeError):
            return pairing_response(500, {"detail": "Pairing journal unavailable"})

    @app.post("/api/pairing/{action}")
    async def post_pairing(action: str, request: Request):
        denied = pairing_denied(request)
        if denied is not None:
            return denied
        if action not in ("approve", "rotate", "confirm"):
            return pairing_response(404, {"detail": "Unknown pairing action"})
        try:
            body = await request.json()
        except (ValueError, UnicodeError):
            return pairing_response(422, {"detail": "Expected a JSON object"})
        if not isinstance(body, dict):
            return pairing_response(422, {"detail": "Expected a JSON object"})
        expected_keys = {"revision", "verified"} | (set() if action == "confirm" else {"channel"})
        revision_value = body.get("revision")
        valid = (
            set(body) == expected_keys
            and body.get("verified") is True
            and isinstance(revision_value, str)
            and bool(revision_value.strip())
        )
        channel = body.get("channel")
        if action != "confirm":
            valid = valid and type(channel) is int and 1 <= channel <= 13
        if not valid:
            return pairing_response(422, {"detail": "Invalid pairing request"})
        try:
            result = await run_in_threadpool(
                update, pairing.root, revision_value, action, channel if action != "confirm" else None)
            return pairing_response(200, result)
        except PairingConflict as exc:
            return pairing_response(409, {"detail": str(exc)})
        except (OSError, KeyError, TypeError):
            return pairing_response(500, {"detail": "Pairing journal unavailable"})

    return app
