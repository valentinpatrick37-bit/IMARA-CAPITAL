from supabase import create_client, Client
from .config import settings

def db() -> Client:
    # Service role is server-side only. Never expose this client/key to the EA or Flutter app.
    return create_client(settings.supabase_url, settings.supabase_service_role_key)
