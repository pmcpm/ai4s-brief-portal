"""Small HTTP wrapper with bounded retries and browser-like defaults."""
from __future__ import annotations

import time

import httpx

DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/140.0 Safari/537.36")


class FetchError(RuntimeError):
    pass


class Client:
    def __init__(self, timeout: float = 30.0, retries: int = 3):
        self.retries = retries
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout, connect=10.0),
            follow_redirects=True,
            headers={"User-Agent": DEFAULT_UA, "Accept-Language": "zh-CN,zh;q=0.9"},
        )

    def close(self) -> None:
        self._client.close()

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                response = self._client.request(method, url, **kwargs)
                if response.status_code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    time.sleep(1.0 * (2 ** attempt))
                    continue
                response.raise_for_status()
                return response
            except httpx.HTTPError as exc:
                last = exc
                if attempt < self.retries:
                    time.sleep(1.0 * (2 ** attempt))
        raise FetchError(f"{method} {url} 失败：{type(last).__name__}") from last

    def get_json(self, url: str, **kwargs) -> dict:
        response = self.request("GET", url, headers={"Accept": "application/json", **kwargs.pop("headers", {})}, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise FetchError(f"GET {url} 返回非 JSON（{response.headers.get('content-type', '')}）") from exc

    def post_json(self, url: str, payload: dict, **kwargs) -> dict:
        response = self.request("POST", url, json=payload,
                                headers={"Accept": "application/json", "Content-Type": "application/json",
                                         **kwargs.pop("headers", {})}, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise FetchError(f"POST {url} 返回非 JSON（{response.headers.get('content-type', '')}）") from exc

    def post_form(self, url: str, data: dict, **kwargs) -> dict:
        response = self.request("POST", url, data=data,
                                headers={"Accept": "application/json",
                                         "Content-Type": "application/x-www-form-urlencoded",
                                         **kwargs.pop("headers", {})}, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise FetchError(f"POST {url} 返回非 JSON（{response.headers.get('content-type', '')}）") from exc

    def get_text(self, url: str, **kwargs) -> str:
        response = self.request("GET", url, **kwargs)
        return response.text

    def get_response(self, url: str, **kwargs):
        return self.request("GET", url, **kwargs)
