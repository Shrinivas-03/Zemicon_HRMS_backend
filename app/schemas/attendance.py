from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


MAX_ATTENDANCE_LOCATION_ACCURACY_METERS = 100


class AttendanceLocation(BaseModel):
    """A single, user-triggered browser location reading for an attendance action."""

    model_config = ConfigDict(extra='forbid')

    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    accuracy_meters: float = Field(ge=0, allow_inf_nan=False)

    @field_validator('accuracy_meters')
    @classmethod
    def require_usable_accuracy(cls, value: float) -> float:
        if value > MAX_ATTENDANCE_LOCATION_ACCURACY_METERS:
            raise ValueError(
                'Location accuracy must be 100 meters or better. Turn on Precise Location/'
                'Location Accuracy, then retry using a GPS-capable phone.'
            )
        return value


class AttendanceChallengeCreate(BaseModel):
    action: Literal['entry', 'exit']


class AttendanceChallengeComplete(BaseModel):
    model_config = ConfigDict(extra='forbid')

    challenge_token: str = Field(min_length=40, max_length=100)
    location: AttendanceLocation


class AdminMissingCheckoutRequest(BaseModel):
    """A checkout time entered by an admin for an open attendance entry."""

    model_config = ConfigDict(extra='forbid')

    exit_time: datetime
    reason: str = Field(min_length=5, max_length=500)

    @field_validator('exit_time')
    @classmethod
    def require_local_checkout_time(cls, value: datetime) -> datetime:
        if value.tzinfo is not None:
            raise ValueError('Checkout time must be entered in the attendance timezone')
        return value

    @field_validator('reason')
    @classmethod
    def require_meaningful_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError('Please enter a correction reason (at least 5 characters)')
        return value


class AdminMissingCheckinRequest(BaseModel):
    """A local check-in time for an employee and date with no attendance entry."""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    target_date: date
    entry_time: datetime
    reason: str = Field(min_length=5, max_length=500)

    @field_validator('entry_time')
    @classmethod
    def require_local_checkin_time(cls, value: datetime) -> datetime:
        if value.tzinfo is not None:
            raise ValueError('Check-in time must be entered in the attendance timezone')
        return value
