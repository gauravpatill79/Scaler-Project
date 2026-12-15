from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.dependencies import (
    get_auth_service,
    get_password_reset_service,
    get_session_service,
    get_user_service,
)
from app.api.schemas import (
    ConfirmPasswordResetRequest,
    LoginRequest,
    ProfileResponse,
    RefreshRequest,
    RegisterRequest,
    RequestPasswordResetRequest,
    TokenResponse,
    UpdateProfileRequest,
    UserResponse,
)
from app.api.security import Principal, current_principal, ensure_owner, require_admin
from app.domain.enums import AuthProviderType
from app.domain.exceptions import DomainError
from app.services.auth_service import AuthService
from app.services.password_reset_service import PasswordResetService
from app.services.session_service import SessionService, TokenPair
from app.services.user_service import UserService

router = APIRouter(prefix="/api/v1/users", tags=["User Management"])


@router.post("/register", response_model=UserResponse, status_code=201)
def register(req: RegisterRequest, service: UserService = Depends(get_user_service)):
    try:
        user = service.register(req.email, req.password, req.first_name or "", req.last_name or "")
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    return UserResponse(id=user.id, email=user.email, status=user.status.value, created_at=user.created_at)


def _token_response(pair: TokenPair) -> TokenResponse:
    return TokenResponse(access_token=pair.access_token, refresh_token=pair.refresh_token, expires_in=pair.expires_in)


def _client(request: Request) -> tuple[str | None, str | None]:
    return request.headers.get("user-agent"), request.client.host if request.client else None


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest, request: Request, service: AuthService = Depends(get_auth_service)):
    credentials = req.model_dump(exclude_none=True)
    try:
        provider_type = AuthProviderType(req.provider)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Unsupported provider '{req.provider}'") from exc
    try:
        pair = service.login(provider_type, credentials, *_client(request))
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    return _token_response(pair)


@router.post("/refresh", response_model=TokenResponse)
def refresh(req: RefreshRequest, request: Request, service: SessionService = Depends(get_session_service)):
    try:
        return _token_response(service.refresh(req.refresh_token, *_client(request)))
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc


@router.post("/logout", status_code=204)
def logout(req: RefreshRequest, service: SessionService = Depends(get_session_service)):
    # Always 204: the response must not reveal whether a token was valid.
    service.logout(req.refresh_token)
    return Response(status_code=204)


@router.get("/{user_id}/profile", response_model=ProfileResponse)
def get_profile(
    user_id: str,
    principal: Principal = Depends(current_principal),
    service: UserService = Depends(get_user_service),
):
    ensure_owner(principal, user_id)
    try:
        profile = service.get_profile(user_id)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    return ProfileResponse(
        user_id=profile.user_id,
        first_name=profile.first_name,
        last_name=profile.last_name,
        city=profile.city,
        country=profile.country,
    )


@router.patch("/{user_id}/profile", response_model=ProfileResponse)
def update_profile(
    user_id: str,
    req: UpdateProfileRequest,
    principal: Principal = Depends(current_principal),
    service: UserService = Depends(get_user_service),
):
    ensure_owner(principal, user_id)
    try:
        profile = service.update_profile(user_id, **req.model_dump(exclude_none=True))
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    return ProfileResponse(
        user_id=profile.user_id,
        first_name=profile.first_name,
        last_name=profile.last_name,
        city=profile.city,
        country=profile.country,
    )


@router.post("/{user_id}/unlock", status_code=204, dependencies=[Depends(require_admin)])
def unlock_user(user_id: str, service: UserService = Depends(get_user_service)):
    """Clears a sign-in lockout and lifts a suspension."""
    try:
        service.unlock(user_id)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    return Response(status_code=204)


@router.post("/password-reset/request", status_code=202)
def request_password_reset(
    req: RequestPasswordResetRequest, service: PasswordResetService = Depends(get_password_reset_service)
):
    service.request_reset(req.email)
    # Always 202, regardless of whether the email exists — avoids user enumeration.
    return {"detail": "If that email is registered, a reset link has been sent."}


@router.post("/password-reset/confirm", status_code=200)
def confirm_password_reset(
    req: ConfirmPasswordResetRequest, service: PasswordResetService = Depends(get_password_reset_service)
):
    try:
        service.confirm_reset(req.token, req.new_password)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    return {"detail": "Password updated successfully."}
