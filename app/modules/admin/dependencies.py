import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database.session import get_db
from app.core.security.admin_jwt import decode_admin_token
from app.modules.admin.models import AdminUser

# HTTPBearer (not OAuth2PasswordBearer) so Swagger's Authorize box for admin
# routes is a plain token field, distinct from the app-user OAuth2 flow.
admin_bearer = HTTPBearer(auto_error=False, scheme_name="AdminBearer")


async def get_current_admin(
    creds: HTTPAuthorizationCredentials | None = Depends(admin_bearer),
    db: AsyncSession = Depends(get_db),
) -> AdminUser:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate admin credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if creds is None:
        raise unauthorized

    payload = decode_admin_token(creds.credentials)
    if payload is None:
        raise unauthorized

    try:
        admin_id = uuid.UUID(str(payload.get("sub")))
    except ValueError:
        raise unauthorized

    admin = await db.get(AdminUser, admin_id)
    if admin is None or not admin.is_active or admin.deleted_at is not None:
        raise unauthorized
    return admin
