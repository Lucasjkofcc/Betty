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
FIRST_CONTACT_SELECTOR = (
    "div.x1g42fcv:nth-child(2) > div:nth-child(1) > div:nth-child(1) > "
    "div:nth-child(1) > div:nth-child(2)"
)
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
    # Reuse Betty's managed Firefox session and profile so WhatsApp Web can
    # keep its existing login and contacts. Do not launch a separate Chromium.
    try:
        from .browser import controller

        if not controller.start() or controller.driver is None:
            raise WhatsAppError(
                "Não consegui iniciar o Firefox da Betty. Verifique o perfil configurado em BETTY_FIREFOX_PROFILE."
            )
        driver = controller.driver
        current_handle = driver.current_window_handle
        whatsapp_handle = None
        for handle in driver.window_handles:
            driver.switch_to.window(handle)
            if "web.whatsapp.com" in driver.current_url:
                whatsapp_handle = handle
                break
        if whatsapp_handle is None:
            driver.switch_to.window(current_handle)
            if not controller.new_tab("https://web.whatsapp.com"):
                raise WhatsAppError("Não consegui abrir uma aba no Firefox da Betty.")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            current_url = driver.current_url or ""
            if "web.whatsapp.com" in current_url:
                return {"backend": "selenium", "driver": driver}
            time.sleep(0.25)
        raise WhatsAppError(
            "O Firefox abriu, mas não chegou ao WhatsApp Web. "
            f"A aba atual está em {driver.current_url or 'uma página vazia'}."
        )
    except WhatsAppError:
        raise
    except Exception as error:
        raise WhatsAppError("Não consegui acessar o Firefox da Betty.") from error


def _ensure_whatsapp_chromium_browser() -> dict:
    """Legacy Chromium launcher retained for compatibility with older callers."""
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
    if page.get("backend") == "selenium":
        try:
            return page["driver"].execute_script(f"return {expression}")
        except Exception as error:
            raise WhatsAppError(
                "Não foi possível consultar a página do WhatsApp no Firefox."
            ) from error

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


def _press_message_enter(page: dict) -> bool:
    """Send the prepared message with the Enter key in the compose field."""
    if page.get("backend") == "selenium":
        try:
            field = page["driver"].find_element(
                "css selector",
                "footer .selectable-text, footer [contenteditable='true']",
            )
            field.send_keys("\n")
            return True
        except Exception as error:
            raise WhatsAppError(
                "Não consegui pressionar Enter na caixa de mensagem do WhatsApp."
            ) from error

    script = """
() => {
  const field = document.querySelector('footer .selectable-text') ||
    document.querySelector('footer [contenteditable="true"]');
  if (!field) return {status:"missing-compose"};
  field.focus();
  field.dispatchEvent(new KeyboardEvent('keydown', {
    key:'Enter', code:'Enter', keyCode:13, which:13, bubbles:true
  }));
  field.dispatchEvent(new KeyboardEvent('keyup', {
    key:'Enter', code:'Enter', keyCode:13, which:13, bubbles:true
  }));
  return {status:"clicked"};
}
"""
    result = _cdp_evaluate(page, f"({script})()")
    if not isinstance(result, dict) or result.get("status") != "clicked":
        return False
    return True


def _wait_for_search(page: dict) -> None:
    script = """
() => Boolean(
  document.querySelector('[data-testid=\"chat-list-search\"]') ||
  document.querySelector('[data-testid=\"chat-list-search-container\"] input[role=\"textbox\"]') ||
  document.getElementById(\"*r_d*\") ||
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


def _wait_for_conversation_composer(page: dict, timeout: float = 12) -> None:
    script = """
() => {
  const field = document.querySelector('[data-testid="conversation-compose-box-input"]') ||
    document.querySelector('footer [contenteditable="true"]');
  return Boolean(field && field.isConnected && field.getClientRects().length);
}
"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if _cdp_evaluate(page, f"({script})()", timeout=3):
                return
        except WhatsAppError:
            pass
        time.sleep(0.25)
    raise WhatsAppError(
        "O contato não abriu uma conversa. Não digitei a mensagem no campo de busca."
    )


