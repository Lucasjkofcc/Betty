import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import urllib.error
from pathlib import Path

from websockets.sync.client import connect


CONTACTS_FILE = Path("whatsapp_contacts.json")
CDP_PORT = 9222
_lock = threading.RLock()


class WhatsAppError(RuntimeError):
    pass


def _read_contacts() -> dict[str, str]:
    try:
        with CONTACTS_FILE.open("r", encoding="utf-8") as file:
            contacts = json.load(file)
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as error:
        raise WhatsAppError("O arquivo de contatos do WhatsApp está inválido.") from error
    except OSError as error:
        raise WhatsAppError("Não foi possível ler os contatos do WhatsApp.") from error
    if not isinstance(contacts, dict):
        raise WhatsAppError("O arquivo de contatos do WhatsApp está inválido.")
    return {
        name: phone
        for name, phone in contacts.items()
        if isinstance(name, str) and isinstance(phone, str)
    }


def _write_contacts(contacts: dict[str, str]) -> None:
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=CONTACTS_FILE.parent,
            prefix=f".{CONTACTS_FILE.name}.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary_path = Path(file.name)
            json.dump(contacts, file, ensure_ascii=False, indent=2)
            file.write("\n")
        temporary_path.replace(CONTACTS_FILE)
    except OSError as error:
        raise WhatsAppError("Não foi possível salvar os contatos do WhatsApp.") from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def add_contact(name: str, phone: str) -> dict:
    name = name.strip()
    digits = re.sub(r"\D", "", phone)
    if not name:
        raise WhatsAppError("Informe o nome do contato.")
    if len(digits) < 8 or len(digits) > 15:
        raise WhatsAppError("O telefone do contato deve conter de 8 a 15 dígitos.")
    with _lock:
        contacts = _read_contacts()
        contacts[name] = digits
        _write_contacts(contacts)
    try:
        from ..sync_service import enqueue_upsert
        enqueue_upsert(
            "betty_contacts",
            name,
            {
                "id": name,
                "name": name,
                "phone": digits,
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "origin_device_id": "",
                "deleted_at": None,
            },
        )
    except (OSError, RuntimeError, ValueError):
        pass
    return {"name": name, "phone": digits}


def remove_contact(name: str) -> bool:
    with _lock:
        contacts = _read_contacts()
        matches = resolve_contact(name)
        if len(matches) != 1:
            return False
        contacts.pop(matches[0]["name"], None)
        _write_contacts(contacts)
        removed_name = matches[0]["name"]
        try:
            from ..sync_service import enqueue_delete
            enqueue_delete("betty_contacts", removed_name)
        except (OSError, RuntimeError, ValueError):
            pass
        return True


def resolve_contact(name: str) -> list[dict]:
    query = name.strip().casefold()
    if not query:
        return []
    matches = []
    with _lock:
        for contact_name, phone in _read_contacts().items():
            normalized = contact_name.casefold().strip()
            if normalized == query:
                return [{"name": contact_name, "phone": phone}]
            if query in normalized or normalized in query:
                matches.append({"name": contact_name, "phone": phone})
    return matches


def _browser_profile_dir() -> Path:
    configured = os.getenv("BETTY_WHATSAPP_PROFILE")
    if configured:
        return Path(configured).expanduser()
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA", Path.home()))
    else:
        base = Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "Betty" / "whatsapp-chromium"


