"""Public AVS commands, prompts, and output."""

from __future__ import annotations

import argparse
import copy
import getpass
import json
import os
import sys
from pathlib import Path

from aviso import __version__
from aviso.browser import cached_version
from aviso.client import Client
from aviso.cli.start import run_start
from aviso.config import DEFAULTS, Settings, load_settings, read_config, set_user_agent
from aviso.errors import AvsError, ConfigError, VerificationRequired
from aviso.paths import detect_paths
from aviso.services.account import account_status
from aviso.services.auth import AuthService
from aviso.services.installation import install_self, resolve_executable, uninstall_self
from aviso.services.useragent import refresh_default_version
from aviso.stores.credentials import KEYS, credential_pair, credential_status
from aviso.stores.session import SessionStore
from aviso.stores.usage import UsageStore
from aviso.telemetry import UsageTracker
from aviso.ui.progress import Progress, format_bytes


def common(parser):
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="output JSON tanpa animasi")
    parser.add_argument("--quiet", action="store_true", default=argparse.SUPPRESS, help="tanpa spinner/footer jaringan")
    parser.add_argument("--no-spinner", action="store_true", default=argparse.SUPPRESS)
    parser.add_argument("--color", choices=("auto", "always", "never"), default=argparse.SUPPRESS)
    parser.add_argument("--user-agent", default=argparse.SUPPRESS, help="override UA untuk command ini")


def positive_int(value):
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("gunakan bilangan bulat positif") from exc
    if not 1 <= number <= 86400:
        raise argparse.ArgumentTypeError("nilai harus 1–86400")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="avs", description="AVISO HTTP-only CLI")
    parser.add_argument("--version", action="version", version=f"avs {__version__}")
    common(parser)
    sub = parser.add_subparsers(dest="command", required=True)
    install = sub.add_parser("install", help="pasang binary sesuai pengguna root/non-root")
    common(install)
    install.add_argument("--dry-run", action="store_true")
    install.add_argument("--bin-dir", type=Path)
    uninstall = sub.add_parser("uninstall", help="hapus instalasi dengan konfirmasi/backup")
    common(uninstall)
    uninstall.add_argument("--yes", "-y", action="store_true")
    uninstall.add_argument("--backup", action="store_true")
    uninstall.add_argument("--backup-path", type=Path)
    uninstall.add_argument("--keep-data", action="store_true")
    uninstall.add_argument("--bin-dir", type=Path)
    login = sub.add_parser("login", help="login dan verifikasi email bila diminta")
    common(login)
    login.add_argument("--email")
    login.add_argument("--password", help="prompt/environment disarankan untuk menjaga riwayat shell")
    login.add_argument("--non-interactive", action="store_true")
    login.add_argument("--save-password", action="store_true")
    login.add_argument("--verify", action="store_true", help="lanjutkan verifikasi pending")
    status = sub.add_parser("status", help="tampilkan informasi akun dari sesi tersimpan")
    common(status)
    start = sub.add_parser("start", help="kerjakan surfing atau YouTube views melalui HTTP")
    common(start)
    types = start.add_mutually_exclusive_group(required=True)
    types.add_argument("--surfing", action="store_true")
    types.add_argument("--youtube-views", action="store_true")
    start.add_argument("--retry-delay", type=positive_int, help="jeda saat tugas kosong; default 20 detik/config")
    start.add_argument("--max-tasks", type=positive_int, help="batas task yang dicoba dimulai dalam sesi ini")
    start.add_argument("--debug", action="store_true", help="simpan event yang telah disamarkan pada log privat")
    start.add_argument("--discard-pending", action="store_true", help="lepaskan journal lokal setelah memeriksa task sebelumnya di AVISO")
    env = sub.add_parser("env", help="lihat status credential file/environment dengan nilai tersamarkan")
    common(env)
    usage = sub.add_parser("usage", help="penggunaan HTTP AVS hari ini, default WIB")
    common(usage)
    dates = usage.add_mutually_exclusive_group()
    dates.add_argument("--date")
    dates.add_argument("--days", type=int)
    ua = sub.add_parser("useragent", help="lihat, set, atau reset user-agent")
    common(ua)
    ua.add_argument("--latest", action="store_true", help="pulihkan profil Pixel 8 Pro dengan Chrome Android Stable terbaru")
    ua_sub = ua.add_subparsers(dest="ua_action")
    setter = ua_sub.add_parser("set", help="simpan UA ke config.toml")
    common(setter)
    setter.add_argument("value")
    reset = ua_sub.add_parser("reset", help="hapus override UA pada file konfigurasi")
    common(reset)
    return parser


def _prompt(text: str, *, secret: bool = False) -> str:
    if secret:
        return getpass.getpass(text, stream=sys.stderr)
    print(text, end="", file=sys.stderr, flush=True)
    return input()


