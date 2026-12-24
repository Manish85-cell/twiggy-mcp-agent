"""Signup, login, profile and evaluation-token endpoints."""
import asyncio
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import (
    AfterValidator,
    AliasChoices,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    computed_field,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    BCRYPT_MAX_BYTES,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.constants import get_city_info, normalize_allergens, normalize_city, normalize_diet
from app.database import get_db
from app.models import User

router = APIRouter(prefix="/api", tags=["auth"])


def _check_password_bytes(value: str) -> str:
    if len(value.encode("utf-8")) > BCRYPT_MAX_BYTES:
        raise ValueError(f"Password must be at most {BCRYPT_MAX_BYTES} bytes")
    return value


Diet = Annotated[str, AfterValidator(normalize_diet)]
City = Annotated[str, AfterValidator(normalize_city)]
Allergens = Annotated[list[str], Field(max_length=30), AfterValidator(normalize_allergens)]
Budget = Annotated[int, Field(gt=0, le=1_000_000)]
Password = Annotated[str, Field(min_length=8), AfterValidator(_check_password_bytes)]
BUDGET_ALIASES = AliasChoices("default_budget", "budget")


class SignupRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False)

    email: EmailStr
    password: Password
    name: str = Field(min_length=1, max_length=120)
    city: City = "Bengaluru"
    address: str | None = Field(default=None, max_length=500)
    diet: Diet = "veg"
    allergens: Allergens = Field(default_factory=list)
    default_budget: Budget = Field(default=500, validation_alias=BUDGET_ALIASES)


class LoginRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    city: City | None = None
    address: str | None = Field(default=None, min_length=1, max_length=500)
    diet: Diet | None = None
    allergens: Allergens | None = None
    default_budget: Budget | None = Field(default=None, validation_alias=BUDGET_ALIASES)


class EvalTokenRequest(BaseModel):
    diet: Diet = "veg"
    allergens: Allergens = Field(default_factory=list)
    city: City = "Bengaluru"
    budget: Budget = 500


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    name: str
    city: str
    address: str
    lat: float
    lng: float
    diet: str
    allergens: list[str]
    default_budget: int
    is_eval_user: bool
    created_at: datetime

    @computed_field
    @property
    def budget(self) -> int:
        return self.default_budget


class AuthResponse(BaseModel):
    token: str
    user: UserOut


class EvalTokenResponse(BaseModel):
    token: str
    user_id: str
    profile: UserOut


def _auth_response(user: User) -> AuthResponse:
    return AuthResponse(token=create_access_token(user.id), user=UserOut.model_validate(user))


@router.post("/auth/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def signup(body: SignupRequest, db: AsyncSession = Depends(get_db)) -> AuthResponse:
    email = body.email.lower()
    duplicate = HTTPException(status.HTTP_409_CONFLICT, detail="Email is already registered")
    if await db.scalar(select(User.id).where(User.email == email)):
        raise duplicate

    info = get_city_info(body.city)
    user = User(
        email=email,
        password_hash=await asyncio.to_thread(hash_password, body.password),
        name=body.name,
        city=body.city,
        address=body.address or info.default_address,
        lat=info.lat,
        lng=info.lng,
        diet=body.diet,
        allergens=body.allergens,
        default_budget=body.default_budget,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise duplicate from None
    return _auth_response(user)


@router.post("/auth/login", response_model=AuthResponse)
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)) -> AuthResponse:
    user = await db.scalar(select(User).where(User.email == body.email.strip().lower()))
    valid = user is not None and await asyncio.to_thread(
        verify_password, body.password, user.password_hash
    )
    if not valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    return _auth_response(user)


@router.get("/profile", response_model=UserOut)
async def read_profile(user: User = Depends(get_current_user)) -> User:
    return user


@router.put("/profile", response_model=UserOut)
async def update_profile(
    body: ProfileUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    changes = body.model_dump(exclude_unset=True, exclude_none=True)

    new_city = changes.get("city")
    if new_city and new_city != user.city:
        info = get_city_info(new_city)
        user.lat, user.lng = info.lat, info.lng
        # An address in the old city would no longer be valid.
        changes.setdefault("address", info.default_address)

    for field, value in changes.items():
        setattr(user, field, value)
    await db.commit()
    return user


@router.post("/eval/token", response_model=EvalTokenResponse)
async def create_eval_token(
    body: EvalTokenRequest | None = None, db: AsyncSession = Depends(get_db)
) -> EvalTokenResponse:
    """Create an isolated evaluation user and return a bearer token for it."""
    body = body or EvalTokenRequest()
    info = get_city_info(body.city)
    user_id = str(uuid.uuid4())
    user = User(
        id=user_id,
        email=f"eval-{user_id}@eval.twiggy.example.com",
        password_hash="!",  # not a bcrypt hash, so password login is impossible
        name=f"Eval User {user_id[:8]}",
        city=body.city,
        address=info.default_address,
        lat=info.lat,
        lng=info.lng,
        diet=body.diet,
        allergens=body.allergens,
        default_budget=body.budget,
        is_eval_user=True,
    )
    db.add(user)
    await db.commit()
    return EvalTokenResponse(
        token=create_access_token(user.id),
        user_id=user.id,
        profile=UserOut.model_validate(user),
    )