def _filter_contact_matches(raw: list[dict], contact_name: str, source: str) -> list[dict]:
    query = contact_name.casefold().strip()
    matches = []
    seen = set()
    for candidate in raw:
        name = str(candidate.get("name", "")).strip()
        key = name.casefold()
        if not name or key in seen:
            continue
        seen.add(key)
        candidate = {**candidate, "name": name, "source": source}
        if key == query or query in key or key in query:
            matches.append(candidate)
    return matches


def _search_contact_picker(page: dict, contact_name: str) -> list[dict]:
    """Search the WhatsApp new-chat contact picker, including contacts without chats."""
    name_json = json.dumps(contact_name, ensure_ascii=False)
    open_script = """
() => {
  const popup = document.querySelector('[data-testid="new-chat-modal"]') ||
    document.querySelector('[data-testid="new-chat-screen"]') ||
    document.querySelector('[role="dialog"]') ||
    document.querySelector('[id="*r_d*"]')?.closest('[role="dialog"]');
  if (popup) return true;
  const button = document.querySelector('[data-testid="chatlist-header-new-chat"]') ||
    document.querySelector('button[aria-label*="Nova conversa"]') ||
    document.querySelector('button[aria-label*="New chat"]') ||
    document.querySelector('[title*="Nova conversa"]') ||
    document.querySelector('[title*="New chat"]') ||
    document.querySelector('[data-icon="new-chat-outline"]') ||
    document.querySelector('[data-icon="new-chat"]') ||
    Array.from(document.querySelectorAll('button, [role="button"]')).find(element =>
      /nova conversa|new chat/i.test(
        `${element.getAttribute('aria-label') || ''} ${element.title || ''} ${element.innerText || ''}`
      )
    );
  if (!button) return false;
  button.click();
  return true;
}
"""
    if not _cdp_evaluate(page, f"({open_script})()", timeout=5):
        raise WhatsAppError("Não encontrei o botão de nova conversa no WhatsApp Web.")

    search_script = f"""
() => {{
  const popup = document.querySelector('[data-testid=\"new-chat-modal\"]') ||
    document.querySelector('[data-testid=\"new-chat-screen\"]') ||
    document.querySelector('[role=\"dialog\"]');
  const roots = popup ? [popup, document] : [document];
  let search = null;
  for (const root of roots) {{
    search = root.querySelector('[id="*r_d*"]') ||
      root.querySelector('input[placeholder*="Pesquisar nome"]') ||
      root.querySelector('input[aria-label*="Pesquisar nome"]') ||
      root.querySelector('input[placeholder*="Search name"]') ||
      root.querySelector('input[aria-label*="Search name"]') ||
      root.querySelector('input[placeholder*="número"]') ||
      root.querySelector('input[placeholder*="number"]') ||
      root.querySelector('[contenteditable="true"][role="textbox"]') ||
      root.querySelector('input[role="textbox"]') ||
      root.querySelector('[id="*r_d*"]');
    if (search) break;
  }}
  if (!search) return {{status:"missing-search"}};
  const name = {name_json};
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
    document.execCommand('insertText', false, name);
    search.dispatchEvent(new InputEvent('input', {{bubbles:true, inputType:'insertText', data:name}}));
  }}
  return {{status:"searched"}};
}}
"""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        search_result = _cdp_evaluate(page, f"({search_script})()", timeout=5)
        if isinstance(search_result, dict) and search_result.get("status") == "searched":
            break
        time.sleep(0.25)
    else:
        return []

    time.sleep(1.0)
    selector_json = json.dumps(FIRST_CONTACT_SELECTOR)
    candidates_script = f"""
() => {{
  const popup = document.querySelector('[data-testid=\"new-chat-modal\"]') ||
    document.querySelector('[data-testid=\"new-chat-screen\"]') ||
    document.querySelector('[role=\"dialog\"]') || document;
  const rows = Array.from(popup.querySelectorAll(
    '[data-testid=\"cell-frame-container\"], [data-testid*=\"contact\"], [role=\"row\"], [role=\"listitem\"]'
  )).filter(row => row.innerText && row.innerText.trim());
  const direct = document.querySelector({selector_json});
  const directRow = direct && (
    direct.closest('[data-testid=\"cell-frame-container\"], [role=\"row\"], [role=\"listitem\"]') || direct
  );
  if (directRow && !rows.includes(directRow)) rows.unshift(directRow);
  return rows.map((row, index) => {{
    const heading = row.querySelector('[data-testid=\"cell-frame-title\"]') ||
      row.querySelector('[dir=\"auto\"]');
    const name = heading ? heading.innerText.trim() : row.innerText.trim().split('\\n')[0];
    return {{index, name, text:row.innerText.trim()}};
  }}).slice(0, 30);
}}
"""
    raw = _cdp_evaluate(page, f"({candidates_script})()", timeout=5)
    if not isinstance(raw, list):
        return []
    return _filter_contact_matches(raw, contact_name, "contacts_picker")


