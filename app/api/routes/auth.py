from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, DbSession
from app.core.config import settings
from app.core.exceptions import AuthenticationError
from app.core.security import create_access_token
from app.schemas.user import LoginRequest, Token, UserCreate, UserOut
from app.services import auth_service, rate_limit_service

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _token_for(user_id: int) -> Token:
    return Token(
        access_token=create_access_token(user_id),
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, db: DbSession, request: Request):
    """Create a new account."""
    rate_limit_service.enforce_register(request)
    return auth_service.register_user(db, payload)


@router.post("/login", response_model=Token)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession, request: Request):
    """OAuth2 password flow (form data). `username` is the account email. Works with Swagger's Authorize button."""
    rate_limit_service.enforce_login(request, form.username)
    try:
        user = auth_service.authenticate(db, form.username, form.password)
    except AuthenticationError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    rate_limit_service.record_login_success(user.email)
    return _token_for(user.id)


@router.post("/login/json", response_model=Token)
def login_json(payload: LoginRequest, db: DbSession, request: Request):
    """Same as /login but accepts a JSON body - convenient for SPAs and mobile clients."""
    rate_limit_service.enforce_login(request, payload.email)
    try:
        user = auth_service.authenticate(db, payload.email, payload.password)
    except AuthenticationError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    rate_limit_service.record_login_success(user.email)
    return _token_for(user.id)


@router.get("/me", response_model=UserOut)
def me(current_user: CurrentUser):
    return current_user
