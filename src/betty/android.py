from .memory import load_memory, save_memory
from .platform import is_android
from .qwen import conversar
from .skills.agenda import (
    list_pending_reminders,
    list_today_reminders,
)
from .supabase import (
    SupabaseAuthError,
    SupabaseError,
    SupabaseUnavailable,
    SupabaseClient,
    device_id,
)
from .sync import SyncEngine
import getpass


def _print_help() -> None:
    print(
        "Comandos: ajuda | sair | status | sync | login e@dominio senha | "
        "cadastro e@dominio senha | logout | agenda | pendentes | "
        "memoria | lembrar chave=valor"
    )


def _apply_memory_remote(record: dict) -> None:
    if record.get("deleted_at"):
        return
    value = record.get("value")
    if isinstance(record.get("id"), str) and value is not None:
        save_memory(record["id"], value)


def _sync_before_shutdown(supabase, sync) -> None:
    if supabase is None or sync is None:
        return
    if not supabase.is_connected():
        return
    try:
        if supabase.internet_available():
            sync.synchronize({"betty_memory": _apply_memory_remote})
    except (SupabaseError, SupabaseUnavailable):
        pass
    finally:
        try:
            sync.close()
        except Exception:
            pass
        try:
            supabase.close()
        except Exception:
            pass


def run_android() -> None:
    if not is_android():
        print("[Betty] Esta interface foi criada para Termux/Android.")
        return

    supabase = None
    sync = None
    try:
        supabase = SupabaseClient()
        sync = SyncEngine(supabase=supabase, device_id=device_id())
        if supabase.recover_session():
            print("[Betty] Sessão Supabase recuperada.")
    except SupabaseError as error:
        print(f"[Betty] Supabase indisponível em modo local: {error}")
        supabase = None
        sync = SyncEngine(device_id=device_id())

    print("[Betty] Interface texto Android iniciada.")
    _print_help()
    history = ""
    while True:
        try:
            command = input(">>> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n[Betty] Encerrada.")
            _sync_before_shutdown(supabase, sync)
            return
        if not command:
            continue

        lower = command.casefold()
        if lower in {"sair", "exit", "quit"}:
            print("[Betty] Encerrada.")
            _sync_before_shutdown(supabase, sync)
            return
        if lower in {"ajuda", "help"}:
            _print_help()
            continue
        if lower in {"status", "estado"}:
            if sync:
                status = sync.status()
                account = "conectada" if supabase and supabase.is_connected() else "desconectada"
                print(
                    f"Conta: {account}; dispositivo: {status['device_id']}; "
                    f"operações pendentes: {status['pending']}"
                )
            continue
        if lower in {"sync", "sincronizar", "sincronização"}:
            if not supabase or not supabase.is_connected():
                print("[Betty] Faça login antes de sincronizar.")
                continue
            try:
                sync.synchronize({"betty_memory": _apply_memory_remote})
                print("[Betty] Sincronização concluída.")
            except (SupabaseError, SupabaseUnavailable) as error:
                print(f"[Betty] Sincronização offline: {error}")
            continue
        if lower in {"logout", "sair da conta"}:
            if supabase:
                supabase.disconnect()
                print("[Betty] Conta desconectada.")
            continue
        if lower == "agenda":
            reminders = list_today_reminders()
            print("Agenda hoje: " + (
                "; ".join(f"{r['due_at'][11:16]} {r['title']}" for r in reminders)
                or "vazia"
            ))
            continue
        if lower in {"pendentes", "pendentes agenda"}:
            reminders = list_pending_reminders()
            print("Pendentes: " + (
                "; ".join(f"{r['legacy_id']} {r['title']}" for r in reminders)
                or "nenhum"
            ))
            continue
        if lower == "memoria":
            memory = load_memory()
            print("Memória: " + (str(memory) if memory else "vazia"))
            continue
        if lower.startswith("lembrar ") and "=" in command:
            key, value = command[len("lembrar "):].split("=", 1)
            save_memory(key.strip(), value.strip())
            if sync and supabase and supabase.is_connected():
                sync.enqueue_upsert(
                    "betty_memory",
                    key.strip(),
                    {
                        "id": key.strip(),
                        "value": value.strip(),
                        "updated_at": __import__("datetime").datetime.now(
                            __import__("datetime").timezone.utc
                        ).isoformat(),
                    },
                )
            print("[Betty] Informação salva na memória.")
            continue
        if lower == "login" or lower.startswith("login ") or lower == "cadastro" or lower.startswith("cadastro "):
            parts = command.strip().split(maxsplit=2)
            email = parts[1].strip() if len(parts) >= 2 else ""
            if not email:
                print("[Betty] Use: login e@dominio")
                continue
            password = getpass.getpass("Senha: ")
            if not password:
                print("[Betty] É necessário informar uma senha.")
                continue
            if supabase is None:
                try:
                    supabase = SupabaseClient()
                    sync = SyncEngine(supabase=supabase, device_id=device_id())
                except SupabaseError as error:
                    print(f"[Betty] Não foi possível configurar o Supabase: {error}")
                    continue
            try:
                if lower.startswith("cadastro"):
                    supabase.sign_up(email, password)
                    print("[Betty] Cadastro solicitado. Confirme o e-mail se necessário.")
                else:
                    supabase.sign_in(email, password)
                    print("[Betty] Login concluído.")
            except (SupabaseAuthError, SupabaseUnavailable, SupabaseError) as error:
                print(f"[Betty] Falha de conta: {error}")
            continue

        try:
            response = conversar(command, history)
            print(f"[Betty] {response}")
            history = "\n".join(
                (history + f"\nUsuário: {command}\nBetty: {response}").splitlines()[-20:]
            )
        except RuntimeError as error:
            print(f"[Betty] Ollama indisponível: {error}")
