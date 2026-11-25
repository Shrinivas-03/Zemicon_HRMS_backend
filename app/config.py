import os
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "https://otegkeaxbczgdroxtpvx.supabase.co")
# Ensure the base url does not have trailing /rest/v1/ for the official client
if SUPABASE_URL.endswith("/rest/v1/"):
    SUPABASE_URL = SUPABASE_URL[:-9]
elif SUPABASE_URL.endswith("/rest/v1"):
    SUPABASE_URL = SUPABASE_URL[:-8]

SUPABASE_KEY = os.getenv(
    "SUPABASE_KEY",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im90ZWdrZWF4YmN6Z2Ryb3h0cHZ4Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTU1NzcxNDUsImV4cCI6MjExMTE1MzE0NX0.LTU8J19y43IzAoxTp3IOdPMmMhtvG9zU4vSkVv2SDfI"
)

