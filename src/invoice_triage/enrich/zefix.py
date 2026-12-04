"""Check a supplier against Zefix, the Swiss central business name index (company register).

Uses the official Zefix public REST API (https://www.zefix.admin.ch/ZefixPublicREST). It needs
credentials from the Federal Office of Justice: set ZEFIX_USER and ZEFIX_PASSWORD in .env.
Without them every check answers status "not_configured" and nothing leaves the machine.
Answers are cached in out/zefix_cache.json for 30 days, so a demo works offline once warmed.
Only the supplier's public name or UID is sent, never invoice content.
"""

import base64
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("ZEFIX_BASE_URL", "https://www.zefix.admin.ch/ZefixPublicREST/api/v1")
TTL = 30 * 24 * 3600
LEGAL_FORMS = (
    r"\b(ag|sa|sagl|gmbh|sarl|sàrl|srl|s\.?a\.?|s\.?p\.?a\.?|ltd|inc|kg|co|cie|& co|und|et|e)\b"
)


def name_key(name: str | None) -> str:
    """A name without accents, punctuation and legal form, for comparing spellings."""
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(LEGAL_FORMS, " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def uid_digits(uid: str | None) -> str | None:
    d = re.sub(r"\D", "", uid or "")
    return d if len(d) == 9 else None


def fmt_uid(digits: str) -> str:
    return f"CHE-{digits[0:3]}.{digits[3:6]}.{digits[6:9]}"


def _company(raw: dict) -> dict:
    """The fields we show, from one Zefix company record (tolerant to missing keys)."""
    lf = raw.get("legalForm") or {}
    lf_name = lf.get("name") or {}
    addr = raw.get("address") or {}
    d = uid_digits(raw.get("uid"))
    return {
        "name": raw.get("name"),
        "uid": fmt_uid(d) if d else raw.get("uid"),
        "legal_form": (lf_name.get("en") or lf_name.get("de"))
        if isinstance(lf_name, dict)
        else lf_name,
        "seat": raw.get("legalSeat"),
        "status": raw.get("status"),
        "address": " ".join(
            str(x)
            for x in (
                addr.get("street"),
                addr.get("houseNumber"),
                addr.get("swissZipCode"),
                addr.get("city"),
            )
            if x
        )
        or None,
    }


class Zefix:
    def __init__(self, cache_path: Path, user: str | None = None, password: str | None = None):
        self.cache_path = cache_path
        self.user = user if user is not None else os.environ.get("ZEFIX_USER")
        self.password = password if password is not None else os.environ.get("ZEFIX_PASSWORD")

    @property
    def configured(self) -> bool:
        return bool(self.user and self.password)

    def _cache(self) -> dict:
        if self.cache_path.exists():
            return json.loads(self.cache_path.read_text(encoding="utf-8"))
        return {}

    def _get(self, key: str, fetch, refresh: bool):
        cache = self._cache()
        hit = cache.get(key)
        if hit and not refresh and time.time() - hit["at"] < TTL:
            return hit["data"], hit["at"]
        if not self.configured:
            if hit:  # stale is better than nothing
                return hit["data"], hit["at"]
            raise LookupError("not_configured")
        data = fetch()
        cache[key] = {"at": time.time(), "data": data}
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        return data, cache[key]["at"]

    def _http(self, method: str, path: str, body: dict | None = None):
        token = base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
        req = urllib.request.Request(
            BASE + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": f"Basic {token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise

    def by_uid(self, digits: str, refresh: bool = False) -> list[dict]:
        def fetch():
            data = self._http("GET", f"/company/uid/CHE{digits}")
            rows = data if isinstance(data, list) else [data] if data else []
            return [_company(r) for r in rows]

        return self._get(f"uid:{digits}", fetch, refresh)

    def by_name(self, name: str, refresh: bool = False) -> list[dict]:
        def fetch():
            data = self._http("POST", "/company/search", {"name": name, "activeOnly": False})
            return [_company(r) for r in (data or [])][:10]

        return self._get(f"name:{name_key(name)}", fetch, refresh)

    def check(self, name: str | None, uid: str | None, refresh: bool = False) -> dict:
        """Compare a supplier's name and UID with the register.

        status: verified | name_differs | uid_unknown | found_by_name | not_found | inactive |
                not_configured | unreachable
        """
        digits = uid_digits(uid)
        out = {
            "status": "not_found",
            "query": {"name": name, "uid": uid},
            "match": None,
            "candidates": [],
            "checked_at": None,
        }
        try:
            rows, at = self.by_uid(digits, refresh) if digits else ([], None)
            out["checked_at"] = at
            if rows:
                m = rows[0]
                out["match"] = m
                same = name_key(m["name"]) == name_key(name) if name else False
                out["status"] = "verified" if same else "name_differs"
                if (m.get("status") or "ACTIVE").upper() not in ("ACTIVE", "EXISTIEREND"):
                    out["status"] = "inactive"
                return out
            if name:
                rows, at = self.by_name(name, refresh)
                out["checked_at"] = at
                exact = [r for r in rows if name_key(r["name"]) == name_key(name)]
                out["candidates"] = rows[:5]
                if exact:
                    out["match"] = exact[0]
                    out["status"] = "uid_unknown" if digits else "found_by_name"
                else:
                    out["status"] = "uid_unknown" if digits else "not_found"
            return out
        except LookupError:
            out["status"] = "not_configured"
            return out
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            out["status"] = "unreachable"
            out["error"] = str(exc)[:200]
            return out
