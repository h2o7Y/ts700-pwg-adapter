"""Canon IPP Local v2 · instalación inicial por USB en Fedora. Sin opciones, solo lectura."""

import argparse
import contextlib
import fcntl
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from bridge import Bridge, Destination, identify, uri
from discovery import candidates, canonical, valid_port

HOME = Path.home()
ROOT = HOME / ".local/share/ts700-ipp-local"
FILE = ROOT / "adaptador.zip"
CONF = ROOT / "config.json"
BACKUP = ROOT / "adaptador-anterior.zip"
NAME = "ts700-ipp-local.service"
UNIT = HOME / ".config/systemd/user" / NAME
NEW = "TS700_IPP"
OLD = "TS700_series"
TEST = "TS700_PWG"
PORT = 18685
HOST = "/run/cups/cups.sock" if Path("/run/cups/cups.sock").is_socket() else "localhost:631"
LOCAL = uri(PORT).decode()
ENV = dict(os.environ, LC_ALL="C", CUPS_SERVER=HOST)
UNIT_TEXT = """[Unit]
Description=Adaptador IPP local para Canon TS700 por USB

[Service]
Type=simple
ExecStart=/usr/bin/python3 -I -B %h/.local/share/ts700-ipp-local/adaptador.zip --servir
Restart=on-failure
RestartSec=10
NoNewPrivileges=yes
UMask=0077

[Install]
WantedBy=default.target
"""


def fail(message):
    raise SystemExit(message)


def command(*args, timeout=20):
    res = subprocess.run(
        args,
        env=ENV,
        check=False,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
    )
    if res.returncode:
        fail(res.stderr.strip() or res.stdout.strip() or f"Error al ejecutar {args[0]}")
    return res.stdout.strip()


def admin(*args):
    tool = shutil.which("lpadmin", path="/usr/sbin:/usr/bin:/sbin:/bin")
    if not tool:
        fail("No se encuentra lpadmin.")
    subprocess.run(["sudo", tool, "-h", HOST, *args], check=True, timeout=120)


def queues():
    result = {}
    p = subprocess.run(
        ["lpstat", "-v"],
        env=ENV,
        check=False,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=15,
    )
    # CUPS 2.4 returns 1 for a healthy server without configured printers.
    if not p.stdout.strip() and p.stderr.strip() == "lpstat: No destinations added.":
        return {}
    if p.returncode:
        fail(p.stderr.strip() or "CUPS no responde. Comprueba lpstat -r.")
    for line in p.stdout.splitlines():
        match = re.fullmatch(r"device for (\S+): (.+)", line)
        if not match:
            fail("No se reconoce la salida de lpstat -v. No se modifica la configuración.")
        result[match[1].casefold()] = match[2]
    return result


def original():
    q = queues()
    ports = dict.fromkeys(candidates(None))
    for target in q.values():
        match = re.fullmatch(r"ipp://(?:localhost|127[.]0[.]0[.]1):([0-9]+)/ipp/print", target)
        if match and valid_port(int(match[1])):
            ports[int(match[1])] = None
    choices = []
    for port in ports:
        try:
            uid = identify(port)
        except (OSError, ValueError, http.client.HTTPException):
            continue
        choices.append((port, uid))
    if not choices:
        fail(
            "No se detectó una Canon TS700 por USB compatible. Comprueba el cable, "
            "el encendido y el resultado de ipp-usb status. No se ha instalado nada."
        )
    if len(choices) > 1:
        fail("Hay varias Canon TS700 compatibles. Conecta solo la deseada y repite la operación.")
    port, uid = choices[0]
    print(f"Canon TS700 por USB verificada en localhost, puerto {port}.", flush=True)
    return port, uid


