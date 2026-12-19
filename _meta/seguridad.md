# Seguridad

Este workspace sabe cómo trabajas, qué proyectos llevas y qué sabes y no sabes. Es privado. Y una IA con acceso a archivos y a la terminal que lee texto de fuera es un blanco de ataques de inyección. El diseño asume ambas cosas.

## Amenazas y controles
| Amenaza | Control |
|---|---|
| Un secreto acaba en el workspace o en su historial | Regla en `AGENTS.md`. `_tools/scan-secrets.py` antes de cada sincronización y en `check.py`. Los secretos viven en un gestor de contraseñas; aquí solo su nombre. `.gitignore` bloquea `*.pem`, `*.jks`, `.env*`. |
| El proveedor de la sincronización lee todo | El remoto es un repo privado de GitHub (ver `sincronizacion.md`): GitHub puede leerlo. No va nada de `_local/` ni de `proyectos/empresa/`. |
| **Inyección de instrucciones** desde un repo, una web, un issue o una skill de terceros | Regla 5 de `AGENTS.md`: lo externo es dato. Una etapa lee lo mínimo (contrato corto). Los agentes de solo lectura no escriben. Nada se envía a fuera sin que el dueño lo confirme. |
| Un agente reescribe tus reglas o tu memoria | Los agentes **no escriben** en `AGENTS.md`, `memoria/` ni `skills/`; dejan una propuesta en `_propuestas/`. El dueño la revisa y la aplica. |
| Una skill de terceros cambia o trae código dañino | `skills.lock` guarda el hash de cada skill. `python3 -I _tools/lock-skills.py --check` avisa de cualquier cambio. Una actualización se revisa con `diff`. Los scripts de una skill (`security-audit`) solo se ejecutan a petición. |
| Un agente hace algo destructivo | Cada rol declara `acceso`. Commit, push y merge solo si el dueño lo pide. Los planes se aprueban antes de editar. `rsync --delete` solo con filtro. |
| Datos confidenciales de una empresa llegan a una IA no autorizada | Ver «Proyectos de empresa» más abajo. |
| Pérdida de un equipo | Disco cifrado en cada equipo. Un equipo perdido se revoca quitando su clave del remoto. |
| El mapa de aprendizaje revela lo que no sabes | Es privado y no sale del remoto del dueño. No se publica ni se manda a servicios externos. |

## Proyectos de empresa
1. **Separados.** Un proyecto confidencial vive en otro repo privado montado en `proyectos/empresa/<slug>/`. Este repo lo ignora (`.gitignore`). Un `git push` de Optimia no puede subirlo.
2. **Motor aprobado.** Antes de trabajar en él, comprueba la política de IA de la empresa. Si no autoriza un proveedor externo, el motor es un **modelo local** (`motores.md`). El primer paso de una tarea de código lo comprueba y para si no.
3. **Ni memoria personal.** No copies datos confidenciales a `memoria/` ni a `aprendizaje/`. Los conceptos aprendidos se anotan en general («cómo funciona X»), sin datos del cliente.
4. **Acceso.** El remoto de ese repo lo decide la empresa o una cuenta suya. Sin tokens en el repo.

## Límites que conviene saber
- Un rol de `acceso: leer` se hace cumplir con instrucciones y con la lista de herramientas del subagente; si le das una terminal, puede modificar. Para exigirlo de verdad, usa las reglas de permisos de tu herramienta.
- Un modelo local puede ser más fácil de engañar con una inyección que uno grande. Redobla la revisión del dueño.
- El análisis de secretos es por patrones: encuentra lo habitual y no lo exótico.

## Lista de comprobación
- [ ] `python3 -I _tools/check.py` pasa.
- [ ] `git log` sin `Co-Authored-By`, `Claude-Session` ni «Generated with».
- [ ] `_local/` está en `.gitignore`.
- [ ] El remoto es privado y la clave de cada equipo está en la lista de revocación.
- [ ] Hay una copia de seguridad del remoto.
