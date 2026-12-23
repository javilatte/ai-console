#!/usr/bin/env python3
"""Gestiona los dispositivos que sincronizan con esta consola. Solo en este ordenador.

    python3 -I _tools/dispositivos.py add <nombre> --perfil <propio|empresa|ideas> [--dias N]
    python3 -I _tools/dispositivos.py list
    python3 -I _tools/dispositivos.py rotate <nombre>     token nuevo; el viejo muere
    python3 -I _tools/dispositivos.py revoke <nombre>     mata el token al momento
    python3 -I _tools/dispositivos.py disable <nombre>    apaga el dispositivo entero
    python3 -I _tools/dispositivos.py enable <nombre>
    python3 -I _tools/dispositivos.py expiry <nombre> <dias|nunca>
    python3 -I _tools/dispositivos.py remove <nombre>
    python3 -I _tools/dispositivos.py proyecto add|list|remove [slug]   proyectos personales
    python3 -I _tools/dispositivos.py proyecto decide <slug> <personal|empresa>
    python3 -I _tools/dispositivos.py proyecto pending   proyectos esperando tu respuesta

El token se enseña una sola vez, al dar de alta o al rotar: tecéalo en el equipo y no lo
guardes en ningún archivo que se sincronice. En el servidor solo queda su hash.
Datos en _local/portal (o $OPTIMIA_PORTAL_DIR), como los usuarios del portal.
"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("AICONSOLE_HOME") or Path(__file__).resolve().parent.parent).resolve()
sys.path.insert(0, str(ROOT / "_web"))
import auth  # noqa: E402
import sync  # noqa: E402

FOLDER = Path(os.environ.get("OPTIMIA_PORTAL_DIR") or ROOT / "_local" / "portal")


def when(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else "nunca"


def show_token(name, token):
    print(f"\nToken de {name}. Se enseña solo ahora; tecéalo en el equipo:")
    print(f"  {token}")


def main(argv):
    cmds = ("add", "list", "rotate", "revoke", "disable", "enable", "expiry", "remove", "proyecto")
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    devices = sync.Devices(FOLDER)
    audit = auth.AuditLog(FOLDER)
    cmd = argv[0]
    try:
        if cmd == "proyecto":
            projects = sync.ProjectRegistry(FOLDER)
            action = argv[1] if len(argv) > 1 else "list"
            if action == "list":
                print("\n".join(projects.personal()) or "(ningún proyecto personal registrado)")
            elif action == "add" and len(argv) > 2:
                projects.add_personal(argv[2])
                audit.write("personal_project_added", argv[2].strip().lower())
                print(f"{argv[2].strip().lower()} queda registrado como proyecto personal.")
            elif action == "remove" and len(argv) > 2:
                projects.remove(argv[2].strip().lower())
                audit.write("personal_project_removed", argv[2].strip().lower())
                print(f"{argv[2].strip().lower()} ya no está en la lista de proyectos personales.")
            elif action == "pending":
                print("\n".join(projects.pending()) or "(ningún proyecto esperando respuesta)")
            elif action == "decide" and len(argv) > 3 and argv[3] in ("personal", "empresa"):
                projects.decide(argv[2], argv[3])
                audit.write("project_decided", argv[2].strip().lower())
                print(f"{argv[2].strip().lower()} queda como proyecto {argv[3]}.")
            else:
                print("uso: proyecto add|list|remove|pending|decide [slug] [personal|empresa]")
                return 2
            return 0
        if cmd == "list":
            rows = devices.list()
            if not rows:
                print("(ningún dispositivo)")
            for r in rows:
                estado = "revocado" if r["revoked"] else "apagado" if r["disabled"] else "activo"
                print(f"{r['name']}  perfil {r['profile']}  ámbitos: {','.join(r['scopes'])}  {estado}"
                      f"  caduca: {when(r['expires'])}  último acceso: {when(r['last_seen'])}")
            return 0
        if len(argv) < 2:
            print("falta el nombre del dispositivo")
            return 2
        name = argv[1].strip().lower()
        if cmd == "add":
            if "--perfil" not in argv or argv.index("--perfil") + 1 >= len(argv) \
                    or argv[argv.index("--perfil") + 1] not in sync.PROFILES:
                print("falta el perfil, que es obligatorio: add <nombre> --perfil <propio|empresa|ideas> [--dias N]")
                print("  propio: lee y escribe comun+personal.")
                print("  empresa: lee comun+personal, no escribe nada en la consola.")
                return 2
            profile = argv[argv.index("--perfil") + 1]
            ttl = int(argv[argv.index("--dias") + 1]) if "--dias" in argv else (90 if profile == "propio" else 30)
            rec, token = devices.create(name, profile, ttl_days=ttl)
            audit.write("device_created", name)
            print(f"{name} dado de alta (perfil {rec['profile']}, ámbitos: {','.join(rec['scopes'])}, caduca: {when(rec['expires'])}).")
            show_token(name, token)
        elif cmd == "rotate":
            rec, token = devices.rotate(name)
            audit.write("device_token_rotated", name)
            print(f"Token de {name} rotado. El anterior ya no vale.")
            show_token(name, token)
        elif cmd == "revoke":
            devices.revoke(name)
            audit.write("device_revoked", name)
            print(f"Token de {name} revocado. Ya no puede sincronizar.")
        elif cmd == "disable":
            devices.set_disabled(name, True)
            audit.write("device_disabled", name)
            print(f"{name} apagado. Sus sesiones han terminado.")
        elif cmd == "enable":
            devices.set_disabled(name, False)
            audit.write("device_enabled", name)
            print(f"{name} encendido.")
        elif cmd == "expiry":
            if len(argv) < 3:
                print("uso: expiry <nombre> <dias|nunca>")
                return 2
            rec = devices.set_expiry(name, None if argv[2] == "nunca" else int(argv[2]))
            audit.write("device_expiry_set", name)
            print(f"{name} caduca: {when(rec['expires'])}.")
        elif cmd == "remove":
            if input(f"¿Borrar {name}? escribe el nombre para confirmar: ").strip() != name:
                raise SystemExit("No confirmado.")
            devices.remove(name)
            audit.write("device_removed", name)
            print("Borrado.")
    except KeyError:
        print(f"no existe ningún dispositivo llamado {name}")
        return 1
    except ValueError as e:
        print(f"no se pudo: {e}")
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (KeyboardInterrupt, EOFError):
        print("\nParado.")
        sys.exit(130)
