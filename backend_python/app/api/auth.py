import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.access import require_superadmin
from app.core.auth import (
    AuthenticatedUser,
    UserStoreError,
    create_access_token,
    get_authenticated_user,
    hash_password,
    load_users,
    save_users,
    verify_password,
)
from app.core.config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["Autenticação"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


class ResetPasswordRequest(BaseModel):
    temporary_password: str = Field(min_length=12, max_length=1024)


@router.post("/login", summary="Autentica um usuário")
def login(body: LoginRequest):
    if not settings.AUTH_SECRET:
        raise HTTPException(
            status_code=503,
            detail={"message": "AUTH_SECRET não está configurada no ambiente do backend."},
        )

    try:
        users = load_users()
    except UserStoreError as err:
        logger.error("Configuração do arquivo de usuários inválida: %s", err)
        raise HTTPException(status_code=503, detail={"message": str(err)}) from err

    normalized_username = body.username.strip().casefold()
    user = next(
        (
            entry for entry in users
            if entry["username"].strip().casefold() == normalized_username
        ),
        None,
    )
    if user is None or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail={"message": "Usuário ou senha incorretos."})

    must_change_password = user.get("must_change_password", True)
    auth_version = user.get("auth_version", 0)
    token = create_access_token(
        user["username"].strip(),
        user["access_level"],
        must_change_password=must_change_password,
        auth_version=auth_version,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "username": user["username"].strip(),
            "access_level": user["access_level"],
            "must_change_password": must_change_password,
        },
    }


@router.get("/me", summary="Retorna o usuário autenticado")
def current_user(user: AuthenticatedUser = Depends(get_authenticated_user)):
    return {
        "data": {
            "username": user.username,
            "access_level": user.access_level,
            "must_change_password": user.must_change_password,
        }
    }


@router.post("/change-password", summary="Altera a senha do usuário autenticado")
def change_password(
    body: ChangePasswordRequest,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    try:
        users = load_users()
    except UserStoreError as err:
        raise HTTPException(status_code=503, detail={"message": str(err)}) from err

    account = next(
        (entry for entry in users if entry["username"].strip().casefold() == user.username.casefold()),
        None,
    )
    if account is None or not verify_password(body.current_password, account["password_hash"]):
        raise HTTPException(status_code=401, detail={"message": "Senha atual incorreta."})
    if verify_password(body.new_password, account["password_hash"]):
        raise HTTPException(
            status_code=400,
            detail={"message": "A nova senha precisa ser diferente da senha atual."},
        )

    account["password_hash"] = hash_password(body.new_password)
    account["must_change_password"] = False
    account["auth_version"] = account.get("auth_version", 0) + 1
    try:
        save_users(users)
    except UserStoreError as err:
        raise HTTPException(status_code=503, detail={"message": str(err)}) from err
    access_token = create_access_token(
        account["username"].strip(),
        account["access_level"],
        must_change_password=False,
        auth_version=account["auth_version"],
    )
    return {
        "data": {"message": "Senha alterada."},
        "access_token": access_token,
        "token_type": "bearer",
    }


@router.get(
    "/users",
    summary="Lista contas para o superadmin",
    dependencies=[Depends(require_superadmin)],
)
def list_users():
    try:
        users = load_users()
    except UserStoreError as err:
        raise HTTPException(status_code=503, detail={"message": str(err)}) from err

    return {
        "data": [
            {
                "username": account["username"],
                "access_level": account["access_level"],
                "must_change_password": account.get("must_change_password", True),
            }
            for account in users
        ]
    }


@router.post(
    "/users/{username}/reset-password",
    summary="Redefine a senha de uma conta",
    dependencies=[Depends(require_superadmin)],
)
def reset_user_password(
    username: str,
    body: ResetPasswordRequest,
):
    try:
        users = load_users()
    except UserStoreError as err:
        raise HTTPException(status_code=503, detail={"message": str(err)}) from err

    account = next(
        (entry for entry in users if entry["username"].strip().casefold() == username.strip().casefold()),
        None,
    )
    if account is None:
        raise HTTPException(status_code=404, detail={"message": "Usuário não encontrado."})

    account["password_hash"] = hash_password(body.temporary_password)
    account["must_change_password"] = True
    account["auth_version"] = account.get("auth_version", 0) + 1
    try:
        save_users(users)
    except UserStoreError as err:
        raise HTTPException(status_code=503, detail={"message": str(err)}) from err
    return {"data": {"message": "Senha temporária definida. O usuário deverá trocá-la ao entrar."}}
