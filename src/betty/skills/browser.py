import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote_plus

try:
    from selenium import webdriver
    from selenium.common.exceptions import (
        NoSuchElementException,
        SessionNotCreatedException,
        StaleElementReferenceException,
        TimeoutException,
        WebDriverException,
    )
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.firefox.options import Options
    from selenium.webdriver.firefox.service import Service
    from selenium.webdriver.support.ui import Select, WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
except ImportError:
    webdriver = None
    Options = None
    Service = None
    WebDriverException = RuntimeError
    TimeoutException = RuntimeError
    SessionNotCreatedException = RuntimeError
    NoSuchElementException = RuntimeError
    StaleElementReferenceException = RuntimeError
    By = Keys = EC = Select = WebDriverWait = ActionChains = None


LOG_PREFIX = "[Betty Browser]"
DEFAULT_WAIT_SECONDS = 15
MAX_READ_CHARS = 30000


def _profile_path():
    override = os.environ.get("BETTY_FIREFOX_PROFILE")
    if override:
        return str(Path(override).expanduser())

    if sys.platform.startswith("linux"):
        try:
            from ..platform import betty_data_dir
            return str(betty_data_dir() / "firefox-profile")
        except (ImportError, OSError):
            return str(Path.home() / ".betty" / "firefox-profile")
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates = [
                Path(appdata) / "Mozilla" / "Firefox" / "Profiles" / "Betty",
                Path(appdata) / "betty" / "firefox-profile",
            ]
            for candidate in candidates:
                if candidate.is_dir():
                    return str(candidate)
            return str(candidates[-1])
    if sys.platform == "darwin":
        return str(
            Path.home()
            / "Library" / "Application Support" / "Betty" / "firefox-profile"
        )
    return str(Path.home() / ".mozilla" / "firefox" / "Betty")


PROFILE = _profile_path()

SENSITIVE_ACTION_TERMS = (
    "comprar", "buy", "checkout", "pagamento", "payment", "enviar",
    "send", "publicar", "publish", "post", "coment", "criar conta",
    "sign up", "signup", "register", "cadastro", "dados pessoais",
    "personal", "configuração importante", "settings", "excluir",
    "delete", "remover", "confirmar", "submit",
    # cliques que gastam dinheiro, apagam ou assinam algo
    "compra", "finalizar pedido", "place order", "pagar", "pague", "pay now",
    "apagar", "deletar", "assinar", "subscribe", "transferir", "doar", "donate",
    "desinstalar", "uninstall",
)


def classify_browser_action(action: str, context: str = "") -> str:
    text = f"{action} {context}".casefold()
    if any(term in text for term in SENSITIVE_ACTION_TERMS):
        return "confirmation_required"
    return "common"


def describe_browser_action(action: str, context: str = "") -> str:
    context_text = context.strip()
    return (
        f"Executar a ação específica '{action}'"
        + (f" na página/contexto '{context_text}'" if context_text else "")
        + "."
    )


def detect_captcha(context: str = "") -> bool:
    text = (context or "").casefold()
    return any(term in text for term in (
        "captcha", "recaptcha", "hcaptcha", "turnstile",
        "verificação humana", "human verification",
        "confirme que você não é um robô",
    ))


