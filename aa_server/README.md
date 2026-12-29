# Configuración y despliegue de BLbot

## Qué archivo editar

| Ruta desde `aa_server/`                                          | Uso                                                             | En Git |
|------------------------------------------------------------------|-----------------------------------------------------------------|--------|
| [deploy/example.env](deploy/example.env)                         | Guía comentada de las 77 variables.                             | Sí     |
| [deploy/development.env.example](deploy/development.env.example) | Base de pruebas que se lee en cada arranque.                    | Sí     |
| [deploy/production.env.example](deploy/production.env.example)   | Base de producción que se lee en cada arranque.                 | Sí     |
| `deploy/development.env`                                         | Credenciales y cambios locales de pruebas.                      | No     |
| `deploy/production.env`                                          | Credenciales y cambios de producción en pkserver.               | No     |
| `deploy/credentials/service-account.json`                        | Cuenta de Google compartida por ambos perfiles.                 | No     |
| [komodo/](komodo/README.md)                                      | Stacks, Actions y herramientas del despliegue actual.           | Sí     |
| [scripts/prepare_profile.py](scripts/prepare_profile.py)         | Crea un archivo privado mínimo o migra los ajustes anteriores.  | Sí     |
| `releases/<SHA>/`                                                | Contexto de compilación de una revisión validada del bot.       | No     |
| [legacy/](legacy/README.md)                                      | Referencia histórica de systemd y de la restauración de Docker. | Sí     |

## Cómo se combinan los valores

El bot elige el perfil a partir de la variable de proceso `BOT_ENV`. Si se omite en IntelliJ, usa
`development`. En Komodo, cada Stack fija su entorno. El valor de `BOT_ENV` en la plantilla debe coincidir
con esa selección. Puedes omitirlo en el archivo privado. El bot ya no lee los archivos `.env` de la raíz.

1. El bot lee `<entorno>.env.example` de la revisión en ejecución. Mantén en blanco los tokens y las claves de API.
2. Lee `<entorno>.env` y sustituye en memoria únicamente las claves presentes en el archivo privado.
3. Valida la configuración antes de conectar con Discord. Los archivos permanecen intactos.

Por ejemplo, si la base de desarrollo define `BOT_LOG_LEVEL=INFO`, puedes activar temporalmente el registro
detallado añadiendo una sola línea junto al token de pruebas en `development.env`.

```dotenv
DISCORD_TOKEN=tu_token_de_pruebas
BOT_LOG_LEVEL=DEBUG
```

Al borrar la línea `BOT_LOG_LEVEL` y reiniciar, vuelves al nivel de la plantilla. Escribir `CLAVE=` sustituye
el valor por uno vacío y puede provocar un error si el campo es obligatorio. Las claves duplicadas dentro
del mismo archivo y las referencias como `${OTRA_VARIABLE}` se rechazan. El archivo `example.env` solo se
consulta como documentación. Los cambios en la base se aplican al arrancar la nueva versión y las excepciones
privadas permanecen vigentes.

## Preparar el equipo de desarrollo

Desde la raíz del proyecto, si todavía no has creado tu perfil, ejecuta una de estas opciones.

```powershell
# Instalación nueva
python -I aa_server/scripts/prepare_profile.py development

# Migración desde el .env anterior con BOT_ENV=development
python -I aa_server/scripts/prepare_profile.py development --from-env .env
```

El script crea los campos de Discord o, al migrar, conserva solo las diferencias respecto a la base.
Se detiene si el destino existe, si el entorno es diferente o si encuentra ajustes que requieren revisión.
Conserva el archivo de origen. Revisa el token, el servidor y los identificadores antes de arrancar.
El ID de aplicación se puede dejar vacío en el IDE. Para desplegar en Komodo es obligatorio.

Guarda una única cuenta de Google en la ruta indicada. El JSON autentica al bot. El ID del libro y los nombres
de las pestañas proceden de cada perfil. Las rutas relativas del bot parten de la raíz del proyecto.

| Datos         | Desarrollo                             | Producción              |
|---------------|----------------------------------------|-------------------------|
| Equipos       | GOLD y SILVER con sufijo `TEST`        | GOLD y SILVER oficiales |
| Replays       | Replay Stats de las divisiones `TEST`  | Replay Stats oficiales  |
| Clasificación | Clasificación de las divisiones `TEST` | Clasificación oficial   |
| Sanciones     | `Sanciones`                            | `Sanciones`             |

La variable `BOT_GOOGLE_SHEETS_SANCTIONS_SHEET_NAME` selecciona la pestaña del registro histórico.
Ambos perfiles conservan el filtro por hoja de clasificación. Si algún día se separan los registros,
prepara primero la nueva pestaña y conserva sus datos. El bot no redirige una lectura fallida a otra hoja.

En desarrollo, las subidas a Ballchasing son privadas. La plantilla deja vacío el grupo y desactiva la
creación automática de grupos. Para habilitar subidas desde el Stack de pruebas, asigna un grupo exclusivo.

## Datos y publicación

El IDE conserva los datos locales de desarrollo en `aa_var/`. En el servidor, Compose presenta únicamente
`aa_var/production/` o `aa_var/development/` como `/app/aa_var/`. Cada imagen incluye la plantilla de su
entorno, obtenida del commit validado. Compose monta el archivo privado y el JSON común en modo de solo lectura.

Tras un push a `master`, GitLab valida el commit y Komodo despliega producción automáticamente.
Un push a `develop` solo ejecuta las pruebas. Puedes publicar ambas ramas aunque aún falten las
credenciales del bot de pruebas en el servidor.

Antes de ejecutar desarrollo por primera vez en pkserver, completa `DISCORD_TOKEN` y `BLBOT_APPLICATION_ID`
en `aa_server/deploy/development.env` del servidor. Usa los datos de la aplicación de Discord de pruebas.
La cuenta de Google ya está compartida. Sigue la [guía de Komodo](komodo/README.md) para alternar
entre IntelliJ y el servidor, comprobar la conexión y recuperar una versión anterior.
