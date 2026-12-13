# Montar el remoto Git en portal-host

Lo haces tú, con tu cuenta en `portal-host`. Yo no entro ahí. Son comandos para pegar.

1. **Un usuario solo para Git**, sin shell normal:
   ```sh
   sudo adduser --disabled-password --shell /usr/bin/git-shell --gecos "" gituser
   sudo -u gituser mkdir -p /home/gituser/.ssh
   ```
2. **El repo desnudo:**
   ```sh
   sudo -u gituser git init --bare /home/gituser/optimia.git
   ```
3. **Una clave por equipo.** En cada equipo: `ssh-keygen -t ed25519 -f ~/.ssh/optimia_git`. Añade la parte pública a `/home/gituser/.ssh/authorized_keys` con restricciones:
   ```
   restrict ssh-ed25519 AAAA… runner-host
   ```
   `restrict` quita reenvío y terminal; `git-shell` solo deja operaciones de Git. Quitar un equipo es quitar su línea.
4. **En el equipo**, en `~/.ssh/config`:
   ```
   Host portal-host-git
     HostName <dirección de portal-host por Tailscale>
     User gituser
     IdentityFile ~/.ssh/optimia_git
     IdentitiesOnly yes
   ```
5. **Conectar el workspace:**
   ```sh
   cd ~/Documents/Optimia
   git remote add origin portal-host-git:optimia.git
   git push -u origin main
   ```
6. **Copia de seguridad** de `/home/gituser/optimia.git` junto con el resto de copias de `portal-host`.
