# dtask como bot — Telegram, Discord y notas de voz

Desde v0.4.0, **dtask** es también un asistente de tareas por chat. Gestionas tus
tareas desde el móvil o desde Discord hablando con el bot, y el audio lo añade
solo. El CLI y los bots **comparten el mismo almacén**: lo que añades desde el
móvil lo ves con `dtask list` en el ordenador, y viceversa.

```
dtask.py         ← núcleo CLI (0 dependencias, stdlib)
dtask_bot.py     ← lógica de comandos compartida por ambos bots
dtask_tg.py      ← bot de Telegram (solo stdlib)
dtask_dc.py      ← bot de Discord (necesita discord.py)
dtask_voice.py   ← reconocimiento de voz offline con Vosk
```

## Instalación

```bash
# Solo el CLI (como siempre, sin dependencias):
pipx install .

# CLI + ambos bots (instala discord.py y vosk):
python3 -m pip install ".[bots]"
```

> El bot de **Telegram** no necesita ningún paquete extra: usa solo la librería
> estándar. El bot de **Discord** sí necesita `discord.py`. El **reconocimiento
> de voz** en cualquiera de los dos necesita `vosk` y **`ffmpeg`** instalado en
> el sistema (`sudo apt install ffmpeg` en Debian/Ubuntu).

## 1. Bot de Telegram

