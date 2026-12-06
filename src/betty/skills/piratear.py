from .browser import open_browser


def search_free_games(query="jogos gratuitos"):
    url = (
        "https://store.steampowered.com/search/?maxprice=free"
        "&supportedlang=portuguese"
    )
    return open_browser(url)