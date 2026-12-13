# Aprendizaje: no perder capacidad mientras la IA construye

La IA puede escribir el código. El dueño sigue siendo quien decide, revisa y responde de ello, así que debe entender lo que se construye. Esta carpeta es el sistema que lo asegura sin convertirlo en un examen.

Idea de partida: [LearnHarness](https://github.com/amosblomqvist/learnharness) (medir lo que sabes, planificar, enseñar un paso de razonamiento cada vez, practicar, y guardar lo aprendido como un grafo de proposiciones). Aquí solo se toman las ideas; su código es AGPL y no se copia.

## Qué hay
- `protocolo.md`: el ciclo (medir, predecir, explicar, comprobar) y la parada del plan; la comprensión no bloquea y deja deuda.
- `niveles.md`: cuánto exigir, por proyecto y por tarea.
- `mapa/`: una nota por concepto entendido (proposiciones y sus premisas).
- `repaso/`: lo que toca repasar hoy (se genera).
- `lagunas.md`: lo que no quedó claro, sin reproches.
- `deuda.md`: lo que aún no has entendido, a la vista (generado desde `mapa/`).
- `sesiones/`: sesiones de «enséñame esto» fuera de una tarea.

## Comandos
`python3 -I _tools/aprendizaje.py due` (qué repasar), `add`, `grade`, `list`, `graph` (el árbol, en JSON) y `debt` (regenera `deuda.md`).

## Qué no es
No es una nota de capacidad del dueño. Guarda ideas y sus conexiones, no puntuaciones de la persona.
