"""Admin-panel business logic. Every mutation writes an AdminAuditLog row in
the same transaction as the change it records."""

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import Date, and_, cast, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.sql.elements import ColumnElement

from app.core.security.admin_jwt import create_admin_token
from app.core.security.password import verify_password
from app.modules.account.service import is_within_grace_period
from app.modules.admin.models import AdminAuditLog, AdminUser
from app.modules.admin.schemas import (
    AdminCommentItem,
    AdminLoginResponse,
    AdminPostItem,
    AdminReportItem,
    AdminResponse,
    AdminUserDetail,
    AdminUserItem,
    AuditLogItem,
    DailyCount,
    Page,
    StatsResponse,
)
from app.modules.auth.models import RefreshToken
from app.modules.chat.models import Message
from app.modules.comments.models import Comment
from app.modules.follows.models import Follow
from app.modules.moderation.models import Report
from app.modules.notifications.models import DeviceToken
from app.modules.posts.models import Post
from app.modules.users.models import User

STATS_DAYS = 30


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _escape_ilike(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _not_found(what: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found"
    )


def _audit(
    db: AsyncSession,
    admin: AdminUser,
    action: str,
    target_type: str,
    target_id: uuid.UUID,
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AdminAuditLog(
            admin_id=admin.id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details,
        )
    )


async def _count(db: AsyncSession, stmt: Any) -> int:
    return int((await db.execute(stmt)).scalar_one())


# ── Auth ────────────────────────────────────────────────────────────────────


async def login(db: AsyncSession, email: str, password: str) -> AdminLoginResponse:
    admin = (
        await db.execute(
            select(AdminUser).where(
                func.lower(AdminUser.email) == email.strip().lower()
            )
        )
    ).scalar_one_or_none()
    if (
        admin is None
        or not admin.is_active
        or admin.deleted_at is not None
        or not verify_password(password, admin.hashed_password)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    token, expires_in = create_admin_token(str(admin.id))
    admin.last_login_at = _now()
    db.add(admin)
    await db.commit()
    await db.refresh(admin)
    return AdminLoginResponse(
        access_token=token,
        expires_in=expires_in,
        admin=AdminResponse.model_validate(admin),
    )


# ── Stats ───────────────────────────────────────────────────────────────────


async def _daily(
    db: AsyncSession, created_at: Any, since: datetime
) -> list[DailyCount]:
    day = cast(created_at, Date)
    rows = (
        await db.execute(
            select(day, func.count()).where(created_at >= since).group_by(day)
        )
    ).all()
    by_day: dict[date, int] = {r[0]: int(r[1]) for r in rows}
    start = since.date()
    return [
        DailyCount(
            date=start + timedelta(days=i),
            count=by_day.get(start + timedelta(days=i), 0),
        )
        for i in range(STATS_DAYS)
    ]


async def get_stats(db: AsyncSession) -> StatsResponse:
    since = datetime.combine(
        _now().date() - timedelta(days=STATS_DAYS - 1),
        datetime.min.time(),
        tzinfo=timezone.utc,
    )
    user_count = select(func.count()).select_from(User)
    return StatsResponse(
        users_total=await _count(db, user_count),
        users_active=await _count(
            db,
            user_count.where(User.is_active.is_(True), User.is_banned.is_(False)),
        ),
        users_banned=await _count(db, user_count.where(User.is_banned.is_(True))),
        users_deleted=await _count(db, user_count.where(User.is_active.is_(False))),
        posts_total=await _count(
            db, select(func.count()).select_from(Post).where(Post.deleted_at.is_(None))
        ),
        comments_total=await _count(db, select(func.count()).select_from(Comment)),
        messages_total=await _count(
            db,
            select(func.count())
            .select_from(Message)
            .where(Message.deleted_at.is_(None)),
        ),
        reports_pending=await _count(
            db,
            select(func.count()).select_from(Report).where(Report.status == "pending"),
        ),
        signups_daily=await _daily(db, User.created_at, since),
        posts_daily=await _daily(db, Post.created_at, since),
    )


# ── Users ───────────────────────────────────────────────────────────────────


async def list_users(
    db: AsyncSession,
    q: str | None,
    status_filter: str | None,
    page: int,
    page_size: int,
) -> Page[AdminUserItem]:
    conds: list[ColumnElement[bool]] = []
    if q and q.strip():
        pattern = f"%{_escape_ilike(q.strip())}%"
        conds.append(
            or_(
                User.username.ilike(pattern, escape="\\"),
                User.email.ilike(pattern, escape="\\"),
                User.display_name.ilike(pattern, escape="\\"),
            )
        )
    if status_filter == "active":
        conds += [User.is_active.is_(True), User.is_banned.is_(False)]
    elif status_filter == "banned":
        conds.append(User.is_banned.is_(True))
    elif status_filter == "deleted":
        conds.append(User.is_active.is_(False))

    total = await _count(db, select(func.count()).select_from(User).where(*conds))
    rows = (
        await db.execute(
            select(User)
            .where(*conds)
            .order_by(User.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars()
    return Page[AdminUserItem](
        items=[AdminUserItem.model_validate(u) for u in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def _get_user(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise _not_found("User")
    return user


def _reports_against_user(user_id: uuid.UUID) -> ColumnElement[bool]:
    return or_(
        and_(Report.target_type == "user", Report.target_id == user_id),
        and_(
            Report.target_type == "post",
            Report.target_id.in_(select(Post.id).where(Post.user_id == user_id)),
        ),
        and_(
            Report.target_type == "comment",
            Report.target_id.in_(select(Comment.id).where(Comment.user_id == user_id)),
        ),
    )


async def get_user_detail(db: AsyncSession, user_id: uuid.UUID) -> AdminUserDetail:
    user = await _get_user(db, user_id)
    count = select(func.count())
    return AdminUserDetail(
        **AdminUserItem.model_validate(user).model_dump(),
        bio=user.bio,
        banned_at=user.banned_at,
        ban_reason=user.ban_reason,
        post_count=await _count(
            db,
            count.select_from(Post).where(
                Post.user_id == user_id, Post.deleted_at.is_(None)
            ),
        ),
        follower_count=await _count(
            db, count.select_from(Follow).where(Follow.followed_id == user_id)
        ),
        following_count=await _count(
            db, count.select_from(Follow).where(Follow.follower_id == user_id)
        ),
        reports_against=await _count(
            db, count.select_from(Report).where(_reports_against_user(user_id))
        ),
        reports_filed=await _count(
            db, count.select_from(Report).where(Report.reporter_id == user_id)
        ),
    )


async def _apply_ban(db: AsyncSession, user: User, reason: str) -> None:
    """Ban without committing. Kills sessions: refresh tokens are revoked so the
    app can't mint new access tokens (existing ones are rejected by
    get_current_user), and device tokens are retired so pushes stop."""
    now = _now()
    user.is_banned = True
    user.banned_at = now
    user.ban_reason = reason
    db.add(user)
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.execute(
        update(DeviceToken)
        .where(DeviceToken.user_id == user.id, DeviceToken.deleted_at.is_(None))
        .values(deleted_at=now)
    )


async def ban_user(
    db: AsyncSession, admin: AdminUser, user_id: uuid.UUID, reason: str
) -> None:
    user = await _get_user(db, user_id)
    if user.is_banned:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="User is already banned"
        )
    await _apply_ban(db, user, reason)
    _audit(
        db,
        admin,
        "user.ban",
        "user",
        user.id,
        {"reason": reason, "username": user.username},
    )
    await db.commit()


async def unban_user(db: AsyncSession, admin: AdminUser, user_id: uuid.UUID) -> None:
    user = await _get_user(db, user_id)
    if not user.is_banned:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="User is not banned"
        )
    user.is_banned = False
    user.banned_at = None
    user.ban_reason = None
    db.add(user)
    _audit(db, admin, "user.unban", "user", user.id, {"username": user.username})
    await db.commit()


async def delete_user(db: AsyncSession, admin: AdminUser, user_id: uuid.UUID) -> None:
    """Soft-delete — identical to the user's own DELETE /users/me, so the
    account_purge worker permanently removes it after the grace period."""
    user = await _get_user(db, user_id)
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="User is already deleted"
        )
    now = _now()
    user.is_active = False
    user.deleted_at = now
    db.add(user)
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    _audit(db, admin, "user.delete", "user", user.id, {"username": user.username})
    await db.commit()


async def restore_user(db: AsyncSession, admin: AdminUser, user_id: uuid.UUID) -> None:
    user = await _get_user(db, user_id)
    if user.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="User is not deleted"
        )
    if not is_within_grace_period(user):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Grace period has passed; the account has been or will be purged",
        )
    user.is_active = True
    user.deleted_at = None
    db.add(user)
    _audit(db, admin, "user.restore", "user", user.id, {"username": user.username})
    await db.commit()


# ── Content ─────────────────────────────────────────────────────────────────


def _post_item(post: Post, username: str) -> AdminPostItem:
    first = post.media[0] if post.media else None
    return AdminPostItem(
        id=post.id,
        user_id=post.user_id,
        username=username,
        caption=post.caption,
        media_type=post.media_type,
        thumbnail_url=(first.thumbnail_url or first.media_url) if first else None,
        media_count=len(post.media),
        created_at=post.created_at,
        deleted_at=post.deleted_at,
    )


async def list_posts(
    db: AsyncSession,
    username: str | None,
    user_id: uuid.UUID | None,
    include_deleted: bool,
    page: int,
    page_size: int,
) -> Page[AdminPostItem]:
    conds: list[ColumnElement[bool]] = []
    if not include_deleted:
        conds.append(Post.deleted_at.is_(None))
    if user_id is not None:
        conds.append(Post.user_id == user_id)
    if username:
        conds.append(User.username == username.strip().lstrip("@"))

    base = select(Post, User.username).join(User, User.id == Post.user_id).where(*conds)
    total = await _count(
        db,
        select(func.count())
        .select_from(Post)
        .join(User, User.id == Post.user_id)
        .where(*conds),
    )
    rows = (
        await db.execute(
            base.options(selectinload(Post.media))
            .order_by(Post.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return Page[AdminPostItem](
        items=[_post_item(p, u) for p, u in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def _soft_delete_post(db: AsyncSession, post: Post) -> None:
    post.deleted_at = _now()
    db.add(post)


async def delete_post(db: AsyncSession, admin: AdminUser, post_id: uuid.UUID) -> None:
    post = await db.get(Post, post_id)
    if post is None:
        raise _not_found("Post")
    if post.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Post is already deleted"
        )
    await _soft_delete_post(db, post)
    _audit(db, admin, "post.delete", "post", post.id, {"user_id": str(post.user_id)})
    await db.commit()


async def restore_post(db: AsyncSession, admin: AdminUser, post_id: uuid.UUID) -> None:
    post = await db.get(Post, post_id)
    if post is None:
        raise _not_found("Post")
    if post.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Post is not deleted"
        )
    post.deleted_at = None
    db.add(post)
    _audit(db, admin, "post.restore", "post", post.id, {"user_id": str(post.user_id)})
    await db.commit()


async def list_comments(
    db: AsyncSession,
    post_id: uuid.UUID | None,
    username: str | None,
    q: str | None,
    page: int,
    page_size: int,
) -> Page[AdminCommentItem]:
    conds: list[ColumnElement[bool]] = []
    if post_id is not None:
        conds.append(Comment.post_id == post_id)
    if username:
        conds.append(User.username == username.strip().lstrip("@"))
    if q and q.strip():
        conds.append(
            Comment.content.ilike(f"%{_escape_ilike(q.strip())}%", escape="\\")
        )

    total = await _count(
        db,
        select(func.count())
        .select_from(Comment)
        .join(User, User.id == Comment.user_id)
        .where(*conds),
    )
    rows = (
        await db.execute(
            select(
                Comment.id,
                Comment.post_id,
                Comment.user_id,
                User.username,
                Comment.content,
                Comment.parent_id,
                Comment.created_at,
            )
            .join(User, User.id == Comment.user_id)
            .where(*conds)
            .order_by(Comment.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return Page[AdminCommentItem](
        items=[AdminCommentItem.model_validate(r._asdict()) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def delete_comment(
    db: AsyncSession, admin: AdminUser, comment_id: uuid.UUID
) -> None:
    comment = await db.get(Comment, comment_id)
    if comment is None:
        raise _not_found("Comment")
    _audit(
        db,
        admin,
        "comment.delete",
        "comment",
        comment.id,
        # Comments are hard-deleted (as in comments.service.delete_comment), so
        # keep the text in the audit trail.
        {
            "user_id": str(comment.user_id),
            "post_id": str(comment.post_id),
            "content": comment.content,
        },
    )
    await db.delete(comment)
    await db.commit()


# ── Reports ─────────────────────────────────────────────────────────────────


async def _build_report_items(
    db: AsyncSession, reports: list[Report]
) -> list[AdminReportItem]:
    """Batch-load reporter, target and resolver info (no N+1)."""
    ids_by_type: dict[str, set[uuid.UUID]] = {
        "user": set(),
        "post": set(),
        "comment": set(),
    }
    for r in reports:
        ids_by_type.setdefault(r.target_type, set()).add(r.target_id)

    posts: dict[uuid.UUID, Post] = {}
    if ids_by_type["post"]:
        posts = {
            p.id: p
            for p in (
                await db.execute(
                    select(Post)
                    .where(Post.id.in_(ids_by_type["post"]))
                    .options(selectinload(Post.media))
                )
            ).scalars()
        }
    comments: dict[uuid.UUID, Comment] = {}
    if ids_by_type["comment"]:
        comments = {
            c.id: c
            for c in (
                await db.execute(
                    select(Comment).where(Comment.id.in_(ids_by_type["comment"]))
                )
            )
            .scalars()
            .unique()
        }

    user_ids = {r.reporter_id for r in reports} | ids_by_type["user"]
    user_ids |= {p.user_id for p in posts.values()}
    user_ids |= {c.user_id for c in comments.values()}
    usernames: dict[uuid.UUID, str] = {}
    if user_ids:
        usernames = {
            row[0]: row[1]
            for row in (
                await db.execute(
                    select(User.id, User.username).where(User.id.in_(user_ids))
                )
            ).all()
        }

    admin_ids = {r.resolved_by for r in reports if r.resolved_by}
    admin_names: dict[uuid.UUID, str] = {}
    if admin_ids:
        admin_names = {
            row[0]: row[1]
            for row in (
                await db.execute(
                    select(AdminUser.id, AdminUser.name).where(
                        AdminUser.id.in_(admin_ids)
                    )
                )
            ).all()
        }

    items: list[AdminReportItem] = []
    for r in reports:
        preview: str | None = None
        thumb: str | None = None
        owner: uuid.UUID | None = None
        removed = True
        if r.target_type == "post" and (post := posts.get(r.target_id)):
            first = post.media[0] if post.media else None
            preview = post.caption or f"[{post.media_type} post]"
            thumb = (first.thumbnail_url or first.media_url) if first else None
            owner = post.user_id
            removed = post.deleted_at is not None
        elif r.target_type == "comment" and (comment := comments.get(r.target_id)):
            preview = comment.content
            owner = comment.user_id
            removed = False
        elif r.target_type == "user" and r.target_id in usernames:
            preview = f"@{usernames[r.target_id]}"
            owner = r.target_id
            removed = False
        items.append(
            AdminReportItem(
                id=r.id,
                reporter_id=r.reporter_id,
                reporter_username=usernames.get(r.reporter_id),
                target_type=r.target_type,
                target_id=r.target_id,
                target_preview=preview,
                target_thumbnail=thumb,
                target_owner_id=owner,
                target_owner_username=usernames.get(owner) if owner else None,
                target_removed=removed,
                reason=r.reason,
                details=r.details,
                status=r.status,
                created_at=r.created_at,
                resolved_at=r.resolved_at,
                resolved_by_name=admin_names.get(r.resolved_by)
                if r.resolved_by
                else None,
                resolution_action=r.resolution_action,
                admin_note=r.admin_note,
            )
        )
    return items


async def list_reports(
    db: AsyncSession,
    status_filter: str | None,
    target_type: str | None,
    page: int,
    page_size: int,
) -> Page[AdminReportItem]:
    conds: list[ColumnElement[bool]] = []
    if status_filter:
        conds.append(Report.status == status_filter)
    if target_type:
        conds.append(Report.target_type == target_type)
    total = await _count(db, select(func.count()).select_from(Report).where(*conds))
    # Pending queue: oldest first (FIFO). Everything else: newest first.
    order = (
        Report.created_at.asc()
        if status_filter == "pending"
        else Report.created_at.desc()
    )
    reports = list(
        (
            await db.execute(
                select(Report)
                .where(*conds)
                .order_by(order)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars()
    )
    return Page[AdminReportItem](
        items=await _build_report_items(db, reports),
        total=total,
        page=page,
        page_size=page_size,
    )


async def get_report(db: AsyncSession, report_id: uuid.UUID) -> AdminReportItem:
    report = await db.get(Report, report_id)
    if report is None:
        raise _not_found("Report")
    return (await _build_report_items(db, [report]))[0]


async def _remove_target_content(db: AsyncSession, report: Report) -> bool:
    """Remove the reported post/comment. Returns True if something was removed."""
    if report.target_type == "post":
        post = await db.get(Post, report.target_id)
        if post is not None and post.deleted_at is None:
            await _soft_delete_post(db, post)
            return True
    elif report.target_type == "comment":
        comment = await db.get(Comment, report.target_id)
        if comment is not None:
            await db.delete(comment)
            return True
    return False


async def _target_owner(db: AsyncSession, report: Report) -> User | None:
    owner_id: uuid.UUID | None = None
    if report.target_type == "user":
        owner_id = report.target_id
    elif report.target_type == "post":
        post = await db.get(Post, report.target_id)
        owner_id = post.user_id if post else None
    elif report.target_type == "comment":
        comment = await db.get(Comment, report.target_id)
        owner_id = comment.user_id if comment else None
    return await db.get(User, owner_id) if owner_id else None


async def _close_reports_on_target(
    db: AsyncSession,
    admin: AdminUser,
    report: Report,
    new_status: str,
    resolution_action: str | None,
    note: str | None,
) -> int:
    """Close this report and every other pending report on the same target —
    one decision covers all duplicates. Returns how many were closed."""
    result = await db.execute(
        update(Report)
        .where(
            Report.target_type == report.target_type,
            Report.target_id == report.target_id,
            or_(Report.status == "pending", Report.id == report.id),
        )
        .values(
            status=new_status,
            resolved_by=admin.id,
            resolved_at=_now(),
            resolution_action=resolution_action,
            admin_note=note,
        )
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def resolve_report(
    db: AsyncSession,
    admin: AdminUser,
    report_id: uuid.UUID,
    action: str,
    note: str | None,
) -> AdminReportItem:
    report = await db.get(Report, report_id)
    if report is None:
        raise _not_found("Report")
    if report.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Report already closed"
        )

    details: dict[str, Any] = {"action": action, "note": note}
    resolution = "none"
    if action == "remove_content":
        if report.target_type == "user":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A user report has no content to remove; use ban_user",
            )
        details["content_removed"] = await _remove_target_content(db, report)
        resolution = "content_removed"
    elif action == "ban_user":
        owner = await _target_owner(db, report)
        if owner is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The reported content or account no longer exists",
            )
        if not owner.is_banned:
            await _apply_ban(
                db, owner, f"Report: {report.reason}" + (f" — {note}" if note else "")
            )
        details["banned_user_id"] = str(owner.id)
        details["content_removed"] = await _remove_target_content(db, report)
        resolution = "user_banned"

    details["reports_closed"] = await _close_reports_on_target(
        db, admin, report, "resolved", resolution, note
    )
    _audit(db, admin, "report.resolve", "report", report.id, details)
    await db.commit()
    db.expire_all()
    return await get_report(db, report_id)


async def dismiss_report(
    db: AsyncSession, admin: AdminUser, report_id: uuid.UUID, note: str | None
) -> AdminReportItem:
    report = await db.get(Report, report_id)
    if report is None:
        raise _not_found("Report")
    if report.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Report already closed"
        )
    closed = await _close_reports_on_target(
        db, admin, report, "dismissed", "none", note
    )
    _audit(
        db,
        admin,
        "report.dismiss",
        "report",
        report.id,
        {"note": note, "reports_closed": closed},
    )
    await db.commit()
    db.expire_all()
    return await get_report(db, report_id)


# ── Audit ───────────────────────────────────────────────────────────────────


async def list_audit_logs(
    db: AsyncSession,
    target_id: uuid.UUID | None,
    page: int,
    page_size: int,
) -> Page[AuditLogItem]:
    conds: list[ColumnElement[bool]] = []
    if target_id is not None:
        conds.append(AdminAuditLog.target_id == target_id)
    total = await _count(
        db, select(func.count()).select_from(AdminAuditLog).where(*conds)
    )
    rows = (
        await db.execute(
            select(AdminAuditLog, AdminUser.name)
            .join(AdminUser, AdminUser.id == AdminAuditLog.admin_id)
            .where(*conds)
            .order_by(AdminAuditLog.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return Page[AuditLogItem](
        items=[
            AuditLogItem(
                id=log.id,
                admin_id=log.admin_id,
                admin_name=name,
                action=log.action,
                target_type=log.target_type,
                target_id=log.target_id,
                details=log.details,
                created_at=log.created_at,
            )
            for log, name in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )
