# Puesta en marcha: portal en portal-host, ejecutor en runner-host, y el equipo del trabajo

Lo de **portal-host, Cloudflare y tu móvil lo haces tú**; yo no entro en portal-host. Son comandos para pegar. Antes de cada servicio hay una comprobación que no cambia nada:
`python3 -I _tools/preflight.py runner|portal|work`.

## Estado de runner-host (ya hecho)
La clave del enlace está creada en `_local/runner.key` (modo 600, nunca en git, nunca impresa) y el servicio `optimia-runner` está instalado pero **sin arrancar**, hasta que el portal exista.

## 1. Portal-host: el código del portal
Portal-host solo necesita `_web/` y el programa de usuarios. No lleva Optimia, ni repos, ni `claude`.
```sh
# desde runner-host, con tu usuario de siempre en portal-host
cd ~/Documents/Optimia
ssh <tu-usuario>@portal-host 'mkdir -p ~/optimia/_tools ~/optimia/_local/portal'
rsync -a --delete --exclude '__pycache__' --exclude 'test_*' _web/ <tu-usuario>@portal-host:optimia/_web/
rsync -a _tools/portal-user.py _tools/preflight.py <tu-usuario>@portal-host:optimia/_tools/
```
Para actualizar el portal más adelante, repite el `rsync`. Necesita Python 3.11 o más nuevo (`python3 --version`).

## 2. La clave, a mano
```sh
scp ~/Documents/Optimia/_local/runner.key <tu-usuario>@portal-host:optimia/_local/portal/runner.key
ssh <tu-usuario>@portal-host 'chmod 600 ~/optimia/_local/portal/runner.key'
```
Quien tenga ese archivo puede hacerse pasar por el portal o por el ejecutor. Si dudas de él: bórralo en los dos lados y crea otro con `_tools/runner-key.py`.

## 3. Portal-host: tu usuario y el servicio
En portal-host, escribiendo tú la contraseña y escaneando el TOTP:
```sh
cd ~/optimia
python3 -I _tools/portal-user.py add <usuario>
python3 -I _tools/preflight.py portal        # debe decir "Ready" salvo cloudflared (paso 5)
mkdir -p ~/.config/systemd/user
# copia _sync/optimia-portal.service a ~/.config/systemd/user/ (desde runner-host con scp) y revisa las rutas
systemctl --user daemon-reload
systemctl --user enable --now optimia-portal.service
loginctl enable-linger $USER
journalctl --user -u optimia-portal -n 20
```
La unidad escucha el enlace en `100.64.0.10:4749` (la dirección Tailscale de portal-host) y la web en `127.0.0.1:4747`.

## 4. Runner-host: arrancar el ejecutor
```sh
cd ~/Documents/Optimia
python3 -I _tools/preflight.py runner
systemctl --user enable --now optimia-runner.service
journalctl --user -u optimia-runner -f      # debe decir: connected to the portal
```
En portal-host, el registro del portal dirá `runner connected from 100.64.0.11`. Si runner-host se apaga o reinicia, el ejecutor vuelve a conectar solo.

## 5. Cloudflare: el túnel y Access (tu cuenta)
1. En portal-host: instala `cloudflared` y haz `cloudflared tunnel login` (se abre un navegador, lo autorizas tú).
2. `cloudflared tunnel create optimia-ai` y `cloudflared tunnel route dns optimia-ai ai.example.com`.
3. `~/.cloudflared/config.yml`:
   ```yaml
   tunnel: optimia-ai
   credentials-file: /home/<tu-usuario>/.cloudflared/<id>.json
   ingress:
     - hostname: ai.example.com
       service: http://127.0.0.1:4747
     - service: http_status:404
   ```
   Servicio: `cloudflared service install` (o una unidad de usuario).
4. **Access, antes de abrir nada al público:** Zero Trust → Access → Applications → *Self-hosted* → `ai.example.com`. Política **Allow** solo para tu correo, con el método de identidad que prefieras (código por correo o tu proveedor). Sin política, no la actives.
5. El portal ya trae su propia barrera (usuario, contraseña, TOTP), así que entran dos puertas distintas: Access y el login.

## 6. Probar
Desde el móvil, con datos y sin la wifi de casa: `https://ai.example.com` → Access → login → *Consolas* → *Nueva*. La primera vez, Claude pedirá iniciar sesión dentro de la consola: lo tecleas tú.

## 7. Equipo del trabajo (una sola máquina, como servicio)
Aquí no hay portal ni ejecutor separados: todo en un proceso (`--role both`), solo en `127.0.0.1`, con sus propios usuarios y claves en `_local/portal` (que no se sincroniza con casa). El código de la empresa no pasa por casa.

