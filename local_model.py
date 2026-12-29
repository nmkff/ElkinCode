import logging
import os
import uuid
import time
import requests

log = logging.getLogger(__name__)

GIGACHAT_AUTH_KEY = os.getenv(
    "GIGACHAT_AUTH_KEY",
    "=="
)
GIGACHAT_SCOPE = "GIGACHAT_API_PERS"
GIGACHAT_MODEL = "GigaChat"

TOKEN_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
API_URL   = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"

_access_token    = None
_token_expires   = 0


def _get_token() -> str:
    global _access_token, _token_expires

    if _access_token and time.time() < _token_expires - 60:
        return _access_token

    log.info("Получаю новый GigaChat Access token...")
    response = requests.post(
        TOKEN_URL,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "RqUID": str(uuid.uuid4()),
            "Authorization": f"Basic {GIGACHAT_AUTH_KEY}",
        },
        data={"scope": GIGACHAT_SCOPE},
        verify=False,
        timeout=15,
    )
    response.raise_for_status()
    data = response.json()
    _access_token  = data["access_token"]
    _token_expires = data.get("expires_at", 0) / 1000
    log.info("GigaChat токен получен ✓")
    return _access_token


def load_model():
    _get_token()
    log.info("GigaChat API готов ✓ (модель: %s)", GIGACHAT_MODEL)


def generate(prompt: str, max_new_tokens: int = 300, temperature: float = 0.7) -> str:
    try:
        token = _get_token()
        response = requests.post(
            API_URL,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
            json={
                "model": GIGACHAT_MODEL,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "Ты — карьерный консультант"
                            "Отвечай кратко, по делу, на русском языке. "
                            "Без лишних вступлений и воды. "
                            "Максимум 3–4 предложения если не указано иное."
                        ),
                    },
                    {
                        "role": "user",
                        "content": prompt,
                    },
                ],
                "max_tokens": max_new_tokens,
                "temperature": temperature,
            },
            verify=False,
            timeout=30,
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        log.error("Ошибка GigaChat API: %s", repr(e))
        return f"Ошибка: {repr(e)}"
