# Diseño de Optimia

## Qué es
Una carpeta que contiene **cómo trabaja el dueño** y el camino para trabajar con él. Una IA entra en ella y sabe: cómo quiere los commits, qué estética le gusta, qué skills tiene, qué proyectos lleva, cómo se hace una tarea con él y qué debe entender antes de cerrarla. Sustituye al servidor web de Faradia como forma de usarlo: se usa directamente Claude (u otra IA) sobre esta carpeta.

## Base: ICM
Se construye con la **Interpretable Context Methodology** (Van Clief y McDermott; la skill `icm-architect` de RinDig, MIT): la estructura de carpetas es la arquitectura del agente.
- Un archivo de entrada pequeño y estable (`AGENTS.md`, menos de 60 líneas) que solo enruta.
- Cada carpeta de trabajo tiene un contrato (`CONTEXT.md`): entradas, proceso, salidas y una comprobación.
- Fábrica (lo estable: `memoria/`, `skills/`, `agentes/`) separada de producto (lo que sale de cada ejecución).
- Cada etapa carga solo lo suyo (menos de ~8.000 tokens), de modo que un modelo pequeño puede seguirla.
- Estado en disco: lo que existe es lo que hay.
- Se valida con la **prueba del paseo**: una IA sin memoria debe orientarse, actuar y decir el estado solo con los archivos. `python3 -I _tools/check.py` lo automatiza en parte. Los scripts `links.py` e `index.py` de `_tools/vendor-icm/` son de `icm-architect` (MIT).

## Qué se pidió y dónde está
| Petición | Dónde |
|---|---|
| La carpeta «Optimia» con cómo trabajo | esta carpeta |
| Memoria de cómo trabajo: commits, sin Claude en el commit | `memoria/trabajo/commits.md` |
| Inspiraciones estéticas, plantillas de documentación | `memoria/estetica/`, `memoria/plantillas/` |
| Skills que Claude puede llamar, todas las de Optimia | `skills/` (20 de Faradia y 4 propias) |
| Entender que es una tarea de código, planificar juntos y crear agentes | `CONTEXT.md`, `flujos/tarea-de-codigo/`, `agentes/` |
| No perder capacidad: entender lo que se implementa | `aprendizaje/` y las etapas 03 y 08 |
| Agnóstico de la IA (Claude o modelos locales) | `_meta/motores.md`, `agentes/` sin proveedor |
| Carpeta de proyectos: ruta del repo y memoria propia | `proyectos/` |
| Pensar en Simplified Technical English al simplificar | `memoria/escritura/ste.md`, skill `simplificar-texto` |
| Seguridad | `_meta/seguridad.md` |
| Sincronización | `_meta/sincronizacion.md` |

## Decisiones y por qué
1. **Carpeta y no servidor.** El estado son archivos que se leen, se editan a mano y se versionan. No hay nada que arrancar, ni puerto, ni base de datos. Pierdes la interfaz visual (tarjetas, streaming en directo, visor de evidencias); ver `faradia.md`.
2. **`AGENTS.md` como entrada, con punteros.** Es el nombre que más herramientas leen. `CLAUDE.md` y `GEMINI.md` solo dicen `@AGENTS.md`. Un solo hogar para cada hecho.
3. **Roles sin proveedor.** Un agente es un archivo con acceso, nivel de razonamiento, principios y skills. Un script lo traduce al formato de Claude Code. Con otro motor, el mismo archivo se lee directamente.
4. **Una parada humana y una deuda.** Aprobar el plan es la única parada. Entender lo hecho no bloquea: lo pendiente se acumula como deuda de conocimiento, a la vista, y se salda cuando el dueño quiere. Más paradas cansan y se acaban saltando.
5. **La comprensión se mide pidiendo que lo explique, no preguntando «¿lo entiendes?».** Ver `aprendizaje/protocolo.md`. No bloquea la tarea: lo que no se entiende queda como deuda a la vista, en un árbol de conceptos.
6. **La ruta local del repo fuera de lo que se sincroniza.** Cada equipo la tiene distinta. La ficha guarda el remoto; `_local/rutas.toml` guarda la ruta.
7. **Los agentes proponen, el dueño aplica**, para `AGENTS.md`, `memoria/` y `skills/`. Evita que un texto malicioso de un repo o una web reescriba tus reglas (ver `seguridad.md`).
8. **Generado, no escrito.** Los índices, la cola de repaso y los agentes de Claude se generan con scripts y se ignoran en git, así no hay conflictos de sincronización.

## Qué se toma de dónde
- **icm-architect** (RinDig, MIT): la metodología y dos scripts.
- **LearnHarness** (Amos Blomqvist, AGPL-3.0): las ideas de medir, planificar, enseñar un paso cada vez, practicar y guardar un grafo de proposiciones. No se copia código.
- **pstack** (Lauren Tan, MIT): los 24 principios, varias skills y el agente `comment-sicko`, sin cambios.
- **ASD-STE100**: se resume en palabras propias; su diccionario no se incluye.

## Qué no está resuelto
- Probar el flujo con un modelo local de verdad. Está diseñado para que quepa, no probado.
- Un panel visual opcional (ver `faradia.md`).
- Vendorizar `apple-design` cuando se confirme su licencia.
