# 06 verificar: Verificar: comprobar con comandos, no con palabras

Un trabajo: Comprobar con comandos, no con palabras. Rol: verifier.

## Inputs
- Working (esta ejecución): `{run}/05-tests.md`
- Reference: `agentes/verifier.md`
- Reference: `memoria/trabajo/verificacion.md`

No cargues: otras ejecuciones, otros proyectos, el resto de `memoria/`.

## Process
1. Descubre cómo se prueba el proyecto (`package.json`, `Makefile`, CI) y ejecuta todo lo que exista: tests, lint, compilación.
2. Guarda cada comando con su código de salida y su salida en `{run}/evidencia/`.
3. Si un fallo lo causa este cambio y el arreglo es pequeño y evidente, arréglalo. Si no, devuélvelo a la etapa 04.
4. Para interfaz, guarda capturas o vídeo del resultado en `{run}/evidencia/`.
5. Escribe el veredicto: `verificado`, `parcial` o `sin verificar`, y lo que no se pudo probar.

## Outputs
- `{run}/06-verificacion.md`
- `{run}/evidencia/`

## Check
Script: `python3 -I _tools/check-evidencia.py {run}` falla si el veredicto es `verificado` y no hay ningún comando, o si el último comando de comprobación falló.