def preflight():
    if CONF.exists():
        saved = config()
        uid = saved["uid"]
        port = Destination(saved["target"], uid).locate()
        print(f"Canon verificada por UUID · puerto USB local {port}.")
    else:
        port, uid = original()
    if port in candidates(None):
        print(f"Detección sin usar el puerto guardado: OK (puerto {port}).", flush=True)
    else:
        print(
            "Aviso: el UUID coincide pero no aparece el puerto en los registros de ipp-usb. "
            "Comprueba ipp-usb status. No se pudo confirmar la detección tras un cambio de puerto.",
            flush=True,
        )
    with Bridge(0, port, uid, read_only=True) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            if identify(server.server_port, True) != uid:
                fail("No coincide el identificador de la impresora.")
        finally:
            server.shutdown()
            worker.join()
    print("Adaptador temporal verificado · PWG Raster · 600 ppp · A4 · doble cara por borde corto.")
    print("Comprobación de lectura terminada. No se ha impreso ni cambiado la configuración.")
    return port, uid


def config():
    if ROOT.is_symlink() or CONF.is_symlink() or not CONF.is_file():
        fail("No se encuentra la instalación propia de este adaptador.")
    saved = json.loads(CONF.read_text())
    if (
        not isinstance(saved, dict)
        or saved.get("version") != 1
        or saved.get("destination") != LOCAL
    ):
        fail("La configuración no corresponde a esta versión.")
    saved["uid"] = canonical(saved.get("uid"))
    if not valid_port(saved.get("target")):
        fail("No se reconoce el último puerto de la instalación.")
    return saved


def installed():
    if not UNIT.is_file() or UNIT.is_symlink() or UNIT.read_text() != UNIT_TEXT:
        fail("No se reconoce la unidad de usuario. No se modifica.")
    return config()


def check(expected=None):
    saved = installed()
    command("systemctl", "--user", "is-active", NAME)
    for i in range(16):
        try:
            info = {}
            if identify(PORT, True, info=info) != saved["uid"]:
                fail("El servicio no identifica a la Canon esperada.")
            version = info.get("version") or "1"
            if expected and version != expected:
                fail("No responde la versión prevista del servicio.")
            if version == "2":
                print(
                    f"Adaptador v2 · UUID verificado · puerto local de la Canon {info['port']} · CUPS {PORT}."
                )
            else:
                print("Adaptador v1 activo.")
            return
        except ConnectionRefusedError:
            if i == 15:
                raise
            time.sleep(0.25)
        except OSError as exc:
            if "HTTP 502" in str(exc):
                fail(
                    "El servicio no pudo verificar la Canon por UUID. Comprueba el cable y el encendido. "
                    "Puedes repetir --estado sin imprimir."
                )
            raise


def atomic(path, data):
    if path.is_symlink():
        fail("Ruta no válida: " + str(path))
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".ts700-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def service():
    saved = config()

    def remember(port):
        # Record only the hint. The original UUID is never learned from a replacement device.
        current = config()
        if current["uid"] == saved["uid"] and current["target"] != port:
            current["target"] = port
            atomic(CONF, json.dumps(current).encode())

    with Bridge(PORT, saved["target"], saved["uid"], read_only=False, on_change=remember) as server:
        server.serve_forever()


