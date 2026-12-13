---
name: simplificar-texto
description: Use when the owner asks to simplify, clarify or shorten a text ("simplifica", "hazlo más claro", "STE"). Applies Simplified Technical English principles without changing the facts.
license: MIT
---

# Simplificar texto

1. Lee `memoria/escritura/ste.md`.
2. Decide el tipo: **procedimiento** (pasos que alguien ejecuta) o **descripción**. Cambian los límites de la frase.
3. Reescribe: frases cortas, imperativo en los pasos, voz activa, una palabra para cada cosa, palabras sencillas, advertencias primero.
4. **No cambies los hechos** y no añadas información. Si algo es ambiguo, déjalo y pregunta.
5. Idioma: si el texto está en inglés, o el dueño dice «STE», entrega inglés STE. Si está en español, aplica los mismos principios en español y dilo en una línea.
6. Ejecuta `python3 -I _tools/ste-check.py <archivo>` si el texto está en un archivo, y corrige lo que avise.
7. Entrega el texto nuevo y, debajo, la lista breve de lo que has cambiado y de lo que has dejado por ambiguo.
