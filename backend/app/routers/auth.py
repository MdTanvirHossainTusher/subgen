"""Sign up / sign in with email + password, email verification, password reset, sessions."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import outbox
from ..db import get_session
from ..deps import SESSION_COOKIE, client_ip, current_user, email_limiter, limit_auth
from ..models import ACTIVE_STATUSES, AuthSession, EmailToken, Job, User, utcnow
from ..pricing import get_pricing
from ..security import (
    DUMMY_HASH,
    aware,
    hash_password,
    needs_rehash,
    new_token,
    password_problems,
    token_hash,
    verify_password,
)
from ..settings import get_settings
from ..storage import get_storage
from ..worker import hosted_minutes_used

router = APIRouter(prefix="/api/auth", tags=["auth"])


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def user_public(session: AsyncSession, user: User) -> dict:
    p = await get_pricing(session)
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "email_verified": user.email_verified_at is not None,
        "has_password": user.password_hash is not None,
        "plan": user.plan,
        "subscription_status": user.subscription_status,
        "current_period_end": user.current_period_end.isoformat() if user.current_period_end else None,
        "minutes_used": round(await hosted_minutes_used(session, user.id), 1),
        "minutes_quota": p.pro_monthly_minutes if user.is_pro else 0,
        "max_active_jobs": p.max_active_jobs(user.is_pro),
        "is_admin": user.is_admin,
    }


async def start_session(session: AsyncSession, user: User, request: Request, response: Response) -> None:
    s = get_settings()
    token = new_token()
    session.add(AuthSession(
        user_id=user.id, token_hash=token_hash(token),
        user_agent=(request.headers.get("user-agent") or "")[:255], ip=client_ip(request)[:64],
        expires_at=utcnow() + timedelta(days=s.session_days)))
    response.set_cookie(SESSION_COOKIE, token, max_age=s.session_days * 86400, httponly=True,
                        secure=s.cookie_secure, samesite="lax", path="/")


async def issue_email_token(session: AsyncSession, user: User, purpose: str, hours: float) -> str:
    # Only the newest token of each kind is valid.
    await session.execute(delete(EmailToken).where(EmailToken.user_id == user.id, EmailToken.purpose == purpose))
    token = new_token()
    session.add(EmailToken(user_id=user.id, purpose=purpose, token_hash=token_hash(token),
                           expires_at=utcnow() + timedelta(hours=hours)))
    return token


async def consume_email_token(session: AsyncSession, token: str, purpose: str) -> User:
    row = (await session.execute(
        select(EmailToken).where(EmailToken.token_hash == token_hash(token), EmailToken.purpose == purpose)
    )).scalars().first()
    if row is None or row.used_at is not None or aware(row.expires_at) < utcnow():
        raise HTTPException(status_code=400, detail="This link is invalid or has expired. Request a new one.")
    row.used_at = utcnow()
    user = await session.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="This link is invalid or has expired.")
    return user


def check_password(password: str, email: str) -> None:
    problems = password_problems(password, email)
    if problems:
        raise HTTPException(status_code=400, detail="Password needs " + ", ".join(problems) + ".")


class SignupBody(BaseModel):
    email: EmailStr
    password: str = Field(max_length=256)
    name: str = Field(default="", max_length=120)


@router.post("/signup", status_code=201, dependencies=[Depends(limit_auth)])
async def signup(body: SignupBody, request: Request, response: Response,
                 session: AsyncSession = Depends(get_session)) -> dict:
    email = normalize_email(body.email)
    check_password(body.password, email)
    if (await session.execute(select(User).where(User.email == email))).scalars().first():
        raise HTTPException(status_code=409,
                            detail="An account with this email already exists. Sign in or reset your password.")
    user = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password))
    session.add(user)
    await session.flush()
    token = await issue_email_token(session, user, "verify", hours=24)
    outbox.add_event(session, "email.verify", {"email": email, "token": token})
    await start_session(session, user, request, response)
    await session.commit()
    return await user_public(session, user)


class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(max_length=256)


@router.post("/login", dependencies=[Depends(limit_auth)])
async def login(body: LoginBody, request: Request, response: Response,
                session: AsyncSession = Depends(get_session)) -> dict:
    s = get_settings()
    email = normalize_email(body.email)
    user = (await session.execute(select(User).where(User.email == email))).scalars().first()
    generic = HTTPException(status_code=401, detail="Wrong email or password.")
    if user is None:
        verify_password(DUMMY_HASH, body.password)  # same timing as a real check
        raise generic
    if user.locked_until and aware(user.locked_until) > utcnow():
        raise HTTPException(status_code=429, detail="Too many failed sign-ins. Try again in a few minutes, "
                                                    "or reset your password.")
    if not verify_password(user.password_hash, body.password):
        user.failed_logins += 1
        if user.failed_logins >= s.login_max_failures:
            user.locked_until = utcnow() + timedelta(minutes=s.login_lock_minutes)
            user.failed_logins = 0
        await session.commit()
        if user.password_hash is None:
            raise HTTPException(status_code=401, detail="This account uses Google or GitHub sign-in. "
                                                        "Use that button, or reset your password to add one.")
        raise generic
    user.failed_logins = 0
    user.locked_until = None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    await start_session(session, user, request, response)
    await session.commit()
    return await user_public(session, user)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        await session.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash(token)))
        await session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me")
async def me(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)) -> dict:
    return await user_public(session, user)


class TokenBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)


@router.post("/verify-email", dependencies=[Depends(limit_auth)])
async def verify_email(body: TokenBody, session: AsyncSession = Depends(get_session)) -> dict:
    user = await consume_email_token(session, body.token, "verify")
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
    await session.commit()
    return {"verified": True}


@router.post("/resend-verification", status_code=202)
async def resend_verification(user: User = Depends(current_user),
                              session: AsyncSession = Depends(get_session)) -> dict:
    if user.email_verified_at is not None:
        return {"sent": False}
    email_limiter.check("verify:" + user.id)
    token = await issue_email_token(session, user, "verify", hours=24)
    outbox.add_event(session, "email.verify", {"email": user.email, "token": token})
    await session.commit()
    return {"sent": True}


class ForgotBody(BaseModel):
    email: EmailStr


@router.post("/forgot-password", status_code=202, dependencies=[Depends(limit_auth)])
async def forgot_password(body: ForgotBody, session: AsyncSession = Depends(get_session)) -> dict:
    email = normalize_email(body.email)
    user = (await session.execute(select(User).where(User.email == email))).scalars().first()
    if user is not None:
        try:
            email_limiter.check("reset:" + user.id)
        except HTTPException:
            return {"sent": True}  # same answer either way: no account enumeration
        token = await issue_email_token(session, user, "reset", hours=1)
        outbox.add_event(session, "email.reset", {"email": user.email, "token": token})
        await session.commit()
    return {"sent": True}


class ResetBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(max_length=256)


@router.post("/reset-password", dependencies=[Depends(limit_auth)])
async def reset_password(body: ResetBody, request: Request, response: Response,
                         session: AsyncSession = Depends(get_session)) -> dict:
    user = await consume_email_token(session, body.token, "reset")
    check_password(body.password, user.email)
    user.password_hash = hash_password(body.password)
    user.failed_logins = 0
    user.locked_until = None
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()  # they just proved they own the inbox
    await session.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    outbox.add_event(session, "email.password_changed", {"email": user.email})
    await start_session(session, user, request, response)
    await session.commit()
    return await user_public(session, user)


class ChangePasswordBody(BaseModel):
    current_password: str = Field(default="", max_length=256)
    new_password: str = Field(max_length=256)


@router.post("/change-password")
async def change_password(body: ChangePasswordBody, request: Request,
                          user: User = Depends(current_user),
                          session: AsyncSession = Depends(get_session)) -> dict:
    if user.password_hash and not verify_password(user.password_hash, body.current_password):
        raise HTTPException(status_code=400, detail="Your current password is not correct.")
    check_password(body.new_password, user.email)
    user.password_hash = hash_password(body.new_password)
    # Sign out every other browser.
    current = getattr(request.state, "auth_session_id", None)
    await session.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.id != current))
    outbox.add_event(session, "email.password_changed", {"email": user.email})
    await session.commit()
    return await user_public(session, user)


class DeleteAccountBody(BaseModel):
    confirm_email: EmailStr


@router.post("/delete-account", status_code=204)
async def delete_account(body: DeleteAccountBody, response: Response, user: User = Depends(current_user),
                         session: AsyncSession = Depends(get_session)) -> None:
    if normalize_email(body.confirm_email) != user.email:
        raise HTTPException(status_code=400, detail="Type your account email to confirm.")
    if user.is_pro and user.subscription_status in ("active", "trialing", "past_due"):
        raise HTTPException(status_code=409, detail="Cancel your Pro subscription first (Account → Manage billing).")
    active = (await session.execute(
        select(Job.id).where(Job.user_id == user.id, Job.status.in_(ACTIVE_STATUSES)))).first()
    if active:
        raise HTTPException(status_code=409, detail="Cancel your running jobs first.")
    get_storage().delete_prefix(user.id)
    await session.delete(user)
    await session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
