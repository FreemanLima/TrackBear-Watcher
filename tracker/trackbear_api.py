"""Thin REST client for the TrackBear API (https://trackbear.app/api/v1)."""

from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional, Tuple

import requests

from tracker import USER_AGENT


class TrackBearAPIError(RuntimeError):
    """Raised when a TrackBear API request fails."""


class TrackBearClient:
    def __init__(
        self,
        api_token: str,
        base_url: str = "https://trackbear.app/api/v1",
        timeout: int = 15,
    ) -> None:
        self.api_token = api_token.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_token}",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request(self, method: str, endpoint: str, json_body: Optional[dict] = None) -> dict | list:
        if not self.api_token:
            raise TrackBearAPIError("No TrackBear API token configured.")
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        try:
            resp = requests.request(
                method,
                url,
                headers=self._headers(),
                json=json_body,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise TrackBearAPIError(f"Network error: {exc}") from exc

        if resp.status_code == 401:
            raise TrackBearAPIError("Unauthorized (401): Check your TrackBear API token.")
        if resp.status_code == 403:
            raise TrackBearAPIError("Forbidden (403): Your token lacks permission for this action.")
        if not resp.ok:
            detail = resp.text[:300].strip()
            raise TrackBearAPIError(f"TrackBear API error ({resp.status_code}): {detail}")

        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError as exc:
            raise TrackBearAPIError(f"Invalid JSON response from TrackBear: {exc}") from exc

    def _unwrap_data(self, payload: dict | list) -> dict | list:
        if isinstance(payload, dict) and "data" in payload:
            return payload["data"]
        return payload

    def ping_token(self) -> Tuple[bool, str]:
        """Verify the configured API token."""
        try:
            result = self._request("GET", "/ping/api-token")
            data = self._unwrap_data(result)
            if isinstance(data, dict) and data.get("username"):
                return True, f"Connected as {data['username']}"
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
