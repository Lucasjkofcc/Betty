"""Web search with the managed Firefox session as a fallback provider."""


def _search_with_ddgs(query: str, max_results: int):
    from ddgs import DDGS

    results = DDGS().text(query, max_results=max_results)
    normalized = []
    for result in results or ():
        title = result.get("title") or ""
        url = result.get("href") or result.get("url") or ""
        snippet = result.get("body") or result.get("snippet") or ""
        if title and url:
            normalized.append({"title": title, "url": url, "snippet": snippet})
        if len(normalized) >= max_results:
            break
    return normalized


def _search_with_browser(query: str, max_results: int):
    from .browser import search_web as browser_search

    return browser_search(query, max_results=max_results)


def search_web(query: str, max_results: int = 5):
    query = (query or "").strip()
    if not query:
        return []
    try:
        max_results = max(1, min(int(max_results), 10))
    except (TypeError, ValueError):
        max_results = 5

    ddgs_error = None
    try:
        results = _search_with_ddgs(query, max_results)
        if results:
            from ..app_logging import log_event
            log_event(
                "web_search_provider_succeeded",
                provider="ddgs",
                result_count=len(results),
            )
            return results
        from ..app_logging import log_event
        log_event("web_search_provider_empty", provider="ddgs")
    except Exception as error:
        ddgs_error = error
        from ..app_logging import log_event
        log_event(
            "web_search_provider_failed",
            level=40,
            provider="ddgs",
            error_type=type(error).__name__,
            error=str(error),
        )

    from ..app_logging import log_event
    log_event(
        "web_search_fallback_started",
        provider="browser",
        reason="ddgs_failed" if ddgs_error else "ddgs_empty",
    )
    try:
        results = _search_with_browser(query, max_results)
        if results:
            from ..app_logging import log_event
            log_event("web_search_fallback_succeeded", provider="browser")
            return results[:max_results]
    except Exception as error:
        from ..app_logging import log_event
        log_event(
            "web_search_fallback_failed",
            level=40,
            error_type=type(error).__name__,
            error=str(error),
        )
        browser_error = error
    else:
        browser_error = None

    from ..app_logging import log_event
    error = browser_error or ddgs_error
    log_event(
        "web_search_failed",
        level=40,
        error_type=type(error).__name__ if error else "NoResults",
        error=str(error) if error else "Nenhum provedor retornou resultados",
    )
    if ddgs_error:
        print(
            "[Betty] DDGS, Mojeek e a busca HTML alternativa não retornaram "
            "resultados."
        )
    return []
