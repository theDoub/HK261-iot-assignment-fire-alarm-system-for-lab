"""Local HTTP API for the T10 UI."""

from __future__ import annotations

import hmac
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from config import GatewayConfig
from state import GatewayState


def create_app(state: GatewayState, config: GatewayConfig, mute: Callable[[], dict[str, object]]) -> FastAPI:
    app = FastAPI(title="Lab Fire Alarm Local IoT Gateway", version="1.0.0")
    token = config.api_token.encode()

    @app.middleware("http")
    async def require_json_and_token(request: Request, call_next):
        if request.method == "POST":
            media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
            if media_type != "application/json":
                return JSONResponse(status_code=415, content={"detail": "Expected application/json"})
            supplied = request.headers.get("x-gateway-token", "").encode("latin-1")
            if token and not hmac.compare_digest(supplied, token):
                return JSONResponse(status_code=401, content={"detail": "Invalid gateway token"})
        return await call_next(request)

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
            {"name": name, "role": role, "online": snap[node]["online"], "lastSeenAgoSec": snap[node]["lastSeenAgoSec"]}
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

    return app
