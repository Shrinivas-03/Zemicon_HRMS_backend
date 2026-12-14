from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator


CommunityCategory = Literal[
    'general', 'questions', 'announcements', 'ideas', 'culture', 'recognition',
]
CommunityPostType = Literal['question', 'discussion', 'announcement']


class InputModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')


class CommunityPostCreate(InputModel):
    title: str = Field(min_length=4, max_length=240)
    body: str = Field(min_length=10, max_length=10000)
    category: CommunityCategory
    post_type: CommunityPostType = 'discussion'
    tags: list[str] = Field(default_factory=list, max_length=5)

    @field_validator('tags')
    @classmethod
    def normalize_tags(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            tag = ' '.join(value.split()).strip().lstrip('#')[:30]
            if tag and tag.casefold() not in {existing.casefold() for existing in cleaned}:
                cleaned.append(tag)
        return cleaned

    @model_validator(mode='after')
    def validate_announcement_category(self):
        if self.post_type == 'announcement' and self.category != 'announcements':
            raise ValueError('Announcements must use the Announcements category')
        return self


class CommunityReplyCreate(InputModel):
    body: str = Field(min_length=2, max_length=10000)


class CommunityPinUpdate(InputModel):
    is_pinned: StrictBool


class CommunitySolutionUpdate(InputModel):
    reply_id: UUID | None