def _search_native_contacts(contact_name: str) -> list[dict]:
    page = _ensure_whatsapp_browser()
    _wait_for_search(page)

    name_json = json.dumps(contact_name, ensure_ascii=False)
    search_script = f"""
() => {{
  const name = {name_json};
  const search = document.querySelector('[data-testid=\"chat-list-search\"]') ||
    document.querySelector('[data-testid=\"chat-list-search-container\"] input[role=\"textbox\"]') ||
    document.getElementById(\"*r_d*\") ||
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
    search.dispatchEvent(new InputEvent('input', {{bubbles:true, inputType:'insertText', data:name}}));
    search.dispatchEvent(new Event('change', {{bubbles:true}}));
  }} else {{
    search.textContent = '';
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

    selector_json = json.dumps(FIRST_CONTACT_SELECTOR)
    candidates_script = f"""
() => {{
  const chatList = document.querySelector('[data-testid=\"chat-list\"]');
  const rows = Array.from(chatList
    ? chatList.querySelectorAll('[role=\"row\"]')
    : document.querySelectorAll('[data-testid=\"cell-frame-container\"], [role=\"row\"], [role=\"listitem\"]')
  ).filter(row => row.innerText && row.innerText.trim());
  const firstResult = document.querySelector({selector_json});
  const firstResultRow = firstResult && (
    firstResult.closest('[role=\"row\"], [data-testid=\"cell-frame-container\"]') || firstResult
  );
  if (firstResultRow && !rows.includes(firstResultRow)) rows.unshift(firstResultRow);
  return rows.map((row, index) => {{
    const heading = row.querySelector('[data-testid=\"cell-frame-title\"]') || row.querySelector('[dir=\"auto\"]');
    const name = heading ? heading.innerText.trim() : row.innerText.trim().split('\\n')[0];
    return {{index, name, text:row.innerText.trim()}};
  }}).slice(0, 12);
}}
"""
    raw = _cdp_evaluate(page, f"({candidates_script})()", timeout=5)
    return _filter_contact_matches(
        raw if isinstance(raw, list) else [], contact_name, "chat_list"
    )


def _open_contact_picker_result(page: dict, index: int) -> bool:
    selector_json = json.dumps(FIRST_CONTACT_SELECTOR)
    script = f"""
() => {{
  const popup = document.querySelector('[data-testid=\"new-chat-modal\"]') ||
    document.querySelector('[data-testid=\"new-chat-screen\"]') ||
    document.querySelector('[role=\"dialog\"]') || document;
  const rows = Array.from(popup.querySelectorAll(
    '[data-testid=\"cell-frame-container\"], [data-testid*=\"contact\"], [role=\"row\"], [role=\"listitem\"]'
  )).filter(row => row.innerText && row.innerText.trim());
  const direct = document.querySelector({selector_json});
  const directRow = direct && (
    direct.closest('[data-testid=\"cell-frame-container\"], [role=\"row\"], [role=\"listitem\"]') || direct
  );
  if (directRow && !rows.includes(directRow)) rows.unshift(directRow);
  const row = rows[{index}];
  if (!row) return false;
  row.click();
  return true;
}}
"""
    return bool(_cdp_evaluate(page, f"({script})()", timeout=5))


def _prepare_native_conversation(
    contact_name: str,
    message: str,
    *,
    source: str = "chat_list",
    selected_result: dict | None = None,
) -> dict:
    page = _ensure_whatsapp_browser()
    if source == "contacts_picker":
        result = selected_result
        if result is None:
            matches = _search_contact_picker(page, contact_name)
            result = matches[0] if matches else None
        if result is None:
            raise WhatsAppError(f"O WhatsApp não encontrou o contato {contact_name}.")
        contact = str(result["name"])
        if not _open_contact_picker_result(page, int(result["index"])):
            raise WhatsAppError("Não consegui abrir o contato escolhido no WhatsApp.")
    else:
        result = selected_result
        if result is None:
            matches = _search_native_contacts(contact_name)
            result = matches[0] if matches else None
        if result is None:
            raise WhatsAppError(f"O WhatsApp não encontrou o contato {contact_name}.")
        row_index = int(result["index"])
        open_selected_result_script = f"""
