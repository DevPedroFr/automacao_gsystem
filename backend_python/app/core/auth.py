import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.db.database import SessionLocal
from app.db.models import AuthStoreMigration, AuthUser

ACCESS_LEVELS = {"spy_car", "g_system", "diretoria", "superadmin"}
TENANT_ACCESS_LEVELS = {"spy_car", "g_system"}
TOKEN_LIFETIME_SECONDS = 12 * 60 * 60
DEFAULT_USERS_FILE = Path(__file__).resolve().parents[2] / "users.json"
USERS_FILE = Path(
    os.getenv("USERS_FILE_PATH") or DEFAULT_USERS_FILE
).expanduser()
_USERS_FILE_MIGRATION_KEY = "users-json-to-database-v1"
_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    username: str
    access_level: str
    must_change_password: bool = False
    auth_version: int = 0


class UserStoreError(Exception):
    pass


def allowed_tenants(user: AuthenticatedUser) -> tuple[str, ...]:
    if user.access_level in {"diretoria", "superadmin"}:
        return ("spy_car", "g_system")
    if user.access_level in TENANT_ACCESS_LEVELS:
        return (user.access_level,)
    raise HTTPException(status_code=403, detail={"message": "Nível de acesso inválido."})


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived_key = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=64,
    )
    return f"scrypt$16384$8$1${salt.hex()}${derived_key.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, n, r, p, salt_hex, key_hex = stored_hash.split("$")
        if algorithm != "scrypt":
            return False
        expected_key = bytes.fromhex(key_hex)
        actual_key = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected_key),
        )
    except (AttributeError, ValueError, TypeError):
        return False
    return hmac.compare_digest(actual_key, expected_key)


def load_users() -> list[dict]:
    session = SessionLocal()
    try:
        _migrate_users_file_once(session)
        users = [
            {
                "username": user.username,
                "password_hash": user.password_hash,
                "access_level": user.access_level,
                "must_change_password": user.must_change_password,
                "auth_version": user.auth_version,
            }
            for user in session.query(AuthUser).all()
        ]
    except UserStoreError:
        raise
    except SQLAlchemyError as err:
        raise UserStoreError("Não foi possível ler as contas de usuário no banco de dados.") from err
    finally:
        session.close()
    return _validate_users(users)


def _validate_users(users: Any) -> list[dict]:
    if not isinstance(users, list):
        raise UserStoreError("As contas de usuário devem estar em uma lista.")

    seen_usernames = set()
    for user in users:
        if not isinstance(user, dict):
            raise UserStoreError("Cada usuário deve ser um objeto JSON.")
        username = user.get("username")
        password_hash = user.get("password_hash")
        access_level = user.get("access_level")
        must_change_password = user.get("must_change_password", True)
        auth_version = user.get("auth_version", 0)
        if (
            not isinstance(username, str)
            or not username.strip()
            or not isinstance(password_hash, str)
            or not isinstance(access_level, str)
            or access_level not in ACCESS_LEVELS
            or not isinstance(must_change_password, bool)
            or type(auth_version) is not int
            or auth_version < 0
        ):
            raise UserStoreError(
                "Cada usuário precisa de username, password_hash e access_level válidos."
            )
        normalized_username = username.strip().casefold()
        if normalized_username in seen_usernames:
            raise UserStoreError("O arquivo contém nomes de usuário duplicados.")
        seen_usernames.add(normalized_username)

    return users


def _migrate_users_file_once(session) -> None:
    if session.get(AuthStoreMigration, _USERS_FILE_MIGRATION_KEY):
        return

    try:
        if session.query(AuthUser).count() == 0:
            users = json.loads(USERS_FILE.read_text(encoding="utf-8"))
            users = _validate_users(users)
            session.add_all([
                AuthUser(
                    username_key=user["username"].strip().casefold(),
                    username=user["username"].strip(),
                    password_hash=user["password_hash"],
                    access_level=user["access_level"],
                    must_change_password=user.get("must_change_password", True),
                    auth_version=user.get("auth_version", 0),
                )
                for user in users
            ])
        session.add(AuthStoreMigration(key=_USERS_FILE_MIGRATION_KEY))
        session.commit()
    except FileNotFoundError as err:
        session.rollback()
        raise UserStoreError(
            f"Arquivo inicial de usuários não encontrado: {USERS_FILE}."
        ) from err
    except (OSError, json.JSONDecodeError) as err:
        session.rollback()
        raise UserStoreError("Não foi possível importar o arquivo inicial de usuários.") from err
    except (SQLAlchemyError, UserStoreError):
        session.rollback()
        raise


def save_users(users: list[dict]) -> None:
    validated_users = _validate_users(users)
    session = SessionLocal()
    try:
        session.query(AuthUser).delete()
        session.add_all([
            AuthUser(
                username_key=user["username"].strip().casefold(),
                username=user["username"].strip(),
                password_hash=user["password_hash"],
                access_level=user["access_level"],
                must_change_password=user.get("must_change_password", True),
                auth_version=user.get("auth_version", 0),
            )
            for user in validated_users
        ])
        if not session.get(AuthStoreMigration, _USERS_FILE_MIGRATION_KEY):
            session.add(AuthStoreMigration(key=_USERS_FILE_MIGRATION_KEY))
        session.commit()
    except SQLAlchemyError as err:
        session.rollback()
        raise UserStoreError("Não foi possível salvar as contas de usuário no banco de dados.") from err
    finally:
        session.close()


