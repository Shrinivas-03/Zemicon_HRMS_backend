from supabase import Client, create_client

from app.config import SUPABASE_KEY, SUPABASE_URL

supabase: Client | None = (
    create_client(SUPABASE_URL, SUPABASE_KEY)
    if SUPABASE_URL and SUPABASE_KEY
    else None
)