() => {{
  const chatList = document.querySelector('[data-testid=\"chat-list\"]');
  const rows = Array.from(chatList
    ? chatList.querySelectorAll('[role=\"row\"]')
    : document.querySelectorAll('[data-testid=\"cell-frame-container\"], [role=\"row\"], [role=\"listitem\"]')
  ).filter(row => row.innerText && row.innerText.trim());
  const firstResult = document.querySelector({json.dumps(FIRST_CONTACT_SELECTOR)});
  const firstResultRow = firstResult && (
    firstResult.closest('[role=\"row\"], [data-testid=\"cell-frame-container\"]') || firstResult
  );
  if (firstResultRow && !rows.includes(firstResultRow)) rows.unshift(firstResultRow);
  const row = rows[{row_index}];
  if (!row) return {{status:'missing-result'}};
  const heading = row.querySelector('[data-testid=\"cell-frame-title\"]') || row.querySelector('[dir=\"auto\"]');
  const name = heading ? heading.innerText.trim() : row.innerText.trim().split('\\n')[0];
  const query = {json.dumps(contact_name.casefold().strip())};
  const normalized = name.toLocaleLowerCase();
  if (!(normalized === query || normalized.includes(query) || query.includes(normalized)))
    return {{status:'result-mismatch', name}};
  row.click();
  return {{status:'clicked', name}};
}}
"""
        click_result = _cdp_evaluate(page, f"({open_selected_result_script})()", timeout=5)
        if not isinstance(click_result, dict) or click_result.get("status") != "clicked":
            raise WhatsAppError(
                "Não consegui abrir o primeiro resultado do WhatsApp. "
                "A conversa continua sem a mensagem preenchida."
            )
        contact = str(click_result.get("name", "")).strip()

    _wait_for_conversation_composer(page)

    message_json = json.dumps(message, ensure_ascii=False)
    compose_script = f"""
() => {{
  const field = document.querySelector('[data-testid=\"conversation-compose-box-input\"]') ||
    document.querySelector('footer [contenteditable=\"true\"]');
  if (!field || !field.isConnected || !field.getClientRects().length) return false;
  field.focus();
  field.textContent = '';
  document.execCommand('insertText', false, {message_json});
  field.dispatchEvent(new InputEvent('input', {{bubbles:true, inputType:'insertText', data:{message_json}}}));
  return field.innerText.trim() === {message_json};
}}
"""
    if not _cdp_evaluate(page, f"({compose_script})()", timeout=5):
        raise WhatsAppError("Não consegui preparar o texto na conversa do WhatsApp.")
    return {
        "status": "prepared",
        "contact": contact,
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
        return {
            "status": "ambiguous",
            "contacts": [str(match["name"]) for match in matches],
        }
    contact = str(matches[0]["name"])
    if matches[0].get("source") == "contacts_picker":
        return _prepare_native_conversation(
            contact,
            message,
            source="contacts_picker",
            selected_result=matches[0],
        )
    # Keep the chat-list path compatible with callers that mock the
    # conversation preparation helper, while it performs its own fresh lookup
    # before opening the selected row.
    return _prepare_native_conversation(contact, message)


def search_whatsapp_contacts(contact_name: str) -> list[str]:
    """Search contacts/chats already visible in WhatsApp Web by display name."""
    return [
        name
        for match in _search_native_contacts(contact_name)
        if (name := str(match.get("name", "")).strip())
    ]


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

    if not _press_message_enter(page):
        raise WhatsAppError(
            "Não encontrei o botão de envio nem consegui enviar a mensagem "
            "com Enter no WhatsApp Web."
        )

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
    document.querySelector('footer .selectable-text[contenteditable="true"]') ||
    document.querySelector('.selectable-text[contenteditable="true"]') ||
    document.querySelector('[contenteditable="true"][data-tab="10"]') ||
    document.querySelector('footer [contenteditable="true"]') ||
    document.querySelector('.selectable-text');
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
        "native_search": "WhatsApp Web via Firefox",
        "optional_contacts": len(_read_contacts()),
        "send_mode": "automação DOM com confirmação explícita",
    }
