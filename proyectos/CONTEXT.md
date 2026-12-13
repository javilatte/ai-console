# Proyectos

Una carpeta por proyecto, personal o de empresa. **El código no está aquí**: vive en su repo. Aquí está lo que el repo no debe o no puede contener: el contexto, cómo se despliega, las decisiones, las fechas, las plantillas de documentación y lo que se aprendió.

## Qué hay en cada proyecto
| Archivo | Contiene |
|---|---|
| `PROYECTO.md` | ficha: tipo, clasificación, dónde está el repo, nivel de aprendizaje |
| `contexto.md` | qué es, para quién, por qué existe |
| `tecnico.md` | qué hay a nivel técnico: lenguajes, piezas, cómo se prueba |
| `despliegue.md` | cómo se lleva a producción y a quién avisar |
| `decisiones/` | ADR: las decisiones de arquitectura, una por archivo |
| `hitos.md` | fechas de entrega y versiones |
| `reutilizacion.md` | dónde sirve esto en otros proyectos, si es un producto |
| `documentacion/` | plantillas y documentos propios del proyecto |
| `tareas/` | una carpeta por tarea (ejecuciones de `flujos/`) |

## La ruta del repo
Cada equipo guarda el repo en un sitio distinto, así que **la ruta local no está en la ficha**: está en `_local/rutas.toml`, que no se sincroniza. La ficha guarda el remoto (URL) y un identificador.

## Dar de alta
`bash _tools/nuevo-proyecto.sh <slug>` o pide «nuevo proyecto» (skill `nuevo-proyecto`).

## Proyectos de empresa
Los confidenciales viven en un repo aparte, montado en `proyectos/empresa/` (ignorado por este repo). Ver `_meta/seguridad.md`.
