"""Клиенты GigaChat и Tooken. Тексты ключей не записываются в результаты."""
import getpass
import json
import os
import ssl
import socket
import time
import uuid
from pathlib import Path
from runpy import run_path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener


TOKEN_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT_URL = "https://api.giga.chat/v1/chat/completions"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_key(name="GIGACHAT_CREDENTIALS"):
    key = os.getenv(name)
    if not key:
        settings = Path(__file__).with_name("api_keys.py")
        if settings.is_file():
            # Читаем локальный файл без создания байткода с копией ключей.
            key = run_path(str(settings)).get("API_KEYS", {}).get(name)
    if not key:
        key = getpass.getpass("Вставьте {} и нажмите Enter (ввод скрыт): ".format(name))
    key = key.strip()
    if not key or not key.isascii() or any(c.isspace() for c in key):
        raise ValueError("Проверьте, что ключ {} скопирован целиком.".format(name))
    return key


class GigaChat:
    def __init__(self, cert_path, model, max_tokens=None, temperature=0.7):
        self.temperature = temperature
        self.expires = 0
        self.model = model
        self.max_tokens = max_tokens
        context = ssl.create_default_context()
        context.load_verify_locations(cafile=str(cert_path))
        self.http = build_opener(HTTPSHandler(context=context), NoRedirect())
        self.token = None

    def post(self, address, data, headers):
        request = Request(address, data=data, headers=dict(headers, Accept="application/json"))
        try:
            with self.http.open(request, timeout=75) as response:
                return json.load(response)
        except HTTPError as error:
            stage = "получении токена" if address == TOKEN_URL else "запросе к модели"
            hints = {400: "Проверьте параметры запроса.", 401: "Проверьте Authorization Key.",
                     402: "Проверьте остаток токенов в личном кабинете.",
                     403: "Проверьте доступ к модели в своём проекте.",
                     429: "Достигнут лимит запросов. Попробуйте позже."}
            raise RuntimeError("HTTP {} при {}. {}".format(
                error.code, stage, hints.get(error.code, "Проверьте доступность сервиса."))) from error
        except (URLError, TimeoutError) as error:
            raise RuntimeError("Не удалось подключиться к GigaChat: {}".format(error.reason if isinstance(error, URLError) else error)) from error

    def authorize(self, key):
        result = self.post(TOKEN_URL, b"scope=GIGACHAT_API_PERS", {
            "Content-Type": "application/x-www-form-urlencoded",
            "RqUID": str(uuid.uuid4()), "Authorization": "Basic " + key})
        self.token = result["access_token"]
        self.expires = result["expires_at"] / 1000
        self.credentials = key

    def judge(self, messages):
        if time.time() >= self.expires - 60:
            self.authorize(self.credentials)
        payload = {"model": self.model, "messages": messages, "temperature": self.temperature}
        if self.max_tokens is not None:
            payload["max_tokens"] = self.max_tokens
        response = self.post(CHAT_URL, json.dumps(payload).encode("utf-8"), {
            "Content-Type": "application/json", "Authorization": "Bearer " + self.token})
        choice = response["choices"][0]
        return {"model": response.get("model", self.model), "reply": choice["message"]["content"],
                "finish_reason": choice.get("finish_reason"), "usage": response.get("usage")}


class Tooken:
    def __init__(self, key, model, max_tokens=512, temperature=0.7):
        self.temperature = temperature
        self.key = key
        self.model = model
        self.max_tokens = max_tokens
        self.http = build_opener(NoRedirect())

    def request(self, path, payload=None):
        for attempt in range(5):
            try:
                return self.request_once(path, payload)
            except HTTPError as error:
                if error.code not in (429, 502, 503, 504):
                    raise
                if attempt == 4:
                    raise RuntimeError("Tooken HTTP {} после пяти попыток".format(error.code)) from error
                hint = error.headers.get("Retry-After", "")
                # Короткий Retry-After иногда повторяется сериями. Сохраняем нарастающую паузу.
                delay = max(5 * 2 ** attempt, int(hint) if hint.isdigit() else 0)
                error.close()
                time.sleep(max(1, delay))
            except (socket.timeout, TimeoutError):
                if attempt == 4:
                    raise
                time.sleep(5 * 2 ** attempt)

    def request_once(self, path, payload):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Authorization": "Bearer " + self.key, "Content-Type": "application/json",
                   "Accept": "application/json", "User-Agent": "MPR-1.5/1.0"}
        req = Request("https://tooken.club/v1/" + path, data=data, headers=headers)
        try:
            timeout = 240 if self.max_tokens > 512 else 90
            with self.http.open(req, timeout=timeout) as response:
                if payload and payload.get("stream") and "event-stream" in response.headers.get("Content-Type", ""):
                    return self.read_stream(response)
                return json.load(response)
        except HTTPError as exc:
            if exc.code in (429, 502, 503, 504):
                raise
            # Сохраняем только стандартный код, без тела ответа и секретов.
            code = None
            try:
                details = json.load(exc)
                if isinstance(details, dict) and isinstance(details.get("error"), dict):
                    code = details["error"].get("code")
            except (UnicodeError, ValueError):
                pass
            if code not in {"invalid_api_key", "insufficient_quota", "model_not_found",
                            "rate_limit_exceeded", "upstream_error", "upstream_timeout",
                            "invalid_request_error", "invalid_model"}:
                code = "проверьте доступ к модели в кабинете"
            raise RuntimeError("Tooken HTTP {} ({})".format(exc.code, code)) from exc
        except URLError as exc:
            raise RuntimeError("Соединение с Tooken: {}".format(exc.reason)) from exc

    @staticmethod
    def read_stream(response):
        parts, usage, finish, model, response_id = [], None, None, None, None
        for line in response:
            if not line.startswith(b"data:"):
                continue
            payload = line[5:].strip()
            if payload == b"[DONE]":
                break
            chunk = json.loads(payload.decode("utf-8"))
            if chunk.get("error"):
                raise RuntimeError("Tooken прервал передачу ответа")
            model = chunk.get("model") or model
            response_id = chunk.get("id") or response_id
            usage = chunk.get("usage") or usage
            for choice in chunk.get("choices", []):
                if choice.get("index", 0) == 0:
                    parts.append((choice.get("delta") or {}).get("content") or "")
                    finish = choice.get("finish_reason") or finish
        if not finish:
            raise RuntimeError("Tooken не подтвердил завершение ответа")
        return {"model": model, "id": response_id, "usage": usage, "choices": [
            {"message": {"content": "".join(parts)}, "finish_reason": finish}]}

    def judge(self, messages, stream=False):
        payload = {"model": self.model, "messages": messages, "temperature": self.temperature,
                   "max_tokens": self.max_tokens}
        if stream:
            payload.update(stream=True, stream_options={"include_usage": True})
        try:
            response = self.request("chat/completions", payload)
        except RuntimeError as error:
            # При тайм-ауте шлюза последняя возможность — получать длинный вывод по частям.
            if stream or not isinstance(error.__cause__, HTTPError) or error.__cause__.code != 524:
                raise
            return self.judge(messages, stream=True)
        choice = response["choices"][0]
        return {"model": response.get("model"), "reply": choice["message"].get("content"),
                "finish_reason": choice.get("finish_reason"), "usage": response.get("usage"),
                "response_id": response.get("id"), "transport": "stream" if stream else "json"}
