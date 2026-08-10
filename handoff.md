# handoff.md — dtask (traspaso entre sesiones de Claude Code)

> **Lee esto primero.** Es el documento de traspaso para que una sesión nueva de
> Claude Code pueda retomar el proyecto `dtask` con contexto completo. Está en
> español porque el producto y el usuario lo son; los identificadores de código
> van en inglés.
>
> _Última actualización: v0.6.0 COMPLETA y verificada, 2026-08-09. Solo falta
> mover la carpeta a `…/Proyectos/dtask` y empujar a GitHub (pasos del usuario)._

---

## 1. Qué es dtask

`dtask` (_do task_ = d + task) es un gestor de tareas minimalista que el usuario
va cultivando versión a versión. Producto **en español** (README y BOTS.md en
español; el usuario escribe en español), licencia **MIT**, distribuido vía
`pyproject.toml` con `console_scripts`: `pipx install .` deja los comandos
`dtask`, `dtask-tg` y `dtask-dc` en el PATH, sin alias ni `python3`.

**Dónde está el proyecto.** Carpeta original:
`/home/mario/Escritorio/Programacion/Python/dtask/`. El usuario lo está
**moviendo** a `/home/mario/Escritorio/Proyectos/dtask/`. Si trabajas en una
sesión nueva, localiza la carpeta por su contenido (`pyproject.toml` con
`name = "dtask"`) antes de asumir la ruta.

**Repo oficial:** <https://github.com/m4r10-tech/dtask> (el usuario lo posee como
`m4r10-tech`, ya pre-seedeado con un `README.md`).

## 2. Reglas durables (no negociables)

1. **El núcleo del CLI es stdlib puro (0 dependencias).** `dtask.py` no debe
   importar nada fuera de la librería estándar. Las funciones de bot son
   _extras_ opcionales (`pip install "dtask[bots]"` → `discord.py` + `vosk`).
2. **El usuario escribe en español** y el producto es en español: mensajes de
   usuario, README, BOTS.md, ayuda, van en español. Los logs internos (`print …
   file=sys.stderr`) pueden ir en inglés.
3. **Voz con Vosk offline** (sin API key, sin coste); necesita `ffmpeg` en el
   sistema. El audio es 100% local.
4. **CLI y bots comparten el mismo formato de almacén** (JSON): lo que añades
   desde el bot lo ves con `dtask -f … list`.
5. **Verifica SIEMPRE con un venv desechable en `/tmp`** (ej.
   `python3 -m venv /tmp/dtask-verify && … pip install --editable .`).
   **Limpia** `build/`, `*.egg-info/`, `__pycache__/`, `dist/` del proyecto
   después de instalar (están en `.gitignore`, pero el árbol lo manages tú a
   mano para commits limpios).

## 3. Git — división del trabajo (NUEVO, 2026-07-28)

> **OJO:** esta política **sustituye** a la regla anterior ("déjame el git a mí").
> Comprueba la memoria `dtask-git-handled-by-user` por si ha vuelto a cambiar.

- **Hace Claude (tú):** `git init`, `git add`, `git commit`, redactar mensajes.
  Termina los mensajes commit con
  `Co-Authored-By: Claude <noreply@anthropic.com>`.
- **Hace el usuario:** `git remote`, `git push`, force-push, tags, releases.
- **No hagas** `git push`, `git remote add`, `git tag`, `git push --tags` — son
  del usuario.
- El proyecto puede **no tener `.git`** todavía en disco en su nueva ubicación:
  `git init` si hace falta un commit.
- El repo remoto ya contiene un `README.md`. El primer push de un `git init`
  local seguramente requiera que el usuario reconcilie ese README (p. ej.
  `git pull --rebase origin main` o un force-push) — **avísale**, pero decide él
  (es una operación de push).

## 4. Estado actual — v0.6.0

`VERSION` en `dtask.py` y `version` en `pyproject.toml` ya están en **`0.6.0`**.

