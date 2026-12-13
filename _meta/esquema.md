# Esquema de archivos

Texto en markdown con cabecera YAML sencilla (`clave: valor`).

| Tipo | Dónde | Campos |
|---|---|---|
| Memoria | `memoria/**` | `origen: declarado \| observado` |
| Agente | `agentes/*.md` | `nombre`, `titulo`, `acceso: leer \| editar`, `razonamiento: alto \| medio \| bajo`, `principios`, `skills` |
| Proyecto | `proyectos/<slug>/PROYECTO.md` | `slug`, `nombre`, `tipo`, `clasificacion`, `estado`, `repo` (`remoto`, `id`), `producto`, `aprendizaje` |
| ADR | `proyectos/<slug>/decisiones/NNNN-*.md` | `estado`, `fecha` |
| Tarea | `proyectos/<slug>/tareas/<run>/tarea.md` | `tipo`, `proyecto`, `clase`, `estado`, `aprendizaje`, `creada` |
| Concepto | `aprendizaje/mapa/*.md` | `tipo`, `estado`, `visto`, `revisar`, `intervalo`, `origen` |
| Skill | `skills/<nombre>/SKILL.md` | `name` (igual que la carpeta), `description` |

Nombres: `kebab-case` para archivos que usan las máquinas, `NN_nombre` para etapas con orden, `_nombre` para lo que trata del workspace y no del trabajo.
