"""Lightweight local HTTP API on the Gateway for T10 UI and Mobile App integration."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from local_client import LocalMqttClient
from state import GatewayState


class AlarmControlBody(BaseModel):
    buzzerStatus: bool
    ledStatus: bool


def create_app(state: GatewayState, local_client: LocalMqttClient) -> FastAPI:
    app = FastAPI(title="Lab Fire Alarm Local IoT Gateway", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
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

    @app.post("/api/mute")
    def mute_buzzer() -> dict[str, object]:
        cmd_id = state.next_cmd_id()
        try:
            local_client.send_command(cmd_id=cmd_id, method="setBuzzer", params=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"queued": True, "cmdId": cmd_id, "method": "setBuzzer", "params": False}

    @app.post("/api/alarm")
    def set_alarm(body: AlarmControlBody) -> dict[str, object]:
        cmd_id = state.next_cmd_id()
        params = {"buzzerStatus": body.buzzerStatus, "ledStatus": body.ledStatus}
        try:
            local_client.send_command(cmd_id=cmd_id, method="setAlarm", params=params)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"queued": True, "cmdId": cmd_id, "method": "setAlarm", "params": params}

    return app
