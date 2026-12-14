from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    database_url: str = Field(default='', repr=False)
    auth_secret_key: str = Field(default='', repr=False)
    auth_session_minutes: int = Field(default=30, ge=30, le=1440)
    frontend_origin: str = 'http://localhost:3000'
    app_timezone: str = 'Asia/Kolkata'
    attendance_office_latitude: float = 17.3266944
    attendance_office_longitude: float = 76.8284722
    attendance_geofence_radius_meters: int = 200
    attendance_max_location_accuracy_meters: int = 100
    zoho_smtp_host: str = 'smtppro.zoho.com'
    zoho_smtp_port: int = Field(default=465, ge=1, le=65535)
    zoho_smtp_username: str = 'nexus@zemicon.in'
    zoho_smtp_password: str = Field(default='', repr=False)
    zoho_from_email: str = 'nexus@zemicon.in'
    notification_broker_url: str = Field(default='', repr=False)
    notification_redis_url: str = Field(default='', repr=False)
    notification_redis_prefix: str = 'zemicon'
    notification_channel_overrides: str = '{}'
    notification_realtime_enabled: bool = False
    notification_realtime_url: str = ''
    notification_realtime_public_key: str = ''
    notification_realtime_signing_secret: str = Field(default='', repr=False)
    notification_vapid_public_key: str = ''
    notification_vapid_private_key: str = Field(default='', repr=False)
    notification_vapid_subject: str = ''
    supabase_mom_bucket: str = 'mom-attachments'
    mom_attachment_max_bytes: int = 10 * 1024 * 1024

@lru_cache
def get_settings() -> Settings:
    return Settings()
