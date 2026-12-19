"""Cliente do LanguageTool local (só loopback; texto nunca sai do PC)."""

from __future__ import annotations

import ipaddress
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, build_opener

LANGUAGE = "pt-BR"
REQUEST_TIMEOUT = 5


def languagetool_url() -> str:
    return os.environ.get("BETTY_LANGUAGETOOL_URL", "http://127.0.0.1:8081/v2/check")


@dataclass(frozen=True)
class Correction:
    start: int
    end: int
    incorrect: str
    replacement: str
    comment: str


def _python_index_for_utf16(text: str, offset: int) -> int:
    """Converte offsets UTF-16 do LanguageTool para índices Python."""
    consumed = 0
    for index, character in enumerate(text):
        if consumed >= offset:
            return index
        consumed += 2 if ord(character) > 0xFFFF else 1
    return len(text)


def comment_for_match(match: Mapping[str, Any], incorrect: str, replacement: str) -> str:
    rule = match.get("rule", {})
    if not isinstance(rule, Mapping):
        rule = {}
    issue_type = str(rule.get("issueType", "")).lower()
    category_data = rule.get("category", {})
    if not isinstance(category_data, Mapping):
        category_data = {}
    category = str(category_data.get("id", "")).lower()
    if issue_type in {"misspelling", "typographical"} or category in {"typos", "misspelling"}:
        return (
            f"Mestre, “{incorrect}” está escrito incorretamente. "
            f"Betty sugere “{replacement}”."
        )
    return (
        "Mestre, esta construção parece ter um problema gramatical. "
        f"Betty sugere “{replacement}”."
    )


def corrections_from_response(response: Mapping[str, Any], text: str) -> list[Correction]:
    corrections = []
    for match in response.get("matches", []):
        if not isinstance(match, Mapping):
            continue
        replacements = match.get("replacements", [])
        if not isinstance(replacements, list) or not replacements:
            continue
        replacement_data = replacements[0]
        if not isinstance(replacement_data, Mapping):
            continue
        try:
            offset = int(match.get("offset", 0))
            length = int(match.get("length", 0))
        except (TypeError, ValueError):
            continue
        start = _python_index_for_utf16(text, offset)
        end = _python_index_for_utf16(text, offset + length)
        if start >= end or end > len(text):
            continue
        incorrect = text[start:end]
        replacement = str(replacement_data.get("value", ""))
        if not incorrect or not replacement or incorrect == replacement:
            continue
        corrections.append(
            Correction(start, end, incorrect, replacement,
                       comment_for_match(match, incorrect, replacement))
        )
    return corrections


def check_text(text: str) -> dict:
    url = languagetool_url()
    parsed_url = urlparse(url)
    try:
        is_loopback = (
            parsed_url.hostname is not None
            and ipaddress.ip_address(parsed_url.hostname).is_loopback
        )
    except ValueError:
        is_loopback = False
    if parsed_url.scheme != "http" or not is_loopback:
        raise ValueError(
            "O LanguageTool deve usar um endereço HTTP local; "
            "o texto digitado não será enviado a um serviço remoto."
        )

    payload = urllib.parse.urlencode({"language": LANGUAGE, "text": text}).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )

    class RejectRedirects(HTTPRedirectHandler):
        def redirect_request(self, request, file, code, message, headers, url):
            return None

    try:
        opener = build_opener(RejectRedirects)
        with opener.open(request, timeout=REQUEST_TIMEOUT) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as error:
        raise ConnectionError(
            f"Não foi possível acessar o LanguageTool local em {url}: {error.reason}"
        ) from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"O LanguageTool local retornou uma resposta inválida: {error}") from error
    if not isinstance(result, dict) or not isinstance(result.get("matches"), list):
        raise ValueError("O LanguageTool local retornou uma resposta sem a lista de correções.")
    return result


def find_corrections(text: str) -> list[Correction]:
    return corrections_from_response(check_text(text), text)
