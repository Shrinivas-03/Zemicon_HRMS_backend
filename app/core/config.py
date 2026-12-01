from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    database_url: str = Field(default='', repr=False)
    auth_secret_key: str = Field(default='', repr=False)
    frontend_origin: str = 'http://localhost:3000'
    app_timezone: str = 'Asia/Kolkata'
    attendance_office_latitude: float = 17.3266944
    attendance_office_longitude: float = 76.8284722
    attendance_geofence_radius_meters: int = 200
    attendance_max_location_accuracy_meters: int = 100
    resend_api_key: str = Field(default='', repr=False)
    resend_from_email: str = 'nexus@zemicon.in'
    supabase_mom_bucket: str = 'mom-attachments'
    mom_attachment_max_bytes: int = 10 * 1024 * 1024

@lru_cache
def get_settings() -> Settings:
    return Settings()
