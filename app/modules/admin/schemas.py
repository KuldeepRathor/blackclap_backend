import uuid
from datetime import date, datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class ActionResponse(BaseModel):
    detail: str


# ── Auth ────────────────────────────────────────────────────────────────────


class AdminLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)


class AdminResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    name: str
    last_login_at: datetime | None


class AdminLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    admin: AdminResponse


# ── Stats ───────────────────────────────────────────────────────────────────


class DailyCount(BaseModel):
    date: date
    count: int


class StatsResponse(BaseModel):
    users_total: int
    users_active: int
    users_banned: int
    users_deleted: int
    posts_total: int
    comments_total: int
    messages_total: int
    reports_pending: int
    signups_daily: list[DailyCount]
    posts_daily: list[DailyCount]


# ── Users ───────────────────────────────────────────────────────────────────

UserStatus = Literal["active", "banned", "deleted"]


class AdminUserItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    email: str
    display_name: str | None
    avatar_url: str | None
    is_active: bool
    is_banned: bool
    created_at: datetime
    deleted_at: datetime | None


class AdminUserDetail(AdminUserItem):
    bio: str | None
    banned_at: datetime | None
    ban_reason: str | None
    post_count: int
    follower_count: int
    following_count: int
    reports_against: int
    reports_filed: int


class BanRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


# ── Reports ─────────────────────────────────────────────────────────────────

ReportStatus = Literal["pending", "resolved", "dismissed"]
TargetType = Literal["user", "post", "comment"]


class AdminReportItem(BaseModel):
    id: uuid.UUID
    reporter_id: uuid.UUID
    reporter_username: str | None
    target_type: str
    target_id: uuid.UUID
    # A short, human-readable view of what was reported. None when the target
    # no longer exists (e.g. hard-deleted comment, purged account).
    target_preview: str | None
    target_thumbnail: str | None
    target_owner_id: uuid.UUID | None
    target_owner_username: str | None
    target_removed: bool
    reason: str
    details: str | None
    status: str
    created_at: datetime
    resolved_at: datetime | None
    resolved_by_name: str | None
    resolution_action: str | None
    admin_note: str | None


class ResolveReportRequest(BaseModel):
    # remove_content: soft-delete the post / delete the comment.
    # ban_user: ban the target's owner AND remove the reported content.
    action: Literal["none", "remove_content", "ban_user"]
    note: str | None = Field(default=None, max_length=1000)


class DismissReportRequest(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


# ── Content ─────────────────────────────────────────────────────────────────


class AdminPostItem(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    username: str
    caption: str | None
    media_type: str
    thumbnail_url: str | None
    media_count: int
    created_at: datetime
    deleted_at: datetime | None


class AdminCommentItem(BaseModel):
    id: uuid.UUID
    post_id: uuid.UUID
    user_id: uuid.UUID
    username: str
    content: str
    parent_id: uuid.UUID | None
    created_at: datetime


# ── Audit ───────────────────────────────────────────────────────────────────


class AuditLogItem(BaseModel):
    id: uuid.UUID
    admin_id: uuid.UUID
    admin_name: str
    action: str
    target_type: str
    target_id: uuid.UUID
    details: dict[str, Any] | None
    created_at: datetime
