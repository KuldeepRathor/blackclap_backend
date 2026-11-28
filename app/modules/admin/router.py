import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database.session import get_db
from app.modules.admin import service
from app.modules.admin.dependencies import get_current_admin
from app.modules.admin.models import AdminUser
from app.modules.admin.schemas import (
    ActionResponse,
    AdminCommentItem,
    AdminLoginRequest,
    AdminLoginResponse,
    AdminPostItem,
    AdminReportItem,
    AdminResponse,
    AdminUserDetail,
    AdminUserItem,
    AuditLogItem,
    BanRequest,
    DismissReportRequest,
    Page,
    ReportStatus,
    ResolveReportRequest,
    StatsResponse,
    TargetType,
    UserStatus,
)

router = APIRouter(prefix="/admin", tags=["Admin"])

PageNum = Query(1, ge=1)
PageSize = Query(20, ge=1, le=100)


# ── Auth (public) ───────────────────────────────────────────────────────────


@router.post("/auth/login", response_model=AdminLoginResponse)
async def admin_login(
    body: AdminLoginRequest, db: AsyncSession = Depends(get_db)
) -> AdminLoginResponse:
    return await service.login(db, body.email, body.password)


@router.get("/auth/me", response_model=AdminResponse)
async def admin_me(admin: AdminUser = Depends(get_current_admin)) -> AdminUser:
    return admin


# ── Stats ───────────────────────────────────────────────────────────────────


@router.get("/stats", response_model=StatsResponse)
async def stats(
    _: AdminUser = Depends(get_current_admin), db: AsyncSession = Depends(get_db)
) -> StatsResponse:
    return await service.get_stats(db)


# ── Users ───────────────────────────────────────────────────────────────────


@router.get("/users", response_model=Page[AdminUserItem])
async def list_users(
    q: str | None = Query(None, max_length=100),
    status_filter: UserStatus | None = Query(None, alias="status"),
    page: int = PageNum,
    page_size: int = PageSize,
    _: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> Page[AdminUserItem]:
    return await service.list_users(db, q, status_filter, page, page_size)


@router.get("/users/{user_id}", response_model=AdminUserDetail)
async def get_user(
    user_id: uuid.UUID,
    _: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminUserDetail:
    return await service.get_user_detail(db, user_id)


@router.post("/users/{user_id}/ban", response_model=ActionResponse)
async def ban_user(
    user_id: uuid.UUID,
    body: BanRequest,
    admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ActionResponse:
    await service.ban_user(db, admin, user_id, body.reason)
    return ActionResponse(detail="User banned")


@router.post("/users/{user_id}/unban", response_model=ActionResponse)
async def unban_user(
    user_id: uuid.UUID,
    admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ActionResponse:
    await service.unban_user(db, admin, user_id)
    return ActionResponse(detail="User unbanned")


@router.delete("/users/{user_id}", response_model=ActionResponse)
async def delete_user(
    user_id: uuid.UUID,
    admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ActionResponse:
    await service.delete_user(db, admin, user_id)
    return ActionResponse(detail="User scheduled for deletion")


@router.post("/users/{user_id}/restore", response_model=ActionResponse)
async def restore_user(
    user_id: uuid.UUID,
    admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ActionResponse:
    await service.restore_user(db, admin, user_id)
    return ActionResponse(detail="User restored")


# ── Reports ─────────────────────────────────────────────────────────────────


@router.get("/reports", response_model=Page[AdminReportItem])
async def list_reports(
    status_filter: ReportStatus | None = Query(None, alias="status"),
    target_type: TargetType | None = None,
    page: int = PageNum,
    page_size: int = PageSize,
    _: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> Page[AdminReportItem]:
    return await service.list_reports(db, status_filter, target_type, page, page_size)


@router.get("/reports/{report_id}", response_model=AdminReportItem)
async def get_report(
    report_id: uuid.UUID,
    _: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminReportItem:
    return await service.get_report(db, report_id)


@router.post("/reports/{report_id}/resolve", response_model=AdminReportItem)
async def resolve_report(
    report_id: uuid.UUID,
    body: ResolveReportRequest,
    admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminReportItem:
    return await service.resolve_report(db, admin, report_id, body.action, body.note)


@router.post("/reports/{report_id}/dismiss", response_model=AdminReportItem)
async def dismiss_report(
    report_id: uuid.UUID,
    body: DismissReportRequest,
    admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminReportItem:
    return await service.dismiss_report(db, admin, report_id, body.note)


# ── Content ─────────────────────────────────────────────────────────────────


@router.get("/posts", response_model=Page[AdminPostItem])
async def list_posts(
    username: str | None = Query(None, max_length=50),
    user_id: uuid.UUID | None = None,
    include_deleted: bool = False,
    page: int = PageNum,
    page_size: int = PageSize,
    _: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> Page[AdminPostItem]:
    return await service.list_posts(
        db, username, user_id, include_deleted, page, page_size
    )


@router.delete("/posts/{post_id}", response_model=ActionResponse)
async def delete_post(
    post_id: uuid.UUID,
    admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ActionResponse:
    await service.delete_post(db, admin, post_id)
    return ActionResponse(detail="Post deleted")


@router.post("/posts/{post_id}/restore", response_model=ActionResponse)
async def restore_post(
    post_id: uuid.UUID,
    admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ActionResponse:
    await service.restore_post(db, admin, post_id)
    return ActionResponse(detail="Post restored")


@router.get("/comments", response_model=Page[AdminCommentItem])
async def list_comments(
    post_id: uuid.UUID | None = None,
    username: str | None = Query(None, max_length=50),
    q: str | None = Query(None, max_length=100),
    page: int = PageNum,
    page_size: int = PageSize,
    _: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> Page[AdminCommentItem]:
    return await service.list_comments(db, post_id, username, q, page, page_size)


@router.delete("/comments/{comment_id}", response_model=ActionResponse)
async def delete_comment(
    comment_id: uuid.UUID,
    admin: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ActionResponse:
    await service.delete_comment(db, admin, comment_id)
    return ActionResponse(detail="Comment deleted")


# ── Audit ───────────────────────────────────────────────────────────────────


@router.get("/audit-logs", response_model=Page[AuditLogItem])
async def audit_logs(
    target_id: uuid.UUID | None = None,
    page: int = PageNum,
    page_size: int = Query(50, ge=1, le=100),
    _: AdminUser = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> Page[AuditLogItem]:
    return await service.list_audit_logs(db, target_id, page, page_size)
