"""Subcomandos: ``doctor``, ``backup``, ``restore``, ``memoria``, ``skills``, ``perfil``, ``profile``.

Sem subcomando, ``betty`` inicia a assistente normalmente.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import zipfile
from pathlib import Path

BACKUP_FORMAT = 1
_SYMBOLS = {"ok": "✔", "aviso": "!", "falha": "✘"}


def _legacy_files() -> dict[str, Path]:
    from .memory import MEMORY_FILE
    from .skills.agenda import AGENDA_FILE

    return {"memory.json": Path(MEMORY_FILE), "agenda.json": Path(AGENDA_FILE)}


def cmd_doctor(args) -> int:
    from .diagnostics import snapshot
    from .health import FAIL, run_all

    if getattr(args, "reparar", False):
        for linha in snapshot.repair():
            print(f" • {linha}")
        print()
    checks = run_all()
    if getattr(args, "completo", True):
        checks += snapshot.check_module_integrity()
    width = max(len(check.name) for check in checks)
    for check in checks:
        print(f" {_SYMBOLS.get(check.status, '?')} {check.name.ljust(width)}  {check.detail}")
        if check.hint and check.status != "ok":
            print(f"   {' ' * width}  → {check.hint}")
    failures = sum(1 for check in checks if check.status == FAIL)
    warnings = sum(1 for check in checks if check.status == "aviso")
    print(f"\n{len(checks)} verificações: {failures} falha(s), {warnings} aviso(s).")
    print("\nComparado com a última inicialização saudável:")
    for linha in snapshot.compare_with_last_healthy(checks):
        print(f" • {linha}")
    if getattr(args, "relatorio", False):
        print(f"\nRelatório reproduzível: {snapshot.write_report(checks)}")
    return 1 if failures else 0


def create_backup(destination: Path, *, store=None) -> Path:
    from .memory_store import get_store

    store = store or get_store()
    destination = Path(destination)
    if destination.is_dir() or not destination.suffix:
        destination.mkdir(parents=True, exist_ok=True)
        destination = destination / time.strftime("betty-backup-%Y%m%d-%H%M%S.zip")
    included = []
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in _legacy_files().items():
            if path.is_file():
                archive.write(path, name)
                included.append(name)
        archive.writestr(
            "memories.json",
            json.dumps(store.export_records(), ensure_ascii=False, indent=1),
        )
        included.append("memories.json")
        if hasattr(store, "export_graph"):
            archive.writestr("memory_graph.json",
                             json.dumps(store.export_graph(), ensure_ascii=False, indent=1))
            included.append("memory_graph.json")
        preferences = _preferences_file()
        if preferences.is_file():
            archive.write(preferences, "features.json")
            included.append("features.json")
        archive.writestr(
            "manifest.json",
            json.dumps(
                {"format": BACKUP_FORMAT, "created_at": time.time(), "files": included},
                indent=1,
            ),
        )
    return destination


def restore_backup(source: Path, *, store=None) -> list[str]:
    from .memory_store import get_store

    store = store or get_store()
    restored = []
    with zipfile.ZipFile(source) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("format") != BACKUP_FORMAT:
            raise ValueError(f"formato de backup não suportado: {manifest.get('format')}")
        names = set(archive.namelist())
        for name, path in _legacy_files().items():
            if name in names:
                data = archive.read(name)
                json.loads(data)  # valida antes de sobrescrever
                temporary = path.with_suffix(".restore-tmp")
                temporary.write_bytes(data)
                temporary.replace(path)
                restored.append(name)
        if "memories.json" in names:
            store.import_records(json.loads(archive.read("memories.json")))
            restored.append("memories.json")
        if "memory_graph.json" in names and hasattr(store, "import_graph"):
            store.import_graph(json.loads(archive.read("memory_graph.json")))
            restored.append("memory_graph.json")
        if "features.json" in names:
            data = archive.read("features.json")
            json.loads(data)
            _preferences_file().write_bytes(data)
            restored.append("features.json")
    return restored


def _preferences_file() -> Path:
    from .platform import betty_data_dir

    return betty_data_dir() / "features.json"


def cmd_backup(args) -> int:
    path = create_backup(Path(args.destino))
    print(f"Backup criado: {path}")
    return 0


def cmd_restore(args) -> int:
    source = Path(args.arquivo)
    if not source.is_file():
        print(f"Arquivo não encontrado: {source}")
        return 1
    if not args.yes:
        answer = input(
            "Isso substitui memória, agenda e memórias estruturadas atuais. "
            "Um backup automático será feito antes. Continuar? [s/N] "
        )
        if answer.strip().lower() not in {"s", "sim", "y", "yes"}:
            print("Cancelado.")
            return 1
    from .platform import betty_data_dir

    safety = create_backup(betty_data_dir() / "backups")
    print(f"Backup de segurança: {safety}")
    restored = restore_backup(source)
    print(f"Restaurado: {', '.join(restored) or 'nada'}")
    return 0


def cmd_memoria(args) -> int:
    from .memory_store import get_store

    store = get_store()
    if args.buscar:
        records = store.recall(" ".join(args.buscar), limit=20)
    else:
        records = store.active()
    for record in records:
        expires = (
            f" (expira {time.strftime('%Y-%m-%d', time.localtime(record.expires_at))})"
            if record.expires_at else ""
        )
        print(f"#{record.id} [{record.kind}] {record.content}{expires}")
    conflicts = store.conflicts()
    if conflicts and not args.buscar:
        print("\nInformações que mudaram (a mais nova vale):")
        for conflict in conflicts:
            print(f"  {conflict.key}: “{conflict.previous.content}” → “{conflict.current.content}”")
    return 0


def _feature_name(raw: str) -> str:
    from .features import resolve

    feature = resolve(raw)
    if feature is None:
        raise SystemExit(f"Funcionalidade desconhecida: {raw} (veja `betty skills`).")
    return feature.name


def _fmt_interval(seconds) -> str:
    if not seconds:
        return "—"
    if seconds < 1:
        return f"{1 / seconds:.0f}/s"
    if seconds < 120:
        return f"{seconds:.0f}s"
    if seconds < 7200:
        return f"{seconds / 60:.0f}min"
    return f"{seconds / 3600:.0f}h"


def cmd_skills(args) -> int:
    from .features import FEATURES, get_manager

    manager = get_manager()
    action = args.acao
    if action in (None, "listar"):
        print(f"Perfil: {manager.profile()} (efetivo: {manager.effective_profile()})\n")
        for name in FEATURES:
            st = manager.status(name)
            reason = f" — {st['reason']}" if st["reason"] else ""
            print(f" {name:<19} {st['state']:<11} {_fmt_interval(st['interval']):>7}  "
                  f"[{st['classification']}]{reason}")
        return 0
    if action == "consumo":
        print("Consumo aproximado medido na Betty em execução: use `betty profile live`.")
        return 0
    if not args.nome:
        raise SystemExit("Informe a funcionalidade.")
    name = _feature_name(args.nome)
    profile = args.perfil
    if action == "pausar":
        minutes = float(args.valor) if args.valor else None
        manager.pause(name, minutes=minutes, reason=args.motivo or "")
        print(f"{name} pausada" + (f" por {minutes:g} min." if minutes else " até você retomar."))
    elif action == "retomar":
        manager.resume(name)
        print(f"{name} retomada.")
    elif action in ("ativar", "desativar"):
        manager.set_enabled(name, action == "ativar", profile=profile)
        print(f"{name} {action[:-1]}da no perfil {profile or manager.profile()}.")
    elif action == "padrao":
        manager.set_enabled(name, None, profile=profile)
        manager.set_interval(name, None, profile=profile)
        manager.set_auto(name, None, profile=profile)
        print(f"Exceções de {name} removidas.")
    elif action == "intervalo":
        if not args.valor:
            raise SystemExit("Informe o intervalo em segundos.")
        manager.set_interval(name, float(args.valor), profile=profile)
        print(f"Intervalo de {name}: {_fmt_interval(float(args.valor))}.")
    elif action == "auto":
        value = (args.valor or "").lower() in {"on", "sim", "1", "true", "liga"}
        manager.set_auto(name, value, profile=profile)
        print(f"Execução automática de {name}: {'ligada' if value else 'só sob demanda'}.")
    elif action == "motivo":
        st = manager.status(name)
        print(f"{name}: {st['state']}" + (f" — {st['reason']}" if st["reason"] else ""))
    return 0


def cmd_perfil(args) -> int:
    from .features import get_manager, machine_profile

    manager = get_manager()
    if args.nome:
        manager.set_profile(args.nome)
        print(f"Perfil definido: {args.nome}. Reinicie a Betty para Discord e voz; o resto muda na hora.")
    else:
        print(f"Perfil atual: {manager.profile()} (efetivo: {manager.effective_profile()})")
        print(f"Recomendado para esta máquina: {machine_profile()}")
    return 0


def cmd_profile(args) -> int:
    from .diagnostics import profile as prof

    if args.modo == "live":
        report = prof.run_live(args.segundos, pid=args.pid)
    elif args.modo == "bench":
        report = {"system": prof.sampler.system_snapshot(), "bench": prof.run_bench()}
    else:
        print("Medindo cenários isolados (dados temporários; a Betty real não é afetada)…")
        profiles = None
        if args.perfis:
            from .diagnostics.harness import FEATURES as HARNESS
            from .features import FEATURES

            profiles = {}
            for name in ("economica", "equilibrada", "completa"):
                enabled = []
                for feature in FEATURES:
                    harness_name = {"battery_monitor": "battery"}.get(feature, feature)
                    on = FEATURES[feature].profiles.get(name, (True, None))[0]
                    if on and harness_name in HARNESS:
                        enabled.append(harness_name)
                profiles[name] = ["core", "memory_store"] + enabled
        report = prof.run_scenarios(args.segundos, profiles=profiles)
    path = prof.save_report(report, args.modo)
    print(prof.render_markdown(report))
    print(f"Relatório salvo em {path} (e .md ao lado).")
    return 0


def cmd_docs(args) -> int:
    from .docs_gen import generate, write

    if args.arquivo:
        print(f"Documentação gerada em {write(args.arquivo)}")
    else:
        print(generate())
    return 0


def _avatar_value(field_type, raw: str):
    if field_type in (bool, "bool"):
        lowered = raw.strip().casefold()
        if lowered not in {"1", "0", "true", "false", "sim", "nao", "não", "on", "off"}:
            raise ValueError(f"use sim/não, não {raw!r}")
        return lowered in {"1", "true", "sim", "on"}
    if field_type in (float, "float"):
        return float(raw.replace(",", "."))
    if field_type in (int, "int"):
        return int(raw)
    return raw


def _avatar_test(seconds: float) -> int:
    """Abre o renderizador sozinho, percorre as expressões e simula fala."""
    import threading

    from .avatar import config as acfg
    from .avatar.estado import EXPRESSIONS, VisualState
    from .avatar.renderer import ProcessRenderer, display_available

    ok, reason = display_available()
    if not ok:
        print(f"Não dá para abrir o avatar aqui: {reason}.")
        return 1
    events = []
    ready = threading.Event()

    def on_event(message):
        events.append(message)
        if message.get("ev") in ("ready", "error"):
            ready.set()

    renderer = ProcessRenderer(on_event)
    config = acfg.load()
    config.enabled = config.visible = True
    if not renderer.start([config.to_message(), VisualState().to_message(), {"cmd": "show"}]):
        print(f"Falhou: {renderer.last_error}")
        return 1
    ready.wait(10)
    pid = renderer.pid
    print(f"Renderizador PID {pid}: {next((e for e in events if e.get('ev') == 'ready'), events[:1])}")
    passo = max(0.6, seconds / (len(EXPRESSIONS) + 2))
    try:
        for expression in EXPRESSIONS:
            for talking in (False, True):
                renderer.send(VisualState(expression=expression, talking=talking).to_message())
                time.sleep(passo / 2)
            print(f"  {expression}")
        renderer.send({"cmd": "react", "kind": "surprised"})
        time.sleep(passo)
    finally:
        renderer.stop()
    erros = [e for e in events if e.get("ev") == "error"]
    print("Encerrado." + (f" Erros: {erros}" if erros else " Sem erros."))
    return 1 if erros else 0


def cmd_avatar(args) -> int:
    from dataclasses import fields

    from .avatar import config as acfg
    from .commands.avatar import describe_status

    running = acfg.read_status() is not None
    aplica = ("aplicado à Betty em execução" if running
              else "vale quando a Betty iniciar (ela não está rodando agora)")
    acao = args.acao
    if acao == "status":
        status = acfg.read_status()
        if status is None:
            from .avatar.renderer import display_available

            config = acfg.load()
            ok, reason = display_available()
            print(describe_status({"ativado": config.enabled, "visivel": False,
                                   "renderizador": "parado (a Betty não está rodando)",
                                   "expressao": "-", "animacao": "-", "configuracao": config.__dict__,
                                   "erro": "" if ok else reason}))
        else:
            print(describe_status(status))
            print(f"  backend: {status.get('backend') or '-'}  PID do renderizador: "
                  f"{status.get('pid_renderizador') or '-'}")
        from .avatar.assets import AssetSet

        try:
            assets = AssetSet.load(acfg.load().assets).describe()
            print(f"  imagens: {assets['pasta']} — {len(assets['expressoes'])} expressões"
                  + (f"; ausentes: {', '.join(assets['ausentes'])}" if assets["ausentes"] else "")
                  + (f"; erros: {'; '.join(assets['erros'])}" if assets["erros"] else ""))
        except Exception as error:
            print(f"  imagens: erro ao ler ({error})")
        return 0
    changes = {"ativar": {"enabled": True, "visible": True}, "desativar": {"enabled": False},
               "mostrar": {"enabled": True, "visible": True}, "ocultar": {"visible": False}}
    if acao in changes:
        acfg.save(**changes[acao])
        print(f"Avatar: {acao} ({aplica}).")
        return 0
    if acao == "testar":
        return _avatar_test(float(args.chave or args.valor or 12))
    # configuracao
    types = {f.name: f.type for f in fields(acfg.AvatarConfig)}
    if not args.chave:
        config = acfg.load()
        for name in types:
            print(f"  {name} = {getattr(config, name)}")
        print("Mude com: betty avatar configuracao <opção> <valor> "
              "(ex.: scale 1.5, opacity 0.8, position superior-esquerdo, assets meu-conjunto)")
        return 0
    if args.chave not in types or args.valor is None:
        print(f"Opções: {', '.join(types)}")
        return 1
    try:
        config = acfg.save(**{args.chave: _avatar_value(types[args.chave], args.valor)})
    except ValueError as error:
        print(f"Valor inválido: {error}")
        return 1
    print(f"{args.chave} = {getattr(config, args.chave)} ({aplica}).")
    return 0


def cmd_config(args) -> int:
    from .config import load_dotenv
    from .configuracao import render, validate

    load_dotenv()
    print(render())
    problems = validate()
    for problem in problems:
        print(f" ! {problem}")
    return 1 if problems else 0


def cmd_atualizar(args) -> int:
    from .atualizador import run_interactive

    return run_interactive()


def cmd_painel(args) -> int:
    import time as _time

    from .painel import open_panel

    url = open_panel(browser=not args.sem_navegador)
    if not url:
        print("Não consegui iniciar a Central de Controle.")
        return 1
    print(f"Central de Controle em {url} (só neste computador). Ctrl+C encerra.", flush=True)
    print("Com a Betty fechada, o painel mostra só o que dá para ler do disco.")
    try:
        while True:
            _time.sleep(3600)
    except KeyboardInterrupt:
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="betty", description="Assistente Betty")
    sub = parser.add_subparsers(dest="comando")
    doctor = sub.add_parser("doctor", help="verifica dependências, configuração, serviços e tarefas")
    doctor.add_argument("--reparar", action="store_true", help="aplica correções seguras antes")
    doctor.add_argument("--relatorio", action="store_true", help="grava um relatório JSON reproduzível")
    doctor.add_argument("--rapido", dest="completo", action="store_false",
                        help="pula a importação de todos os módulos")
    doctor.set_defaults(func=cmd_doctor)
    backup = sub.add_parser("backup", help="exporta memória, agenda e memórias estruturadas")
    backup.add_argument("destino", nargs="?", default=".")
    backup.set_defaults(func=cmd_backup)
    restore = sub.add_parser("restore", help="restaura um backup")
    restore.add_argument("arquivo")
    restore.add_argument("-y", "--yes", action="store_true", help="não pedir confirmação")
    restore.set_defaults(func=cmd_restore)
    memoria = sub.add_parser("memoria", help="lista ou busca memórias estruturadas")
    memoria.add_argument("buscar", nargs="*")
    memoria.set_defaults(func=cmd_memoria)
    skills = sub.add_parser("skills", help="estado, pausa e configuração das funcionalidades")
    skills.add_argument("acao", nargs="?", choices=[
        "listar", "pausar", "retomar", "ativar", "desativar", "intervalo", "auto",
        "motivo", "padrao", "consumo",
    ])
    skills.add_argument("nome", nargs="?")
    skills.add_argument("valor", nargs="?", help="minutos (pausar), segundos (intervalo) ou on/off (auto)")
    skills.add_argument("--motivo", default="")
    skills.add_argument("--perfil", default=None, help="aplica a exceção só a este perfil")
    skills.set_defaults(func=cmd_skills)
    perfil = sub.add_parser("perfil", help="mostra ou define o perfil de recursos")
    perfil.add_argument("nome", nargs="?", choices=["padrao", "economica", "equilibrada", "completa", "auto"])
    perfil.set_defaults(func=cmd_perfil)
    profile = sub.add_parser("profile", help="mede o consumo real (cenários, Betty em execução ou benchmarks)")
    profile.add_argument("modo", nargs="?", default="scenarios", choices=["scenarios", "live", "bench"])
    profile.add_argument("--segundos", type=float, default=15.0)
    profile.add_argument("--pid", type=int, default=None)
    profile.add_argument("--perfis", action="store_true", help="inclui os cenários por perfil")
    profile.set_defaults(func=cmd_profile)
    docs = sub.add_parser("docs", help="gera a referência de comandos, ações, tarefas e plugins")
    docs.add_argument("arquivo", nargs="?", help="grava em um arquivo (ex.: docs/referencia.md)")
    docs.set_defaults(func=cmd_docs)
    avatar = sub.add_parser("avatar", help="controla o avatar visual (PNGTuber)")
    avatar.add_argument("acao", choices=["status", "ativar", "desativar", "mostrar", "ocultar",
                                         "configuracao", "testar"])
    avatar.add_argument("chave", nargs="?", help="opção (configuracao) ou segundos (testar)")
    avatar.add_argument("valor", nargs="?")
    avatar.set_defaults(func=cmd_avatar)
    config = sub.add_parser("config", help="mostra todas as configurações BETTY_* (segredos ocultos)")
    config.set_defaults(func=cmd_config)
    atualizar = sub.add_parser("atualizar", help="busca atualizações no git e aplica com confirmação")
    atualizar.set_defaults(func=cmd_atualizar)
    painel = sub.add_parser("painel", help="abre a Central de Controle local")
    painel.add_argument("--sem-navegador", action="store_true", help="só mostra o endereço")
    painel.set_defaults(func=cmd_painel)
    return parser


def dispatch(argv: list[str]) -> int | None:
    """Executa um subcomando; retorna None se não houver (iniciar a Betty)."""
    if not argv:
        return None
    parser = build_parser()
    if argv[0] not in {"doctor", "backup", "restore", "memoria", "skills", "perfil", "profile", "docs", "config", "avatar",
                       "atualizar", "painel", "-h", "--help"}:
        return None
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(dispatch(sys.argv[1:]) or 0)


def entry() -> None:
    """Ponto de entrada do comando `betty`.

    Subcomandos rodam sem importar o ``main`` (que carrega voz, TTS e skills);
    sem subcomando, inicia a assistente.
    """
    exit_code = dispatch(sys.argv[1:])
    if exit_code is not None:
        raise SystemExit(exit_code)
    from .app_logging import quiet_third_party

    quiet_third_party()  # antes de importar NeMo/Kokoro/PyTorch
    from .main import run

    run()