**Qué se hizo en v0.6.0 (Tarea #19 — COMPLETADA):**

- **Slash commands nativos de Discord** bajo un grupo `/dtask`
  (`add`/`edit`/`list`/`done`/`undone`/`rm`/`show`/`next`/`tags`/`stats`/`config`/
  `help`), vía `discord.app_commands`. El bot ahora hereda de
  `commands.Bot` (antes `discord.Client`) para que el árbol de comandos se
  conecte automáticamente a `on_interaction`.
- Refactor del cerebro compartido en `dtask_bot.py` para que la ruta `!` (texto)
  y la ruta `/` (slash) compartan **un único** punto de fijación de campos:
  `apply_event_fields(task, *, due, clear_due, remind, clear_remind, priority,
  channel, mention, add_tags, remove_tags, default_pri)`. Las entradas
  estructuradas nuevas son `create_event(...)` y `update_event(...)` (sin
  smart-parsear texto). Añadí `from __future__ import annotations` en
  `dtask_dc.py` para que las anotaciones `X | None` sean seguras en Python 3.8/3.9
  (pyproject declara `>=3.8`).
- Autocompletado: ids de evento (`#id texto`), prioridades, sort, claves de
  config, acciones de config. Respuestas **ephemeral** (no spam en canal).
- Sync del árbol **por guild** en `on_ready` (mediante `tree.copy_global_to` +
  `tree.sync(guild=obj)`, con un set `_synced_guilds` para no re-sync) y en
  `on_guild_join`. Env var `DTASK_DC_SYNC=global` conmuta a sync global.
- El recordatorio (`_reminder_loop` / `_sweep_reminders` / `_post_reminder`) y
  los almacenes por servidor quedaron **sin cambios** respecto a v0.5.

**Historia breve de versiones:** v0.3 (due relativo, show/tags/completion,
config) → v0.4 (bots Telegram+Discord + voz Vosk) → v0.5 (modo servidor Discord:
avisos de eventos por servidor, `--remind`, due con hora, re-escalado de
vencidas) → v0.6 (slash commands + refactor estructurado).

## 5. Tareas pendientes

> **v0.6.0 está TERMINADA.** #19 (slash), #20 (Docker) y #21 (empaquetado +
> verificación) están completos y verificados. Lo único que falta son pasos que
> dependen del usuario (mover carpeta + empujar a GitHub), no de Claude.

### #20 — Despliegue Docker 24/7 — ✅ HECHO

Añadidos `Dockerfile` + `docker-compose.yml` + `.dockerignore` + `.env.example`,
y una sección "Despliegue con Docker" en `BOTS.md`. Resumen del diseño elegido:
un `Dockerfile` único (imagen `python:3.12-slim` + `ffmpeg`, usuario no-root
uid 1000, `HOME=/data` y `DTASK_BOT_DIR=/data/dtask-bot` para que los almacenes
y el modelo de Vosk caigan en volúmenes persistentes) y un `docker-compose.yml`
con **dos servicios** (`discord` corre `dtask-dc`, `telegram` corre `dtask-tg`),
cada uno con su propio volumen de datos (`dc-data` / `tg-data`) y un volumen
compartido `model-cache` para el modelo de Vosk. `restart: unless-stopped`,
tokens por `.env` vía `env_file: .env`. Verificado: `yaml.safe_load` del
compose valida (2 servicios, `unless-stopped`, 3 volúmenes top-level), Dockerfile
coherente (slim+ffmpeg, `USER dtask`, `CMD ["dtask-dc"]`), `.gitignore` y
`.dockerignore` cubren `.env` sin filtrar módulos ni manifest. _No se construyó
la imagen completa aquí_ (tarda y descarga capas); el usuario lo validará con
`docker compose up -d --build` en su máquina.

### #21 — Empaquetado + verificación final — ✅ HECHO

- ✅ `VERSION` (`dtask.py`) y `version` (`pyproject.toml`) en **0.6.0**.
- ✅ `py_compile` pasa en los 5 módulos.
- ✅ Instalación en venv desechable → `dtask.VERSION == 0.6.0`, `dtask add …
  --remind` + `list` + `stats` funcionan, y `--remind` se persiste en la tarea.
- ✅ `dtask_dc` hace `sys.exit` con mensaje útil cuando falta `discord.py` (el
  guard evita traceback críptico en contenedores sin la extra).
- ✅ Routing slash→cerebro verificado offline (§7), 15/15 ítems.
- ✅ Compose + Dockerfile validados estructuralmente.
- ✅ `__pycache__`/`build`/`egg-info` limpiados del árbol; `.env` y `.claude/`
  en `.gitignore`.

### Lo único pendiente (operación del usuario, no de Claude)

1. **Mover** el proyecto a `/home/mario/Escritorio/Proyectos/dtask` (el
   `handoff.md` viaja con él dentro de la carpeta).
