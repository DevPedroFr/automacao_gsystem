"""
Chamada à Claude API (Messages) para pesquisar o dono/diretor e o telefone de UMA empresa.

Configuração barata e validada (prompt v3):
- modelo Claude Haiku 5.5 com effort "high";
- só as ferramentas de servidor web_search e web_fetch, com limite de uso;
- 1 empresa por chamada.
"""
import asyncio
import json
import logging
import os
import random
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.services.director_search.prompt import build_system_prompt

logger = logging.getLogger(__name__)

API_URL = "https://api.anthropic.com/v1/messages"
MAX_FETCHES = 4
MAX_TOKENS = 20000
FETCH_MAX_CONTENT_TOKENS = 15000
MAX_PAUSE_CONTINUATIONS = 6
MAX_HTTP_ATTEMPTS = 5
RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}
REQUEST_TIMEOUT = httpx.Timeout(connect=20.0, read=600.0, write=60.0, pool=60.0)


def _price(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


# Preços em US$ — Claude Haiku 5.5 (prompts até 100 mil tokens) e web search.
# Podem ser ajustados por variável de ambiente sem mexer no código.
PRICE_INPUT_PER_MTOK = _price("DIRECTOR_PRICE_INPUT_PER_MTOK", 0.10)
PRICE_OUTPUT_PER_MTOK = _price("DIRECTOR_PRICE_OUTPUT_PER_MTOK", 0.50)
PRICE_CACHE_READ_PER_MTOK = _price("DIRECTOR_PRICE_CACHE_READ_PER_MTOK", 0.01)
PRICE_CACHE_WRITE_PER_MTOK = _price("DIRECTOR_PRICE_CACHE_WRITE_PER_MTOK", 0.125)
PRICE_PER_WEB_SEARCH = _price("DIRECTOR_PRICE_PER_WEB_SEARCH", 0.01)

EMPTY = "—"


class ClaudeAPIError(Exception):
    """Erro definitivo da API (não adianta repetir a chamada)."""

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


def is_configured() -> bool:
    return bool((settings.ANTHROPIC_API_KEY or "").strip())


def build_user_message(lead: dict, previous: Optional[dict] = None) -> str:
    lines = [
        f"Empresa: {lead.get('nome') or ''}",
        f"Endereço: {lead.get('endereco') or EMPTY}",
    ]
    if lead.get("telefone"):
        lines.append(f"Telefone (Google Maps): {lead['telefone']}")
    if lead.get("site"):
        lines.append(f"Site (Google Maps): {lead['site']}")
    if previous:
        lines.append("Tentativa anterior: " + json.dumps(previous, ensure_ascii=False))
    return "\n".join(lines)


def build_tools(max_searches: int) -> list[dict]:
    return [
        {
            "type": "web_search_20250305",
            "name": "web_search",
            "max_uses": max_searches,
            "user_location": {"type": "approximate", "country": "BR"},
        },
        {
            "type": "web_fetch_20250910",
            "name": "web_fetch",
            "max_uses": MAX_FETCHES,
            "max_content_tokens": FETCH_MAX_CONTENT_TOKENS,
        },
    ]


def extract_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("A resposta não trouxe JSON.")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("O JSON da resposta não é um objeto.")
    return data


def normalize_result(data: dict) -> dict:
    for key in ("diretor_planilha", "telefone_planilha"):
        value = data.get(key)
        data[key] = str(value).strip() if value not in (None, "") else EMPTY
    return data


def empty_usage() -> dict:
    return {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "web_search_requests": 0,
        "web_fetch_requests": 0,
    }


def add_usage(total: dict, usage: Optional[dict]) -> dict:
    usage = usage or {}
    for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        total[key] = total.get(key, 0) + int(usage.get(key) or 0)
    server = usage.get("server_tool_use") or {}
    for key in ("web_search_requests", "web_fetch_requests"):
        total[key] = total.get(key, 0) + int(server.get(key) or usage.get(key) or 0)
    return total


def estimate_cost(usage: dict) -> float:
    cost = (
        usage.get("input_tokens", 0) * PRICE_INPUT_PER_MTOK
        + usage.get("output_tokens", 0) * PRICE_OUTPUT_PER_MTOK
        + usage.get("cache_read_input_tokens", 0) * PRICE_CACHE_READ_PER_MTOK
        + usage.get("cache_creation_input_tokens", 0) * PRICE_CACHE_WRITE_PER_MTOK
    ) / 1_000_000
    cost += usage.get("web_search_requests", 0) * PRICE_PER_WEB_SEARCH
    return round(cost, 6)


def _api_error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
        message = (body.get("error") or {}).get("message") or response.text
    except ValueError:
        message = response.text
    return f"Claude API {response.status_code}: {message[:300]}"


async def _post(client: httpx.AsyncClient, payload: dict) -> dict:
    headers = {
        "x-api-key": (settings.ANTHROPIC_API_KEY or "").strip(),
        "anthropic-version": settings.ANTHROPIC_API_VERSION,
        "content-type": "application/json",
    }
    last_error = "erro desconhecido"
    for attempt in range(1, MAX_HTTP_ATTEMPTS + 1):
        try:
            response = await client.post(API_URL, json=payload, headers=headers, timeout=REQUEST_TIMEOUT)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = f"falha de conexão com a Claude API: {exc.__class__.__name__}"
            response = None
        if response is not None:
            if response.status_code == 200:
                return response.json()
            last_error = _api_error_message(response)
            if response.status_code not in RETRYABLE_STATUS:
                raise ClaudeAPIError(last_error, response.status_code)
        if attempt == MAX_HTTP_ATTEMPTS:
            break
        retry_after = None
        if response is not None:
            try:
                retry_after = float(response.headers.get("retry-after", ""))
            except ValueError:
                retry_after = None
        wait = retry_after if retry_after is not None else min(60.0, 2 ** attempt + random.random() * 2)
        logger.warning("Claude API: tentativa %s falhou (%s). Nova tentativa em %.0fs.", attempt, last_error, wait)
        await asyncio.sleep(wait)
    raise ClaudeAPIError(last_error)


def _text_of(content: list[dict]) -> str:
    return "".join(block.get("text", "") for block in content if block.get("type") == "text")


async def research_lead(
    client: httpx.AsyncClient,
    lead: dict,
    max_searches: int,
    previous: Optional[dict] = None,
) -> dict[str, Any]:
    """Pesquisa uma empresa e devolve {dados, usage, cost_usd}."""
    payload: dict[str, Any] = {
        "model": settings.ANTHROPIC_MODEL,
        "max_tokens": MAX_TOKENS,
        "system": build_system_prompt(max_searches, MAX_FETCHES),
        "tools": build_tools(max_searches),
        "output_config": {"effort": "high"},
        "messages": [{"role": "user", "content": build_user_message(lead, previous)}],
    }
    usage = empty_usage()

    data = await _post(client, payload)
    add_usage(usage, data.get("usage"))
    continuations = 0
    # Com várias buscas a API pode pausar o turno; devolvemos a resposta para ela continuar.
    while data.get("stop_reason") == "pause_turn" and continuations < MAX_PAUSE_CONTINUATIONS:
        payload["messages"].append({"role": "assistant", "content": data.get("content") or []})
        data = await _post(client, payload)
        add_usage(usage, data.get("usage"))
        continuations += 1

    content = data.get("content") or []
    try:
        result = extract_json(_text_of(content))
    except ValueError:
        # Uma tentativa curta de recuperar só o JSON, sem novas buscas.
        payload["messages"].append({"role": "assistant", "content": content})
        payload["messages"].append({
            "role": "user",
            "content": "Não faça novas buscas. Responda agora só com o JSON final, no formato pedido.",
        })
        data = await _post(client, payload)
        add_usage(usage, data.get("usage"))
        try:
            result = extract_json(_text_of(data.get("content") or []))
        except ValueError as exc:
            raise ClaudeAPIError(f"Resposta sem JSON válido (stop_reason={data.get('stop_reason')}).") from exc

    return {
        "dados": normalize_result(result),
        "usage": usage,
        "cost_usd": estimate_cost(usage),
    }
