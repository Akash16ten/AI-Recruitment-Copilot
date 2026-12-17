from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import authenticate, create_access_token, get_current_user, hash_password
from app.config import get_settings
from app.database import get_db
from app.models import Role, User
from app.schemas import DemoCredential, LoginRequest, RegisterRequest, TokenResponse, UserOut
from seed.seed import load_demo_credentials

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = authenticate(db, body.email, body.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
        )
    return TokenResponse(access_token=create_access_token(user), user=UserOut.model_validate(user))


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Public sign-up. Always creates a CANDIDATE account; the client can never pick the role."""
    email = body.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please sign in instead.",
        )
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        role=Role.CANDIDATE,
        full_name=body.full_name.strip(),
    )
    db.add(user)
    db.commit()
    return TokenResponse(access_token=create_access_token(user), user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.get("/demo-credentials", response_model=list[DemoCredential])
def demo_credentials() -> list[dict[str, str]]:
    """Public list of the fictional demo logins (disable with SHOW_DEMO_CREDENTIALS=false)."""
    if not get_settings().show_demo_credentials:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not available.")
    return load_demo_credentials()