def _browser_executable() -> str | None:
    configured = os.getenv("BETTY_WHATSAPP_BROWSER")
    if configured:
        executable = shutil.which(configured) or configured
        if executable and Path(executable).is_file():
            return str(executable)

    names = (
        "chrome",
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "msedge",
        "microsoft-edge",
        "microsoft-edge-stable",
    )
    for name in names:
        executable = shutil.which(name)
        if executable:
            return executable
    if os.name == "nt":
        candidates = (
            Path(os.getenv("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.getenv("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.getenv("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft/Edge/Application/msedge.exe",
        )
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    return None


def _cdp_pages() -> list[dict]:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{CDP_PORT}/json",
            timeout=1,
        ) as response:
            raw = response.read().decode("utf-8", "replace")
            pages = json.loads(raw)
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return []
    return [page for page in pages if isinstance(page, dict)]


def _ensure_whatsapp_browser() -> dict:
    pages = _cdp_pages()
    for page in pages:
        url = page.get("url", "")
        if "web.whatsapp.com" in url:
            return page

    executable = _browser_executable()
    if executable is None:
        raise WhatsAppError(
            "Não encontrei Chrome, Chromium ou Edge para automatizar o WhatsApp Web."
        )

    profile = _browser_profile_dir()
    profile.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.Popen(
            [
                executable,
                f"--remote-debugging-port={CDP_PORT}",
                "--remote-debugging-address=127.0.0.1",
                "--remote-allow-origins=*",
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "https://web.whatsapp.com",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise WhatsAppError("Não foi possível abrir o navegador com o WhatsApp Web.") from error

    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        time.sleep(0.25)
        pages = _cdp_pages()
        for page in pages:
            if "web.whatsapp.com" in page.get("url", ""):
                return page
    raise WhatsAppError(
        "O WhatsApp Web não ficou disponível. Abra o site no Chrome/Edge "
        "e conclua o login se necessário."
    )


def _cdp_evaluate(page: dict, expression: str, *, timeout: float = 8) -> object:
    websocket_url = page.get("webSocketDebuggerUrl")
    if not isinstance(websocket_url, str) or not websocket_url:
        raise WhatsAppError("A página do WhatsApp não oferece automação.")

    request_id = 1
    payload = json.dumps(
        {
            "id": request_id,
            "method": "Runtime.evaluate",
            "params": {
                "expression": expression,
                "awaitPromise": True,
                "returnByValue": True,
            },
        }
    )
    try:
        with connect(
            websocket_url,
            open_timeout=3,
            origin="http://127.0.0.1",
        ) as websocket:
            websocket.send(payload)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                message = json.loads(websocket.recv(timeout=deadline - time.monotonic()))
                if message.get("id") != request_id:
                    continue
                if "error" in message:
                    raise WhatsAppError(
                        "Falha na automação da interface do WhatsApp."
                    )
                result = message.get("result", {}).get("result", {})
                if result.get("subtype") == "error":
                    raise WhatsAppError(
                        "Falha ao executar a automação no WhatsApp Web."
                    )
                return result.get("value")
    except TimeoutError as error:
        raise WhatsAppError("A automação do WhatsApp demorou demais.") from error
    except Exception as error:
        if isinstance(error, WhatsAppError):
            raise
        raise WhatsAppError("Não foi possível comunicar com o WhatsApp Web.") from error


def _wait_for_search(page: dict) -> None:
    script = """
() => Boolean(
  document.querySelector('[data-testid=\"chat-list-search\"]') ||
  document.querySelector('[data-testid=\"chat-list-search-container\"] input[role=\"textbox\"]') ||
  document.querySelector('input[role=\"textbox\"][data-tab=\"3\"]') ||
  document.querySelector('input[placeholder*=\"Pesquisar\"]') ||
  document.querySelector('input[aria-label*=\"Pesquisar\"]') ||
  document.querySelector('[contenteditable=\"true\"][data-tab=\"3\"]') ||
  document.querySelector('[role=\"textbox\"][contenteditable=\"true\"]')
)
"""
    deadline = time.monotonic() + 15
    last_error = None
    while time.monotonic() < deadline:
        try:
            if _cdp_evaluate(page, f"({script})()", timeout=3):
                return
        except WhatsAppError as error:
            last_error = error
        time.sleep(0.5)
    if last_error is not None:
        raise WhatsAppError(
            f"Não consegui consultar a interface do WhatsApp: {last_error}"
        ) from last_error
    raise WhatsAppError(
        "O WhatsApp abriu, mas o campo de busca não apareceu. "
        "Verifique se a página terminou de carregar e se o login está ativo."
    )


def _search_native_contacts(contact_name: str) -> list[dict]:
    page = _ensure_whatsapp_browser()
    _wait_for_search(page)

    name_json = json.dumps(contact_name, ensure_ascii=False)
    search_script = f"""
() => {{
  const name = {name_json};
  const search = document.querySelector('[data-testid=\"chat-list-search\"]') ||
    document.querySelector('[data-testid=\"chat-list-search-container\"] input[role=\"textbox\"]') ||
    document.querySelector('input[role=\"textbox\"][data-tab=\"3\"]') ||
    document.querySelector('input[placeholder*=\"Pesquisar\"]') ||
    document.querySelector('input[aria-label*=\"Pesquisar\"]') ||
    document.querySelector('[contenteditable=\"true\"][data-tab=\"3\"]') ||
    document.querySelector('[role=\"textbox\"][contenteditable=\"true\"]');
  if (!search) return {{status:\"missing-search\"}};
  search.focus();
  if (search instanceof HTMLInputElement || search instanceof HTMLTextAreaElement) {{
    const prototype = search instanceof HTMLInputElement
      ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(prototype, 'value').set;
    setter.call(search, name);
    search.dispatchEvent(new InputEvent('input', {{
      bubbles:true, inputType:'insertText', data:name
    }}));
    search.dispatchEvent(new Event('change', {{bubbles:true}}));
  }} else {{
    search.textContent = '';
    search.dispatchEvent(new InputEvent('input', {{bubbles:true, inputType:'deleteContent'}}));
    document.execCommand('insertText', false, name);
    search.dispatchEvent(new InputEvent('input', {{bubbles:true, inputType:'insertText', data:name}}));
  }}
  return {{status:\"searched\"}};
}}
"""
    search_result = _cdp_evaluate(page, f"({search_script})()", timeout=5)
    if not isinstance(search_result, dict) or search_result.get("status") != "searched":
        raise WhatsAppError("Não encontrei o campo de busca do WhatsApp.")
    time.sleep(1.5)

    candidates_script = """
() => {
  const chatList = document.querySelector('[data-testid=\"chat-list\"]');
  const rows = Array.from(chatList
    ? chatList.querySelectorAll('[role=\"row\"]')
    : document.querySelectorAll('[data-testid=\"cell-frame-container\"], [role=\"row\"], [role=\"listitem\"]')
  ).filter(row => row.innerText && row.innerText.trim());
  return rows.map((row, index) => {
    const heading = row.querySelector('[data-testid=\"cell-frame-title\"]') ||
      row.querySelector('[dir=\"auto\"]');
    const name = heading ? heading.innerText.trim() : row.innerText.trim().split('\\n')[0];
    return {index, name, text: row.innerText.trim()};
  }).slice(0, 12);
}
"""
    raw = _cdp_evaluate(page, f"({candidates_script})()", timeout=5)
    if not isinstance(raw, list):
        return []

    query = contact_name.casefold().strip()
    exact = []
    partial = []
    seen = set()
    for candidate in raw:
        name = str(candidate.get("name", "")).strip()
        key = name.casefold()
        if not name or key in seen:
            continue
        seen.add(key)
        if key == query:
            exact.append(candidate)
        elif query in key or key in query:
            partial.append(candidate)
    return exact or partial


def _prepare_native_conversation(contact_name: str, message: str) -> dict:
    page = _ensure_whatsapp_browser()
    candidate_script = """
() => {
  const chatList = document.querySelector('[data-testid=\"chat-list\"]');
  const rows = Array.from(chatList
    ? chatList.querySelectorAll('[role=\"row\"]')
    : document.querySelectorAll('[data-testid=\"cell-frame-container\"], [role=\"row\"], [role=\"listitem\"]')
  ).filter(row => row.innerText && row.innerText.trim());
  return rows.map((row, index) => {
    const heading = row.querySelector('[data-testid=\"cell-frame-title\"]') ||
      row.querySelector('[dir=\"auto\"]');
    const name = heading ? heading.innerText.trim() : row.innerText.trim().split('\\n')[0];
    return {index, name};
  }).slice(0, 12);
}
"""
    candidates = _cdp_evaluate(page, f"({candidate_script})()", timeout=5)
    if not isinstance(candidates, list):
        candidates = []

    query = contact_name.casefold().strip()
    matches = [
        candidate
        for candidate in candidates
        if str(candidate.get("name", "")).strip().casefold() == query
        or query in str(candidate.get("name", "")).strip().casefold()
    ]
    if len(matches) != 1:
        if not matches:
            raise WhatsAppError(f"O WhatsApp não encontrou o contato {contact_name}.")
        raise WhatsAppError(
            f"Encontrei contatos semelhantes a {contact_name}; informe o nome completo."
        )

    index = int(matches[0]["index"])
    click_script = f"""
() => {{
  const rows = Array.from(document.querySelectorAll(
    '[data-testid=\"chat-list\"] [role=\"row\"]'
  )).filter(row => row.innerText && row.innerText.trim());
  const fallbackRows = rows.length ? rows : Array.from(document.querySelectorAll(
  '[data-testid=\"cell-frame-container\"], [role=\"row\"], [role=\"listitem\"]'
  )).filter(row => row.innerText && row.innerText.trim());
  const row = fallbackRows[{index}];
  if (!row) return false;
  row.click();
  return true;
}}
"""
    if not _cdp_evaluate(page, f"({click_script})()", timeout=5):
        raise WhatsAppError("Não consegui abrir a conversa encontrada no WhatsApp.")
    time.sleep(0.8)

    message_json = json.dumps(message, ensure_ascii=False)
    compose_script = f"""
() => {{
  const field = document.querySelector('[data-testid=\"conversation-compose-box-input\"]') ||
    document.querySelector('[contenteditable=\"true\"][data-tab=\"10\"]') ||
    document.querySelector('footer [contenteditable=\"true\"]');
  if (!field) return false;
  field.focus();
  field.textContent = '';
  document.execCommand('insertText', false, {message_json});
  field.dispatchEvent(new InputEvent('input', {{bubbles:true, inputType:'insertText', data:{message_json}}}));
  return true;
}}
"""
    if not _cdp_evaluate(page, f"({compose_script})()", timeout=5):
        raise WhatsAppError("Não consegui preparar o texto na conversa do WhatsApp.")
    return {
        "status": "prepared",
        "contact": str(matches[0]["name"]),
        "message": message,
        "send_mode": "browser_accessibility",
    }


def prepare_whatsapp_message(contact_name: str, message: str) -> dict:
    contact_name = contact_name.strip()
    message = message.strip()
    if not contact_name:
        raise WhatsAppError("Informe o destinatário da mensagem.")
    if not message:
        raise WhatsAppError("A mensagem não pode estar vazia.")

    matches = _search_native_contacts(contact_name)
    if not matches:
        raise WhatsAppError(
            f"O WhatsApp não encontrou o contato {contact_name}. "
            "Informe outro nome, apelido ou nome completo."
        )
    if len(matches) > 1:
        names = []
        for match in matches:
            name = str(match.get("name", "")).strip()
            if name and name not in names:
                names.append(name)
        if len(names) > 1:
            return {"status": "ambiguous", "contacts": names}

    contact = str(matches[0]["name"])
    return _prepare_native_conversation(contact, message)


def open_whatsapp_url(prepared: dict) -> dict:
    if prepared.get("status") != "prepared":
        raise WhatsAppError("A mensagem não está preparada para envio.")
    try:
        _prepare_native_conversation(prepared["contact"], prepared["message"])
    except WhatsAppError:
        raise
    return {
        "status": "awaiting_manual_send",
        "contact": prepared["contact"],
        "message": prepared["message"],
    }


def send_whatsapp_prepared(prepared: dict) -> dict:
    if prepared.get("status") != "prepared":
        raise WhatsAppError("A mensagem não está preparada para envio.")

    page = _ensure_whatsapp_browser()
    message_json = json.dumps(prepared["message"], ensure_ascii=False)
    before_script = f"""
() => {{
  const text = {message_json};
  const main = document.querySelector('#main') || document.body;
  return (main.innerText.match(new RegExp(text.replace(/[.*+?^${{}}()|[\\]\\\\]/g, '\\\\$&'), 'g')) || []).length;
}}
"""
    before = _cdp_evaluate(page, f"({before_script})()", timeout=5)
    before = int(before) if isinstance(before, int) else 0

    send_script = """
() => {
  const send = document.querySelector('[data-testid="send"]') ||
    document.querySelector('button[aria-label*="Enviar"]') ||
    document.querySelector('[aria-label*="Enviar"]');
  if (!send) return {status:"missing-send"};
  send.click();
  return {status:"clicked"};
}
"""
    send_result = _cdp_evaluate(page, f"({send_script})()", timeout=5)
    if not isinstance(send_result, dict) or send_result.get("status") != "clicked":
        raise WhatsAppError("Não encontrei o botão de envio no WhatsApp Web.")

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        time.sleep(0.35)
        after = _cdp_evaluate(page, f"({before_script})()", timeout=3)
        after = int(after) if isinstance(after, int) else 0
        draft_empty = _cdp_evaluate(
            page,
            """
() => {
  const field = document.querySelector('[data-testid="conversation-compose-box-input"]') ||
    document.querySelector('[contenteditable="true"][data-tab="10"]') ||
    document.querySelector('footer [contenteditable="true"]');
  return !field || !field.innerText.trim();
}
""",
            timeout=3,
        )
        if after > before and draft_empty:
            return {
                "status": "sent",
                "contact": prepared["contact"],
                "message": prepared["message"],
            }
    raise WhatsAppError(
        "O WhatsApp não confirmou o envio na conversa. A mensagem pode não ter sido enviada."
    )


def whatsapp_status() -> dict:
    return {
        "status": "ready",
        "native_search": "WhatsApp Web via Chrome/Edge",
        "optional_contacts": len(_read_contacts()),
        "send_mode": "automação DOM com confirmação explícita",
    }