2. **Empujar a GitHub** (<https://github.com/m4r10-tech/dtask>). El remoto ya
   tiene un `README.md`: el primer push de un `git init` local puede chocar →
   `git pull --rebase origin main` o force-push. Avísale, pero decide él.
3. (Opcional, futuro) **#24 — pruebas en Discord real**: los slash commands y el
   recordatorio están verificados offline, pero nunca se han ejercitado contra
   el gateway de Discord en vivo. Cuando el bot tenga token y esté en un
   servidor de prueba, validar `/dtask add|edit|done|config`, el sync por guild,
   y que el loop dispara los recordatorios al canal correcto. No es bloqueante
   para publicar v0.6.0, pero es la próxima caja sin tick.

## 6. Arquitectura (5 módulos)

```
dtask.py         ← núcleo CLI (0 deps, stdlib) + smart_parse/fmt_task_plain/parse_lead
dtask_bot.py     ← cerebro compartido (offline-testable): dispatch/dispatch_server/
                   pick_reminders/reminder_message/apply_event_fields/create_event/update_event
dtask_tg.py       ← bot de Telegram (solo stdlib, urllib long-polling)
dtask_dc.py      ← bot de Discord (commands.Bot; app_commands slash + ! + voz + recordatorios)
dtask_voice.py   ← STT con Vosk offline (descarga modelo es pequeño a ~/.cache/dtask)
```

**Puntos de entrada** (`pyproject.toml → [project.scripts]`): `dtask`,
`dtask-tg` (stdlib), `dtask-dc` (necesita el extra `discord`). **Extras:**
`discord` (`discord.py>=2.0`), `vosk`, `bots` (ambos).

## 7. Cómo verificar (offline, sin discord.py)

El cerebro (`dtask_bot.py`) y el núcleo (`dtask.py`) son puros y se prueban sin
discord. He aquí un script compacto y re-ejecutable. Guárdalo y córrelo desde
la raíz del proyecto:

```python
# /tmp/test_slash_brain.py
import os, sys, tempfile
from datetime import datetime
import dtask, dtask_bot

tmp = tempfile.mkdtemp()
store = os.path.join(tmp, "s.json")
cfg = {"announce_channel": "107", "mod_roles": [], "mention_role": "@comunidad",
       "default_priority": "medium", "overdue_min": 0}
dtask_bot.save_guild_cfg(os.path.join(tmp, "c.json"), cfg)

fails = []
def chk(n, c):
    if not c: fails.append(n)
    print(f"  {'OK ' if c else 'FAIL '}{n}")

# create_event con backfill de canal/mención
dtask_bot.create_event(store, "E1", due="viernes 20:00", remind="1d,1h",
    priority="high", channel=None, mention=None,
    channel_id="42", announce_channel="107", mention_default="@comunidad")
t = dtask.load(store)[0]
chk("channel backfill 42", t["channel"] == "42")
chk("mention backfill @comunidad", t["mention"] == "@comunidad")
chk("remind [1d,1h]", t["remind"] == ["1d", "1h"])

# explicit override
dtask_bot.create_event(store, "E2", channel="99", mention="@here",
    channel_id="42", announce_channel="107", mention_default="@x")
t2 = dtask.load(store)[-1]
chk("explicit channel 99", t2["channel"] == "99")
chk("explicit mention @here", t2["mention"] == "@here")

# update_event rearma recordatorios
dtask_bot.update_event(store, t["id"], text="cambiado #urgente",
    due="2026-08-01T10:00", priority="medium", add_tags=["extra"])
t = dtask.load(store)[0]
chk("text cambiado", t["text"] == "cambiado #urgente")
chk("due nuevo", t["due"].startswith("2026-08-01"))
chk("reminders_fired rearmado []", t["reminders_fired"] == [])
chk("missing id -> None", dtask_bot.update_event(store, 999) is None)

# toggle / rm
dtask_bot._toggle(str(t2["id"]), store, True)
chk("done True", [x for x in dtask.load(store) if x["id"]==t2["id"]][0]["done"] is True)
dtask_bot._toggle(str(t2["id"]), store, False)
chk("undone", [x for x in dtask.load(store) if x["id"]==t2["id"]][0]["done"] is False)

# pick_reminders dispara leads+due cuando toca
now = datetime(2026, 8, 1, 19, 1)
picks = dtask_bot.pick_reminders(t, now, 0)
chk("picks contiene lead", any(e["kind"]=="lead" for e in picks))
chk("picks contiene due", any(e["kind"]=="due" for e in picks))

# config
cfg2 = dtask_bot.load_guild_cfg(os.path.join(tmp, "c.json"))
chk("list config", "announce_channel" in dtask_bot._server_config(
    "list", store, os.path.join(tmp,"c.json"), cfg2, True))
chk("non-mod bloqueado", "Solo los moderadores" in dtask_bot._server_config(
    "set overdue_min 5", store, os.path.join(tmp,"c.json"), cfg2, False))

print("\nFALLOS:", len(fails), fails)
sys.exit(1 if fails else 0)
```

Compilación de todos los módulos: `python3 -m py_compile dtask.py dtask_bot.py
dtask_dc.py dtask_tg.py dtask_voice.py`.

## 8. Hechos técnicos clave (para no pisar minas)

- **`expand_ids`** acepta **rangos** (`1-5`) e **IDs separados por espacios**
  (`1 3 5`), **NO** separados por comas (`"1,2"` se interpreta como el id `12`
  en algunos caminos). Úsalo en consecuencia.
- **Idempotencia de recordatorios:** `pick_reminders` guarda en el propio evento
  `reminders_fired` (tokens `lead:<lead>`, `due`) y `overdue_fired_at`. Cambiar
  `due` o `remind` los rearma (vía `apply_event_fields`).
- **`_due_dt`** es el accessor tolerante: acepta `YYYY-MM-DD` o
  `YYYY-MM-DDTHH:MM[:SS]`. `parse_due()` genera ISO datetime desde `viernes
  20:00`, `2026-07-20T20:00`, etc.
- **`normalize_task`** back-fill `due`/`tags`/`remind`/`reminders_fired`/`completed`/`created`
  para almacenes viejos (compatibilidad hacia atrás).
- **Config de guild** (`GUILD_CFG_DEFAULTS`): `announce_channel`, `mod_roles`
  (lista), `mention_role`, `default_priority`, `overdue_min` (240 por defecto; 0 = off).
- **`_is_mod(member, cfg)` / `_is_mod(user_roles, cfg)`:** `manage_guild` → True;
  si no hay `mod_roles` configurados, servidor abierto (todos son mod); si los hay,
  solo quienes tengan uno de esos roles son mod.
- **Env vars (básico):** `DTASK_DC_TOKEN` (req), `DTASK_DC_ADMINS`, `DTASK_DC_PREFIX`
  (`!`), `DTASK_DC_SYNC` (`global` para sync global), `DTASK_BOT_DIR`
  (`~/.dtask-bot`), `DTASK_REMINDER_INTERVAL` (30), `DTASK_DEFAULT_PRIORITY`
  (`medium`), `DTASK_MULTIUSER=1`, `DTASK_STORE`, `DTASK_TG_TOKEN`,
  `DTASK_TG_ADMINS`, `DTASK_VOSK_MODEL`.
- **`discord.app_commands`:** el grupo `/dtask` se añade con
  `self.tree.add_command(dtask_grp)` en el `__init__` del bot. Sync por guild
  con `tree.copy_global_to(guild=obj)` + `await tree.sync(guild=obj)`.

## 9. Cómo le gusta trabajar al usuario

- **Iterativo y por versiones**, de una en una ("hazlas una por una, no del
  tirón"). Presenta el plan, aprueba el enfoque, ejecuta una versión, verifica,
  subir, repetir.
- **"Continua"** = modo autónomo: sigue adelante con las tareas pendientes sin
  pedir permiso cada paso, pero sin amontonar: incremental, verificado, una
  versión por ciclo.
- **Comunica en español.** Si finished algo, di "hecho" sin rodeos; si algo
  falla, di qué y muestra la salida.
- **No init git/push** pero sí **commit** y **avisa** para que él empuje.

## 10. Memorias (se cargan solas al iniciar sesión)

Están en `~/.claude/projects/-home-mario-Escritorio-Programacion-Python/memory/`
(o su equivalente en la nueva carpeta del proyecto):

- `MEMORY.md` — índice.
- `dtask-project.md` — descripción v0.6.0 del proyecto (este handoff la
  complementa).
- `dtask-git-handled-by-user.md` — la división de trabajo git (actualízala si
  cambia).

Si este handoff y las memorias coinciden, puedes seguir sin preguntarme nada
obvio. Si discrepan, **cree siempre al usuario** y al código (`dtask.py`,
`dtask_bot.py`), no al documento.

---

_Fin del traspaso. dtask v0.6.0 — slash commands hechos, Docker pendiente._