class BrowserController:
    def __init__(self, profile=None, timeout=DEFAULT_WAIT_SECONDS, action_confirmation=None):
        self.profile = profile or PROFILE
        self.timeout = timeout
        self.driver = None
        self._search_results = []
        self._lock = threading.RLock()
        self._process_id = None
        self.action_confirmation = action_confirmation
        self.captcha_paused = False

    def _log(self, message):
        print(f"{LOG_PREFIX} {message}")

    def _firefox_binary(self):
        override = os.environ.get("BETTY_FIREFOX_BINARY")
        if override:
            return override
        for name in ("firefox", "firefox-esr"):
            found = shutil.which(name)
            if found:
                return found
        return None

    def _new_options(self):
        options = Options()
        if not sys.platform.startswith("win"):
            options.add_argument("-no-remote")
        options.add_argument("-profile")
        options.add_argument(self.profile)
        binary = self._firefox_binary()
        if binary:
            options.binary_location = binary
        # Downloads vão para uma pasta própria, sem perguntar onde salvar.
        try:
            download_dir = downloads_folder()
            download_dir.mkdir(parents=True, exist_ok=True)
            options.set_preference("browser.download.folderList", 2)
            options.set_preference("browser.download.dir", str(download_dir))
            options.set_preference("browser.download.useDownloadDir", True)
        except (OSError, AttributeError):
            pass
        return options

    def _session_alive(self):
        if self.driver is None:
            return False
        try:
            _ = self.driver.current_window_handle
            return True
        except (WebDriverException, AttributeError):
            self._log("A sessão anterior foi encerrada.")
            self.driver = None
            self._search_results = []
            return False

    def start(self):
        with self._lock:
            if self._session_alive():
                return True
            if webdriver is None:
                self._log("Selenium não está disponível.")
                return False
            if not self.profile:
                self._log("Perfil exclusivo da Betty não configurado.")
                return False
            try:
                profile_path = Path(self.profile).expanduser()
                profile_path.mkdir(parents=True, exist_ok=True)
                self.profile = str(profile_path)
                options = self._new_options()
                self.driver = webdriver.Firefox(options=options)
                self._process_id = getattr(self.driver.service, "process", None)
                self._log(f"Instância iniciada com perfil Betty: {self.profile}")
                return True
            except (WebDriverException, SessionNotCreatedException, OSError) as error:
                self._log(f"Erro ao iniciar Firefox: {error}")
                self.driver = None
                return False

    def close(self):
        with self._lock:
            if self.driver is None:
                return True
            try:
                self.driver.quit()
                self._log("Instância Betty encerrada.")
                return True
            except WebDriverException as error:
                self._log(f"Erro ao encerrar instância Betty: {error}")
                return False
            finally:
                self.driver = None
                self._process_id = None
                self._search_results = []

    def _wait(self):
        return WebDriverWait(self.driver, self.timeout)

    def _invalidate_results(self):
        self._search_results = []

    def pause_for_captcha(self, context=""):
        self.captcha_paused = detect_captcha(context)
        if self.captcha_paused:
            self._log(
                "A página exige verificação humana (CAPTCHA). "
                "A operação foi pausada até intervenção manual."
            )
        return self.captcha_paused

    def resume_after_human_check(self):
        if not self.captcha_paused:
            return True
        self.captcha_paused = False
        self._log("Verificação manual concluída; operação retomada.")
        return True

    def open(self, url):
        with self._lock:
            if not self.start():
                return False
            normalized = self._normalize_url(url)
            try:
                self.driver.get(normalized)
                self._wait().until(lambda d: d.execute_script("return document.readyState") in ("interactive", "complete"))
                self._invalidate_results()
                _record_visit(self.current_url() or normalized, self.title() or "")
                return True
            except (WebDriverException, TimeoutException) as error:
                self._log(f"Falha ao abrir {normalized}: {error}")
                return False

    def _normalize_url(self, value):
        value = (value or "").strip()
        if not value:
            return "https://www.google.com"
        if re.match(r"^https?://", value, re.I):
            return value
        known = {
            "youtube": "https://www.youtube.com",
            "steam": "https://store.steampowered.com",
            "google": "https://www.google.com",
            "gmail": "https://mail.google.com",
            "whatsapp": "https://web.whatsapp.com",
        }
        if value.casefold() in known:
            return known[value.casefold()]
        if "." in value and " " not in value:
            return "https://" + value
        return "https://www.mojeek.com/search?q=" + quote_plus(value)

    def back(self):
        if not self._session_alive():
            return False
        try:
            self.driver.back()
            self._invalidate_results()
            return True
        except WebDriverException as error:
            self._log(f"Não foi possível voltar: {error}")
            return False

    def forward(self):
        if not self._session_alive():
            return False
        try:
            self.driver.forward()
            self._invalidate_results()
            return True
        except WebDriverException as error:
            self._log(f"Não foi possível avançar: {error}")
            return False

    def refresh(self):
        if not self._session_alive():
            return False
        try:
            self.driver.refresh()
            self._invalidate_results()
            return True
        except WebDriverException as error:
            self._log(f"Não foi possível atualizar: {error}")
            return False

    def current_url(self):
        if not self._session_alive():
            return None
        try:
            return self.driver.current_url
        except WebDriverException:
            return None

    def title(self):
        if not self._session_alive():
            return None
        try:
            return self.driver.title
        except WebDriverException:
            return None

    def new_tab(self, url=None):
        if not self._session_alive() and not self.start():
            return False
        try:
            self.driver.switch_to.new_window("tab")
            if url:
                self.driver.get(self._normalize_url(url))
            self._invalidate_results()
            return True
        except WebDriverException as error:
            self._log(f"Não foi possível criar aba: {error}")
            return False

    def switch_tab(self, number):
        if not self._session_alive():
            return False
        try:
            handles = self.driver.window_handles
            index = int(number) - 1
            if index < 0 or index >= len(handles):
                return False
            self.driver.switch_to.window(handles[index])
            self._invalidate_results()
            return True
        except (WebDriverException, ValueError, IndexError):
            return False

    def close_tab(self):
        if not self._session_alive():
            return False
        try:
            if len(self.driver.window_handles) <= 1:
                return self.close()
            self.driver.close()
            handles = self.driver.window_handles
            if handles:
                self.driver.switch_to.window(handles[-1])
            self._invalidate_results()
            return True
        except WebDriverException as error:
            self._log(f"Não foi possível fechar aba: {error}")
            return False

    def _find(self, selector, timeout=None):
        if not self._session_alive():
            return None
        if timeout is None:
            timeout = self.timeout
        wait = WebDriverWait(self.driver, timeout)
        strategies = []
        selector = (selector or "").strip()
        if not selector:
            return None
        if selector.startswith(("/", "(")):
            strategies.append((By.XPATH, selector))
        elif selector.startswith("//"):
            strategies.append((By.XPATH, selector))
        else:
            strategies.append((By.CSS_SELECTOR, selector))
        strategies.append((By.ID, selector))
        strategies.append((By.NAME, selector))
        literal = self._xpath_literal(selector)
        strategies.append((By.XPATH, f"//*[@aria-label={literal} or @title={literal} or normalize-space(.)={literal}]"))
        # Por função e texto acessível: botões, links, campos (placeholder/label/valor).
        strategies.append((By.XPATH, (
            f"//button[contains(normalize-space(.), {literal}) or contains(@aria-label, {literal})]"
            f" | //a[contains(normalize-space(.), {literal}) or contains(@aria-label, {literal})]"
            f" | //*[@role='button' or @role='link' or @role='tab' or @role='menuitem']"
            f"[contains(normalize-space(.), {literal}) or contains(@aria-label, {literal})]"
            f" | //input[@placeholder={literal} or @value={literal} or @aria-label={literal}]"
            f" | //textarea[@placeholder={literal} or @aria-label={literal}]"
            f" | //input[@id=//label[contains(normalize-space(.), {literal})]/@for]"
        )))
        for by, value in strategies:
            try:
                return wait.until(EC.presence_of_element_located((by, value)))
            except (TimeoutException, WebDriverException, NoSuchElementException):
                continue
        return None

    @staticmethod
    def _xpath_literal(value):
        if "'" not in value:
            return "'" + value + "'"
        if '"' not in value:
            return '"' + value + '"'
        parts = value.split("'")
        return "concat(" + ", \"'\", ".join("'" + p + "'" for p in parts) + ")"

    def _click_with_recovery(self, locate, attempts=3):
        """Clica e, se o elemento sumir ou for recriado pela página, localiza de novo."""
        last_error = None
        for attempt in range(attempts):
            element = locate()
            if element is None:
                return False
            try:
                try:
                    self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
                except WebDriverException:
                    pass
                element.click()
                self._invalidate_results()
                return True
            except StaleElementReferenceException as error:
                last_error = error  # a página trocou o elemento: procura de novo
            except WebDriverException as error:
                last_error = error
                try:  # algo cobrindo o elemento: tenta o clique via JavaScript uma vez
                    self.driver.execute_script("arguments[0].click();", element)
                    self._invalidate_results()
                    return True
                except WebDriverException:
                    pass
            time.sleep(0.4 * (attempt + 1))
        self._log(f"Falha ao clicar depois de {attempts} tentativas: {last_error}")
        return False

    def click_element(self, selector):
        return self._click_with_recovery(lambda: self._find(selector))

    def click_text(self, text):
        escaped = self._xpath_literal(text)

        def locate():
            element = self._find(f"//*[normalize-space(.)={escaped} or @aria-label={escaped}]", timeout=5)
            if element is None:
                element = self._find(f"//*[contains(normalize-space(.), {escaped})]", timeout=5)
            return element

        return self._click_with_recovery(locate)

    def tabs(self):
        """Abas abertas: número, título e URL (volta para a aba atual no fim)."""
        if not self._session_alive():
            return []
        with self._lock:
            try:
                current = self.driver.current_window_handle
                result = []
                for number, handle in enumerate(self.driver.window_handles, 1):
                    self.driver.switch_to.window(handle)
                    result.append({"numero": number, "handle": handle,
                                   "titulo": self.driver.title or "", "url": self.driver.current_url or "",
                                   "atual": handle == current})
                self.driver.switch_to.window(current)
                return result
            except WebDriverException:
                return []

    def double_click(self, selector):
        element = self._find(selector)
        if element is None:
            return False
        try:
            ActionChains(self.driver).double_click(element).perform()
            return True
        except WebDriverException:
            return False

    def hover(self, selector):
        element = self._find(selector)
        if element is None:
            return False
        try:
            ActionChains(self.driver).move_to_element(element).perform()
            return True
        except WebDriverException:
            return False

    def scroll(self, direction="down", amount=500):
        if not self._session_alive():
            return False
        try:
            amount = max(0, min(int(amount), 10000))
        except (TypeError, ValueError):
            amount = 500
        delta = amount if direction.lower() in {"down", "baixo"} else -amount
        if direction.lower() in {"left", "esquerda"}:
            script = "window.scrollBy(-arguments[0], 0)"
        elif direction.lower() in {"right", "direita"}:
            script = "window.scrollBy(arguments[0], 0)"
        elif direction.lower() in {"top", "topo", "inicio", "início"}:
            script = "window.scrollTo(0, 0)"
            delta = 0
        else:
            script = "window.scrollBy(0, arguments[0])"
        try:
            self.driver.execute_script(script, abs(delta))
            return True
        except WebDriverException:
            return False

    def type_text(self, selector, text, clear=False):
        element = self._find(selector)
        if element is None:
            return False
        try:
            if clear:
                element.clear()
            element.send_keys(text)
            return True
        except WebDriverException:
            return False

    def press_key(self, key):
        if not self._session_alive():
            return False
        aliases = {
            "enter": Keys.RETURN,
            "return": Keys.RETURN,
            "tab": Keys.TAB,
            "escape": Keys.ESCAPE,
            "esc": Keys.ESCAPE,
            "backspace": Keys.BACKSPACE,
            "delete": Keys.DELETE,
            "up": Keys.ARROW_UP,
            "down": Keys.ARROW_DOWN,
            "left": Keys.ARROW_LEFT,
            "right": Keys.ARROW_RIGHT,
        }
        try:
            self.driver.switch_to.active_element.send_keys(aliases.get(key.casefold(), key))
            return True
        except WebDriverException:
            return False

    def submit(self, selector):
        if callable(self.action_confirmation):
            confirmed = self.action_confirmation(
                "submit",
                "Enviar o formulário pode transmitir ou publicar dados.",
            )
            if not confirmed:
                return False
        element = self._find(selector)
        if element is None:
            return False
        try:
            element.submit()
            return True
        except WebDriverException:
            return False

    def select_option(self, selector, value):
        element = self._find(selector)
        if element is None:
            return False
        try:
            select = Select(element)
            try:
                select.select_by_value(value)
            except NoSuchElementException:
                select.select_by_visible_text(value)
            return True
        except (WebDriverException, NoSuchElementException):
            return False

    def read_page(self):
        if not self._session_alive():
            return {"title": "", "url": "", "text": "", "error": "browser unavailable"}
        try:
            text = self.driver.execute_script(
                "return document.body ? document.body.innerText : ''"
            ) or ""
            text = re.sub(r"\n{3,}", "\n\n", text).strip()[:MAX_READ_CHARS]
            return {"title": self.title(), "url": self.current_url(), "text": text}
        except WebDriverException as error:
            return {"title": "", "url": "", "text": "", "error": str(error)}

    def read_element(self, selector):
        element = self._find(selector)
        if element is None:
            return ""
        try:
            return (element.text or element.get_attribute("value") or "").strip()
        except (WebDriverException, StaleElementReferenceException):
            return ""

    def links(self, limit=50):
        if not self._session_alive():
            return []
        try:
            elements = self.driver.find_elements(By.TAG_NAME, "a")
            links = []
            seen = set()
            for element in elements[:500]:
                try:
                    href = element.get_attribute("href")
                    title = (element.text or element.get_attribute("aria-label") or "").strip()
                    if href and title and href not in seen:
                        seen.add(href)
                        links.append({"title": title[:200], "url": href})
                        if len(links) >= limit:
                            break
                except StaleElementReferenceException:
                    continue
            return links
        except WebDriverException:
            return []

    def search_results(self, limit=10):
        if not self._session_alive():
            return []
        current_url = self.current_url()
        if isinstance(current_url, str) and "duckduckgo.com/html" in current_url:
            results = []
            seen = set()
            for item in self.driver.find_elements(By.CSS_SELECTOR, ".result"):
                if len(results) >= limit:
                    break
                try:
                    link = item.find_element(By.CSS_SELECTOR, "a.result__a")
                    href = link.get_attribute("href")
                    title = (link.text or "").strip()
                    if not href or not title or href in seen:
                        continue
                    snippets = item.find_elements(By.CSS_SELECTOR, ".result__snippet")
                    description = (snippets[0].text or "").strip() if snippets else ""
                    seen.add(href)
                    results.append({
                        "number": len(results) + 1,
                        "title": title[:300],
                        "url": href,
                        "description": description[:1000],
                    })
                except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
                    continue
            self._search_results = results
            return results

        mojeek_items = self.driver.find_elements(
            By.XPATH, "//ul[contains(@class,'results-standard')]/li"
        )
        if mojeek_items:
            results = []
            seen = set()
            for item in mojeek_items:
                if len(results) >= limit:
                    break
                try:
                    link = item.find_element(By.XPATH, ".//h2/a[@href]")
                    href = link.get_attribute("href")
                    title = (link.text or "").strip()
                    if not href or not title or href in seen:
                        continue
                    snippet_elements = item.find_elements(
                        By.XPATH, ".//p[contains(concat(' ', normalize-space(@class), ' '), ' s ')]"
                    )
                    snippet = (snippet_elements[0].text or "").strip() if snippet_elements else ""
                    seen.add(href)
                    results.append({
                        "number": len(results) + 1,
                        "title": title[:300],
                        "url": href,
                        "description": snippet[:1000],
                    })
                except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
                    continue
            self._search_results = results
            return results

        candidates = self.driver.find_elements(
            By.XPATH, "//a[.//h1 or .//h2 or .//h3][@href]"
        )
        results = []
        seen = set()
        for element in candidates:
            if len(results) >= limit:
                break
            try:
                href = element.get_attribute("href")
                if not href or href in seen:
                    continue
                headings = element.find_elements(By.XPATH, ".//*[self::h1 or self::h2 or self::h3]")
                title = (headings[0].text if headings else element.text).strip()
                if not title:
                    continue
                card_text = self.driver.execute_script(
                    "let node=arguments[0];"
                    "for(let i=0;node&&i<8;i++,node=node.parentElement){"
                    "const text=(node.innerText||'').trim();"
                    "if(text.length>arguments[1].length+20&&text.length<2000)"
                    "return text;}return arguments[0].innerText||'';",
                    element,
                    title,
                ) or element.text or ""
                description = card_text.strip()
                if title in description:
                    description = description.replace(title, "", 1).strip(
                        " \n—–-:"
                    )
                seen.add(href)
                results.append({
                    "number": len(results) + 1,
                    "title": title[:300],
                    "url": href,
                    "description": description[:1000],
                })
            except (StaleElementReferenceException, WebDriverException):
                continue
        self._search_results = results
        return results

    def search(self, query, limit=5):
        query = (query or "").strip()
        if not query:
            return []
        limit = max(1, min(int(limit), 10))
        mojeek_url = "https://www.mojeek.com/search?q=" + quote_plus(query)
        if not self.open(mojeek_url):
            return []
        try:
            self._wait().until(
                lambda driver: driver.find_elements(
                    By.XPATH,
                    "//ul[contains(@class,'results-standard')]/li//h2/a[@href]",
                )
            )
        except (TimeoutException, WebDriverException):
            page = self.read_page()
            context = f"{page.get('title', '')} {page.get('text', '')[:2000]}"
            if detect_captcha(context):
                self._log("Mojeek apresentou CAPTCHA; não vou tentar contorná-lo.")
            else:
                self._log("Mojeek não exibiu resultados; tentando a busca HTML do DuckDuckGo.")

        results = self.search_results(limit=limit)
        if results:
            return results

        duckduckgo_url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
        if not self.open(duckduckgo_url):
            return []
        try:
            self._wait().until(
                lambda driver: driver.find_elements(By.CSS_SELECTOR, ".result a.result__a")
            )
        except (TimeoutException, WebDriverException):
            self._log("A busca HTML do DuckDuckGo não retornou resultados.")
            return []
        return self.search_results(limit=limit)

    def open_result(self, number):
        try:
            number = int(number)
        except (TypeError, ValueError):
            return False
        if not self._search_results:
            self.search_results(limit=10)
        if number < 1 or number > len(self._search_results):
            return False
        return self.open(self._search_results[number - 1]["url"])

    def structure(self):
        if not self._session_alive():
            return {"title": "", "url": "", "links": 0, "forms": 0, "headings": [], "inputs": []}
        try:
            headings = [
                (element.tag_name, (element.text or "").strip())
                for element in self.driver.find_elements(By.XPATH, "//h1|//h2|//h3")
                if (element.text or "").strip()
            ]
            inputs = []
            for element in self.driver.find_elements(By.XPATH, "//input|//textarea|//select"):
                if len(inputs) >= 30:
                    break
                inputs.append({
                    "tag": element.tag_name,
                    "type": element.get_attribute("type") or "",
                    "name": element.get_attribute("name") or "",
                    "placeholder": element.get_attribute("placeholder") or "",
                    "aria_label": element.get_attribute("aria-label") or "",
                })
            return {
                "title": self.title(),
                "url": self.current_url(),
                "links": len(self.driver.find_elements(By.TAG_NAME, "a")),
                "forms": len(self.driver.find_elements(By.TAG_NAME, "form")),
                "headings": headings[:30],
                "inputs": inputs,
            }
        except WebDriverException:
            return {"title": "", "url": "", "links": 0, "forms": 0, "headings": [], "inputs": []}


