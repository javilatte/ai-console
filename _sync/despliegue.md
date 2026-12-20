# Puesta en marcha: la web en un servidor, y el equipo del trabajo

La web corre en **un solo ordenador**: el que tiene la carpeta. En casa es el servidor siempre encendido (con SAI), que se sirve por Cloudflare; en el trabajo, el propio equipo en `localhost`. Los demás ordenadores no llevan la web: tienen su copia de la carpeta y la sincronizan con Git (`_meta/sincronizacion.md`).

Lo del servidor, GitHub, Cloudflare y tu móvil **lo haces tú**: son comandos para pegar. Antes de instalar hay una comprobación que no cambia nada: `AICONSOLE_HOME=<carpeta> python3 -I _tools/preflight.py [--tunnel]`.

## 1. El producto en el servidor
El servidor necesita este repo, sin `_web/ui/` (las fuentes de la interfaz; la web ya va compilada en `_web/static/`). Desde un equipo que lo tenga:
```sh
cd <este repo>
rsync -a --delete --exclude '.git' --exclude '__pycache__' --exclude 'test_*' --exclude '/_web/ui/' --exclude '/_local/' ./ <tu-usuario>@servidor:ai-console/
```
Para actualizar, repite el `rsync` y reinicia el servicio (`systemctl --user restart optimia-web`). Necesita Python 3.11 o más nuevo y Git. No necesita Node.

## 2. Tu carpeta en el servidor, con permiso para subir
La web hace commit y push de lo que guardas, así que el servidor necesita escribir en el repo privado. Usa una **clave de despliegue solo para ese repo** (si roban el servidor, solo sirve para él y la revocas en GitHub):
```sh
# en el servidor
ssh-keygen -t ed25519 -N "" -C "ai-console-web" -f ~/.ssh/workspace_deploy
cat ~/.ssh/workspace_deploy.pub
```
En GitHub: el repo → Settings → Deploy keys → Add deploy key → pega la clave pública y marca **Allow write access**. Luego, en el servidor, `~/.ssh/config`:
```
Host github-workspace
  HostName github.com
  User git
  IdentityFile ~/.ssh/workspace_deploy
  IdentitiesOnly yes
```
y el clon (acepta la huella de GitHub la primera vez):
```sh
git clone git@github-workspace:youruser/your-workspace.git ~/workspace
git -C ~/workspace config user.name "<tu nombre>"
git -C ~/workspace config user.email "<tu correo>"
```

## 3. Tu usuario y el servicio
En el servidor, escribiendo tú la contraseña y escaneando el TOTP:
```sh
cd ~/ai-console
AICONSOLE_HOME=~/workspace python3 -I _tools/portal-user.py add <usuario>
AICONSOLE_HOME=~/workspace python3 -I _tools/preflight.py --tunnel
_tools/install-service.sh --home ~/workspace --public-host ai.example.com
```
`install-service.sh` escribe `~/.config/systemd/user/optimia-web.service`, lo arranca, activa `linger` y comprueba que responde en `127.0.0.1:4747`. Los usuarios viven en `~/workspace/_local/portal/` (nunca se suben a Git); si ya los tienes en otra carpeta, pásala con `OPTIMIA_PORTAL_DIR=<carpeta>` delante de las dos órdenes. Varios nombres (el del túnel y el de Tailscale): `--public-host ai.example.com,servidor.tailnet.ts.net`.

## 4. Cloudflare: el túnel y Access (tu cuenta)
1. En el servidor: instala `cloudflared` y haz `cloudflared tunnel login` (se abre un navegador, lo autorizas tú).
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
4. **Access, antes de abrir nada al público:** Zero Trust → Access → Applications → *Self-hosted* → `ai.example.com`. Política **Allow** solo para tu correo. Sin política, no la actives.
5. La web trae su propia barrera (usuario, contraseña y TOTP, o passkey), así que hay dos puertas distintas: Access y el login.

## 5. Probar
Desde el móvil, con datos y sin la wifi de casa: `https://ai.example.com` → Access → login → abre un archivo, «Editar», cambia algo y «Guardar». Debe decir «Guardado y subido»; el commit aparece en GitHub y en tus otros ordenadores tras su siguiente sincronización.

## 6. Equipo del trabajo (en local)
Igual, sin túnel: todo en `127.0.0.1`, con sus propios usuarios en `_local/portal` (que no se sincroniza con casa). El código de la empresa no pasa por casa.
1. Trae tu carpeta con Git. Lo más corto: el prompt de «Set up another computer» del `README.md`, que hace los pasos 1 y 2 y la sincronización. Solo hace falta Python 3.11+, Git y `gh`.
2. `cp _sync/rutas.example.toml <carpeta>/_local/rutas.toml` y pon dónde están los repos del trabajo.
3. `_tools/install-service.sh --home <carpeta>`: crea tu usuario si no hay (lo tecleas tú), instala y arranca. Otro puerto: `--port 4800`. Estado: `--status`. Quitarlo: `--uninstall` (tus datos en `_local/` se quedan). En macOS usa launchd; está escrito pero sin probar en un Mac.

## Las propuestas
`_propuestas/` no se sube a Git, a propósito: lo que deja un agente no viaja sin que lo revises. Se ven en la web del ordenador donde trabajan los agentes. En el servidor, la pestaña solo aparece si hay alguna.

## Si algo va mal
| Problema | Qué hacer |
|---|---|
| La web no carga | `systemctl --user status optimia-web` y `journalctl --user -u optimia-web -n 30` en el servidor |
| Guarda pero no sube | Panel de Git → «Subir». Si sigue: `ssh -T github-workspace` en el servidor (la clave de despliegue) |
| Dice que algo choca | Resuélvelo en un ordenador con `git pull` y vuelve a editar; la web nunca resuelve sola |
| Sospecho del servidor | `systemctl --user stop optimia-web`, quita la clave de despliegue en GitHub y desactiva la app en Cloudflare Access |
| Un usuario sobra | `python3 -I _tools/portal-user.py remove <usuario>` en el servidor (sus sesiones terminan) |
| Quiero ver quién entró | `python3 -I _tools/portal-user.py log 50` en el servidor |