1. Habla con [@BotFather](https://t.me/BotFather) → `/newbot` → copia el
   **token**.
2. Para saber tu ID de usuario, manda un mensaje a [@userinfobot](https://t.me/userinfobot).
3. Arranca el bot:

```bash
export DTASK_TG_TOKEN=123456:ABC-tu-token
export DTASK_TG_ADMINS=123456789          # tu id (opcional pero recomendado)
dtask-tg                                   # o: python3 dtask_tg.py
```

Ya puedes hablarle. Lo que **no** empiece por `/` se añade como tarea
(intuyendo prioridad y fecha de palabras como *urgente*, *mañana*, *+3d*); las
notas de voz se transcriben y se añaden.

## 2. Bot de Discord

1. Crea la app en el [Developer Portal](https://discord.com/developers/applications),
   crea un bot y copia el **token**.
2. Activa el **Message Content Intent** (Bot → *Privileged Gateway Intents*).
3. Invita al bot a tu servidor con los permisos de *Enviar mensajes* y *Leer
   el historial*.

```bash
export DTASK_DC_TOKEN=tu-token
export DTASK_DC_ADMINS=123456789          # opcional, tu id de Discord
dtask-dc                                   # o: python3 dtask_dc.py
```

En un **servidor** usa prefijo: `!add comprar pan mañana`, `!list`, `!done 1-3`.
En un **mensaje directo** (DM) basta con escribir el texto (sin prefijo), como
en Telegram. Los audios adjuntos se transcriban y se añaden.

## Comandos (Telegram `/…`, Discord `!…`)

| Mensaje | Acción |
|---------|--------|
| texto libre | añade una tarea (intuye prioridad + fecha) |
| `/add texto` | igual que escribir texto libre |
| `/list [all\|done\|overdue\|#tag] [-s due]` | lista tareas |
| `/done 1-3` / `/undone 1` | marca / reabre (admite rangos) |
| `/rm 5` | borra tarea(s) |
| `/show 3` | detalle de una tarea |
| `/next` | la tarea más prioritaria |
| `/tags` | etiquetas con recuento |
| `/stats` | totales y vencidas |
| 🗣️ nota de voz / audio | transcribe y añade la tarea |
| `/help` | ayuda |

> Tales los textos naturales: *“recuérdame llamar al dentista mañana urgente”*
> → tarea `llamar al dentista`, prioridad **HIGH**, fecha **mañana**.

## Variables de entorno

| Variable | Descripción |
|----------|-------------|
| `DTASK_TG_TOKEN` / `DTASK_DC_TOKEN` | token del bot (obligatorio para cada bot) |
| `DTASK_TG_ADMINS` / `DTASK_DC_ADMINS` | ids de usuario permitidos (separados por comas). Si no se pone, **cualquiera** puede usarlo |
| `DTASK_STORE` | almacén compartido (por defecto `~/.dtask.json`, el del CLI) |
| `DTASK_MULTIUSER=1` | cada usuario recibe su propio almacén en `~/.dtask-bot/` |
| `DTASK_BOT_DIR` | carpeta para los almacenes por usuario y la caché de Vosk |
| `DTASK_DEFAULT_PRIORITY` | prioridad por defecto para los adds (por defecto `medium`) |
| `DTASK_DC_PREFIX` | prefijo de comandos en servidores (por defecto `!`) |
| `DTASK_REMINDER_INTERVAL` | segundos entre barridos del avisador (por defecto `30`) |
| `DTASK_VOSK_MODEL` | ruta a un modelo Vosk (si no, descarga uno pequeño en español) |

## El bot como avisador de eventos en servidores de Discord

Desde v0.5.0 el bot de Discord funciona como **comunidad**: los moderadores
curan eventos y el bot **avisa solo** cuando toca, en el canal que decidas y
mencionando a quien toque. Cada servidor tiene su propio almacén (`discord-
guild-<id>.json`), en el mismo formato JSON que el CLI —verlo desde tu
ordenador con `dtask -f ~/.dtask-bot/discord-guild-<id>.json list`.

Añadir un evento:

```
!add --due "viernes 20:00" --remind 1d --remind 1h -p high \
       --channel #eventos --mention @rol Stream semanal de la comunidad
```

- `--due` fecha/hora: `hoy`, `mañana`, `viernes`, `+3d`, `2026-07-20T20:00` o
  `"viernes 20:00"` (con comillas para que conserve la hora).
- `--remind` anticipos a avisar (repetible): `1d`, `2h`, `30m`, `1d2h`.
- `--channel #canal` dónde avisar (si no, el `announce_channel` del servidor).
- `--mention @rol|#canal|@here` a quién mencionar al avisar.
- `-p high|medium|low` y `--add-tag`/`--remove-tag` (repetibles) como en el CLI.

El programa de avisos: dispara los `--remind` cuando les toca, un aviso
**"¡es ahora!"** al llegar la fecha, y **re-escalado de vencidas** cada
`overdue_min` minutos (0 lo desactiva). Es idempotente y **sobrevive a
reinicios** (registra qué ya avisó en el propio evento). Al borrar un evento
se acaba; al cambiar su fecha se rearmab los avisos.

Comandos del servidor: `!add` `!edit` `!done 1-3` `!undone 1` `!rm 2`
`!list [all|done|overdue|#tag]` `!show 3` `!next` `!tags` `!stats` `!help`.
El gestor de configuración del servidor:

```
!config set announce_channel #eventos     # canal por defecto para avisos
!config set mod_roles @Moderadores @Staff   # quién puede gestionar eventos
!config set mention_role @Comunidad         # mención por defecto en avisos
!config set overdue_min 240                 # re-escalar vencidas cada 4h (0 = off)
!config list
```

> Sin `mod_roles`, cualquier miembro puede gestionar eventos (servidor
> abierto). Quien tenga **Gestionar servidor** siempre es moderador de facto.


## Modelo de voz (Vosk)

En el primer uso con audio, `dtask_voice` **descarga automáticamente** un
modelo pequeño de español (~40 MB) en `~/.cache/dtask/` (si no hay conexión,
descárgalo de <https://alphacephei.com/vosk/models> y apunta
`DTASK_VOSK_MODEL` a la carpeta descomprimida). Calidad suficiente para notas
cortas; para mejor precisión usa `vosk-model-es-0.42` (más grande).

> El audio funciona **100% offline**: ni tu voz ni tus tareas salen de tu
> máquina. No hay claves de API ni coste.

## Seguridad

Si puedes compartir el bot con otra gente, define `DTASK_ADMINS` para que solo tú
(o quien tú decidas) pueda crear/modificar tus tareas. Sin ese listado, y al no
activar `DTASK_MULTIUSER`, todos compartirían el mismo almacén `~/.dtask.json` —
no lo expongas públicamente sin protegerlo.

Para desplegarlo para varias personas a la vez, usa `DTASK_MULTIUSER=1`: cada
usuario tendrá su propio almacén automáticamente.

## Despliegue con Docker (24/7)

Desde v0.6.0 puedes dejar los bots corriendo siempre con Docker. El repo trae un
`Dockerfile` (imagen `python:3.12-slim` con `ffmpeg`, usuario **no-root**) y un
`docker-compose.yml` con **dos servicios**: `discord` (`dtask-dc`) y `telegram`
(`dtask-tg`). Cada uno con su propio volumen de datos; el modelo de Vosk se
descarga una sola vez en un volumen compartido.

1. Crea tu `.env` a partir de la plantilla (los tokens nunca van al repo):

```bash
cp .env.example .env
# edita .env y pon DTASK_DC_TOKEN / DTASK_TG_TOKEN
```

2. Levanta ambos bots en segundo plano:

```bash
docker compose up -d --build
docker compose logs -f discord      # sigue los logs del bot de Discord
docker compose logs -f telegram
```

3. Operación:

```bash
docker compose restart discord      # reinicia solo Discord
docker compose stop                 # detiene todo
docker compose down                 # detiene y borra los contenedores (NO los volúmenes)
docker compose down -v              # ⚠️ borra también los almacenes y el modelo
```

- **`restart: unless-stopped`**: si el contenedor cae o reinicias el host,
  vuelve solo.
- **Volúmenes**: `dc-data` y `tg-data` guardan los almacenes JSON por
  usuario/servidor; `model-cache` guarda el modelo de Vosk (`~/.cache/dtask`).
  Sobreviven a `docker compose down` (solo se borran con `down -v`).
- ¿Quieres **solo Discord** (o solo Telegram)? Comenta el servicio que no uses en
  `docker-compose.yml`.
- **Slash commands**: por defecto el bot los sincroniza **por servidor** al
  arrancar (instante). Para publicarlos globalmente, descomenta
  `DTASK_DC_SYNC=global` en el servicio `discord` del compose (Discord cachea
  los globales hasta ~1h).
