from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from moviedb.errors import (
    ApiError,
    AuthExpired,
    AuthRequired,
    NotFound,
    RateLimited,
    SignatureRejected,
    TransportError,
)
from moviedb.models import ApiEnvelope, ClientConfig
from moviedb.signature import make_jdsignature

_AUTH_ACTIONS = {
    "JWTVerificationError",
    "Unauthorized",
    "LoginRequired",
    "TokenInvalid",
    "TokenExpired",
}


class JavdbClient:
    def __init__(
        self,
        config: ClientConfig | None = None,
        token: str | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
    ):
        self.config = config or ClientConfig()
        self.token = token
        self._client = httpx.Client(
            base_url=self.config.base_url.rstrip("/"),
            timeout=self.config.timeout,
            transport=transport,
            headers={"user-agent": self.config.user_agent},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> JavdbClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def set_token(self, token: str | None) -> None:
        self.token = token

    def public_params(self) -> dict[str, str]:
        c = self.config
        return {
            "platform": c.platform,
            "app_channel": c.app_channel,
            "app_version": c.app_version,
            "app_version_number": c.app_version_number,
            "system_version": c.system_version,
            "device_model": c.device_model,
            "device_name": c.device_name,
            "device_uuid": c.device_uuid,
        }

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        form: dict[str, Any] | None = None,
    ) -> ApiEnvelope:
        """HTTP call. GET uses query params; POST prefers form body (App style)."""
        from moviedb.backup_domains import (
            decrypt_backup_domains,
            get_active_api_domains,
            save_cached_domains,
        )

        public = self.public_params()
        headers = {
            "jdsignature": make_jdsignature(),
            "accept-language": self.config.accept_language,
            "user-agent": self.config.user_agent,
        }
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"

        method_u = method.upper()
        req_params: dict[str, Any] | None = None
        req_data: dict[str, Any] | None = None
        req_json = json

        if form is not None:
            # App login: public + form fields as application/x-www-form-urlencoded
            req_data = {**public}
            for k, v in form.items():
                if v is not None and v != "":
                    req_data[k] = v
            if params:
                for k, v in params.items():
                    if v is not None and v != "":
                        req_data[k] = v
        else:
            merged: dict[str, Any] = {**public}
            if params:
                for k, v in params.items():
                    if v is not None and v != "":
                        merged[k] = v
            req_params = merged

        # Build candidate domain list for failover (if no custom mock transport is injected)
        candidate_domains = [self.config.base_url.rstrip("/")]
        if getattr(self, "_transport", None) is None:
            for d in get_active_api_domains():
                norm = d.rstrip("/")
                if norm not in candidate_domains:
                    candidate_domains.append(norm)

        last_error: Exception | None = None

        for domain_idx, domain in enumerate(candidate_domains):
            if domain != self.config.base_url.rstrip("/"):
                self.config.base_url = domain
                self._client.base_url = httpx.URL(domain)

            try:
                resp = self._client.request(
                    method_u,
                    path,
                    params=req_params,
                    data=req_data,
                    json=req_json,
                    headers=headers,
                )
            except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPError) as e:
                last_error = TransportError(str(e))
                if domain_idx < len(candidate_domains) - 1:
                    continue
                raise last_error from e

            if resp.status_code in {502, 503, 504} and domain_idx < len(candidate_domains) - 1:
                last_error = TransportError(f"HTTP {resp.status_code} on {domain}")
                continue

            if resp.status_code == 404:
                raise NotFound(f"HTTP 404 {path}")
            if resp.status_code == 429:
                raise RateLimited(f"HTTP 429 {path}")

            try:
                body = resp.json()
            except ValueError as e:
                raise ApiError("InvalidJSON", resp.text[:200]) from e

            if not isinstance(body, dict) or "success" not in body:
                raise ApiError(
                    "InvalidEnvelope",
                    f"status={resp.status_code} body={str(body)[:200]}",
                )

            env = ApiEnvelope.model_validate(body)
            if env.ok:
                # If startup payload contains fresh backup_domains_data, cache it
                if (
                    isinstance(env.data, dict)
                    and "backup_domains_data" in env.data
                    and env.data["backup_domains_data"]
                ):
                    try:
                        dec = decrypt_backup_domains(env.data["backup_domains_data"])
                        save_cached_domains(dec)
                    except Exception:
                        pass
                return env

            action = env.action or ""
            message = env.message or ""
            lowered = f"{action} {message}".lower()

            if "jdsignature" in message.lower() or action in {
                "ParameterInvalid",
                "SignatureInvalid",
                "InvalidSignature",
            }:
                if "jdsignature" in message.lower() or "signature" in lowered:
                    raise SignatureRejected(f"{action}: {message}")

            if action in _AUTH_ACTIONS or "login" in lowered or "token" in lowered:
                if action in {"TokenExpired", "JWTVerificationError", "TokenInvalid"}:
                    raise AuthExpired(f"{action}: {message}")
                raise AuthRequired(f"{action}: {message}")

            if action in {"NotFound", "RecordNotFound"} or resp.status_code == 404:
                raise NotFound(f"{action}: {message}")

            if "rate" in lowered or "too many" in lowered:
                raise RateLimited(f"{action}: {message}")

            if action == "ParameterInvalid" and "jdsignature" in message.lower():
                raise SignatureRejected(f"{action}: {message}")

            raise ApiError(action, message)

        if last_error:
            raise last_error
        raise TransportError("All API domain candidates failed")

    def get(self, path: str, **kwargs: Any) -> ApiEnvelope:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> ApiEnvelope:
        return self.request("POST", path, **kwargs)

    def post_form(self, path: str, form: dict[str, Any]) -> ApiEnvelope:
        return self.request("POST", path, form=form)

    def startup(self) -> ApiEnvelope:
        return self.get("/api/v1/startup")

    def search(
        self,
        q: str,
        page: int = 1,
        *,
        type_: str | None = None,
        zone: str | None = None,
        sort: str | None = None,
        filter_by: str | None = None,
        limit: int | None = None,
    ) -> ApiEnvelope:
        from moviedb.filters import ZONES

        params: dict[str, Any] = {"q": q, "page": page}
        if type_:
            params["type"] = type_
        if zone and zone != "all":
            z = zone.strip().lower()
            if z in ZONES:
                params["movie_type"] = ZONES[z]
            elif z.isdigit():
                params["movie_type"] = int(z)
        if sort:
            params["movie_sort_by"] = sort
        if filter_by:
            params["movie_filter_by"] = filter_by
        if limit is not None:
            params["limit"] = limit
        return self.get("/api/v2/search", params=params)

    def movies_tags(
        self,
        *,
        filter_by: str,
        filter_by_tags: str = "",
        sort_by: str = "release",
        order_by: str = "desc",
        page: int = 1,
        limit: int = 20,
    ) -> ApiEnvelope:
        params: dict[str, Any] = {
            "filter_by": filter_by,
            "sort_by": sort_by,
            "order_by": order_by,
            "page": page,
            "limit": limit,
        }
        if filter_by_tags:
            params["filter_by_tags"] = filter_by_tags
        return self.get("/api/v1/movies/tags", params=params)

    def movies_top(
        self,
        *,
        year: int | str | None = None,
        page: int = 1,
        **extra: Any,
    ) -> ApiEnvelope:
        """GET /api/v1/movies/top.

        Year filter uses ``type=year&type_value=YYYY`` (plain ``year=`` is ignored by API).
        All-time: omit year, or pass ``all`` / empty.
        """
        params: dict[str, Any] = {"page": page, **extra}
        if year is not None and str(year) not in ("", "all"):
            # App contract: type=year, type_value=YYYY — not year=
            params.setdefault("type", "year")
            params.setdefault("type_value", str(year))
        return self.get("/api/v1/movies/top", params=params)

    def lists_simple(self, page: int = 1) -> ApiEnvelope:
        return self.get("/api/v1/lists/simple", params={"page": page})

    def collected_lists(
        self, page: int = 1, *, sort_by: str = "created"
    ) -> ApiEnvelope:
        # omitting sort_by makes the server return raw HTTP 500
        return self.get(
            "/api/v1/users/collected_lists",
            params={"page": page, "sort_by": sort_by},
        )

    def lists(
        self,
        page: int = 1,
        *,
        sort_by: str = "created",
    ) -> ApiEnvelope:
        # same as collected_lists: no sort_by → raw HTTP 500
        return self.get(
            "/api/v1/lists", params={"page": page, "sort_by": sort_by}
        )

    def list_detail(self, list_id: str) -> ApiEnvelope:
        return self.get(f"/api/v1/lists/{list_id}")

    def lists_related(self, movie_id: str) -> ApiEnvelope:
        return self.get(
            "/api/v1/lists/related", params={"movie_id": movie_id}
        )

    def create_list(self, name: str) -> ApiEnvelope:
        return self.post_form("/api/v1/lists", form={"name": name})

    def list_movie_action(
        self, list_id: str, movie_id: str, name: str
    ) -> ApiEnvelope:
        """name: add | remove"""
        return self.post_form(
            f"/api/v1/lists/{list_id}/movie_actions",
            form={"movie_id": movie_id, "name": name},
        )

    def actor_collect_action(self, actor_id: str, name: str) -> ApiEnvelope:
        """name: collect | uncollect"""
        return self.post_form(
            f"/api/v1/actors/{actor_id}/collect_actions",
            form={"name": name},
        )

    def post_review(
        self,
        movie_id: str,
        status: str,
        *,
        score: int | float | None = None,
        content: str | None = None,
    ) -> ApiEnvelope:
        form: dict[str, Any] = {"status": status}
        if score is not None:
            form["score"] = score
        if content is not None:
            form["content"] = content
        return self.post_form(f"/api/v1/movies/{movie_id}/reviews", form=form)

    def delete_review(self, movie_id: str, review_id: str | int) -> ApiEnvelope:
        return self.request(
            "DELETE", f"/api/v1/movies/{movie_id}/reviews/{review_id}"
        )

    def download_image(self, url: str, dest: str | Path) -> int:
        from moviedb.media import download_image as _download_image

        def fetch(u: str) -> bytes:
            try:
                r = self._client.get(
                    u,
                    headers={
                        "user-agent": self.config.user_agent,
                        "accept-language": self.config.accept_language,
                    },
                )
            except httpx.HTTPError as e:
                raise TransportError(str(e)) from e
            if r.status_code >= 400:
                raise TransportError(f"HTTP {r.status_code} {u[:80]}")
            return r.content

        return _download_image(url, dest, fetch)

    def movie(self, movie_id: str) -> ApiEnvelope:
        return self.get(f"/api/v4/movies/{movie_id}")

    def magnets(self, movie_id: str) -> ApiEnvelope:
        return self.get(f"/api/v1/movies/{movie_id}/magnets")

    def play(self, movie_id: str, source_id: int | str) -> ApiEnvelope:
        """Online play URL; requires JWT + VIP. source_id from movie.play_sources[].id."""
        return self.get(
            f"/api/v1/movies/{movie_id}/play",
            params={"source_id": source_id},
        )

    def resume_play(
        self, movie_id: str, source_id: int | str | None = None
    ) -> ApiEnvelope:
        """Resume/offline play. Errors may be plain text (not JSON) — may raise ApiError."""
        params: dict[str, Any] = {}
        if source_id is not None:
            params["source_id"] = source_id
        return self.get(f"/api/v1/movies/{movie_id}/resume_play", params=params or None)

    def search_magnet(self, q: str, page: int = 1) -> ApiEnvelope:
        return self.get("/api/v1/search_magnet", params={"q": q, "page": page})

    def magnet_apps(self) -> ApiEnvelope:
        return self.get("/api/v1/magnet_apps")

    def reviews(self, movie_id: str, page: int = 1) -> ApiEnvelope:
        return self.get(
            f"/api/v1/movies/{movie_id}/reviews", params={"page": page}
        )

    def actor(self, actor_id: str) -> ApiEnvelope:
        return self.get(f"/api/v1/actors/{actor_id}")

    def rankings(
        self,
        type_: str = "censored",
        period: str = "daily",
        **params: Any,
    ) -> ApiEnvelope:
        q = {"type": type_, "period": period, **params}
        return self.get("/api/v1/rankings", params=q)

    def ranking_actors(self, period: str = "daily") -> ApiEnvelope:
        """period: daily|weekly|monthly (also accepts day|week|month)."""
        p = {
            "day": "daily",
            "week": "weekly",
            "month": "monthly",
        }.get(period, period)
        return self.get("/api/v1/rankings/actors", params={"type": p})

    def ranking_playback(
        self,
        period: str = "daily",
        *,
        filter_by: str = "all",
    ) -> ApiEnvelope:
        return self.get(
            "/api/v1/rankings/playback",
            params={"filter_by": filter_by, "period": period},
        )

    def review_movies(
        self,
        status: str = "want_watch",
        page: int = 1,
    ) -> ApiEnvelope:
        """User review list. status: want_watch|watched|want|reviewed."""
        return self.get(
            "/api/v2/users/review_movies",
            params={"status": status, "page": page},
        )

    def recent_viewed(self, page: int = 1) -> ApiEnvelope:
        return self.get(
            "/api/v1/users/recent_viewed", params={"page": page}
        )

    def tags(self, type_: str | int = 0, **params: Any) -> ApiEnvelope:
        q = {"type": str(type_), **params}
        return self.get("/api/v2/tags", params=q)

    def collected_actors(self, page: int = 1) -> ApiEnvelope:
        return self.get("/api/v1/users/collected_actors", params={"page": page})

    def download_preview(
        self,
        movie_id: str,
        dest: str | Path,
        *,
        max_segments: int | None = None,
    ) -> int:
        """Download free preview HLS for movie_id to dest (.ts).

        Uses detail ``preview_video_url`` (server-signed). Returns bytes written.
        """
        from moviedb.media import download_hls

        env = self.movie(movie_id)
        movie = (env.data or {}).get("movie") or {}
        url = movie.get("preview_video_url")
        if not url:
            raise ApiError("NoPreview", f"movie {movie_id} has no preview_video_url")

        def fetch(u: str) -> bytes:
            try:
                r = self._client.get(
                    u,
                    headers={
                        "user-agent": self.config.user_agent,
                        "accept-language": self.config.accept_language,
                    },
                )
            except httpx.HTTPError as e:
                raise TransportError(str(e)) from e
            if r.status_code >= 400:
                raise TransportError(f"HTTP {r.status_code} {u[:80]}")
            return r.content

        return download_hls(url, dest, fetch, max_segments=max_segments)
