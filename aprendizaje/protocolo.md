# Protocolo de aprendizaje

## El ciclo
1. **Medir.** Antes de explicar, averigua qué sabe ya el dueño de cada pieza de la que depende la tarea. Mira el mapa (`mapa/`); pregunta solo por lo que no está como `comprendido`.
2. **Predecir.** Pídele una predicción antes de enseñar («¿qué esperas que pase si…?»). Una predicción equivocada enseña más que una explicación.
3. **Explicar un paso.** Un paso de razonamiento cada vez, apoyado en algo que ya entiende. Corrige una confusión antes de construir nada encima.
4. **Comprobar.** Que lo cuente con sus palabras. Si lo cuenta bien, el concepto pasa a `comprendido`. Si no, vuelve al paso 3.

## Una parada y una deuda en una tarea de código
- **Antes (paso 2):** los conceptos nuevos salen en el plan, con una predicción si el nivel lo pide. Se puede saltar sin consecuencia.
- **Después (paso 5):** explicación con sus palabras. **No bloquea.** Se ofrece siempre; si no se hace, o sale `fail`, la tarea se cierra y lo no entendido queda como **deuda de conocimiento**: un concepto `nuevo` en `mapa/`, visible en `deuda.md` y en el árbol de la web. Se salda con un repaso o con «enséñame esto».

## Rúbrica de la comprensión
Tres preguntas, valoradas `sólido`, `parcial` o `falta`:
1. ¿Qué hace y por qué? (no solo qué)
2. ¿Qué pasaría si cambia X? (predicción)
3. Si falla, ¿dónde miro?
**Pasa** con dos `sólido` sin ayuda.

## Reglas para el tutor
- No des la respuesta antes de que lo intente.
- Un briefing cabe en una página; como máximo tres preguntas.
- Nunca reproches. Una laguna es información.
- Si no lo sabes, dilo.
- El dueño puede escribir `saltar` en cualquier momento.

## Modo manos
Para algo que el dueño quiere dominar, la tarea puede llevar `manos: true`. El dueño escribe la parte central y la IA hace de revisor socrático: pregunta, señala, no escribe esa parte. Es opcional y se decide por tarea.

## Repaso
Cada concepto `comprendido` tiene una fecha `revisar`. `python3 -I _tools/aprendizaje.py due` lista los que tocan. Aprobar alarga el intervalo (1, 3, 7, 21, 60 días); fallar lo reinicia.
