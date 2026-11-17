import argparse, hashlib, secrets
from app.db import db

parser = argparse.ArgumentParser(description="Create one MT5 terminal token for an IMARA owner")
parser.add_argument("--user-id", required=True)
parser.add_argument("--label", required=True)
args = parser.parse_args()
token = secrets.token_urlsafe(40)
digest = hashlib.sha256(token.encode()).hexdigest()
row = db().table("mt5_terminal_tokens").insert({
    "user_id":args.user_id, "label":args.label, "token_hash":digest, "enabled":True
}).execute().data[0]
print("Terminal token created. Copy it now; it cannot be recovered later:")
print(token)
print("Token record:", row["id"])
