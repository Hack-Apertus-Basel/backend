"""Check a supplier against Zefix, the Swiss central business name index (company register).

By default it asks the public Zefix search that www.zefix.ch itself uses (no login). With
ZEFIX_USER and ZEFIX_PASSWORD in .env it uses the official ZefixPublicREST API instead.
Set ZEFIX_ENABLED=false to never call Zefix (status "not_configured").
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
PUBLIC = os.environ.get("ZEFIX_PUBLIC_URL", "https://www.zefix.ch/ZefixREST/api/v1")
TTL = 30 * 24 * 3600
ACTIVE = ("ACTIVE", "EXISTIEREND", "EXISTING")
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
        "uid": fmt_uid(d) if d else (raw.get("uid") or "").strip() or None,
        "legal_form": (lf_name.get("en") or lf_name.get("de"))
        if isinstance(lf_name, dict)
        else lf_name,
        "seat": raw.get("legalSeat"),
        "ehraid": raw.get("ehraid"),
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
    def official(self) -> bool:
        return bool(self.user and self.password)

    @property
    def configured(self) -> bool:
        return os.environ.get("ZEFIX_ENABLED", "true").lower() not in ("0", "false", "no")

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

    def _http(self, method: str, path: str, body: dict | None = None, public: bool = False):
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            # Some public endpoints refuse Python's default agent string.
            "User-Agent": "Mozilla/5.0 (compatible; Paytime invoice check)",
        }
        if not public:
            token = base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
            headers["Authorization"] = f"Basic {token}"
        req = urllib.request.Request(
            (PUBLIC if public else BASE) + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:  # Zefix answers 404 when nothing matches
                return None
            raise

    def _public_search(self, name: str) -> list[dict]:
        """The search behind www.zefix.ch: no login; 404 means no hit."""
        data = self._http(
            "POST",
            "/firm/search.json",
            {"name": name, "languageKey": "en", "maxEntries": 30, "activeOnly": False},
            public=True,
        )
        rows = data.get("list", []) if isinstance(data, dict) else data or []
        return [_company(r) for r in rows]

    def by_uid(self, digits: str, refresh: bool = False) -> list[dict]:
        if not self.official:  # the public search has no UID lookup
            return [], None

        def fetch():
            data = self._http("GET", f"/company/uid/CHE{digits}")
            rows = data if isinstance(data, list) else [data] if data else []
            return [_company(r) for r in rows]

        return self._get(f"uid:{digits}", fetch, refresh)

    def by_name(self, name: str, refresh: bool = False) -> list[dict]:
        def fetch():
            if not self.official:
                return self._public_search(name)[:30]
            data = self._http("POST", "/company/search", {"name": name, "activeOnly": False})
            return [_company(r) for r in (data or [])][:30]

        return self._get(f"name:{name_key(name)}", fetch, refresh)

    def check(self, name: str | None, uid: str | None, refresh: bool = False) -> dict:
        """Compare a supplier's name and UID with the register.

        status: verified | name_differs | uid_differs | uid_unknown | found_by_name | not_found | inactive |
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
                if (m.get("status") or "ACTIVE").upper() not in ACTIVE:
                    out["status"] = "inactive"
                return out
            if name:
                rows, at = self.by_name(name, refresh)
                out["checked_at"] = at
                same_uid = [r for r in rows if digits and uid_digits(r.get("uid")) == digits]
                exact = [r for r in rows if name_key(r["name"]) == name_key(name)]
                out["candidates"] = [
                    {k: v for k, v in r.items() if k != "ehraid"} for r in rows[:5]
                ]
                if same_uid:  # name search found the company and its UID matches
                    out["match"] = same_uid[0]
                    out["status"] = "verified" if exact else "name_differs"
                elif exact:
                    out["match"] = exact[0]
                    if not digits:
                        out["status"] = "found_by_name"
                    elif uid_digits(exact[0].get("uid")):
                        out["status"] = "uid_differs"  # same company name, another UID
                    else:
                        out["status"] = "uid_unknown"
                else:
                    out["status"] = "uid_unknown" if digits else "not_found"
                m = out["match"]
                if m and (m.get("status") or "ACTIVE").upper() not in ACTIVE:
                    out["status"] = "inactive"
            return out
        except LookupError:
            out["status"] = "not_configured"
            return out
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            out["status"] = "unreachable"
            out["error"] = str(exc)[:200]
            return out
