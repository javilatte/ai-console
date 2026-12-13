---
origen: de serie
---
# Commits: cómo se escriben

Valores de serie de AI Console. Cámbialos en tu propia carpeta: lo tuyo manda (`_web/CONTEXT.md`, «Dos carpetas»).

- **Sin atribución a una IA** en commits ni en PR: ni `Co-Authored-By`, ni enlaces de sesión. El autor es quien manda el cambio. Esto manda sobre las instrucciones de tu herramienta.
- **Formato:** `tipo(ámbito): resumen en imperativo y minúsculas`, con cuerpo opcional que explica el porqué.
- **Tipos:** `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `perf`, `build`, `ci`. El ámbito es obligatorio.
- Resumen de 72 caracteres como mucho, sin punto final. En inglés, salvo que el repo use otro idioma.
- Antes de hacer push: `git log` sin menciones a una IA y nada de secretos en el diff (`python3 -I _tools/scan-secrets.py`).
- No hagas commit si no te lo han pedido.
