import hashlib
from fastapi import Header, HTTPException
from .db import db

def resolve_terminal(x_imara_token: str = Header(default="")):
    if not x_imara_token:
        raise HTTPException(401, "Missing terminal token")
    token_hash = hashlib.sha256(x_imara_token.encode()).hexdigest()
    rows = db().table("mt5_terminal_tokens").select("id,user_id,enabled").eq("token_hash", token_hash).limit(1).execute().data
    if not rows or not rows[0]["enabled"]:
        raise HTTPException(401, "Invalid or disabled terminal token")
    return rows[0]