def _confirm(text: str) -> bool:
    try:
        return _prompt(text).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _run(args, settings, client, store, progress, tracker) -> dict:
    paths = settings.paths
    if args.command == "start":
        return run_start(args, settings, client, tracker, progress)
    if args.command == "install":
        def initialize_profile():
            current = load_settings(paths, user_agent=getattr(args, "user_agent", None))
            version = None
            if current.user_agent_source == "default":
                version = refresh_default_version(current, tracker, progress)
                current = load_settings(paths, user_agent=getattr(args, "user_agent", None))
            return {"user_agent": current.user_agent,
                    "chrome_version": version.version if version else None,
                    "chrome_version_source": version.source if version else "custom",
                    "session_matches": SessionStore(paths).ua_match(current.user_agent)}
        return install_self(paths, dry_run=args.dry_run, initialize_user_agent=initialize_profile)
    if args.command == "uninstall":
        backup = args.backup or args.backup_path is not None
        if not args.yes:
            if not sys.stdin.isatty():
                raise ConfigError("Uninstall noninteraktif memerlukan --yes.")
            print(f"Binary: {paths.binary}\nDir: {paths.data}", file=sys.stderr)
            if not _confirm("Do you want to uninstall this app? [y/N] "):
                return {"cancelled": True}
            if not backup:
                backup = _confirm("Backup konfigurasi dan sesi sebelum uninstall? [y/N] ")
        return uninstall_self(paths, backup=backup, backup_path=args.backup_path, keep_data=args.keep_data)
    if args.command == "usage":
        return store.report(selected_date=args.date, days=args.days if args.days is not None else 1)
    if args.command == "env":
        return credential_status(paths)
    if args.command == "useragent":
        if args.latest and args.ua_action == "set":
            raise ConfigError("--latest tidak dapat digabung dengan set UA custom.")
        if args.ua_action in ("set", "reset"):
            set_user_agent(paths, args.value if args.ua_action == "set" else None)
            settings = load_settings(paths, user_agent=getattr(args, "user_agent", None))
        version = None
        if args.latest or args.ua_action == "reset":
            if args.latest:
                set_user_agent(paths, None)
            version = refresh_default_version(settings, tracker, progress, force=True)
            settings = load_settings(paths, user_agent=getattr(args, "user_agent", None))
        if settings.user_agent_source == "default" and version is None:
            version = cached_version(paths)
        raw = read_config(paths)
        return {"user_agent": settings.user_agent, "source": settings.user_agent_source,
                "configured_user_agent": raw.get("http", {}).get("user_agent"),
                "chrome_version": version.version if version and settings.user_agent_source == "default" else None,
                "chrome_version_source": version.source if version and settings.user_agent_source == "default" else "custom",
                "config": str(paths.config), "session_matches": SessionStore(paths).ua_match(settings.user_agent)}
    if args.command == "status":
        account = account_status(settings, client,
            on_relogin=lambda: progress.notice("Sesi berakhir; login ulang otomatis dengan credential yang tersedia."))
        return {"account": account, "dir": str(paths.data), "binary": str(resolve_executable().path)}
    interactive = sys.stdin.isatty() and not args.non_interactive
    if args.verify:
        code = os.environ.get("AVISO_2FA_CODE")
        if not code and interactive:
            progress.clear()
            code = _prompt("Kode verifikasi email: ", secret=True)
        if not code:
            raise VerificationRequired("Set AVISO_2FA_CODE lalu jalankan avs login --verify.")
        return AuthService(settings, client).verify(code)
    email, password = credential_pair(paths, email=args.email, password=args.password)
    if interactive:
        if not email:
            email = _prompt("Email: ").strip()
        if not password:
            password = _prompt("Password: ", secret=True)
    if not email or not password or len(email) > 320 or len(password) > 4096:
        raise ConfigError("Email/password belum lengkap; gunakan prompt, flag, atau environment AVISO.")
    if settings.user_agent_source == "default":
        refresh_default_version(settings, tracker, progress)
        settings = load_settings(paths, user_agent=getattr(args, "user_agent", None))
        client.settings = settings
    service = AuthService(settings, client)
    result = service.start(email, password, save_password=args.save_password)
    if result.get("verification_required"):
        code = os.environ.get("AVISO_2FA_CODE")
        if not code and interactive:
            progress.clear()
            code = _prompt("Kode verifikasi email: ", secret=True)
        if not code:
            raise VerificationRequired("Kode email diperlukan. Set AVISO_2FA_CODE lalu jalankan avs login --verify.")
        result = service.verify(code, password_to_save=password if args.save_password else None)
    return result


