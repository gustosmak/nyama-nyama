"""Account and order routes from the database branch, using the shared catalog."""

import hashlib
import secrets
import time
import bcrypt
import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr, Field
from database.accounts_v2 import orders, tokens, users
from database.schema_v1 import dishes, restaurants
from database.store import get_menu_batch


class Registration(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class NewOrder(BaseModel):
    dish_id: int = Field(gt=0)
    rating: int | None = Field(None, ge=1, le=5)


def account_routes(engine):
    router = APIRouter()
    bearer = OAuth2PasswordBearer(tokenUrl="/auth/token")

    def current(token: str = Depends(bearer)):
        digest = hashlib.sha256(token.encode()).hexdigest()
        with engine.connect() as conn:
            uid = conn.scalar(
                sa.select(users.c.id)
                .join(tokens)
                .where(
                    tokens.c.digest == digest,
                    tokens.c.expires_at > int(time.time()),
                    users.c.is_active,
                )
            )
        if uid is None:
            raise HTTPException(401, "Invalid or expired token")
        return uid

    @router.post("/auth/register")
    def register(data: Registration):
        password = data.password.encode()
        if len(password) > 72:
            raise HTTPException(422, "Password exceeds 72 bytes")
        try:
            with engine.begin() as conn:
                row = (
                    conn.execute(
                        users.insert()
                        .values(
                            email=str(data.email),
                            is_active=True,
                            password_hash=bcrypt.hashpw(
                                password, bcrypt.gensalt()
                            ).decode(),
                        )
                        .returning(
                            users.c.id,
                            users.c.email,
                            users.c.is_active,
                            users.c.created_at,
                        )
                    )
                    .mappings()
                    .one()
                )
                return dict(row)
        except sa.exc.IntegrityError:
            raise HTTPException(409, "Email already registered")

    @router.post("/auth/token")
    def login(form: OAuth2PasswordRequestForm = Depends()):
        with engine.begin() as conn:
            user = (
                conn.execute(
                    sa.select(users).where(
                        users.c.email == form.username, users.c.is_active
                    )
                )
                .mappings()
                .first()
            )
            if (
                not user
                or len(form.password.encode()) > 72
                or not bcrypt.checkpw(
                    form.password.encode(), user["password_hash"].encode()
                )
            ):
                raise HTTPException(401, "Invalid credentials")
            token = secrets.token_urlsafe(32)
            conn.execute(tokens.delete().where(tokens.c.expires_at <= int(time.time())))
            conn.execute(
                tokens.insert().values(
                    digest=hashlib.sha256(token.encode()).hexdigest(),
                    user_id=user["id"],
                    expires_at=int(time.time()) + 3600,
                )
            )
            conn.execute(
                users.update()
                .where(users.c.id == user["id"])
                .values(last_login=sa.func.now())
            )
            return {"access_token": token, "token_type": "bearer"}

    @router.post("/orders/")
    def order(data: NewOrder, uid: int = Depends(current)):
        with engine.begin() as conn:
            price = conn.scalar(
                sa.select(dishes.c.price_kop)
                .join(restaurants)
                .where(
                    dishes.c.id == data.dish_id,
                    dishes.c.is_available,
                    dishes.c.is_verified,
                    dishes.c.expires_at > int(time.time()),
                    restaurants.c.is_active,
                    ~restaurants.c.menu_unknown,
                )
            )
            if price is None:
                raise HTTPException(404, "Dish unavailable")
            row = (
                conn.execute(
                    orders.insert()
                    .values(
                        user_id=uid,
                        dish_id=data.dish_id,
                        price_kop=price,
                        rating=data.rating,
                    )
                    .returning(*orders.c)
                )
                .mappings()
                .one()
            )
            return dict(row)

    @router.get("/orders/")
    def history(skip: int = 0, limit: int = 100, uid: int = Depends(current)):
        with engine.connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    sa.select(orders)
                    .where(orders.c.user_id == uid)
                    .order_by(orders.c.id.desc())
                    .offset(max(skip, 0))
                    .limit(max(0, min(limit, 100)))
                ).mappings()
            ]

    @router.get("/restaurants/")
    def list_restaurants():
        with engine.connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    sa.select(restaurants).where(restaurants.c.is_active)
                ).mappings()
            ]

    @router.get("/dishes/")
    def list_dishes(restaurant_id: int):
        return (
            get_menu_batch(engine, [restaurant_id])
            .get(restaurant_id, {})
            .get("dishes", [])
        )

    return router