def version_of(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if archive.testzip() is not None or not {"__main__.py", "bridge.py", "prueba.pdf"}.issubset(
            archive.namelist()
        ):
            fail("El archivo del adaptador está incompleto.")
        return "2" if "discovery.py" in archive.namelist() else "1"


def update(restore=False):
    installed()
    if not FILE.is_file() or FILE.is_symlink() or BACKUP.is_symlink():
        fail("La instalación no coincide con la ruta esperada.")
    if queues().get(NEW.casefold()) != LOCAL:
        fail("La cola TS700_IPP no apunta al adaptador esperado. No se modifica.")
    if restore and not BACKUP.is_file():
        fail("No se ha encontrado una versión anterior.")
    with contextlib.ExitStack() as stack:
        lock = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY)
        stack.callback(os.close, lock)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fail("Ya hay una actualización en curso.")
        previous = FILE.read_bytes()
        new = (BACKUP if restore else Path(sys.argv[0])).read_bytes()
        old_version = version_of(previous)
        desired = version_of(new)
        if previous == new:
            print("Ya está instalada esa versión. Se conserva la copia anterior.")
            status()
            return
        if not restore and desired != "2":
            fail("No se ha podido validar la actualización.")
        if not restore:
            preflight()
        if command("lpstat", "-W", "not-completed", "-o", NEW):
            fail(
                "Hay trabajos en TS700_IPP. Espera a que termine la cola y vuelve a ejecutar el comando."
            )
        previous_config = CONF.read_bytes()
        if not restore:
            atomic(BACKUP, previous)
        print("Reiniciando únicamente el adaptador de usuario…", flush=True)
        try:
            atomic(FILE, new)
            command("systemctl", "--user", "restart", NAME, timeout=60)
            if restore:
                command("systemctl", "--user", "is-active", NAME)
            else:
                status(expected=desired)
        except (Exception, SystemExit, KeyboardInterrupt) as exc:
            atomic(FILE, previous)
            atomic(CONF, previous_config)
            try:
                command("systemctl", "--user", "restart", NAME, timeout=60)
            except (Exception, SystemExit) as restart:
                fail(
                    f"Se recuperaron los archivos anteriores, pero no se pudo reiniciar el servicio: {restart}"
                )
            fail(f"No se completó el cambio ({exc}). Restaurado el adaptador v{old_version}.")
        if restore:
            print(f"Restaurado el adaptador v{desired}.")
        else:
            print("Actualización completada. La copia anterior queda disponible con --volver.")
        print("Se conserva TS700_IPP. No se ha enviado nada a imprimir.")


def rollback():
    update(restore=True)


def add():
    # A source checkout is not the self-contained archive used by systemd.
    if not zipfile.is_zipfile(sys.argv[0]) or version_of(Path(sys.argv[0]).read_bytes()) != "2":
        fail(
            "Genera el archivo con python3 build.py y ejecuta python3 ts700-pwg-adapter.pyz --instalar."
        )
    if NEW.casefold() in queues():
        fail("Ya existe TS700_IPP. Se conserva sin modificar. Usa --estado para comprobarla.")
    if ROOT.exists() or ROOT.is_symlink() or UNIT.exists() or UNIT.is_symlink():
        fail("Ya existen archivos en la ruta prevista. No se sobrescriben. Usa --estado.")
    target, uid = preflight()
    with Bridge(PORT, target, uid):
        pass
    command("systemctl", "--user", "show", "--property=Version")
    ROOT.mkdir(mode=0o700, parents=True)
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    try:
        atomic(
            CONF,
            json.dumps({"uid": uid, "version": 1, "target": target, "destination": LOCAL}).encode(),
        )
        atomic(FILE, Path(sys.argv[0]).read_bytes())
        with UNIT.open("x") as f:
            f.write(UNIT_TEXT)
    except (OSError, KeyboardInterrupt):
        FILE.unlink(missing_ok=True)
        CONF.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            ROOT.rmdir()
        raise
    try:
        register()
    except (Exception, SystemExit, KeyboardInterrupt):
        # lpadmin can time out after the scheduler accepted the new queue.
        # Never delete a queue on an ambiguous install or discard pending jobs.
        print(
            "Instalación interrumpida. Revisa --estado y lpstat -v. Para retirar esta instalación usa --quitar.",
            file=sys.stderr,
        )
        raise


def register():
    print("Activando un servicio local de usuario. Para retirarlo usa --quitar.", flush=True)
    command("systemctl", "--user", "daemon-reload")
    command("systemctl", "--user", "enable", "--now", NAME)
    check()
    if NEW.casefold() in queues():
        fail("Apareció otra cola con el mismo nombre. No se sobrescribe.")
    print("Se solicitará permiso solo para crear TS700_IPP con el modelo everywhere.", flush=True)
    admin(
        "-p",
        NEW,
        "-E",
        "-D",
        "Canon TS700 - IPP local PWG",
        "-v",
        LOCAL,
        "-m",
        "everywhere",
        "-o",
        "printer-is-shared=false",
    )
    status()