def ensure_superadmin(initial_password: Optional[str] = None) -> bool:
    users = load_users()
    existing = next(
        (user for user in users if user["username"].strip().casefold() == "superadmin"),
        None,
    )
    if existing is not None:
        if existing["access_level"] != "superadmin":
            raise UserStoreError(
                "O nome de usuário reservado 'superadmin' já pertence a outra função."
            )
        return True

    password = initial_password or settings.SUPERADMIN_INITIAL_PASSWORD
    if not password:
        return False
    if len(password) < 12:
        raise UserStoreError("SUPERADMIN_INITIAL_PASSWORD precisa ter pelo menos 12 caracteres.")

    users.append({
        "username": "superadmin",
        "password_hash": hash_password(password),
        "access_level": "superadmin",
        "must_change_password": True,
        "auth_version": 0,
    })
    save_users(users)
    return True


def create_access_token(
    username: str,
    access_level: str,
    expires_in: int = TOKEN_LIFETIME_SECONDS,
    *,
    must_change_password: bool = False,
    auth_version: int = 0,
) -> str:
    if not settings.AUTH_SECRET:
        raise RuntimeError("AUTH_SECRET não está configurada.")
    header = _encode_segment({"alg": "HS256", "typ": "JWT"})
    payload = _encode_segment({
        "iss": "automacao-de-leads",
        "sub": username,
        "access_level": access_level,
        "must_change_password": must_change_password,
        "auth_version": auth_version,
        "exp": int(time.time()) + expires_in,
    })
    signing_input = f"{header}.{payload}"
    signature = hmac.new(
        settings.AUTH_SECRET.encode("utf-8"),
        signing_input.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{signing_input}.{_encode_bytes(signature)}"


def decode_access_token(token: str) -> AuthenticatedUser:
    if not settings.AUTH_SECRET:
        raise HTTPException(status_code=503, detail={"message": "AUTH_SECRET não está configurada."})

    try:
        header_segment, payload_segment, signature_segment = token.split(".")
        signing_input = f"{header_segment}.{payload_segment}"
        expected_signature = hmac.new(
            settings.AUTH_SECRET.encode("utf-8"),
            signing_input.encode("ascii"),
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(_decode_segment(signature_segment), expected_signature):
            raise ValueError("Invalid token signature")

        header = _decode_json_segment(header_segment)
        payload = _decode_json_segment(payload_segment)
        if header.get("alg") != "HS256" or payload.get("iss") != "automacao-de-leads":
            raise ValueError("Invalid token claims")
        if not isinstance(payload.get("exp"), int) or payload["exp"] <= int(time.time()):
            raise ValueError("Expired token")

        username = payload.get("sub")
        access_level = payload.get("access_level")
        must_change_password = payload.get("must_change_password", False)
        auth_version = payload.get("auth_version", 0)
        if (
            not isinstance(username, str)
            or not isinstance(access_level, str)
            or access_level not in ACCESS_LEVELS
            or not isinstance(must_change_password, bool)
            or type(auth_version) is not int
            or auth_version < 0
        ):
            raise ValueError("Invalid user claims")
    except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(
            status_code=401,
            detail={"message": "Sessão inválida ou expirada."},
            headers={"WWW-Authenticate": "Bearer"},
        ) from None

    return AuthenticatedUser(
        username=username,
        access_level=access_level,
        must_change_password=must_change_password,
        auth_version=auth_version,
    )


def get_authenticated_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail={"message": "Autenticação obrigatória."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    token_user = decode_access_token(credentials.credentials)
    try:
        users = load_users()
    except UserStoreError as err:
        raise HTTPException(
            status_code=503,
            detail={"message": "Não foi possível validar a conta no momento."},
        ) from err

    stored_user = next(
        (
            entry for entry in users
            if entry["username"].strip().casefold() == token_user.username.strip().casefold()
        ),
        None,
    )
    if (
        stored_user is None
        or stored_user["access_level"] != token_user.access_level
        or stored_user.get("auth_version", 0) != token_user.auth_version
    ):
        raise HTTPException(
            status_code=401,
            detail={"message": "Sessão inválida ou expirada."},
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthenticatedUser(
        username=stored_user["username"].strip(),
        access_level=stored_user["access_level"],
        must_change_password=stored_user.get("must_change_password", True),
        auth_version=stored_user.get("auth_version", 0),
    )


def get_current_user(
    user: AuthenticatedUser = Depends(get_authenticated_user),
) -> AuthenticatedUser:
    if user.must_change_password:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "password_change_required",
                "message": "Altere sua senha antes de continuar.",
            },
        )
    return user


def _encode_segment(value: dict) -> str:
    return _encode_bytes(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _encode_bytes(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode_segment(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _decode_json_segment(value: str) -> dict:
    decoded = json.loads(_decode_segment(value).decode("utf-8"))
    if not isinstance(decoded, dict):
        raise ValueError("Invalid token segment")
    return decoded
