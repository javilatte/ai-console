# Skills

Skills en formato [Agent Skills](https://agentskills.io): una carpeta con `SKILL.md` (el nombre de la carpeta es el `name`). Cualquier IA que las lea puede usarlas.

## Las skills, por para qué sirven
Una sola lista, agrupada por uso. Vienen de dos sitios (las de Faradia, copiadas sin cambios con su `LICENSE` y `SOURCE.md`, y las propias de Optimia), pero eso no importa para usarlas. **Cuando te pregunten qué skills hay, respóndelas así, sin separarlas por origen.**

**Cómo trabajo (flujos del dueño)**
- `tarea`: reconoce una tarea de código y abre `flujos/tarea-de-codigo/`.
- `comprension`: que entiendas lo que se construye (no bloquea: lo pendiente es deuda).
- `nuevo-proyecto`: da de alta un proyecto con su memoria.
- `simplificar-texto`: aclara un texto con Simplified Technical English.
- `capturar-idea`: guarda una idea que dictas en la consola. Solo si la invocas tú (`/capturar-idea`).

**Escribir y cambiar código**
- `ponytail`: el cambio mínimo que resuelve la tarea. `ponytail-review` revisa un cambio concreto; `ponytail-audit` audita el repo entero.
- `architect`: bosqueja tipos y estructura antes de programar.
- `tdd`: test primero, solo si lo pides o el bug tiene un objetivo de test claro.
- `no-comments`: quita comentarios sobrantes. `unslop`: deshace lo que huele a texto o interfaz hechos en piloto automático.
- `blast-radius`: qué más puede romper un cambio. `correct`: convierte un error repetido en algo imposible. `arena`: varios candidatos en paralelo y te quedas con lo mejor.

**Interfaces y diseño**
- `frontend-craft`: lista de comprobación para interfaces (velocidad percibida, teclado, accesibilidad). `apple-design`: diseño y movimiento al estilo Apple. `unslop` también aplica aquí.

**Seguridad y calidad**
- `security-audit`: revisión de seguridad. `plan-optimizer`: mejora un plan por iteraciones. `benchmark-checklist`: comprueba que una medición de rendimiento vale. `create-verification-skill` y `maintain-verification-skill`: verificación propia de un proyecto.

**Entender y preguntar**
- `how`: cómo funciona algo y dónde debería vivir. `why`: por qué está así. `in-your-own-words`: repite con sus palabras lo que has pedido. `interrogate`: revisión adversaria de una idea o un cambio.

**Siempre disponibles** (las que Claude carga en cada sesión): `frontend-craft`, `unslop`, `security-audit`, `plan-optimizer`, `ponytail`, `ponytail-review`, `ponytail-audit`, más `apple-design` y las propias de Optimia.

## Cómo las ve tu IA
`_tools/install.sh` enlaza cada skill (y las de `ecc/ACTIVAS`) en `~/.claude/skills` y en `~/.agents/skills` (nada se copia: un solo hogar). Si una skill de terceros cambia, `python3 -I _tools/lock-skills.py --check` lo avisa: `skills.lock` guarda el hash de cada una. Una actualización se revisa con `diff` antes de aceptarla.

## Otras externas (copiadas sin cambios, con su `LICENSE` y `SOURCE.md`)
- `apple-design` (Emil Kowalski, MIT): la usa la estética (`memoria/estetica/`).
- `ecc/`: las 327 skills de ECC (Affaan Mustafa, MIT) que Faradia llevaba incluidas. Solo las 20 de `ecc/ACTIVAS` se enlazan en tu IA, porque cada skill enlazada gasta contexto en todas las sesiones. Las demás se leen a demanda (`skills/ecc/<nombre>/SKILL.md`) o se activan añadiéndolas a `ACTIVAS`. Sus agentes y comandos no se incluyeron.

## Notas
- `ponytail` está modificada: no deja comentarios marcador en el código (los límites de un atajo van en la respuesta). Se usa solo la skill, nunca sus hooks de telemetría.
