import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.auth import (
    ChangePasswordRequest,
    LoginRequest,
    ResetPasswordRequest,
    change_password,
    list_users,
    login,
    reset_user_password,
)
from app.core.access import require_superadmin
from app.core.auth import (
    AuthenticatedUser,
    allowed_tenants,
    create_access_token,
    decode_access_token,
    get_authenticated_user,
    get_current_user,
    hash_password,
    load_users,
    verify_password,
)
from app.core.config import settings
from app.db.database import Base


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        database_path = Path(self.temp_dir.name) / "auth.sqlite"
        self.engine = create_engine(f"sqlite:///{database_path}")
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        session_factory = sessionmaker(bind=self.engine)
        session_local_patcher = patch("app.core.auth.SessionLocal", session_factory)
        session_local_patcher.start()
        self.addCleanup(session_local_patcher.stop)

    def test_password_hash_and_login_issue_access_level_token(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            users_file = Path(temp_dir) / "users.json"
            users_file.write_text(json.dumps([{
                "username": "spy-user",
                "password_hash": hash_password("strong-test-password"),
                "access_level": "spy_car",
            }]), encoding="utf-8")

            with (
                patch("app.core.auth.USERS_FILE", users_file),
                patch.object(settings, "AUTH_SECRET", "test-signing-secret"),
            ):
                result = login(LoginRequest(username="SPY-USER", password="strong-test-password"))
                user = decode_access_token(result["access_token"])
                with self.assertRaises(HTTPException) as error:
                    get_current_user(user)

            self.assertEqual(user, AuthenticatedUser("spy-user", "spy_car", True, 0))
        self.assertEqual(result["user"]["access_level"], "spy_car")
        self.assertTrue(result["user"]["must_change_password"])
        self.assertEqual(error.exception.status_code, 403)

    def test_invalid_password_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            users_file = Path(temp_dir) / "users.json"
            users_file.write_text(json.dumps([{
                "username": "spy-user",
                "password_hash": hash_password("correct-password"),
                "access_level": "spy_car",
            }]), encoding="utf-8")

            with (
                patch("app.core.auth.USERS_FILE", users_file),
                patch.object(settings, "AUTH_SECRET", "test-signing-secret"),
            ):
                with self.assertRaises(HTTPException) as error:
                    login(LoginRequest(username="spy-user", password="wrong-password"))

        self.assertEqual(error.exception.status_code, 401)

    def test_tampered_token_is_rejected(self):
        with patch.object(settings, "AUTH_SECRET", "test-signing-secret"):
            token = create_access_token("director", "diretoria")
            header, payload, signature = token.split(".")
            replacement = "A" if signature[0] != "A" else "B"
            with self.assertRaises(HTTPException) as error:
                decode_access_token(f"{header}.{payload}.{replacement}{signature[1:]}")

        self.assertEqual(error.exception.status_code, 401)

    def test_directoria_can_access_both_tenants(self):
        self.assertEqual(
            allowed_tenants(AuthenticatedUser("director", "diretoria")),
            ("spy_car", "g_system"),
        )

    def test_password_change_removes_forced_flag_and_increments_auth_version(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            users_file = Path(temp_dir) / "users.json"
            users_file.write_text(json.dumps([{
                "username": "spy-user",
                "password_hash": hash_password("current-password"),
                "access_level": "spy_car",
            }]), encoding="utf-8")

            with (
                patch("app.core.auth.USERS_FILE", users_file),
                patch.object(settings, "AUTH_SECRET", "test-signing-secret"),
            ):
                result = login(LoginRequest(username="spy-user", password="current-password"))
                old_credentials_user = decode_access_token(result["access_token"])
                updated = change_password(
                    ChangePasswordRequest(
                        current_password="current-password",
                        new_password="new-password-at-least-12",
                    ),
                    old_credentials_user,
                )
                refreshed_user = get_authenticated_user(
                    HTTPAuthorizationCredentials(
                        scheme="Bearer",
                        credentials=updated["access_token"],
                    )
                )
                with self.assertRaises(HTTPException) as error:
                    get_authenticated_user(
                        HTTPAuthorizationCredentials(
                            scheme="Bearer",
                            credentials=result["access_token"],
                        )
                    )
                stored_user = load_users()[0]
                new_login = login(
                    LoginRequest(username="spy-user", password="new-password-at-least-12")
                )
                with self.assertRaises(HTTPException) as temporary_password_error:
                    login(LoginRequest(username="spy-user", password="current-password"))
                authenticated = get_authenticated_user(
                    HTTPAuthorizationCredentials(
                        scheme="Bearer",
                        credentials=new_login["access_token"],
                    )
                )

        self.assertIn("Senha alterada", updated["data"]["message"])
        self.assertFalse(refreshed_user.must_change_password)
        self.assertEqual(refreshed_user.auth_version, 1)
        self.assertFalse(stored_user["must_change_password"])
        self.assertEqual(stored_user["auth_version"], 1)
        self.assertFalse(authenticated.must_change_password)
        self.assertEqual(error.exception.status_code, 401)
        self.assertEqual(temporary_password_error.exception.status_code, 401)

    def test_user_store_can_be_written_to_a_persistent_directory(self):
        from app.core.auth import save_users

        with tempfile.TemporaryDirectory() as temp_dir:
            users_file = Path(temp_dir) / "persistent" / "users.json"
            user = {
                "username": "spy-user",
                "password_hash": hash_password("permanent-password"),
                "access_level": "spy_car",
                "must_change_password": False,
                "auth_version": 1,
            }
            with patch("app.core.auth.USERS_FILE", users_file):
                save_users([user])
                persisted_user = load_users()[0]

        self.assertEqual(persisted_user, user)

    def test_password_change_survives_database_recreation_and_ignores_stale_json(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            users_file = Path(temp_dir) / "users.json"
            users_file.write_text(json.dumps([{
                "username": "spy-user",
                "password_hash": hash_password("old-password-from-image"),
                "access_level": "spy_car",
                "must_change_password": False,
                "auth_version": 0,
            }]), encoding="utf-8")
            database_path = Path(temp_dir) / "persistent-auth.sqlite"
            engine = create_engine(f"sqlite:///{database_path}")
            Base.metadata.create_all(engine)

            with (
                patch("app.core.auth.USERS_FILE", users_file),
                patch("app.core.auth.SessionLocal", sessionmaker(bind=engine)),
                patch.object(settings, "AUTH_SECRET", "test-signing-secret"),
            ):
                initial_login = login(
                    LoginRequest(username="spy-user", password="old-password-from-image")
                )
                changed = change_password(
                    ChangePasswordRequest(
                        current_password="old-password-from-image",
                        new_password="new-password-that-persists",
                    ),
                    decode_access_token(initial_login["access_token"]),
                )
            engine.dispose()

            rebuilt_engine = create_engine(f"sqlite:///{database_path}")
            Base.metadata.create_all(rebuilt_engine)
            try:
                with (
                    patch("app.core.auth.USERS_FILE", users_file),
                    patch("app.core.auth.SessionLocal", sessionmaker(bind=rebuilt_engine)),
                    patch.object(settings, "AUTH_SECRET", "test-signing-secret"),
                ):
                    new_login = login(
                        LoginRequest(username="spy-user", password="new-password-that-persists")
                    )
                    with self.assertRaises(HTTPException) as error:
                        login(
                            LoginRequest(username="spy-user", password="old-password-from-image")
                        )
            finally:
                rebuilt_engine.dispose()

        self.assertIn("Senha alterada", changed["data"]["message"])
        self.assertTrue(new_login["access_token"])
        self.assertEqual(error.exception.status_code, 401)

    def test_superadmin_can_list_and_reset_without_exposing_password_hashes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            users_file = Path(temp_dir) / "users.json"
            users_file.write_text(json.dumps([
                {
                    "username": "superadmin",
                    "password_hash": hash_password("initial-superadmin-password"),
                    "access_level": "superadmin",
                    "must_change_password": False,
                    "auth_version": 0,
                },
                {
                    "username": "spy-user",
                    "password_hash": hash_password("old-user-password"),
                    "access_level": "spy_car",
                },
            ]), encoding="utf-8")

            with (
                patch("app.core.auth.USERS_FILE", users_file),
                patch.object(settings, "AUTH_SECRET", "test-signing-secret"),
            ):
                accounts = list_users()["data"]
                old_token = create_access_token("spy-user", "spy_car")
                result = reset_user_password(
                    "spy-user",
                    ResetPasswordRequest(temporary_password="temporary-password-12"),
                )
                spy_user = next(user for user in load_users() if user["username"] == "spy-user")
                with self.assertRaises(HTTPException) as error:
                    get_authenticated_user(
                        HTTPAuthorizationCredentials(scheme="Bearer", credentials=old_token)
                    )

        self.assertNotIn("password_hash", accounts[0])
        self.assertEqual(result["data"]["message"], "Senha temporária definida. O usuário deverá trocá-la ao entrar.")
        self.assertTrue(verify_password("temporary-password-12", spy_user["password_hash"]))
        self.assertTrue(spy_user["must_change_password"])
        self.assertEqual(spy_user["auth_version"], 1)
        self.assertEqual(error.exception.status_code, 401)

    def test_superadmin_bootstrap_requires_environment_password_and_forces_rotation(self):
        from app.core.auth import ensure_superadmin

        with tempfile.TemporaryDirectory() as temp_dir:
            users_file = Path(temp_dir) / "users.json"
            users_file.write_text("[]", encoding="utf-8")

            with (
                patch("app.core.auth.USERS_FILE", users_file),
                patch.object(settings, "SUPERADMIN_INITIAL_PASSWORD", None),
            ):
                self.assertFalse(ensure_superadmin())
                self.assertTrue(ensure_superadmin("initial-superadmin-password"))
                account = load_users()[0]

        self.assertEqual(account["username"], "superadmin")
        self.assertEqual(account["access_level"], "superadmin")
        self.assertTrue(account["must_change_password"])
        self.assertTrue(verify_password("initial-superadmin-password", account["password_hash"]))

    def test_only_superadmin_can_manage_accounts(self):
        with self.assertRaises(HTTPException) as error:
            require_superadmin(AuthenticatedUser("director", "diretoria"))

        self.assertEqual(error.exception.status_code, 403)
        self.assertIsNone(require_superadmin(AuthenticatedUser("root", "superadmin")))


if __name__ == "__main__":
    unittest.main()