def _print_result(command: str, result: dict) -> None:
    if command == "start":
        print("Runner dihentikan." if result["stopped"] else "Sesi runner selesai.")
        print(f"Type: {result['kind']} | Started: {result['started']} | Confirmed: {result['confirmed']} | "
              f"Rejected: {result['rejected']} | Cancelled: {result['cancelled']} | Unknown: {result['unknown']}")
        print(f"Reward menurut server: {result['server_reported_reward_rub']} руб. | Elapsed: {result['elapsed_seconds']:g}s")
    elif command == "install":
        print("Rencana instalasi" if result["dry_run"] else "Instalasi berhasil")
        print(f"Owner: {result['owner']} (uid={result['uid']}, {result['role']})")
        print(f"Mode: {result['mode']}\nBinary: {result['binary']}\nDir: {result['dir']}")
        if result.get("user_agent"):
            print(f"User-Agent: {result['user_agent']}")
        if result.get("chrome_version"):
            print(f"Chrome Android Stable: {result['chrome_version']} ({result['chrome_version_source']})")
        if result.get("session_matches") is False:
            print("UA sesi berbeda; login ulang diperlukan sebelum request akun.")
        if result.get("in_path") is False:
            print("Direktori binary belum ada di PATH; tambahkan sesuai shell Anda.")
    elif command == "uninstall":
        print("Uninstall dibatalkan." if result.get("cancelled") else "Uninstall selesai.")
        if result.get("backup"):
            print(f"Backup: {result['backup']}")
    elif command == "useragent":
        print(f"User-Agent: {result['user_agent']}\nSource: {result['source']}\nConfig: {result['config']}")
        if result.get("chrome_version"):
            print(f"Chrome Android Stable: {result['chrome_version']} ({result['chrome_version_source']})")
        if result["session_matches"] is False:
            print("UA sesi berbeda; login ulang diperlukan sebelum request akun.")
    elif command == "usage":
        totals = result["totals"]
        print(f"Usage: {result['from']} — {result['to']} ({result['timezone']})")
        print(f"Requests: {totals['requests']}\nIN: {format_bytes(totals['bytes_received'])}\nOUT: {format_bytes(totals['bytes_sent'])}\nTOTAL: {format_bytes(totals['total_bytes'])}")
        for day in result["days"]:
            for name, values in sorted(day["by_command"].items()):
                print(f"  {day['date']} {name}: IN {format_bytes(values['bytes_received'])}, OUT {format_bytes(values['bytes_sent'])}")
        print(f"Basis: estimasi HTTP AVS (body terkompresi + header)\nDir: {result['directory']}")
    elif command == "env":
        print(f"Env: {result['file']}")
        for key in KEYS:
            field = result["stored"][key]
            value = field["value"] or '\"\"'
            state = "diset" if field["is_set"] else "kosong"
            print(f"{key}={value} [{state}]")
        states = [f"{key}={'diset' if result['environment'][key]['is_set'] else 'kosong'}" for key in KEYS]
        sources = [f"{key}={result['effective'][key]['source'] or '-'}" for key in KEYS]
        print("Environment Linux: " + ", ".join(states))
        print("Sumber login: " + ", ".join(sources))
        print("Siap login: " + ("ya" if result["ready"] else "tidak"))
    elif command == "status":
        account = result["account"]
        for label, value in (("ID", account["id"]), ("Ник", account["nickname"]), ("Статус", account["rank"]),
                             ("Balance", account["balance"]), ("Email", account.get("email") or "-"),
                             ("Dir", result["dir"]), ("Binary", result["binary"])):
            print(f"{label}: {value}")
    else:
        print("Login berhasil; sesi akun sudah diverifikasi.")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    json_mode = bool(getattr(args, "json", False))
    progress = tracker = client = None
    result, error, code = None, None, 0
    try:
        paths = detect_paths(bin_dir=getattr(args, "bin_dir", None))
        if args.command == "uninstall" or (args.command == "install" and args.dry_run):
            settings = Settings(paths, copy.deepcopy(DEFAULTS), "default")
        else:
            settings = load_settings(paths, user_agent=getattr(args, "user_agent", None))
        progress = Progress(settings, quiet=getattr(args, "quiet", False), json_mode=json_mode,
                            no_spinner=getattr(args, "no_spinner", False), color=getattr(args, "color", None))
        store = UsageStore(paths, settings.usage["timezone"], settings.usage["retention_days"])
        tracker = UsageTracker(store, args.command, progress.warning)
        # Chrome metadata uses its own cookie-free client only when requested.
        client = Client(settings, tracker, progress) if args.command in ("login", "status", "start") else None
        result = _run(args, settings, client, store, progress, tracker)
        if args.command == "start" and result.get("stopped"):
            code = 130
    except AvsError as exc:
        error, code = {"type": type(exc).__name__, "message": str(exc)}, exc.exit_code
    except (EOFError, KeyboardInterrupt):
        error, code = {"type": "Cancelled", "message": "Operasi dibatalkan."}, 130
    except OSError:
        error, code = {"type": "FileError", "message": "Operasi lokal gagal; periksa izin dan ruang penyimpanan."}, 1
    except Exception:
        error, code = {"type": "InternalError", "message": "Kesalahan internal AVS; detail sensitif tidak ditampilkan."}, 1
    finally:
        if client is not None:
            client.close()
        if tracker is not None:
            tracker.flush()
        if progress is not None:
            progress.close()
    network = tracker.summary() if tracker is not None else None
    if error:
        if json_mode:
            print(json.dumps({"error": error, "network": network}, ensure_ascii=False))
        else:
            print(error["message"], file=sys.stderr)
    elif json_mode:
        if args.command in ("login", "status", "start") or (network is not None and network["requests"]):
            result["network"] = network
        print(json.dumps(result, ensure_ascii=False))
    else:
        _print_result(args.command, result)
    if progress is not None and network is not None:
        progress.footer(network)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
