import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .config import supabase_config
from .platform import betty_data_dir


class SupabaseError(RuntimeError):
    pass


class SupabaseAuthError(SupabaseError):
    pass


class SupabaseUnavailable(SupabaseError):
    pass


def device_id() -> str:
    path = betty_data_dir() / "device.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data.get("device_id"), str) and data["device_id"]:
            return data["device_id"]
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    identifier = str(uuid.uuid4())
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"device_id": identifier}), encoding="utf-8")
    os.replace(temporary, path)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return identifier


class SupabaseClient:
    def __init__(self, timeout: float = 15.0) -> None:
        self.timeout = timeout
        self._lock = threading.RLock()
        try:
            self.config = supabase_config()
        except ValueError as error:
            raise SupabaseError(str(error)) from error
        self.session_file = betty_data_dir() / "supabase-session.json"
        self.session = self._load_session()
        self._http = httpx.Client(timeout=httpx.Timeout(timeout))

    def _load_session(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.session_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None

    def _save_session(self, session: dict[str, Any] | None) -> None:
        if session is None:
            self.session_file.unlink(missing_ok=True)
            return
        temporary = self.session_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(session, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, self.session_file)
        try:
            self.session_file.chmod(0o600)
        except OSError:
            pass
        self.session = session

    def _headers(self, bearer: bool = True) -> dict[str, str]:
        headers = {
            "apikey": self.config.anon_key,
            "Content-Type": "application/json",
        }
        if bearer and isinstance(self.session, dict):
            token = self.session.get("access_token")
            if isinstance(token, str) and token:
                headers["Authorization"] = f"Bearer {token}"
        return headers

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        request_headers = self._headers()
        supplied_headers = kwargs.pop("headers", None)
        if isinstance(supplied_headers, dict):
            request_headers.update(supplied_headers)
        try:
            response = self._http.request(
                method,
                f"{self.config.url}{path}",
                headers=request_headers,
                **kwargs,
            )
        except httpx.TimeoutException as error:
            raise SupabaseUnavailable("O Supabase não respondeu dentro do tempo limite.") from error
        except httpx.HTTPError as error:
            raise SupabaseUnavailable("Não foi possível comunicar com o Supabase.") from error

        if response.status_code in {401, 403}:
            try:
                detail = response.json().get("msg") or response.json().get("message")
            except (json.JSONDecodeError, AttributeError):
                detail = None
            raise SupabaseAuthError(detail or "Autenticação inválida ou sessão expirada.")
        if response.status_code >= 400:
            raise SupabaseError(f"Erro do Supabase HTTP {response.status_code}.")
        return response

    def sign_up(self, email: str, password: str) -> dict[str, Any]:
        return self._auth_request("signup", {"email": email, "password": password})

    def sign_in(self, email: str, password: str) -> dict[str, Any]:
        return self._auth_request(
            "token?grant_type=password",
            {"email": email, "password": password},
        )

    def _auth_request(self, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._http.post(
                f"{self.config.url}/auth/v1/{operation}",
                headers={
                    "apikey": self.config.anon_key,
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self.timeout,
            )
        except httpx.TimeoutException as error:
            raise SupabaseUnavailable("O servidor de autenticação não respondeu.") from error
        except httpx.HTTPError as error:
            raise SupabaseUnavailable("Não foi possível acessar a autenticação.") from error
        if response.status_code >= 400:
            try:
                message = response.json().get("msg") or response.json().get("error_description")
            except (json.JSONDecodeError, AttributeError):
                message = None
            raise SupabaseAuthError(message or "Falha de autenticação.")
        data = response.json()
        if isinstance(data, dict) and data.get("access_token"):
            self._save_session(data)
        return data

    def refresh_session(self) -> dict[str, Any]:
        refresh_token = self.session.get("refresh_token") if self.session else None
        if not isinstance(refresh_token, str) or not refresh_token:
            raise SupabaseAuthError("Não há uma sessão para renovar.")
        data = self._auth_request(
            "token?grant_type=refresh_token",
            {"refresh_token": refresh_token},
        )
        return data

    def recover_session(self) -> dict[str, Any] | None:
        if not self.session:
            return None
        expires_at = self.session.get("expires_at")
        if isinstance(expires_at, (int, float)) and expires_at <= time.time() + 30:
            try:
                return self.refresh_session()
            except SupabaseAuthError:
                self.disconnect()
                return None
        return self.session

    def disconnect(self) -> None:
        if self.session:
            try:
                self._http.post(
                    f"{self.config.url}/auth/v1/logout",
                    headers=self._headers(),
                    timeout=self.timeout,
                )
            except httpx.HTTPError:
                pass
        self._save_session(None)

    def is_connected(self) -> bool:
        return isinstance(self.session, dict) and bool(self.session.get("access_token"))

    def account_email(self) -> str | None:
        if not isinstance(self.session, dict):
            return None
        user = self.session.get("user")
        if isinstance(user, dict):
            email = user.get("email")
            if isinstance(email, str) and email:
                return email
        email = self.session.get("email")
        return email if isinstance(email, str) and email else None

    def user_id(self) -> str | None:
        if not isinstance(self.session, dict):
            return None
        user = self.session.get("user")
        if isinstance(user, dict):
            identifier = user.get("id")
            if isinstance(identifier, str) and identifier:
                return identifier
        identifier = self.session.get("user_id")
        return identifier if isinstance(identifier, str) and identifier else None

    def internet_available(self) -> bool:
        host = urlparse(self.config.url).hostname
        if not host:
            return False
        try:
            response = self._http.get(f"{self.config.url}/auth/v1/health", timeout=min(3.0, self.timeout))
            return response.status_code < 500
        except httpx.HTTPError:
            return False

    def close(self) -> None:
        self._http.close()

    def rest_select(
        self,
        table: str,
        *,
        select: str = "*",
        params: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        response = self._request(
            "GET",
            f"/rest/v1/{table}",
            params={"select": select, **(params or {})},
        )
        data = response.json()
        if not isinstance(data, list):
            raise SupabaseError("Resposta inesperada do Supabase.")
        return data

    def rest_upsert(self, table: str, record: dict[str, Any]) -> dict[str, Any]:
        response = self._request(
            "POST",
            f"/rest/v1/{table}",
            params={"on_conflict": "id"},
            json=[record],
            headers={
                **self._headers(),
                "Prefer": "resolution=merge-duplicates,return=representation",
            },
        )
        data = response.json()
        if isinstance(data, list) and data:
            return data[0]
        return record

    def rest_delete(self, table: str, record_id: str) -> None:
        self._request(
            "PATCH",
            f"/rest/v1/{table}",
            params={"id": f"eq.{record_id}"},
            json={"deleted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
            headers={**self._headers(), "Prefer": "return=minimal"},
        )
