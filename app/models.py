from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

FormatId = Literal["1080p", "720p", "480p", "best", "mp3", "m4a"]


class InspectRequest(BaseModel):
    url: str = Field(..., max_length=2048)


class FormatOption(BaseModel):
    id: FormatId
    label: str
    kind: Literal["video", "audio"]
    ext: str
    available: bool
    est_size: Optional[int] = None


class InspectResponse(BaseModel):
    url: str
    platform: str
    platform_label: str
    id: Optional[str] = None
    title: str
    uploader: Optional[str] = None
    thumbnail: Optional[str] = None
    duration: Optional[float] = None
    view_count: Optional[int] = None
    max_height: Optional[int] = None
    formats: list[FormatOption]


class DownloadRequest(BaseModel):
    url: str = Field(..., max_length=2048)
    format: FormatId = "best"
