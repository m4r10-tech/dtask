# dtask

**dtask** — _do task_ — es un gestor de tareas minimalista para terminal.
Guarda tus tareas en un único archivo JSON y se maneja con subcomandos, al
estilo de `git`. Sin dependencias externas: solo la librería estándar de
Python.

Diseñado para todo tipo de usuario: el principiante lo usa con `dtask add` y
`dtask list`; quien sigue fechas límite con `--due` y `dtask today`; quien
organiza con etiquetas `#tag`; y quien programa scripts contra él con
`--json` y configuración por usuario.

## Instalación

La forma recomendada es con `pipx` (aisla `dtask` en su propio entorno y deja
el comando `dtask` disponible en todo el sistema):

```bash
pipx install .
```

Si no tienes `pipx`, también funciona con `pip`:

```bash
python3 -m pip install --user .
```

Tras instalar, el comando **`dtask`** queda disponible desde cualquier
carpeta — **no hace falta configurar ningún alias ni escribir `python3`**.

> ¿No tienes `pipx`? Instálalo con `python3 -m pip install --user pipx`
> (o `sudo apt install pipx` en Debian/Ubuntu).

## Uso

```bash
dtask add "Comprar pan" -p high --due tomorrow
dtask add "Subir el PR #42 al repo"          # #subir, #repo se capturan como tags
dtask add "Estudiar argparse #estudio" --due +3d
dtask list -s priority        # ordenadas por prioridad
dtask list --tag estudio       # filtrar por etiqueta
dtask list --overdue           # solo las vencidas
dtask list --done              # solo las terminadas
dtask list --json | jq '.[].id'   # salida para scripts
dtask show 3                   # detalle completo de una tarea
dtask today                    # lo que vence hoy o está atrasado
dtask next                     # la siguiente tarea prioritaria
dtask done 1 3                 # marcar varias a la vez
dtask done 1-5                 # ...o un rango de ids
dtask undone 1
dtask edit 2 -p high --due +2d  # cambiar texto, prioridad o fecha
dtask edit 2 --add-tag trabajo --remove-tag inbox  # gestionar etiquetas
dtask edit 2 --clear-due       # quitar la fecha límite
dtask rm 1-3                   # borrar por rango
dtask tags                     # todas las etiquetas con recuento
dtask clear -y                 # borrar todas las terminadas
dtask stats
```

### Comandos

| Comando | Descripción |
|---------|-------------|
| `add TEXTO [-p high\|medium\|low] [--due D] [--tag T]` | Añade una tarea (el texto puede ir sin comillas). |
| `list [--all] [--done] [-g TEXT] [--tag T] [--overdue] [--due] [-s id\|created\|priority\|due]` | Lista tareas (por defecto solo pendientes). |
| `done ID…` / `undone ID…` | Marca como terminadas / vuelve a pendientes. Los IDs admiten rangos (`1-5`). |
| `edit ID [TEXTO] [-p P] [--due D] [--clear-due] [--add-tag T] [--remove-tag T]` | Cambia texto, prioridad, fecha o etiquetas de una tarea. |
| `rm ID…` | Borra tareas (los IDs admiten rangos: `rm 1-5`). |
| `clear [-y]` | Borra las terminadas (pide confirmación sin `-y`). |
| `today` | Muestra lo que vence hoy o está atrasado. |
| `next [--limit N]` | Muestra la(s) tarea(s) más prioritaria(s). |
| `show ID` | Muestra el detalle completo de una tarea. |
| `tags [--pending]` | Lista las etiquetas con el número de tareas de cada una. |
| `stats` | Totales, barras por prioridad y recuento de vencidas. |
| `config list\|get\|set\|unset` | Gestiona los valores por defecto del usuario. |
| `completion bash\|zsh\|fish` | Imprime un script de autocompletado para esa shell. |

Opciones globales: `-f ARCHIVO` (o `$DTASK_FILE`) para otro almacén, `--no-color`
para forzar salida sin color, y `--json` en los comandos de consulta para
salida apta para scripts (combinable con `jq`).

### Fechas límite (`--due`)

Formatos aceptados: `today`, `tomorrow`, `+Nd` (dentro de N días), `+Nw`
(dentro de N semanas) o `YYYY-MM-DD`. En `list`, las vencidas se muestran en
rojo y las de hoy en amarillo, y puedes ordenar por fecha con `-s due`. Las
fechas se muestran de forma relativa cuando están cerca (`today`, `tomorrow`,
`in 3d`, `2d ago`) y como fecha ISO cuando están a más de una semana; el
comando `show` muestra ambas.

### Etiquetas (`#tag`)

Cualquier `#palabra` del texto de una tarea se captura como etiqueta. Se
muestran al final de cada línea en `list`/`today`/`next` — desactívalo con
`config set show_tags false` —, filtra con `list --tag estudio` (con o sin
`#`), y consulta el recuento de cada una con `tags`. Gestiona las etiquetas sin
reescribir el texto: `edit ID --add-tag trabajo --remove-tag inbox` (ambos
repetibles, con o sin `#`).

### Configuración por usuario (`config`)

Los valores por defecto viven en `~/.config/dtask/config.json` (o `$DTASK_CONFIG`).
Cada usuario puede adaptar `dtask` a su gusto:

```bash
dtask config set default_priority high      #prioridad por defecto al añadir
dtask config set default_sort priority      #orden de list por defecto
dtask config set show_tags false            #no mostrar etiquetas en cada línea
dtask config set prefer_color true          #colores incluso desde un pipe
dtask config set data_file ~/trabajo/tareas.json   #almacén por defecto
dtask config list                           #ver todo
dtask config unset prefer_color             #borrar un valor
```

Claves disponibles: `default_priority`, `default_sort`, `data_file`,
`prefer_color`, `show_tags`.

### Autocompletado de shell (opcional)

Genera el script de autocompletado para tu shell y cárgalo:

```bash
# bash (necesita bash-completion instalado)
dtask completion bash | source /dev/stdin    # solo esta sesión
echo 'source <(dtask completion bash)' >> ~/.bashrc   # permanente

# zsh (usa bashcompinit, incluido de serie)
echo 'source <(dtask completion zsh)' >> ~/.zshrc

# fish
dtask completion fish > ~/.config/fish/completions/dtask.fish
```

El autocompletado sugiere subcomandos, opciones y valores válidos (prioridades,
órdenes de ordenación, claves de configuración).

## Dónde guarda los datos

Las tareas en `~/.dtask.json` (o `$DTASK_FILE` / `--file` / config `data_file`)
y la configuración en `~/.config/dtask/config.json` (o `$DTASK_CONFIG`). Cambia
el almacén con un entorno por proyecto:

```bash
export DTASK_FILE=~/trabajo/tareas.json
dtask add "Tarea del proyecto de trabajo"
```

## Cómo funciona

- **Persistencia** en JSON con **escritura atómica** (archivo temporal +
  `os.replace`): no se corrompe si lo interrumpes a mitad de escribir.
- **IDs estables** que no cambian al borrar otras tareas.
- **Compatibilidad hacia atrás**: los almacenes de versiones anteriores (sin
  `due`, `tags`, `completed` ni `created`) se cargan y se les añaden esos campos
  automáticamente; si el registro no tiene etiquetas, se derivan del texto.
- **Fechas con hora**: `--due` admite ahora un horario, además de fechas —
  `today`, `tomorrow`, `viernes`, `+3d`, `2026-07-20`, `2026-07-20T20:00` o
  `"viernes 20:00"`. Las cercanas se muestran relativas (`today`/`tomorrow`/
  `in 3d`/`2d ago`); a partir de una semana, la fecha ISO; con hora, se añade
  `HH:MM`. Cómpralo con `-s due` y en `show`.
- **Recordatorios** (`--remind 1d`/`2h`/`30m`, repetible): prepara anticipos
  que el bot de Discord dispara antes de la fecha — ver la sección de bots.
- **Rangos de IDs** en `done`/`undone`/`rm` (por ejemplo: `dtask done 1-5`).
- **Gestión de etiquetas** con `edit --add-tag`/`--remove-tag`, vista agregada
  con `tags`, y visualización en línea en cada tarea (controlada por
  `config show_tags`).
- **Autocompletado de shell** para bash, zsh y fish (`dtask completion <shell>`).
- **Colores ANSI** automáticos en terminal; se desactivan si no hay TTY o si
  `NO_COLOR` está definida, y se pueden forzar con `config prefer_color`.
- **`--json`** en los comandos de consulta (`list`, `stats`, `today`, `next`,
  `show`, `tags`, `add`, `config`) para integrarlos en pipelines.
- **Códigos de salida**: `0` si todo bien, `1` ante errores (id inexistente,
  rango inválido, fecha mal formada), `2` para valor de configuración inválido,
  útil para integrar en scripts.

## Bots (Telegram, Discord, notas de voz y avisos de eventos)

Desde v0.5.0, **dtask** no es solo personal: el bot de Discord funciona como
**avisador de eventos para tu servidor**. Los moderadores curan eventos por
adelantado y el bot **avisa solo** cuando toca, en el canal y mencionando a
quien tú decidas:

```
!add --due "viernes 20:00" --remind 1d --remind 1h -p high \
       --channel #eventos --mention @rol Stream semanal de la comunidad
```

Además, lo personal sigue funcionando: hablas con el bot desde Telegram o por DM
en Discord, mandas una **nota de voz** y la añade como tarea sola. Y como el CLI
y los bots **comparten el mismo almacén** (por servidor), lo que añades desde el
móvil lo ves con `dtask -f ~/.dtask-bot/discord-guild-<id>.json list` en tu
ordenador.

```bash
pipx install . && python3 -m pip install ".[bots]"   # instala discord.py + vosk
export DTASK_TG_TOKEN=…      # token de @BotFather
dtask-tg                      # arranca el bot de Telegram (solo stdlib)
```

```bash
export DTASK_DC_TOKEN=…       # token del Developer Portal de Discord (intents: Message Content)
dtask-dc                       # arranca el bot de Discord (necesita discord.py)
```

El avisador dispara los `--remind` cuando tocan, un aviso de "¡es ahora!" al
llegar la fecha, y re-escalado de vencidas. Es idempotente y **sobrevive a
reinicios** (registra qué ya avisó en el propio evento). El reconocimiento de
voz usa **Vosk** (sin API key, sin coste, 100% offline) y solo necesita
`ffmpeg` en el sistema. Toda la configuración (tokens, allowlist, moderadores
por rol, almacén por servidor, etc.) está documentada en **[BOTS.md](BOTS.md)**.

## Desarrollo

Para ejecutarlo sin instalar (directo desde el código):

```bash
python3 dtask.py add "probar algo" -p high --due +3d
python3 dtask.py list -s due
```

## Licencia

MIT.