def status(expected=None):
    check(expected)
    if queues().get(NEW.casefold()) != LOCAL:
        fail("No se ha podido confirmar la nueva cola TS700_IPP.")
    # CUPS 2 builds a private description asynchronously after lpadmin returns.
    for _ in range(16):
        res = subprocess.run(
            ["lpoptions", "-p", NEW, "-l"], env=ENV, check=False, capture_output=True, timeout=8
        )
        if res.returncode == 0 and b"DuplexTumble" in res.stdout and b"A4" in res.stdout:
            break
        time.sleep(0.5)
    else:
        fail("CUPS todavía no confirma el dúplex A4. No imprimas. Consulta --estado.")
    print("TS700_IPP disponible. CUPS confirma A4 y doble cara. Las demás colas se conservan.")


def test_print():
    status()
    q = queues()
    for name in (OLD, TEST, NEW):
        if name.casefold() in q and command("lpstat", "-W", "not-completed", "-o", name):
            fail("Hay trabajos en espera. No se envía la prueba.")
    with zipfile.ZipFile(sys.argv[0]) as z:
        pdf = z.read("prueba.pdf")
    print(
        "Se enviará un PDF a TS700_IPP · 1 copia · A4 normal · 2 caras · borde corto.", flush=True
    )
    subprocess.run(
        [
            "lp",
            "-d",
            NEW,
            "-n",
            "1",
            "-t",
            "Prueba TS700 IPP",
            "-o",
            "media=iso_a4_210x297mm",
            "-o",
            "print-quality=4",
            "-o",
            "print-scaling=none",
            "-o",
            "print-color-mode=monochrome",
            "-o",
            "sides=two-sided-short-edge",
            "-",
        ],
        check=True,
        timeout=40,
        env=ENV,
        input=pdf,
    )
    print("Envío aceptado por CUPS. Comprueba el papel y la cola. No se repite el envío.")


def remove():
    installed()
    q = queues()
    if NEW.casefold() in q:
        if q[NEW.casefold()] != LOCAL:
            fail("Esa cola tiene otro destino. No se borra.")
        if len(q) > 1 and command("lpstat", "-d").casefold().endswith(": " + NEW.casefold()):
            fail("Elige primero otra impresora predeterminada en KDE.")
        if command("lpstat", "-W", "not-completed", "-o", NEW):
            fail("Hay trabajos pendientes. No se borra la cola.")
        admin("-x", NEW)
        if NEW.casefold() in queues():
            fail("No se pudo retirar TS700_IPP.")
    command("systemctl", "--user", "disable", "--now", NAME)
    UNIT.unlink()
    command("systemctl", "--user", "daemon-reload")
    FILE.unlink(missing_ok=True)
    BACKUP.unlink(missing_ok=True)
    CONF.unlink()
    with contextlib.suppress(OSError):
        ROOT.rmdir()
    print("Retirados el adaptador y su cola TS700_IPP. No se han tocado las demás colas.")


def main():
    if os.geteuid() == 0:
        fail("Ejecuta python3 sin sudo.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    options = parser.add_mutually_exclusive_group()
    for flag, alias, func, text in [
        ("--comprobar", "--check", preflight, "Consultar capacidades, sin cambios"),
        (
            "--actualizar",
            "--update",
            update,
            "Actualizar en el mismo sitio con copia y verificación",
        ),
        ("--volver", "--rollback", rollback, "Restaurar el programa anterior, conservando la cola"),
        (
            "--instalar",
            "--install",
            add,
            "Crear servicio de usuario y cola TS700_IPP, sin imprimir",
        ),
        ("--estado", "--status", status, "Consultar servicio y cola"),
        ("--prueba", "--test-print", test_print, "Imprimir una sola vez en la cola nueva"),
        ("--quitar", "--uninstall", remove, "Eliminar solo el adaptador y su cola vacía"),
        ("--servir", "--serve", service, argparse.SUPPRESS),
    ]:
        options.add_argument(
            flag, alias, dest="action", action="store_const", const=func, help=text
        )
    (parser.parse_args().action or preflight)()


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        subprocess.SubprocessError,
        http.client.HTTPException,
        KeyError,
        zipfile.BadZipFile,
    ) as exc:
        fail(
            f"Operación interrumpida ({exc}). Si se envió un trabajo, revisa la cola antes de repetir."
        )
