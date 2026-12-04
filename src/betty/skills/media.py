import subprocess as sp
import sys
import urllib.parse


if sys.platform.startswith("win"):
    import threading

    from libspotifyctl import SpotifyClient

    def _run_spotify_action(action, start=False, wait=False):
        def worker():
            with SpotifyClient() as spotify:
                if start:
                    spotify.start()
                return getattr(spotify, action)()

        if wait:
            return worker()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return None

    def proxima_media():
        _run_spotify_action("next", start=True)

    def anterior_media():
        _run_spotify_action("previous")

    def pausar_temporario(*, wait=False):
        return _run_spotify_action("pause", wait=wait)

    def retomar_temporario():
        _run_spotify_action("play")

elif sys.platform.startswith("linux"):
    def pausar_temporario(*, wait=False):
        if wait:
            return sp.run(
                ["playerctl", "pause"],
                stderr=sp.DEVNULL,
                stdout=sp.DEVNULL,
                check=False,
            ).returncode == 0
        sp.Popen(["playerctl", "pause"], stderr=sp.DEVNULL, stdout=sp.DEVNULL)
        return None

    def retomar_temporario():
        sp.Popen(["playerctl", "play"], stderr=sp.DEVNULL, stdout=sp.DEVNULL)

    def proxima_media():
        sp.Popen(["playerctl", "next"], stderr=sp.DEVNULL, stdout=sp.DEVNULL)

    def anterior_media():
        sp.Popen(["playerctl", "previous"], stderr=sp.DEVNULL, stdout=sp.DEVNULL)

else:
    def pausar_temporario(*, wait=False):
        return False

    def retomar_temporario():
        return None

    def proxima_media():
        return None

    def anterior_media():
        return None


def _linux_media_result(args, *, timeout=3):
    try:
        result = sp.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, sp.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _windows_spotify_client():
    if not sys.platform.startswith("win"):
        return None
    try:
        from libspotifyctl import SpotifyClient

        return SpotifyClient()
    except (ImportError, OSError, RuntimeError, MemoryError):
        return None


def media_status():
    if sys.platform.startswith("linux"):
        title = _linux_media_result(["playerctl", "metadata", "title"])
        artist = _linux_media_result(["playerctl", "metadata", "artist"])
        status = _linux_media_result(["playerctl", "status"])
        if not title and not artist:
            return {"status": "unavailable"}
        track = " - ".join(part for part in (title, artist) if part)
        return {
            "status": status.casefold() if status else "unknown",
            "track": track or None,
        }

    if sys.platform.startswith("win"):
        client = _windows_spotify_client()
        if client is None:
            return {"status": "unavailable"}
        try:
            client.start()
            state = client.latest_state()
            track = " - ".join(part for part in (state.title, state.artist) if part)
            state_name = {
                1: "stopped",
                2: "paused",
                3: "playing",
                4: "changing",
            }.get(int(state.status), "unknown")
            return {"status": state_name, "track": track or None}
        except (OSError, RuntimeError):
            return {"status": "unavailable"}
        finally:
            client.close()
    return {"status": "unavailable"}


def media_play(query=None):
    if query:
        if sys.platform.startswith("win"):
            client = _windows_spotify_client()
            if client is None:
                return {"status": "unavailable", "query": query}
            try:
                from libspotifyctl import uri_search

                client.start()
                opened = client.open_uri(uri_search(query))
                return {
                    "status": "search_opened" if opened else "unavailable",
                    "query": query,
                }
            except (ImportError, OSError, RuntimeError):
                return {"status": "unavailable", "query": query}
            finally:
                client.close()

        if sys.platform.startswith("linux"):
            uri = f"spotify:search:{urllib.parse.quote(query, safe='')}"
            try:
                sp.Popen(
                    ["xdg-open", uri],
                    stdout=sp.DEVNULL,
                    stderr=sp.DEVNULL,
                )
                return {"status": "search_opened", "query": query}
            except OSError:
                return {"status": "unavailable", "query": query}
        return {"status": "unavailable", "query": query}

    if sys.platform.startswith("linux"):
        success = _linux_media_result(["playerctl", "play"]) is not None
        return {"status": "playing" if success else "unavailable"}
    if sys.platform.startswith("win"):
        client = _windows_spotify_client()
        if client is None:
            return {"status": "unavailable"}
        try:
            client.start()
            success = client.play()
            return {"status": "playing" if success else "unavailable"}
        except (OSError, RuntimeError):
            return {"status": "unavailable"}
        finally:
            client.close()
    return {"status": "unavailable"}


def media_pause():
    if sys.platform.startswith("linux"):
        success = _linux_media_result(["playerctl", "pause"]) is not None
        return {"status": "paused" if success else "unavailable"}
    if sys.platform.startswith("win"):
        client = _windows_spotify_client()
        if client is None:
            return {"status": "unavailable"}
        try:
            client.start()
            success = client.pause()
            return {"status": "paused" if success else "unavailable"}
        except (OSError, RuntimeError):
            return {"status": "unavailable"}
        finally:
            client.close()
    return {"status": "unavailable"}


def media_resume():
    return media_play()


def media_next():
    if sys.platform.startswith("linux"):
        success = _linux_media_result(["playerctl", "next"]) is not None
        return {"status": "changed" if success else "unavailable"}
    if sys.platform.startswith("win"):
        client = _windows_spotify_client()
        if client is None:
            return {"status": "unavailable"}
        try:
            client.start()
            success = client.next()
            return {"status": "changed" if success else "unavailable"}
        except (OSError, RuntimeError):
            return {"status": "unavailable"}
        finally:
            client.close()
    return {"status": "unavailable"}


def media_previous():
    if sys.platform.startswith("linux"):
        success = _linux_media_result(["playerctl", "previous"]) is not None
        return {"status": "changed" if success else "unavailable"}
    if sys.platform.startswith("win"):
        client = _windows_spotify_client()
        if client is None:
            return {"status": "unavailable"}
        try:
            client.start()
            success = client.previous()
            return {"status": "changed" if success else "unavailable"}
        except (OSError, RuntimeError):
            return {"status": "unavailable"}
        finally:
            client.close()
    return {"status": "unavailable"}