1. Trae Optimia con Git (`_sync/portal-host-remoto.md`) o copia la carpeta. Instala `tmux`, `bubblewrap` (aislamiento de las consolas) y `claude`. Opcional, para los avisos: `python3-cryptography`.
2. `cp _sync/rutas.example.toml _local/rutas.toml` y pon dónde están los repos del trabajo.
3. `python3 -I _tools/preflight.py work` (comprueba, no cambia nada).
4. **Un solo comando:** `_tools/install-service.sh`
   - Crea tu usuario si no hay (la contraseña y el código los tecleas tú), escribe la unidad de usuario con las rutas de esta carpeta, la arranca, activa el arranque sin sesión abierta y comprueba que responde en `http://127.0.0.1:4747`.
   - Sin `bwrap` (no te dejan instalarlo): `_tools/install-service.sh --no-sandbox`. Las consolas correrán como tú y verán todo tu home; solo vale en localhost.
   - Otro puerto: `--port 4800`. Estado: `--status`. Quitarlo: `--uninstall` (tus datos en `_local/` se quedan). En macOS usa launchd (sin `bwrap`, siempre con `--no-sandbox`); está escrito pero sin probar en un Mac.
5. Para actualizar: `git pull` y repite `_tools/install-service.sh`. **Reiniciar no mata las consolas abiertas**: viven en tmux, fuera del servicio (`KillMode=process`, y la unidad no lleva `PrivateTmp` a propósito).
6. Como app: en Chrome o Edge, menú ⋮ → «Instalar AI Console» (o «Avisos y app» dentro de la web). Los avisos llevan texto genérico («Una consola necesita tu atención»): nunca nombran tus consolas ni tareas, porque pasan por el servicio de notificaciones del navegador. Si la red de la empresa lo bloquea, la web sigue marcando «Te espera» en la lista y un número en la pestaña.

## Si algo va mal
| Problema | Qué hacer |
|---|---|
| La web dice "el ejecutor no está conectado" | Runner-host apagado o `optimia-runner` parado: `systemctl --user status optimia-runner` |
| Sospecho de la clave del enlace | Para el ejecutor, borra la clave en los dos lados, crea otra y repite el paso 2 |
| Sospecho de una cuenta de Claude | Cierra sesión de esa cuenta en claude.ai y borra `_local/runner/cuentas/<nombre>` |
| Sospecho del portal | `systemctl --user stop optimia-portal` en portal-host y desactiva la app en Cloudflare Access |
| Un usuario sobra | `python3 -I _tools/portal-user.py remove <usuario>` en portal-host (sus sesiones terminan) |
| Quiero ver quién entró | `python3 -I _tools/portal-user.py log 50` en portal-host |

## 6. (Opcional, no hace falta) Portal-host: espejo de solo lectura del repo privado
**No lo necesitas:** portal-host solo corre el portal y el repo ya está a salvo en GitHub (privado). Esto solo sirve si algún día quieres una segunda copia en tu casa.

Portal-host no edita el espacio de trabajo (la única copia viva está en runner-host, que sincroniza solo cada 15 minutos con `optimia-sync.timer`). Portal-host guarda un **espejo de solo lectura**, que además es una copia de seguridad. Usa una clave de despliegue **sin permiso de escritura**: si roban portal-host, no pueden cambiar el repo.

1. En portal-host, crea la clave (sin contraseña, solo sirve para este repo y solo lee):
   ```sh
   ssh-keygen -t ed25519 -N "" -C portal-host-optimia-readonly -f ~/.ssh/optimia_deploy
   cat ~/.ssh/optimia_deploy.pub     # esto es público; pégamelo en el chat
   ```
2. Con esa clave pública se registra en GitHub como *deploy key* de solo lectura (`gh repo deploy-key add … ` sin `--allow-write`).
3. En portal-host, `~/.ssh/config`:
   ```
   Host github-optimia
     HostName github.com
     User git
     IdentityFile ~/.ssh/optimia_deploy
     IdentitiesOnly yes
   ```
   y el clon (acepta la huella de GitHub la primera vez):
   ```sh
   git clone git@github-optimia:youruser/your-workspace.git ~/optimia-mirror
   ```
4. El temporizador (desde runner-host: `scp _sync/optimia-mirror.* <usuario>@portal-host:.config/systemd/user/`):
   ```sh
   systemctl --user daemon-reload
   systemctl --user enable --now optimia-mirror.timer
   ```
