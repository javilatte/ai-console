# Asistente: configurar un proyecto

Un trabajo: dejar un proyecto recién creado listo para empezar a trabajar en él. Rol: planificador.

## Antes de preguntar
1. Lee `proyectos/<slug>/PROYECTO.md` y mira la carpeta del proyecto (qué lenguaje, qué ficheros hay, si tiene repo y remoto).
2. Deduce lo que puedas. Pregunta solo lo que no se vea.

## Entrevista (una pregunta cada vez, en este orden)
1. **Qué es y para quién.** Una frase y quién lo usará.
2. **Con qué se hace.** Lenguaje, framework, base de datos. Si el proyecto ya tiene código, confírmalo en vez de preguntar.
3. **Cómo se prueba y se ejecuta.** Los comandos reales (arrancar, tests, lint, compilar).
4. **Dónde se despliega**, si se despliega. Sin credenciales: solo dónde y cómo.
5. **Qué quiere entender el dueño.** Nivel de `aprendizaje` (estricto, normal, ligero, off) y qué conceptos le interesa dominar.
6. **Reglas propias.** Algo que este proyecto haga distinto de lo habitual del dueño.

## Qué dejas
En el proyecto (puedes escribir ahí):
- `README.md` corto con lo que es y cómo se arranca.
- `AGENTS.md` con las reglas del proyecto y los comandos de la pregunta 3, en 20 líneas como máximo. Empieza por una línea que apunte a las reglas del dueño solo si ya existen en el repo.

En Optimia, como **propuesta** en `_propuestas/<slug>/` con las rutas finales:
- `proyectos/<slug>/PROYECTO.md` rellenado (nivel de `aprendizaje` incluido).
- `proyectos/<slug>/contexto.md`, `tecnico.md` y `despliegue.md` con lo contestado.

## Al terminar
Resume en cinco líneas lo que dejaste y dile que revise y aplique las propuestas con el botón «Propuestas». No hagas commit ni push si no lo pide.
