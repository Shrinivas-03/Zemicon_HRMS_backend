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
