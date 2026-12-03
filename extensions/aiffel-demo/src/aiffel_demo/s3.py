"""Client S3 minimal (PUT d'un objet), signature AWS SigV4, adressage par chemin.

Suffit pour l'export du journal vers un stockage compatible S3 (QNAP QuObjects, MinIO, AWS)
sans dépendance de plus. Les clés ne figurent ni dans les journaux ni dans les erreurs.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

import httpx

EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


class S3Error(Exception):
    pass


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def sign_v4(
    *,
    method: str,
    host: str,
    path: str,
    query: str,
    headers: dict[str, str],
    payload_sha256: str,
    access_key: str,
    secret_key: str,
    region: str,
    amz_date: str,
    service: str = "s3",
) -> str:
    """En-tête ``Authorization`` ; ``headers`` sans ``host`` (ajouté ici), noms en minuscules."""
    signed = {**{k.lower(): v.strip() for k, v in headers.items()}, "host": host}
    names = sorted(signed)
    canonical = "\n".join(
        [
            method,
            path,
            query,
            "".join(f"{n}:{signed[n]}\n" for n in names),
            ";".join(names),
            payload_sha256,
        ]
    )
    day = amz_date[:8]
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()]
    )
    key = _hmac(
        _hmac(_hmac(_hmac(f"AWS4{secret_key}".encode(), day), region), service), "aws4_request"
    )
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    return (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
        f"SignedHeaders={';'.join(names)}, Signature={signature}"
    )


class S3Client:
    def __init__(
        self,
        http: httpx.AsyncClient,
        endpoint: str,
        bucket: str,
        access_key: str,
        secret_key: str,
        region: str = "us-east-1",
    ) -> None:
        self._http = http
        parts = urlsplit(endpoint.rstrip("/"))
        if parts.scheme not in ("https", "http") or not parts.netloc:
            raise S3Error("Adresse S3 invalide")
        self._base = f"{parts.scheme}://{parts.netloc}{parts.path}"
        self._host = parts.netloc
        self._prefix_path = parts.path
        self.bucket = bucket
        self._access, self._secret, self._region = access_key, secret_key, region

    async def _request(
        self, method: str, key: str, data: bytes = b"", content_type: str | None = None
    ) -> httpx.Response:
        path = f"{self._prefix_path}/{quote(self.bucket)}"
        if key:
            path += f"/{quote(key, safe='/')}"
        sha = hashlib.sha256(data).hexdigest()
        amz_date = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        headers = {"x-amz-content-sha256": sha, "x-amz-date": amz_date}
        if content_type:
            headers["content-type"] = content_type
        headers["authorization"] = sign_v4(
            method=method,
            host=self._host,
            path=path,
            query="",
            headers=headers,
            payload_sha256=sha,
            access_key=self._access,
            secret_key=self._secret,
            region=self._region,
            amz_date=amz_date,
        )
        try:
            return await self._http.request(
                method,
                f"{self._base.removesuffix(self._prefix_path)}{path}",
                content=data or None,
                headers=headers,
                timeout=120.0,
            )
        except httpx.HTTPError as exc:
            raise S3Error(f"Stockage S3 injoignable ({type(exc).__name__})") from None

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        response = await self._request("PUT", key, data, content_type)
        if response.status_code not in (200, 201):
            raise S3Error(f"Stockage S3 : HTTP {response.status_code}")

    async def get(self, key: str) -> bytes:
        response = await self._request("GET", key)
        if response.status_code != 200:
            raise S3Error(f"Stockage S3 : HTTP {response.status_code}")
        return response.content

    async def create_bucket(self) -> None:
        """Pour les tests et une installation locale (MinIO)."""
        response = await self._request("PUT", "")
        if response.status_code not in (200, 409):
            raise S3Error(f"Stockage S3 : HTTP {response.status_code}")
