---
origen: declarado
---
# Credenciales

- «No es seguro darte contraseñas de equipos.» Nunca pidas una contraseña, un token o una clave al dueño en el chat.
- El dueño teclea sus contraseñas y tokens él mismo. Si algo los necesita, dale el comando para que lo ejecute (en Claude Code, con el prefijo `!`).
- No leas `~/.npmrc`, `~/.ssh/id_*`, `*.pem`, `*.jks` ni ficheros `.env`. No los copies ni los pegues. Para saber si una clave existe, comprueba su ruta, no su contenido.
- Un secreto nunca entra en esta carpeta: ni en memoria, ni en proyectos, ni en un log. Se guarda en un gestor de contraseñas y aquí se anota solo el nombre.
- `python3 -I _tools/scan-secrets.py` busca secretos antes de cada sincronización.
