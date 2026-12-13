# Mapa de conceptos

Una nota por concepto, copiada de `_templates/concepto.md`: una proposición, las premisas de las que depende (enlaces a otras notas) y el interés de repasarla. Está vacío hasta que la primera tarea deje conceptos comprendidos.

Estado: `nuevo`, `visto`, `comprendido`, `dominado`. Los nombres de archivo van en `kebab-case`.

`premisas:` (en el frontmatter) lista los conceptos de los que depende; con ellas la web dibuja el árbol. `_index.md` lo genera `python3 -I _tools/aprendizaje.py list`. No se edita a mano.