def downloads_folder() -> Path:
    from ..arquivos import downloads_dir

    return downloads_dir() / "Betty"


def _record_visit(url, title):
    try:
        from ..navegacao import record_visit

        record_visit(url, title)
    except Exception:
        pass


controller = BrowserController()


def list_tabs():
    return controller.tabs()


def open_browser(url="https://www.google.com"):
    return controller.open(url)


def close_browser():
    return controller.close()


def go_back():
    return controller.back()


def go_forward():
    return controller.forward()


def refresh_page():
    return controller.refresh()


def get_current_url():
    return controller.current_url()


def get_page_title():
    return controller.title()


def new_tab(url=None):
    return controller.new_tab(url)


def switch_tab(number):
    return controller.switch_tab(number)


def close_tab():
    return controller.close_tab()


def click_element(selector):
    return controller.click_element(selector)


def click_text(text):
    return controller.click_text(text)


def click_result(number):
    return controller.open_result(number)


def double_click_element(selector):
    return controller.double_click(selector)


def hover_element(selector):
    return controller.hover(selector)


def scroll_page(direction="down", amount=500):
    return controller.scroll(direction, amount)


def type_text(selector, text):
    return controller.type_text(selector, text, clear=False)


def clear_and_type(selector, text):
    return controller.type_text(selector, text, clear=True)


def press_key(key):
    return controller.press_key(key)


def submit_form(selector):
    return controller.submit(selector)


def select_option(selector, value):
    return controller.select_option(selector, value)


def read_page():
    return controller.read_page()


def read_element(selector):
    return controller.read_element(selector)


def get_links(limit=50):
    return controller.links(limit)


def get_search_results(limit=10):
    return controller.search_results(limit)


def search_browser(query, max_results=5):
    """Search Mojeek in the managed Firefox session and cache result links."""
    return controller.search(query, limit=max_results)


def search_web(query, max_results=5):
    """Search via the managed Firefox session and normalize its results."""
    results = search_browser(query, max_results=max_results)
    return [
        {
            "title": result["title"],
            "url": result["url"],
            "snippet": result["description"],
        }
        for result in results
    ]


def get_page_structure():
    return controller.structure()
