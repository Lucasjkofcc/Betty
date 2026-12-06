from .browser import *

def search_free_games(query="jogos gratuitos"):
    url = (
        "https://store.steampowered.com/search/?maxprice=free"
        "&supportedlang=portuguese"
    )
    return open_browser(url)


def piratear(jogo=""):
    url = "https://ankergames.net/"
    if not open_browser(url):
        return False

    if not click_element("button.w-8"):
        return False

    if not type_text('input[class~="focus:outline-none"]', jogo):
        return False

    if not click_element("li.group:nth-child(1) > a:nth-child(1) > div:nth-child(1)"):
        return False

    return True


if __name__ == "__main__":
    piratear("gta 6")