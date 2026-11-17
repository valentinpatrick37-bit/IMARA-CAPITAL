"""Trusted command queue helpers. API callers must validate account ownership and risk policy."""
from fastapi import HTTPException
from .db import db

ALLOWED = {"OPEN_MARKET", "MODIFY_SLTP", "CLOSE_POSITION"}

def enqueue_command(user_id: str, account_id: str, command_type: str, payload: dict):
    if command_type not in ALLOWED:
        raise HTTPException(400, "Unsupported command")
    if command_type == "OPEN_MARKET":
        required = {"symbol","side","volume","sl","tp","client_request_id"}
        if not required.issubset(payload):
            raise HTTPException(422, f"Missing fields: {sorted(required-set(payload))}")
        if payload["side"] not in {"BUY","SELL"} or float(payload["volume"]) <= 0:
            raise HTTPException(422, "Invalid side or volume")
        if not payload["client_request_id"]:
            raise HTTPException(422, "client_request_id required for idempotency")
    result = db().table("mt5_commands").insert({
        "user_id":user_id, "account_id":account_id,
        "command_type":command_type, "payload":payload
    }).execute()
    return result.data[0]
