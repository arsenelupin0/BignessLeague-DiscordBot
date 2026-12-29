# BLbot en GitLab y Komodo

El proyecto [blbot](https://gitlab.peakswinds.com/bigness-league/global-bot-develop/discord/blbot)
tiene ID 3. La publicación usa una Action independiente para cada entorno en pkserver.

| Rama      | Qué hace el push          | Cómo se ejecuta                                                                                     | Stack                    |
|-----------|---------------------------|-----------------------------------------------------------------------------------------------------|--------------------------|
| `master`  | Verifica y avisa a Komodo | La Action `blbot-publicar-master` despliega el commit vigente al terminar bien su pipeline de push. | `bigness-league-bot`     |
| `develop` | Solo verifica             | **Run** en la Action `blbot-publicar-develop` y **Stop** en el Stack                                | `bigness-league-bot-dev` |

## Alternar las pruebas entre IntelliJ IDEA y pkserver

- **Para probar en IntelliJ IDEA**, pulsa primero **Stop** en el Stack `bigness-league-bot-dev` de Komodo.
  Espera a que se detenga antes de arrancar el bot en el IDE. El bloqueo local por token solo detecta
  otras instancias en la misma máquina.
- **Para probar en pkserver**, detén primero el bot del IDE. Comprueba que el último commit de `develop` tenga una
  pipeline correcta de push o de ejecución web. Pulsa **Run** en `blbot-publicar-develop`. Si ese commit
  aún no ha pasado la CI, la Action se detiene. **Start** del Stack puede arrancar una imagen anterior.
- **Si cambias `development.env` en pkserver**, pulsa **Stop** y vuelve a ejecutar la Action. Una segunda
  ejecución sobre el mismo commit deja el contenedor en marcha si ya está sano.

Un push a `develop` deja intacto el bot que esté en marcha. Tras reiniciar Docker,
desarrollo permanece apagado (`restart: "no"`). Producción usa `unless-stopped`. Ambos servicios se llaman `bot`.

## Estado y transición a aa_server

El 29 de diciembre de 2026 se migró pkserver a `aa_server/`. Los dos Stacks leen los archivos de Compose
de `/etc/blbot/stacks/`. Se actualizaron los helpers, se comprobó el perfil de producción con `bl-user`
y se verificó la copia de los datos antes de moverlos a `aa_var/production/`. El bot reconectó con la
misma identidad de Discord. Desarrollo quedó apagado, pendiente de su token e ID de aplicación en el servidor.

La imagen de transición `bigness-league-discord-bot:previa-1a4372755d23fedc` conserva la versión del bot
anterior a GitLab. Se compararon su código, dependencias, recursos, configuración, permisos y archivos del
sistema con la instancia activa. Esta imagen aún lee `/app/.env` y la ruta anterior de Google **dentro del
contenedor**. En el host ya usa `aa_server/deploy/` y `aa_var/production/`. Las imágenes de GitLab usarán
las rutas nuevas también dentro del contenedor.

**Hasta que la Action registre la primera revisión de GitLab**, evita pulsar **Deploy** en el Stack.
El primer push a `master` debe incluir la CI, los archivos de `aa_server/` y los cambios del bot.
No hace falta repetir el alta de SSH, instalar de nuevo los Stacks ni hacer un pull en el clon del servidor.
Los perfiles privados y los helpers instalados se mantienen fuera de los despliegues de GitLab.

### Referencia para la recuperación del origen anterior

En pkserver, `bigness-league-bot` estaba en ejecución con un servicio `bot`, proyecto Compose del mismo
nombre que el Stack, origen GitHub `arsenelupin0/BignessLeague-DiscordBot`, rama `master`, directorio `.`
y archivo `aa_deploy/komodo/compose.git.yaml`. La revisión desplegada era `f47e345`. Tenía activados **Webhook
Enabled**, **Pre Pull Images** y **Pre Build Images**. El sondeo, la actualización automática,
la recreación forzada y la destrucción previa estaban desactivados. Un webhook habilitado en Komodo
por sí solo no confirma que GitHub esté enviando eventos.

También existía el Resource Sync `bigness-league-bot-config` en estado **PENDING**, sincronizado por última
vez con `f47e345`. Leía `aa_deploy/komodo/stack.toml` desde el mismo GitHub. Se desactivaron su webhook
y **Sync Resources**. Déjalo inactivo para evitar que vuelva a aplicar la configuración antigua.

## Primer push a GitLab

En pkserver ya se completó el alta. Los pasos de [preparación del servidor](#preparar-pkserver) sirven
para una instalación nueva o para actualizar los componentes del despliegue. Antes de publicar `master`,
comprueba el perfil de producción como `bl-user` en pkserver.

```bash
/usr/local/libexec/blbot/prepare_release.py check master
```

El resultado esperado es `BLbot profile ready: master`. Puedes completar el perfil de pruebas cuando
vayas a ejecutar su Action por primera vez.

1. Comprueba que se desea visibilidad pública. El selector y el servidor leen la API pública del proyecto
   y sus jobs. Si cambias la visibilidad, prepara primero autenticación de lectura para esos dos componentes.
   Los perfiles versionados incluyen identificadores. Mantén fuera de Git las claves, las cuentas de servicio,
   los datos, las copias, los perfiles privados y `aa_server/releases/`.
2. En **Settings → Repository → Branch rules**, protege `master` y `develop`, sin force push. Restringe push y merge a
   Maintainers. Quien pueda cambiar el YAML en una rama protegida puede alterar sus jobs.
   La CI rechaza otras ramas, tags y orígenes distintos de push o ejecución web. Comprueba que los runners
   globales WIN01 (#3, PowerShell) y pkserver (#1, Docker) están habilitados para el proyecto.
3. Comprueba las cuatro variables protegidas en **Settings → CI/CD → Variables**. El aviso de despliegue
   debe llegar a la Action de producción. Deja desactivado el webhook de push del Stack.
4. Incluye en el commit de `master` la configuración de CI (`.gitlab-ci.yml` y `.gitlab/`), `.gitattributes`,
   los archivos públicos de `aa_server/`, el código, los recursos, las pruebas y la documentación.
   Comprueba también que el commit elimine las rutas antiguas `aa_deploy/`, `.env.production` y `.env.development`.

Publica primero `master` desde el equipo de desarrollo. Comprueba que `origin` apunta al proyecto GitLab
`blbot`. El remoto `github` conserva el origen anterior.

```powershell
git remote -v
git push -u origin master
```

Comprueba el [resultado del despliegue](#verificación-y-recuperación) antes de publicar `develop`.
Con el árbol limpio, avanza la rama de pruebas por *fast-forward*. Si el cambio de rama o el avance falla,
detente y revisa la divergencia antes de hacer push.

```powershell
git switch develop
git merge --ff-only master
git push -u origin develop
```

En un repositorio vacío, GitLab puede marcar la rama por defecto como protegida al crearla. Confirma la
protección de ambas antes de confiar en la CI. Si una rama se creó sin protección, el push no inició pipeline.
Una ejecución web valida el código y sirve para la Action de desarrollo. Producción exige una pipeline de push.
Si publicas antes de configurar SSH, el job de aviso a producción fallará de forma explícita. Tras configurar
las variables, reintenta el job del push vigente o publica el siguiente cambio validado de `master`.

## Cómo se valida cada cambio

- En modo `auto`, GitLab ofrece las pruebas a WIN01 y ejecuta el selector en pkserver. Cuando el selector
  encuentra el trabajo pendiente y sin asignar, espera hasta 15 segundos. Si sigue libre, solicita su
  cancelación y comprueba que se haya retirado antes de ejecutar las pruebas en pkserver.
  Un fallo de Windows, una cancelación externa o una asignación dudosa detienen el proceso.
- En **Build → Pipelines → New pipeline**, el parámetro `verification_runner` permite probar `host-win01`
  o `host-pkserver`. Estos lanzamientos web no avisan a producción.
- WIN01 necesita Python 3.14 y Node.js en el PATH de la cuenta del servicio. El verificador usa uv 0.13.17
  en un directorio temporal, `uv.lock`, `unittest`, los contratos de importación y las pruebas Node de la Action.
  La verificación Linux usa Docker y ejecuta las pruebas sin privilegios.
- El job `request_production_deploy` solo se ejecuta en pkserver. Su clave restringida permite enviar el ID de
  la pipeline y el SHA a un único comando. El usuario de aviso carece de acceso al bot y a Docker.
  Komodo recibe el evento en loopback y espera el éxito de la pipeline, incluido el job de aviso.
  Cuando la pipeline de producción termine correctamente, comprueba también el resultado de la Action
  y la conexión del bot a Discord.

## Preparar pkserver

Genera el paquete desde la raíz con `python -I aa_server/komodo/package_komodo.py`. El ZIP
`build/blbot-komodo.zip` incluye dos Actions listas para pegar, los dos Compose de entorno, el Compose común,
las plantillas públicas de perfil y de Stack, los helpers, el script de preparación y esta guía. Revisa los scripts
antes de instalarlos. No hace falta
instalar un segundo bot con systemd. Los pasos de alta de SSH se ejecutan una sola vez en Debian.

### 1. Conservar producción y el clon de bl-user

Antes del cambio exporta la configuración del Stack activo, anota la imagen y la revisión que funcionan y
haz una copia privada y consistente de `.env`, `aa_var/` y `aa_resources/google/service-account.json`.
Mantén el mismo Stack, proyecto Compose y servicio de producción. No ejecutes `down -v`, `git clean`
ni `reset --hard`. No inicies un segundo proyecto con el token de producción.

Antes de detener el servicio, comprueba que Docker todavía puede crear un contenedor a partir de la imagen
activa. La etiqueta `:git` puede apuntar a otra compilación aunque el bot lleve días funcionando.

```bash
bot=bigness-league-bot-bot-1
activo="$(docker inspect --format '{{.Image}}' "$bot")"
docker image inspect --format '{{.Id}} {{.RepoTags}}' "$activo"
```

Si Docker ya no encuentra ese ID, conserva el contenedor en marcha hasta disponer de una imagen de
recuperación verificada. Confirma su contenido, dependencias, permisos, configuración y montajes antes
del cambio. Conserva una referencia a esa imagen y evita la limpieza de Docker durante la transición.

En **Syncs → bigness-league-bot-config** guarda la configuración de recuperación y desactiva **Webhook Enabled** y
**Sync Resources** antes de modificar el Stack. Deja **Delete Unmatched Resources**
y **Managed** desactivados. Verifica que ninguna tarea siga ejecutando ese Sync. No pulses **Execute**.
El clon de GitLab lo actualiza la Action después de pasar la CI. Deja retirado el Sync de GitHub.
Volver a sincronizar la plantilla tras cada push podría sobrescribir la revisión gestionada por la Action.

Como `bl-user` (1005:1005), comprueba el directorio de trabajo existente. En pkserver ya hay un clon.
No ejecutes otro `git clone` encima, ni limpies la carpeta para vaciarla.

```bash
cd '/home/bl-user/Bigness League/Discord Bot'
id
git status --short --branch
git remote -v
git ls-remote --heads origin
```

El helper exige el remoto HTTPS exacto del proyecto GitLab sin credenciales en la URL. El remoto
`github` conserva la referencia al origen anterior. Ambos pueden coexistir. Para cada despliegue el helper
ejecuta `git fetch origin` para la rama elegida, comprueba el SHA validado por GitLab y extrae solo los
archivos necesarios en `aa_server/releases/<SHA>`. Los dos perfiles pueden utilizar el mismo SHA.
No se necesita `git pull` ni un segundo clon. El directorio principal puede seguir mostrando el commit
antiguo. Comprueba la revisión en la Action y en la etiqueta de la imagen del contenedor.

### 2. Aislar las identidades y los datos

| Recurso relativo al clon | Producción                                          | Desarrollo                         |
|--------------------------|-----------------------------------------------------|------------------------------------|
| Variables privadas       | `aa_server/deploy/production.env`                   | `aa_server/deploy/development.env` |
| Única cuenta de Google   | `aa_server/deploy/credentials/service-account.json` | El mismo archivo                   |
| Datos, logs y bloqueos   | `aa_var/production/`                                | `aa_var/development/`              |

En el clon antiguo, protege estas rutas en `.git/info/exclude` **antes de crear los archivos privados**.
El helper no actualiza el `.gitignore` del directorio de trabajo al obtener una revisión.

```gitignore
/aa_server/deploy/*.env
!/aa_server/deploy/example.env
/aa_server/deploy/credentials/
/aa_server/releases/
/aa_var/
```

Descomprime el paquete en una carpeta privada de preparación. Con `bl-user`, desde esa carpeta,
prepara los perfiles si aún no existen. En un alta nueva, omite `--from-env`. El script de migración
requiere el `BOT_ENV` correcto y se detiene si encuentra ajustes que no puede copiar con seguridad.

```bash
root='/home/bl-user/Bigness League/Discord Bot'
umask 077
python3 -I scripts/prepare_profile.py production --from-env "$root/.env" --directory "$root/aa_server/deploy"
python3 -I scripts/prepare_profile.py development --directory "$root/aa_server/deploy"
```

Completa `DISCORD_TOKEN` y `BLBOT_APPLICATION_ID` en cada archivo privado. Usa aplicaciones y tokens distintos.
Añade solo las credenciales y las opciones locales que deban cambiar. Cada imagen contiene su propia base
`<entorno>.env.example` del SHA validado. Al arrancar, las claves de `<entorno>.env` reemplazan en memoria
las de la base. El archivo `example.env` contiene la guía y queda fuera de las imágenes.
Ambas plantillas apuntan a `aa_server/deploy/credentials/service-account.json`.
Instala ahí el JSON de la cuenta existente con permisos privados de `bl-user`. Conserva el antiguo archivo
hasta validar la migración. El registro `Sanciones` es común y conserva el filtro de la hoja de clasificación.
Los demás nombres de pestaña de pruebas deben ser distintos de los oficiales. Las plantillas ya seleccionan
las pestañas correspondientes del mismo libro. Deja vacío el token de Ballchasing en pruebas si no tienes
grupo propio con visibilidad privada. `BLBOT_HEALTH_FILE` lo define Compose.

**Migración de datos existente.** El contenedor antiguo monta todo `aa_var/` con escritura. No crees
la carpeta de pruebas dentro de ese montaje mientras el contenedor antiguo siga activo. Prepara una copia
privada fuera del árbol montado. En la ventana de cambio, detén la instancia antigua antes de la sincronización
final. Conserva íntegro el contenido anterior en `aa_var/production/`, incluidos tickets, horarios, fichajes,
replays, herramientas y permisos. Comprueba los recuentos contra la copia. Crea `aa_var/development/` vacío
y verifica que el nuevo servicio solo pueda ver su propio directorio en `/app/aa_var`. Nunca sustituir
los datos de producción por una carpeta vacía. Para volver atrás, restaura también la ruta antigua de datos.

Compose monta un solo perfil y la cuenta de Google en modo de solo lectura. Los secretos quedan fuera
de la imagen. Comprueba cada perfil antes del primer despliegue de su entorno.

### 3. Instalar los helpers y configurar Komodo

Descomprime el ZIP en un directorio de administración privado fuera del checkout. Como administrador,
desde ese directorio ejecuta `sudo bash install-host.sh`. Esto instala los dos scripts Python
en `/usr/local/libexec/blbot/`, las bases para la comprobación inicial en su subdirectorio `deploy/`
y los Compose en `/etc/blbot/stacks/<perfil>/`. Comprueba la configuración de ambos Stacks.
Cada despliegue valida la plantilla extraída de su propia revisión antes de cambiar el servicio.
No cambia la cuenta SSH, el Stack o los contenedores. Al actualizar los helpers o Compose, revisa el nuevo
paquete y repite este paso. Los cambios normales del código del bot solo necesitan su pipeline.

Ejecuta la comprobación de cada entorno como `bl-user` en el servidor. Estos comandos revisan los perfiles,
las credenciales y los permisos de datos sin iniciar el bot ni conectarse a Discord. La comprobación de
desarrollo también verifica que las identidades de Discord y las pestañas de juego estén separadas.
Cada Action repite su comprobación antes de preparar la imagen.

```bash
# Antes del primer push de producción
/usr/local/libexec/blbot/prepare_release.py check master

# Antes de ejecutar la Action de desarrollo por primera vez
/usr/local/libexec/blbot/prepare_release.py check develop
```

Usa el `stack.toml` del ZIP como plantilla inicial, disponible antes del primer push. Edita el Stack
existente de producción y crea uno nuevo para pruebas.
En producción desactiva y guarda **Webhook Enabled** antes de abandonar la fuente Git. Con **Files on Server**
esa opción puede no aparecer. Para el alta de desarrollo aplica explícitamente `webhook_enabled = false`
desde la plantilla o desactívalo antes de seleccionar la fuente definitiva.
En ambos selecciona **Files on Server**, configura el directorio absoluto de su perfil, los dos archivos
Compose en el orden indicado, el proyecto, `revision.env` y **Pre Build Images**. Desactiva la fuente Git
anterior, **Pre Pull Images**, autoactualización, sondeo, recreación forzada y destrucción previa.
Guarda y comprueba los valores sin pulsar **Deploy**. Deja vacío **Environment** en el alta.
La Action gestionará el único valor, `BLBOT_REVISION`. No lo restablezcas con una sincronización periódica.

| Action                   | Código del paquete   | Disparo                                     |
|--------------------------|----------------------|---------------------------------------------|
| `blbot-publicar-master`  | `release-master.js`  | Webhook GitLab solo para `master`, sin cron |
| `blbot-publicar-develop` | `release-develop.js` | Solo manual, sin webhook ni cron            |

Crea las Actions desde una cuenta de administración de Komodo. Revisa permisos de edición y limita quién
puede ejecutarlas. Desactiva **Run on Startup** y **Schedule** en ambas y activa **Failure Alert**.
Si aplicas un límite externo de ejecución, reserva 35 minutos para preparación, esperas y recuperación.
La terminal de Periphery debe poder ejecutar `/usr/sbin/runuser -u bl-user` en pkserver. Las operaciones
de Git y el bot se ejecutan como `bl-user`. Guarda el ID hexadecimal de la Action de producción para el
siguiente paso. Al cambiar `release.js`, regenera el ZIP y actualiza cada Action con su archivo específico.

### 4. Crear el aviso restringido de producción

Usa el instalador solo en el alta inicial. Está preparado para el puente Docker `172.17.0.1/16`, SSH en 2222,
la clave de host Ed25519 de pkserver y Komodo en `127.0.0.1:9120`. Comprueba estas rutas en el servidor.
Conserva una sesión administrativa abierta para verificar el acceso después de la recarga.

```bash
sudo bash install-bridge.sh ID_HEXADECIMAL_DE_LA_ACTION_MASTER
sudo /usr/sbin/sshd -t
sudo /usr/sbin/sshd -T -C user=blbot-deploy,host=localhost,addr=172.17.0.2 | grep '^allowusers '
```

El instalador crea `blbot-deploy` con una sola clave y un comando SSH forzado, limitado al puente Docker.
Si la clave privada ya se generó directamente para GitLab, pasa la clave pública Ed25519 correspondiente
como segundo argumento de `install-bridge.sh`. En ese modo el servidor solo recibe la clave pública con
el comentario `blbot-master-ci`. No genera otra pareja ni guarda una copia de la clave privada.
Rechaza instalaciones previas y no recarga SSH. Si no había una lista global `AllowUsers`, se detiene antes
de crear la cuenta. Comprueba que siguen permitidos los accesos administrativos y los de otros servicios,
además de `blbot-deploy@172.17.0.0/16`. Después ejecuta `sudo systemctl reload ssh` y verifica
otra conexión administrativa. Esta recarga solo aplica la regla de SSH.

Configura en la Action de producción el secreto del webhook GitLab con el contenido privado de
`/etc/blbot/webhook-token` sin salto de línea. La ruta usada es
`/listener/gitlab/action/<id>/master`. Conserva los secretos de las demás Actions y el global de Komodo.
Usa **Webhook Secret** en la Action y selecciona GitLab, ID y rama `master` al comprobar la URL.
Nunca envíes este secreto o credenciales de Discord a GitLab.

### 5. Variables de GitLab

En **Settings → CI/CD → Variables** del proyecto 3 crea las siguientes variables protegidas y sin expandir
referencias. Las tres últimas se leen de los archivos homónimos de `/root/blbot-ci/` en pkserver cuando se
genera allí la clave. En modo de clave pública conserva la clave privada ya configurada en GitLab.
Usa un canal privado. No incluyas sus valores en commits, logs ni capturas.

| Nombre                             | Ámbito de entorno     | Contenido                                                                                                                            |
|------------------------------------|-----------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| `BLBOT_WIN01_CANCEL_TOKEN`         | `ci/runner-selection` | Token granular limitado al proyecto 3 con permiso `update_job`. Oculto y enmascarado. Necesario para retirar una oferta no asignada. |
| `BLBOT_PRODUCTION_SSH_TARGET`      | `production`          | `blbot-deploy@172.17.0.1`                                                                                                            |
| `BLBOT_PRODUCTION_SSH_KNOWN_HOSTS` | `production`          | Tipo **File**, clave de host verificada del puerto 2222, incluido el salto de línea final.                                           |
| `BLBOT_PRODUCTION_SSH_KEY_B64`     | `production`          | Clave del aviso en base64, oculta y enmascarada.                                                                                     |

Renueva el token de cancelación antes de que caduque y conserva su ámbito de entorno. Utiliza credenciales
exclusivas de este proyecto. No des acceso al socket Docker a los runners
de verificación ni a la cuenta SSH de aviso.

## Verificación y recuperación

1. Comprueba la referencia protegida y el SHA de `verify_blbot`. Para `master` también debe haber terminado
   bien `request_production_deploy`. Un fallo en la CI no debe sustituir la versión en servicio.
2. En **Actions → Last run** comprueba el SHA solicitado, el ID de la operación y el resultado final.
   Si el aviso se perdió tras un push exitoso, vuelve a ejecutar la Action de producción. Solo admite
   el último SHA de `master` con pipeline de push válida. Una ejecución repetida de una versión sana no
   reinicia el bot.
3. En **Stacks → Services → bot** comprueba `Running`, salud `healthy`, etiqueta con el perfil y el SHA,
   el log `Bot conectado como` y la identidad correcta. Verifica una única instancia por token, los tickets
   existentes y los montajes. Si Komodo devuelve un ID `sha256:`, la Action inspecciona el contenedor
   y contrasta la imagen y la etiqueta de revisión. Comprueba también `bigness-league-comprobar-tickets`
   después del cambio. Se conservan el proyecto de producción y el servicio `bot`.
4. Haz un push de prueba a `develop` y confirma que sigue parado. Inícialo con su Action, valida el
   servidor de Discord de pruebas, detenlo y comprueba que producción conserva su versión.

Si el nuevo despliegue falla, la Action intenta recuperar la revisión gestionada anterior cuando estaba
sana y el Stack sigue libre y sin cambios ajenos. El fallo permanece visible. No se revierten los datos de
`aa_var` ni los cambios en servicios externos.

**Recuperación durante el primer despliegue.** Hasta tener una primera revisión sana gestionada por Komodo,
la recuperación es manual. Comprueba que la Action y el despliegue hayan terminado, revisa el estado del
servicio y conserva los datos actuales. En el respaldo privado de la migración en pkserver,
`transicion.json` utiliza la imagen verificada con los montajes nuevos. `original.json` requiere restaurar
las rutas antiguas. Si necesitas recuperar la versión de transición, verifica primero la imagen local
contra la segunda línea de `identidad-imagen`. Como administrador, desde el directorio de ese respaldo,
usa el mismo proyecto y servicio para evitar otra instancia.

```bash
imagen='bigness-league-discord-bot:previa-1a4372755d23fedc'
esperada="$(sed -n '2p' identidad-imagen)"
test -n "$esperada" && test "$(docker image inspect --format '{{.Id}}' "$imagen")" = "$esperada" &&
  docker compose -p bigness-league-bot -f transicion.json up -d --no-build --pull never --no-deps bot
```

Confirma que hay una sola instancia de producción y que reconecta con la aplicación correcta.
Comprueba la revisión configurada en el Stack antes de reintentar la Action. Mantén el repositorio
anterior y las copias privadas hasta validar el cambio.

El contexto histórico de recuperación de diciembre usaba `compose.yaml` y `compose.verificar.yaml` con
la revisión `8a348fde`. Comprueba su existencia y los montajes antes de utilizarlo. Conserva los contextos
de la versión activa y de la última sana para poder volver atrás. Supervisa el espacio de `aa_server/releases/`
y las imágenes de Docker.
