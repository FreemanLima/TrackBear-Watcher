"""Thin REST client for the TrackBear API (https://trackbear.app/api/v1)."""

from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional, Tuple

import requests

from tracker import USER_AGENT


class TrackBearAPIError(RuntimeError):
    """Raised when a TrackBear API request fails."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        is_read_timeout: bool = False,
        is_ambiguous: bool = False,
        retry_after: Optional[float] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.is_read_timeout = is_read_timeout
        self.is_ambiguous = is_ambiguous or is_read_timeout
        self.retry_after = retry_after
        self.is_permanent = status_code in (400, 401, 403)


class TrackBearClient:
    def __init__(
        self,
        api_token: str,
        base_url: str = "https://trackbear.app/api/v1",
        connect_timeout: float = 5.0,
        read_timeout: float = 15.0,
    ) -> None:
        self.api_token = api_token.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = (connect_timeout, read_timeout)

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_token}",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request(
        self,
        method: str,
        endpoint: str,
        *,
        json_body: Optional[dict] = None,
        params: Optional[dict] = None,
    ) -> dict | list:
        if not self.api_token:
            raise TrackBearAPIError("No TrackBear API token configured.", status_code=401)
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        try:
            resp = requests.request(
                method,
                url,
                headers=self._headers(),
                json=json_body,
                params=params,
                timeout=self.timeout,
            )
        except UnicodeEncodeError as exc:
            raise TrackBearAPIError(
                "This API key contains characters that aren't allowed.",
                status_code=401,
                is_ambiguous=False,
            ) from exc
        except requests.ConnectTimeout as exc:
            # Connection never opened, so safe to retry without GET /tally verification (R4)
            raise TrackBearAPIError(
                f"Connection timeout reaching TrackBear: {exc}",
                is_ambiguous=False,
            ) from exc
        except requests.ReadTimeout as exc:
            raise TrackBearAPIError(
                f"Read timeout waiting for TrackBear: {exc}",
                is_read_timeout=True,
                is_ambiguous=True,
            ) from exc
        except requests.RequestException as exc:
            # Dropped connection / reset after sending request may have succeeded server-side (R4)
            raise TrackBearAPIError(
                f"Network error: {exc}",
                is_ambiguous=True,
            ) from exc

        if resp.status_code == 401:
            raise TrackBearAPIError(
                "Unauthorized (401): Check your TrackBear API token.",
                status_code=401,
            )
        if resp.status_code == 403:
            raise TrackBearAPIError(
                "Forbidden (403): Your token lacks permission for this action.",
                status_code=403,
            )
        if resp.status_code == 429:
            retry_after: Optional[float] = None
            raw_ra = resp.headers.get("Retry-After")
            if raw_ra:
                try:
                    retry_after = float(raw_ra)
                except ValueError:
                    retry_after = None
            raise TrackBearAPIError(
                "Rate limited (429): Too many requests to TrackBear.",
                status_code=429,
                retry_after=retry_after,
            )
        if not resp.ok:
            detail = resp.text[:300].strip()
            # 5xx errors may still have persisted the tally server-side (R4)
            is_ambiguous = resp.status_code >= 500
            raise TrackBearAPIError(
                f"TrackBear API error ({resp.status_code}): {detail}",
                status_code=resp.status_code,
                is_ambiguous=is_ambiguous,
            )

        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError as exc:
            # S10: HTTP succeeded, so the tally may already be stored on TrackBear
            raise TrackBearAPIError(
                f"Invalid JSON response from TrackBear: {exc}",
                is_ambiguous=True,
            ) from exc

    @staticmethod
    def _unwrap_data(payload: dict | list) -> dict | list:
        if isinstance(payload, dict) and "data" in payload:
            return payload["data"]
        return payload

    def ping_token(self) -> Tuple[bool, str]:
        """Verify the configured API token (TrackBear responds with 'pong')."""
        try:
            self._request("GET", "/ping/api-token")
            return True, "Connected successfully."
        except TrackBearAPIError as exc:
            return False, str(exc)

    def list_projects(self) -> List[dict]:
        """Fetch user projects from TrackBear."""
        raw = self._unwrap_data(self._request("GET", "/project"))
        if isinstance(raw, list):
            return [
                {
                    "id": p.get("id"),
                    "title": p.get("title") or f"Project {p.get('id')}",
                    "phase": p.get("phase") or "",
                }
                for p in raw
                if p.get("id") is not None
            ]
        return []

    def list_tags(self) -> List[dict]:
        """Fetch user tags from TrackBear."""
        raw = self._unwrap_data(self._request("GET", "/tag"))
        if isinstance(raw, list):
            return [
                {"id": t.get("id"), "name": t.get("name") or ""}
                for t in raw
                if t.get("name")
            ]
        return []

    def list_tallies(self, *, work_id: Optional[int] = None, tally_date: Optional[str] = None) -> List[dict]:
        """Fetch tallies, optionally filtered by project or date (used for H3 duplicate checks)."""
        params: dict = {}
        if work_id is not None:
            params["workId"] = int(work_id)
        if tally_date:
            params["startDate"] = tally_date
            params["endDate"] = tally_date
        raw = self._unwrap_data(self._request("GET", "/tally", params=params or None))
        return raw if isinstance(raw, list) else []

    def create_tally(
        self,
        *,
        measure: str,
        count: int,
        work_id: int,
        tally_date: Optional[str] = None,
        note: str = "",
        tags: Optional[List[str]] = None,
        set_total: bool = False,
    ) -> dict:
        """Create a tally entry on TrackBear."""
        payload = {
            "date": tally_date or date.today().isoformat(),
            "measure": measure,
            "count": int(count),
            "workId": int(work_id),
            "setTotal": bool(set_total),
            "note": note or "",
            "tags": list(tags) if tags else [],
        }
        raw = self._unwrap_data(self._request("POST", "/tally", json_body=payload))
        return raw if isinstance(raw, dict) else {"result": raw}
