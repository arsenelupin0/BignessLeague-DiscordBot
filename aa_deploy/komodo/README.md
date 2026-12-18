# Bot de Discord en Komodo

El Stack `bigness-league-bot` ejecuta el servicio `bot` en `pkserver` con el UID y GID `1005:1005` de
`bl-user`. [stack.toml](stack.toml) define el Stack para el modo **Git Repo**.

## Archivos de producción en Debian

El repositorio de trabajo de `bl-user` y los datos persistentes viven en `/home/bl-user/Bigness League/Discord Bot`. El
directorio es privado y contiene `.git`, `.env`, `aa_var/` y `aa_resources/google/service-account.json`. Los datos, las
credenciales y los respaldos quedan fuera del Git. El contenedor monta `aa_var/` con escritura para conservar tickets,
horarios, fichajes, replays y logs. Monta `.env` y la credencial Google en lectura. Mantén vacío el campo
**Environment** del Stack para que los tokens sigan en los archivos privados del bot.

La copia del 15 de diciembre quedó en `/home/bl-user/.local/share/bigness-league/backups/20261215`. El enlace desde
`/home/bl-user/DiscordBot/BignessLeague-DiscordBot` permite que el contenedor inicial resuelva sus montajes hasta que el
despliegue de Git recree el contenedor con las rutas actuales.

## Imagen de recuperación

El contexto de recuperación `/home/pk-server/.local/share/komodo-bigness-league/8a348fde` conserva la revisión
`8a348fde` y las dependencias efectivas del Debian anterior, incluido Pillow 11.3.0. `compose.yaml` usa esa imagen y los
datos actuales. Para recuperar esa versión, selecciona **Files on Server** con ese directorio y `compose.yaml`, y pulsa
**Deploy**. Así se mantiene el mismo proyecto Compose y el mismo estado persistente.

La variante `compose.verificar.yaml` se usó para comprobar los datos antes del cambio inicial. Ejecuta un proceso de
verificación que compara el código, carga los almacenes y procesa un replay sin iniciar sesión en Discord. Para
verificar un Stack en producción usa la Action de tickets, que ejecuta su propia consulta sin reemplazar el contenedor
activo.

## Diagnóstico

**Services → bot → Log** muestra el flujo de consola del bot, incluidos arranque, comandos y errores emitidos por el
logger. **Updates** registra las ejecuciones de Komodo. El logger también conserva `aa_var/logs/bigness_league.log` y
sus copias rotadas en Debian. El nivel habitual es `INFO`. Para una investigación puntual, `BOT_LOG_LEVEL=DEBUG` en el
`.env` privado toma efecto tras reiniciar. `BOT_LOG_ALL_MESSAGES=false` evita registrar el texto de los mensajes de
Discord.

La Action `bigness-league-comprobar-tickets` comprueba los hilos activos usando una consulta a Discord. El resultado
aparece en **Last run** de la Action y en **Updates → Run Stack Service** del Stack. Su código está en
`comprobar-tickets.ts`.

## Actualizaciones desde Git

`compose.git.yaml` construye la imagen de Python 3.14.11 con el código, los recursos versionados, `.env.production` y
las versiones de `uv.lock`, instaladas con uv 0.13.17. Antes de cambiar el origen, traslada a `.env` cualquier ajuste
aplicado solo al `.env.production` del servidor y revisa los recursos personalizados que deban seguir disponibles.

Una vez publicado ese perfil, configura el Stack existente desde `stack.toml` o aplica sus valores en Komodo. El origen
es `arsenelupin0/BignessLeague-DiscordBot`, rama `master`, con **Run Directory** `.` y **File Paths**
`aa_deploy/komodo/compose.git.yaml`. **Pre Build Images** construye la imagen antes de sustituir el contenedor. Conserva
el nombre del proyecto Compose y el servicio `bot`. Para publicar cada cambio, haz el push habitual y pulsa **Deploy**.
Comprueba que el servicio está `RUNNING`, que el log dice `Bot conectado como` y que la Action sigue encontrando los
hilos activos.
