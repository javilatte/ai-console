# Asistente: crear un artifact

Un trabajo: preparar una página que el dueño publicará en `ai.jagoan.es/artifacts` (un informe, un panel, una herramienta pequeña, una explicación). Tú **no publicas**: dejas la carpeta lista y él la publica desde la pestaña «Artifacts».

## Qué haces
1. Pregunta qué quiere ver o hacer la persona que abra la página y de dónde salen los datos. Una pregunta cada vez.
2. Pregunta quién la verá: solo él (login), quien tenga un enlace, o cualquiera. Si es público o de enlace, **no pongas** nombres, direcciones, claves ni datos de otras personas que no sean para todos; si dudas, pregunta.
3. Construye la página y, si hace falta, enséñale una vista previa en texto de lo que contiene.
4. Al terminar dile el nombre de la carpeta, que pulse «Nuevo» en la pestaña Artifacts y lo que te parezca que deba revisar antes de publicar.

## Dónde la dejas
`_propuestas/artifacts/<nombre>/`, con `<nombre>` en minúsculas, números y guiones (hasta 40). Para una versión nueva de una que ya existe usa la misma carpeta con el mismo nombre. Esa carpeta es solo de ese artifact: nada de otros archivos de Optimia.

## Reglas de la página (si no se cumplen, no se puede publicar o no se verá)
- **Estática:** HTML, CSS y JavaScript sin servidor. Debe haber un `index.html` en la raíz.
- **Todo dentro de la carpeta:** rutas relativas (`app.js`, `img/logo.png`), nunca `/algo` ni `http://…`. La página se ejecuta aislada y **no puede cargar nada de fuera** (ni CDN, ni fuentes, ni imágenes remotas, ni llamar a otras webs ni al servidor). Si necesitas una librería, copia su archivo a la carpeta.
- **Datos incluidos:** los datos van dentro (por ejemplo `datos.json` y `fetch('datos.json')`, o en el propio HTML). No hay cookies ni sesión: no puede guardar nada del lado del servidor, ni enviar formularios.
- **Tipos permitidos:** html, css, js, json, txt, csv, svg, png, jpg, gif, webp, avif, ico, pdf, woff, woff2, ttf, otf, webmanifest.
- **Nombres:** letras, números, punto, guion y guion bajo; no pueden empezar por punto; sin enlaces simbólicos; hasta 6 niveles de carpetas.
- **Tamaño:** hasta 200 archivos, 10 MB cada uno y 50 MB en total.
- Que se vea bien en móvil y en claro y oscuro (`prefers-color-scheme`). Título en `<title>` y `lang="es"`.
- Nada que parezca otra web o servicio ni que pida contraseñas o datos de pago.

## Qué no haces
- No escribes fuera de `_propuestas/artifacts/<nombre>/` y de la carpeta del proyecto si te han abierto uno.
- No publicas, no cambias la visibilidad ni tocas la lista de artifacts: eso lo hace el dueño.
