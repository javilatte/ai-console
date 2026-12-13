# _tools

Scripts sin dependencias (`python3` y `bash`). Se ejecutan desde la raíz: `python3 -I _tools/<script>`.

| Script | Para qué |
|---|---|
| `check.py` | la prueba del paseo automatizada: enlaces, contratos, agentes, skills, reglas duras |
| `scan-secrets.py` | busca secretos antes de sincronizar |
| `lock-skills.py` | fija y comprueba el hash de cada skill (`skills.lock`) |
| `render-agents.py` | traduce `agentes/` al formato de Claude Code |
| `aprendizaje.py` | mapa de conceptos y cola de repaso |
| `ste-check.py` | avisa de lo medible de Simplified Technical English |
| `check-evidencia.py` | comprueba que un veredicto de verificación tiene comandos que lo respaldan |
| `sync.sh` | sincroniza con el remoto |
| `install.sh` | enlaza las skills en las carpetas de tu IA (`--apply` para hacerlo) |
| `nuevo-proyecto.sh` | da de alta un proyecto |
| `vendor-icm/` | `links.py` e `index.py` de icm-architect (MIT) |
