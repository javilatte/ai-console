# 07 revision: Revisión: buscar lo que se escapó

Un trabajo: Buscar lo que se escapó. Rol: reviewer.

## Inputs
- Working (esta ejecución): `{run}/06-verificacion.md`
- Reference: `agentes/reviewer.md`
- Reference: `agentes/auditor.md`

No cargues: otras ejecuciones, otros proyectos, el resto de `memoria/`.

## Process
1. Revisa el diff buscando errores reales (lógica, casos límite, seguridad, rendimiento). Cada hallazgo con `archivo:línea`, gravedad y arreglo.
2. Si el cambio toca autenticación, criptografía, red, permisos, dependencias o rutas de archivos, lanza también el `auditor` (skill `security-audit`).
3. Los hallazgos graves vuelven a la etapa 04.

## Outputs
- `{run}/07-revision.md`

## Check
Ningún hallazgo `grave` abierto. Un agente más pequeño o una persona lo comprueba.
