import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin.models import AdminAuditLog, AdminUser
from app.modules.comments.models import Comment
from app.modules.moderation.models import Report
from app.modules.posts.models import Post
from tests.conftest import PASSWORD, make_user, user_login

pytestmark = pytest.mark.asyncio(loop_scope="session")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ── Auth isolation ──────────────────────────────────────────────────────────


async def test_admin_login_wrong_password(
    client: AsyncClient, admin: AdminUser
) -> None:
    res = await client.post(
        "/admin/auth/login", json={"email": admin.email, "password": "nope"}
    )
    assert res.status_code == 401


async def test_admin_me(client: AsyncClient, admin_headers: dict[str, str]) -> None:
    res = await client.get("/admin/auth/me", headers=admin_headers)
    assert res.status_code == 200
    assert res.json()["email"] == "admin@blackclap.test"


async def test_admin_routes_require_token(client: AsyncClient) -> None:
    assert (await client.get("/admin/stats")).status_code == 401


async def test_user_token_rejected_on_admin_routes(
    client: AsyncClient, db: AsyncSession
) -> None:
    tokens = await user_login(client, await make_user(db))
    res = await client.get("/admin/stats", headers=bearer(tokens["access"]))
    assert res.status_code == 401


async def test_admin_token_rejected_on_user_routes(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    res = await client.get("/users/me", headers=admin_headers)
    assert res.status_code == 401


# ── Users ───────────────────────────────────────────────────────────────────


async def test_ban_locks_user_out_and_unban_restores(
    client: AsyncClient, db: AsyncSession, admin_headers: dict[str, str]
) -> None:
    user = await make_user(db)
    tokens = await user_login(client, user)

    res = await client.post(
        f"/admin/users/{user.id}/ban", json={"reason": "spam"}, headers=admin_headers
    )
    assert res.status_code == 200, res.text

    # Existing access token, refresh, and fresh login are all rejected.
    me = await client.get("/users/me", headers=bearer(tokens["access"]))
    assert me.status_code == 403
    refresh = await client.post(
        "/auth/refresh", json={"refresh_token": tokens["refresh"]}
    )
    assert refresh.status_code == 401
    login = await client.post(
        "/auth/login",
        json={"email_or_username": user.username, "password": PASSWORD},
    )
    assert login.status_code == 403

    # Shows up under the banned filter, with details.
    listed = await client.get("/admin/users?status=banned", headers=admin_headers)
    assert [u["id"] for u in listed.json()["items"]] == [str(user.id)]
    detail = await client.get(f"/admin/users/{user.id}", headers=admin_headers)
    assert detail.json()["ban_reason"] == "spam"

    res = await client.post(f"/admin/users/{user.id}/unban", headers=admin_headers)
    assert res.status_code == 200
    await user_login(client, user)  # can log in again

    actions = (
        await db.execute(
            select(AdminAuditLog.action)
            .where(AdminAuditLog.target_id == user.id)
            .order_by(AdminAuditLog.created_at)
        )
    ).scalars()
    assert list(actions) == ["user.ban", "user.unban"]


async def test_delete_and_restore_user(
    client: AsyncClient, db: AsyncSession, admin_headers: dict[str, str]
) -> None:
    user = await make_user(db)
    res = await client.delete(f"/admin/users/{user.id}", headers=admin_headers)
    assert res.status_code == 200
    detail = (await client.get(f"/admin/users/{user.id}", headers=admin_headers)).json()
    assert detail["is_active"] is False and detail["deleted_at"]

    res = await client.post(f"/admin/users/{user.id}/restore", headers=admin_headers)
    assert res.status_code == 200
    detail = (await client.get(f"/admin/users/{user.id}", headers=admin_headers)).json()
    assert detail["is_active"] is True and detail["deleted_at"] is None


async def test_user_search(
    client: AsyncClient, db: AsyncSession, admin_headers: dict[str, str]
) -> None:
    await make_user(db, "findme_alice")
    await make_user(db, "someone_else")
    res = await client.get("/admin/users?q=findme", headers=admin_headers)
    assert [u["username"] for u in res.json()["items"]] == ["findme_alice"]


# ── Reports ─────────────────────────────────────────────────────────────────


async def test_resolve_report_removes_post_and_closes_duplicates(
    client: AsyncClient, db: AsyncSession, admin_headers: dict[str, str]
) -> None:
    author = await make_user(db)
    reporter_a = await make_user(db)
    reporter_b = await make_user(db)
    post = Post(user_id=author.id, caption="bad post", media_type="text")
    db.add(post)
    await db.commit()

    report_ids = []
    for reporter in (reporter_a, reporter_b):
        tokens = await user_login(client, reporter)
        res = await client.post(
            "/reports",
            json={"target_type": "post", "target_id": str(post.id), "reason": "spam"},
            headers=bearer(tokens["access"]),
        )
        assert res.status_code in (200, 201), res.text
        report_ids.append(res.json()["id"])

    queue = await client.get("/admin/reports?status=pending", headers=admin_headers)
    items = queue.json()["items"]
    assert len(items) == 2
    assert items[0]["target_preview"] == "bad post"
    assert items[0]["target_owner_username"] == author.username

    res = await client.post(
        f"/admin/reports/{report_ids[0]}/resolve",
        json={"action": "remove_content", "note": "clear spam"},
        headers=admin_headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["target_removed"] is True

    await db.refresh(post)
    assert post.deleted_at is not None
    rows = (await db.execute(select(Report.status, Report.resolution_action))).all()
    assert [tuple(r) for r in rows] == [("resolved", "content_removed")] * 2

    stats = (await client.get("/admin/stats", headers=admin_headers)).json()
    assert stats["reports_pending"] == 0


async def test_ban_via_comment_report(
    client: AsyncClient, db: AsyncSession, admin_headers: dict[str, str]
) -> None:
    author = await make_user(db)
    reporter = await make_user(db)
    post = Post(user_id=reporter.id, caption="hi", media_type="text")
    db.add(post)
    await db.flush()
    comment = Comment(post_id=post.id, user_id=author.id, content="abuse")
    db.add(comment)
    await db.commit()
    report = Report(
        reporter_id=reporter.id,
        target_type="comment",
        target_id=comment.id,
        reason="harassment",
    )
    db.add(report)
    await db.commit()
    comment_id, report_id = comment.id, report.id

    res = await client.post(
        f"/admin/reports/{report_id}/resolve",
        json={"action": "ban_user"},
        headers=admin_headers,
    )
    assert res.status_code == 200, res.text
    detail = (
        await client.get(f"/admin/users/{author.id}", headers=admin_headers)
    ).json()
    assert detail["is_banned"] is True
    db.expire_all()
    assert await db.get(Comment, comment_id) is None

    # Already closed → 409
    again = await client.post(
        f"/admin/reports/{report_id}/dismiss", json={}, headers=admin_headers
    )
    assert again.status_code == 409


# ── Content ─────────────────────────────────────────────────────────────────


async def test_delete_and_restore_post(
    client: AsyncClient, db: AsyncSession, admin_headers: dict[str, str]
) -> None:
    author = await make_user(db)
    post = Post(user_id=author.id, caption="x", media_type="text")
    db.add(post)
    await db.commit()

    assert (
        await client.delete(f"/admin/posts/{post.id}", headers=admin_headers)
    ).status_code == 200
    live = await client.get("/admin/posts", headers=admin_headers)
    assert live.json()["total"] == 0
    everything = await client.get(
        "/admin/posts?include_deleted=true", headers=admin_headers
    )
    assert everything.json()["items"][0]["deleted_at"] is not None

    assert (
        await client.post(f"/admin/posts/{post.id}/restore", headers=admin_headers)
    ).status_code == 200
    assert (await client.get("/admin/posts", headers=admin_headers)).json()[
        "total"
    ] == 1

    logs = (await client.get("/admin/audit-logs", headers=admin_headers)).json()[
        "items"
    ]
    assert [log["action"] for log in logs] == ["post.restore", "post.delete"]
