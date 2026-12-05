import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


def load_dotenv(path: Path | None = None) -> None:
    if path is not None:
        candidates = [path]
    else:
        candidates = [
            Path.cwd() / ".env",
            Path(__file__).resolve().parents[2] / ".env",
            Path.home() / ".betty" / ".env",
        ]
    env_path = next((item for item in candidates if item.is_file()), None)
    if env_path is None:
        return
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class SupabaseConfig:
    url: str
    anon_key: str


def supabase_config() -> SupabaseConfig:
    load_dotenv()
    url = (
        os.environ.get("BETTY_SUPABASE_URL")
        or os.environ.get("SUPABASE_URL")
        or ""
    ).strip().rstrip("/")
    anon_key = (
        os.environ.get("BETTY_SUPABASE_ANON_KEY")
        or os.environ.get("SUPABASE_ANON_KEY")
        or os.environ.get("SUPABASE_KEY")
        or os.environ.get("SUPASE_KEY")
        or ""
    ).strip()
    if not url or not anon_key:
        raise ValueError(
            "Configure BETTY_SUPABASE_URL e BETTY_SUPABASE_ANON_KEY no arquivo .env."
        )
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("BETTY_SUPABASE_URL é inválida.")
    lowered_key = anon_key.casefold()
    if not anon_key or lowered_key.startswith(("service_role", "sb_secret")):
        raise ValueError("Configure uma chave publishable/anon do Supabase.")
    return SupabaseConfig(url=url, anon_key=anon_key)
