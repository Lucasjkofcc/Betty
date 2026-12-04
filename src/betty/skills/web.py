from ddgs import DDGS


def search_web(query: str, max_results: int = 5):
    try:
        results = DDGS().text(
            query,
            max_results=max_results,
        )

        return [
            {
                "title": result["title"],
                "url": result["href"],
                "snippet": result["body"],
            }
            for result in results
        ]
    except DDGS.DDGSException as e:
        print(f"Erro ao ao realizar a pesquisa: {e}")