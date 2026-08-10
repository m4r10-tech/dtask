#!/usr/bin/env python3
"""Shared command brain for the dtask chat bots (Telegram + Discord).

Both platforms translate their events into plain-text requests and hand them
here, so the command logic lives in one place and is unit-testable offline
(no network, no bot tokens). Reply strings are plain text (no ANSI) with a few
emoji marks that render fine in any chat client.
"""

from datetime import date, datetime
import json
import os
import re

import dtask

TODAY = date.today            # indirection so tests could monkeypatch


def _today():
    return TODAY().isoformat()


HELP_TEXT = (
    "*dtask — tu gestor de tareas por chat*\n"
    "Mándame texto y lo añado como tarea (intuyo prioridad y fecha de palabras "
    "como `urgente`, `hoy`, `mañana`, `+3d`, `viernes`).\n"
    "O usa comandos:\n"
    "  /add texto      añadir tarea (prioridad/fecha auto)\n"
    "  /list [all|done|overdue|\\#tag] [-s due]   ver tareas\n"
    "  /done 1-3       marcar terminadas (admite rangos)\n"
    "  /undone 1       volver a pendientes\n"
    "  /rm 5           borrar tarea(s)\n"
    "  /show 3         detalle de una tarea\n"
    "  /next           la tarea más prioritaria\n"
    "  /tags           etiquetas con recuento\n"
    "  /stats          totales y vencidas\n"
    "🗣️ También puedes enviar una nota de voz y la añado."
)


def handle_text(raw, store, default_priority="medium"):
    """Treat free-form text as a smart add; return a reply string."""
    text, pri, due = dtask.smart_parse(raw, default_priority)
    tasks = dtask.load(store)
    t = dtask.new_task(tasks, text, pri, due=due)
    tasks.append(t)
    dtask.save(store, tasks)
    r = f"✅ Added #{t['id']} [{dtask.PRIORITY_LABELS[pri]}] {t['text']}"
    if due:
        r += f"  due {due}"
    if t["tags"]:
        r += "  " + " ".join("#" + x for x in t["tags"])
    return r


def _list(arg, store):
    tasks = dtask.load(store)
    toks = arg.split()
    show_all = any(t in ("all", "todo", "-a", "--all") for t in toks)
    done_only = any(t in ("done", "hecho", "terminadas") for t in toks)
    overdue = any(t in ("overdue", "vencidas") for t in toks)
    sort = "id"
    for flag in ("-s", "--sort"):
        if flag in toks:
            i = toks.index(flag)
            if i + 1 < len(toks) and toks[i + 1] in dtask.SORT_CHOICES:
                sort = toks[i + 1]
    tag = next((t.lstrip("#") for t in toks if t.startswith("#")), None)
    if tag is None:
        noise = {"all", "todo", "-a", "--all", "done", "hecho", "terminadas",
                 "overdue", "vencidas", "-s", "--sort"}
        tag = next((t for t in toks
                    if t and not t.startswith("-") and t.lower() not in noise), None)
    today = _today()
    if done_only:
        shown = [t for t in tasks if t["done"]]
    elif show_all:
        shown = list(tasks)
    else:
        shown = [t for t in tasks if not t["done"]]
    if overdue:
        shown = [t for t in shown
                 if not t["done"] and t.get("due") and t["due"] < today]
    if tag:
        wanted = tag.lower().lstrip("#")
        shown = [t for t in shown if wanted in t["tags"]]
    dtask._sort_tasks(shown, sort)
    if not shown:
        return "No tasks. ✨ Add one just by typing it!"
    lines = [f"{len(shown)} task(s):"]
    lines.extend(dtask.fmt_task_plain(t, today) for t in shown)
    return "\n".join(lines)


def _toggle(arg, store, done):
    try:
        ids = dtask.expand_ids(arg.split())
    except ValueError as e:
        return f"⚠️ {e}"
    tasks = dtask.load(store)
    now = datetime.now().isoformat(timespec="seconds")
    hits = [t for t in tasks if t["id"] in ids]
    if not hits:
        return f"No tasks with id(s) {', '.join(map(str, ids))}"
    for t in hits:
        t["done"] = done
        t["completed"] = now if done else None
    dtask.save(store, tasks)
    mark = "✅" if done else "🔄"
    verb = "done" if done else "pending again"
    return "\n".join(f"{mark} #{t['id']} {verb}: {t['text']}" for t in hits)


def _rm(arg, store):
    try:
        ids = set(dtask.expand_ids(arg.split()))
    except ValueError as e:
        return f"⚠️ {e}"
    tasks = dtask.load(store)
    removed = [t for t in tasks if t["id"] in ids]
    kept = [t for t in tasks if t["id"] not in ids]
    if not removed:
        return f"No tasks with id(s) {', '.join(map(str, sorted(ids)))}"
    dtask.save(store, kept)
    return "\n".join(f"🗑️ #{t['id']} {t['text']}" for t in removed)


def _show(arg, store):
    try:
        tid = int(arg.strip())
    except ValueError:
        return "⚠️ usage: show <id>"
    tasks = dtask.load(store)
    t = next((x for x in tasks if x["id"] == tid), None)
    if not t:
        return f"No task #{tid}"
    today = date.today()
    lines = [f"#{t['id']}  {t['text']}",
             f"priority: {dtask.PRIORITY_LABELS[t['priority']]}",
             f"status: {'done' if t['done'] else 'pending'}"]
    if t["done"] and t.get("completed"):
        lines.append(f"completed: {t['completed']}")
    due = t.get("due")
    lines.append(f"due: {due}  ({dtask.human_due(due, today)})" if due else "due: —")
    tags = t.get("tags", [])
    lines.append("tags: " + (" ".join("#" + x for x in tags) if tags else "(none)"))
    lines.append(f"created: {t.get('created') or '?'}")
    return "\n".join(lines)


def _tags(store):
    tasks = dtask.load(store)
    counts = {}
    for t in tasks:
        for tg in t.get("tags", []):
            counts[tg] = counts.get(tg, 0) + 1
    order = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    if not counts:
        return "No tags yet."
    width = len(str(max(counts.values())))
    return "\n".join(f"{str(n).rjust(width)}  #{tg}" for tg, n in order)


def _stats(store):
    tasks = dtask.load(store)
    today = _today()
    total = len(tasks)
    done = sum(1 for t in tasks if t["done"])
    pending = total - done
    over = sum(1 for t in tasks
               if not t["done"] and t.get("due") and t["due"] < today)
    dtoday = sum(1 for t in tasks
                 if not t["done"] and t.get("due") == today)
    s = f"Total {total}  done {done}  pending {pending}"
    if over or dtoday:
        s += f"  | overdue {over}  due today {dtoday}"
    return s


def _next(store):
    tasks = dtask.load(store)
    pending = [t for t in tasks if not t["done"]]
    if not pending:
        return "Nothing pending — all done! 🎉"
    pending.sort(key=lambda t: (dtask.PRIORITY_RANK[t["priority"]],
                                t.get("due") or dtask.NO_DUE, t["id"]))
    return "Next: " + dtask.fmt_task_plain(pending[0], _today())


def run_command(cmdline, store, default_priority="medium"):
    """Parse a `/cmd args` or `!cmd args` line and return a reply string."""
    parts = cmdline.strip().split(maxsplit=1)
    cmd = parts[0].lstrip("/!").lower() if parts else ""
    arg = parts[1].strip() if len(parts) > 1 else ""
    if cmd in ("", "start", "help", "ayuda"):
        return HELP_TEXT
    if cmd in ("add", "a", "anadir", "añadir", "agregar"):
        if not arg:
            return "✏️ Usage: add <text>  (priority/due are guessed from words like 'urgente', 'mañana', '+3d')"
        return handle_text(arg, store, default_priority)
    if cmd in ("list", "ls", "l", "lista"):
        return _list(arg, store)
    if cmd in ("done", "finish", "ok", "hecho"):
        return _toggle(arg, store, True)
    if cmd in ("undone", "reopen", "pendiente"):
        return _toggle(arg, store, False)
    if cmd in ("rm", "del", "delete", "borrar"):
        return _rm(arg, store)
    if cmd in ("show", "task"):
        return _show(arg, store)
    if cmd in ("tags", "etiquetas"):
        return _tags(store)
    if cmd in ("stats", "estadisticas", "estadísticas"):
        return _stats(store)
    if cmd in ("next", "top"):
        return _next(store)
    return f"🤔 Unknown command '{cmd}'. Send 'help'."


def dispatch(raw, store, default_priority="medium"):
    """Route a single chat message: command if it starts with / or !, else smart add."""
    s = (raw or "").strip()
    if not s:
        return "Send me a task, or 'help'."
    if s[0] in "/!":
        return run_command(s, store, default_priority)
    return handle_text(s, store, default_priority)


# --------------------------------------------------------------------------- #
# Discord server mode — events curated by moderators, with reminder scheduler
# --------------------------------------------------------------------------- #
import shlex
from datetime import timedelta

# Guild-config schema stored next to the per-guild task store (see dtask_dc.py).
GUILD_CFG_DEFAULTS = {
    "announce_channel": None,   # default channel for reminders (id or name)
    "mod_roles": [],            # role ids/names that may manage events
    "mention_role": None,       # default @mention to ping on reminders
    "default_priority": "medium",
    "overdue_min": 240,         # re-escalate overdue every N minutes (0 = off)
}
GUILD_CFG_KEYS = tuple(GUILD_CFG_DEFAULTS)

# Which chat tokens are flags, and how they take values.
_VALUE_FLAGS = ("-p", "--priority", "--due", "--channel", "--mention")
_REPEAT_FLAGS = ("--remind", "--add-tag", "--remove-tag")
_BOOL_FLAGS = ("--clear-due", "--clear-remind", "-a", "--all",
               "--overdue", "--done")

# Commands that change the store and so require moderator permission.
_MOD_COMMANDS = {"add", "edit", "done", "undone", "rm", "config"}


def parse_chat_args(text):
    """Tokenize a chat command body with shlex, splitting flags from positional text.

    Returns (positional_text, flags) where flags maps flag->value (single), or
    flag->list (repeatable), or flag->True (boolean). Raises ValueError on bad
    quoting or a flag missing its value. Quotes let you write
    `--due "viernes 20:00"` so the date keeps its time as one value.
    """
    try:
        toks = shlex.split(text)
    except ValueError as e:
        raise ValueError(f"no pude leer las comillas: {e}")
    positional, flags = [], {}
    i = 0
    while i < len(toks):
        tk = toks[i]
        if tk in _VALUE_FLAGS:
            if i + 1 >= len(toks):
                raise ValueError(f"`{tk}` necesita un valor")
            flags[tk] = toks[i + 1]
            i += 2
        elif tk in _REPEAT_FLAGS:
            if i + 1 >= len(toks):
                raise ValueError(f"`{tk}` necesita un valor")
            flags.setdefault(tk, []).append(toks[i + 1])
            i += 2
        elif tk in _BOOL_FLAGS:
            flags[tk] = True
            i += 1
        else:
            positional.append(tk)
            i += 1
    return " ".join(positional).strip(), flags


SERVER_HELP = (
    "*dtask — eventos del servidor*\n"
    "Los moderadores curan eventos; el bot avisa en el canal que toca.\n"
    "`!add --due \"viernes 20:00\" --remind 1d --remind 1h -p high "
    "--channel #eventos --mention @rol Stream semanal`\n"
    "  • `--due` fecha/hora (`hoy`, `mañana`, `viernes`, `+3d`, `2026-07-20T20:00`, "
    "o \"viernes 20:00\" entre comillas)\n"
    "  • `--remind` anticipo (repetible): `1d`, `2h`, `30m`, `1d2h`\n"
    "  • `--channel #canal` dónde avisar (default: el canal configurado)\n"
    "  • `--mention @rol|#canal|@here` a quién mencionar al avisar\n"
    "  • `-p high|medium|low`  ·  `--add-tag`/`--remove-tag` (repetibles)\n"
    "`!edit ID ...`  `!done 1-3`  `!undone 1`  `!rm 2`  `!list [all|done|overdue|#tag]`\n"
    "`!show 3`  `!next`  `!tags`  `!stats`\n"
    "`!config set announce_channel #eventos` · `!config set mod_roles @mods @staff`\n"
    "`!config set mention_role @rol` · `!config set overdue_min 240`"
)


def _norm_channel(v):
    """'#eventos' -> 'eventos', '<#123>' -> '123', plain text left as-is."""
    if v is None:
        return None
    s = str(v).strip()
    if s.startswith("<#") and s.endswith(">"):
        return s[2:-1]
    return s.lstrip("#")


def _guild_get(key, cfg):
    return cfg.get(key, GUILD_CFG_DEFAULTS.get(key))


def _is_mod(user_roles, cfg):
    """user_roles: iterable of role ids/names the author holds."""
    mods = set(_guild_get("mod_roles", cfg) or [])
    if not mods:
        return True  # no mod list configured → anyone may manage (open server)
    return any(str(r) in mods or str(r) in {str(m) for m in mods}
               for r in (user_roles or []))


def apply_event_fields(task, *, due=None, clear_due=False, remind=None,
                       clear_remind=False, priority=None, channel=None,
                       mention=None, add_tags=(), remove_tags=(),
                       default_pri="medium"):
    """Set event fields directly from structured kwargs (no text smart-parsing).

    The single field-setting path shared by the Discord slash commands and the
    chat `!` path (which via `_apply_server_flags` translates flag strings into
    these kwargs). Changing due/remind re-arms them (`reminders_fired` for those
    kinds is dropped) so the scheduler re-announces after an edit. Raises
    ValueError on a bad priority or due value so callers can surface it.
    """
    if priority is not None:
        if priority not in dtask.PRIORITY_RANK:
            raise ValueError(f"prioridad inválida {priority!r}; usa high/medium/low")
        task["priority"] = priority

    def _drop_lead_fires():
        task["reminders_fired"] = [k for k in task.get("reminders_fired", [])
                                   if not k.startswith("lead:")]

    if clear_due:
        task["due"] = None
        task["reminders_fired"] = []
        task.pop("overdue_fired_at", None)
    elif due is not None:
        task["due"] = dtask.parse_due(due)  # raises ValueError on a bad date
        task["reminders_fired"] = []  # new due → re-arm lead+due reminders
        task.pop("overdue_fired_at", None)

    if clear_remind:
        task["remind"] = []
        _drop_lead_fires()
    elif remind is not None:
        leads = dtask.normalize_remind(remind)
        task["remind"] = [dtask.fmt_lead(td) for td in leads]
        _drop_lead_fires()
        task.pop("overdue_fired_at", None)

    if channel is not None:
        task["channel"] = _norm_channel(channel)
    if mention is not None:
        task["mention"] = mention
    if add_tags:
        task["tags"] = sorted(set(task.get("tags", [])) |
                              {str(tg).lower().lstrip("#") for tg in add_tags})
    if remove_tags:
        task["tags"] = sorted(set(task.get("tags", [])) -
                              {str(tg).lower().lstrip("#") for tg in remove_tags})
    return task


def _apply_server_flags(task, flags, default_pri, sp_text=None, sp_pri=None,
                        sp_due=None):
    """Translate parsed chat flags into structured kwargs (the `!` path)."""
    pri = flags.get("-p") or flags.get("--priority") or sp_pri or default_pri
    clear = flags.get("--clear-due") or False
    due = None
    if not clear:
        due = flags.get("--due") or sp_due or None
    apply_event_fields(
        task,
        priority=pri,
        due=due, clear_due=clear,
        remind=flags.get("--remind"),
        clear_remind=flags.get("--clear-remind") or False,
        channel=flags.get("--channel"),
        mention=flags.get("--mention"),
        add_tags=flags.get("--add-tag", []) or [],
        remove_tags=flags.get("--remove-tag", []) or [],
        default_pri=default_pri,
    )


def _server_add(positional, flags, store, default_pri, channel_id, cfg):
    text = positional
    if not text:
        return ("✏️ Uso: `!add --due \"viernes 20:00\" --remind 1d -p high "
                "--channel #eventos --mention @rol Texto del evento`")
    sp_text, sp_pri, sp_due = dtask.smart_parse(text, default_pri)
    final_text = flags.get("--text") or sp_text
    tasks = dtask.load(store)
    t = dtask.new_task(tasks, final_text, default_pri, remind=[])
    tasks.append(t)
    _apply_server_flags(t, flags, default_pri, sp_text, sp_pri, sp_due)
    if "channel" not in t:
        t["channel"] = _norm_channel(channel_id) or _guild_get("announce_channel", cfg)
    if "mention" not in t:
        t["mention"] = _guild_get("mention_role", cfg)
    dtask.save(store, tasks)
    return _event_summary(t, "✅ Evento añadido")


def _server_edit(positional, flags, store, default_pri, cfg):
    toks = positional.split(maxsplit=1)
    if not toks:
        return "✏️ Uso: `!edit ID [texto] --due ... --remind ...`"
    try:
        tid = int(toks[0])
    except ValueError:
        return f"⚠️ ID inválido: {toks[0]!r}"
    tasks = dtask.load(store)
    t = next((x for x in tasks if x["id"] == tid), None)
    if not t:
        return f"No hay evento #{tid}"
    new_text = toks[1].strip() if len(toks) > 1 else None
    sp_text = sp_pri = sp_due = None
    if new_text:
        sp_text, sp_pri, sp_due = dtask.smart_parse(new_text, default_pri)
        t["text"] = sp_text
        t["tags"] = sorted(set(t.get("tags", [])) | set(dtask.extract_tags(sp_text)))
    if flags.get("--channel") is not None:
        t["channel"] = _norm_channel(flags["--channel"])
    if flags.get("--mention") is not None:
        t["mention"] = flags["--mention"]
    _apply_server_flags(t, flags, default_pri, sp_text, sp_pri, sp_due)
    dtask.save(store, tasks)
    return _event_summary(t, "✏️ Evento editado")


def _event_summary(t, head):
    today = date.today()
    line = f"{head} #{t['id']} [{dtask.PRIORITY_LABELS[t['priority']]}] {t['text']}"
    if t.get("due"):
        line += f"  ·  {t['due']}"
    if t.get("remind"):
        line += f"  ·  recuerda " + ",".join(t["remind"])
    if t.get("channel"):
        line += f"  ·  avisa en #{t['channel']}"
    if t.get("mention"):
        line += f"  ·  menciona {t['mention']}"
    return line


def create_event(store, text, *, due=None, remind=None, priority=None,
                 channel=None, mention=None, add_tags=(), default_pri="medium",
                 head="✅ Evento añadido",
                 channel_id=None, announce_channel=None, mention_default=None):
    """Structured event creation (no smart-parse of the text).

    Used by the Discord slash commands; reuses `apply_event_fields` so the chat
    `!add` path and slash share one field-setting routine. Tags from `#word` in
    the text are captured as usual. Returns a one-line summary string.

    `channel_id`/`announce_channel`/`mention_default` carry the server fallbacks
    (invocation channel → `announce_channel` cfg → …) so a slash create with no
    explicit channel/mention inherits the same defaults the `!add` text path
    applies. Pass None when you don't want that backfill.
    """
    tasks = dtask.load(store)
    t = dtask.new_task(tasks, text, priority or default_pri, remind=[])
    tasks.append(t)
    apply_event_fields(t, due=due, remind=remind, priority=priority,
                       channel=channel, mention=mention, add_tags=add_tags,
                       default_pri=default_pri)
    if "channel" not in t or not t.get("channel"):
        t["channel"] = _norm_channel(channel_id) or _norm_channel(announce_channel)
    if "mention" not in t or t.get("mention") is None:
        t["mention"] = mention_default
    dtask.save(store, tasks)
    return _event_summary(t, head)


def update_event(store, task_id, *, text=None, due=None, clear_due=False,
                  remind=None, clear_remind=False, priority=None, channel=None,
                  mention=None, add_tags=(), remove_tags=(), default_pri="medium"):
    """Structured event edit (no smart-parse). Returns summary, or None if not found."""
    tasks = dtask.load(store)
    t = next((x for x in tasks if x["id"] == task_id), None)
    if t is None:
        return None
    if text is not None:
        t["text"] = text
        t["tags"] = sorted(set(t.get("tags", [])) | set(dtask.extract_tags(text)))
    apply_event_fields(t, due=due, clear_due=clear_due, remind=remind,
                       clear_remind=clear_remind, priority=priority,
                       channel=channel, mention=mention, add_tags=add_tags,
                       remove_tags=remove_tags, default_pri=default_pri)
    dtask.save(store, tasks)
    return _event_summary(t, "✏️ Evento editado")


def _server_config(arg, store, cfg_path, cfg, is_mod):
    parts = arg.split(maxsplit=2)
    act = parts[0].lower() if parts else "list"
    if act not in ("list", "get", "set", "unset"):
        return "✏️ Uso: `!config [list|get KEY|set KEY VAL|unset KEY]`\n" \
               f"  claves: {', '.join(GUILD_CFG_KEYS)}"
    if act in ("set", "unset") and not is_mod:
        return "⛔ Solo los moderadores pueden cambiar la configuración."
    if act == "list":
        lines = [f"{k} = {cfg.get(k, GUILD_CFG_DEFAULTS[k])}" for k in GUILD_CFG_KEYS]
        return "Config del servidor:\n" + "\n".join(lines)
    if act == "get":
        return f"{parts[1]} = {cfg.get(parts[1], GUILD_CFG_DEFAULTS.get(parts[1]))}"
    # set / unset
    key = parts[1] if len(parts) > 1 else ""
    if key not in GUILD_CFG_KEYS:
        return f"⚠️ Clave desconocida '{key}'. Disponibles: {', '.join(GUILD_CFG_KEYS)}"
    if act == "unset":
        cfg.pop(key, None)
        _save_guild_cfg(cfg_path, cfg)
        return f"🔄 {key} borrado (usará el valor por defecto)."
    # set: value may be the whole rest, joined
    value = parts[2].strip() if len(parts) > 2 else ""
    if key == "announce_channel":
        cfg[key] = _norm_channel(value)
    elif key == "mention_role":
        cfg[key] = value or None
    elif key == "mod_roles":
        cfg[key] = [r.strip() for r in re.split(r"[,\s]+", value) if r.strip()]
    elif key == "default_priority":
        if value not in dtask.PRIORITY_RANK:
            return f"⚠️ prioridad inválida; usa {', '.join(dtask.PRIORITY_RANK)}"
        cfg[key] = value
    elif key == "overdue_min":
        try:
            cfg[key] = int(value)
        except ValueError:
            return "⚠️ overdue_min debe ser un número de minutos."
    _save_guild_cfg(cfg_path, cfg)
    return f"✅ {key} = {cfg[key]}"


def load_guild_cfg(path):
    if not os.path.exists(path):
        return dict(GUILD_CFG_DEFAULTS)
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except (json.JSONDecodeError, OSError):
        return dict(GUILD_CFG_DEFAULTS)
    out = dict(GUILD_CFG_DEFAULTS)
    if isinstance(cfg, dict):
        out.update({k: v for k, v in cfg.items() if k in GUILD_CFG_DEFAULTS})
    return out


def save_guild_cfg(path, cfg):
    dirname = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(dirname, exist_ok=True)
    tmp = os.path.join(dirname, f".{os.path.basename(path)}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


_save_guild_cfg = save_guild_cfg  # alias used inside _server_config


def dispatch_server(raw, store, is_mod, channel_id, user_roles, cfg_path, cfg):
    """Handle a `!cmd ...` message from a Discord server. Returns a reply string."""
    s = (raw or "").strip()
    if not s:
        return SERVER_HELP
    parts = s.split(maxsplit=1)
    cmd = parts[0].lstrip("!").lower()
    rest = parts[1].strip() if len(parts) > 1 else ""
    if cmd in ("", "help", "ayuda"):
        return SERVER_HELP
    if cmd in _MOD_COMMANDS and not _is_mod(user_roles, cfg):
        return "⛔ Solo los moderadores pueden usar `!" + cmd + "`."

    if cmd in ("add", "a", "evento", "event"):
        default_pri = _guild_get("default_priority", cfg)
        try:
            text, flags = parse_chat_args(rest)
        except ValueError as e:
            return f"⚠️ {e}"
        return _server_add(text, flags, store, default_pri,
                           _norm_channel(channel_id), cfg)

    if cmd in ("edit", "e"):
        default_pri = _guild_get("default_priority", cfg)
        try:
            text, flags = parse_chat_args(rest)
        except ValueError as e:
            return f"⚠️ {e}"
        return _server_edit(text, flags, store, default_pri, cfg)

    # Commands that don't need flag parsing reuse the plain chat handlers:
    if cmd in ("done", "hecho", "ok"):
        return _toggle(rest, store, True)
    if cmd in ("undone", "reopen", "pendiente"):
        return _toggle(rest, store, False)
    if cmd in ("rm", "del", "delete", "borrar"):
        return _rm(rest, store)
    if cmd in ("list", "ls", "l", "lista"):
        return _list(rest, store)
    if cmd in ("show", "evento"):
        return _show(rest, store)
    if cmd in ("tags", "etiquetas"):
        return _tags(store)
    if cmd in ("stats", "estadisticas", "estadísticas"):
        return _stats(store)
    if cmd in ("next", "top"):
        return _next(store)
    if cmd == "config":
        return _server_config(rest, store, cfg_path, cfg, is_mod)
    return f"🤔 Comando desconocido `!{cmd}`. Usa `!help`."


# --------------------------------------------------------------------------- #
# Reminder selection (pure, testable; the scheduler in dtask_dc.py posts them)
# --------------------------------------------------------------------------- #
def pick_reminders(task, now, overdue_min=240):
    """Which reminder events should fire for `task` at `now`. Returns a list of
    dicts: {key, kind, label, fire_at}. `key` dedups (stored in reminders_fired)
    for lead/due events; `kind=='overdue'` re-escalates via overdue_fired_at.
    """
    if task.get("done") or not task.get("due"):
        return []
    ddt = dtask._due_dt(task["due"])
    fired = set(task.get("reminders_fired", []))
    out = []
    for lead_str in task.get("remind", []):
        try:
            lead = dtask.parse_lead(lead_str)
        except ValueError:
            continue
        fire_at = ddt - lead
        key = f"lead:{lead_str}"
        if fire_at <= now and key not in fired:
            out.append({"key": key, "kind": "lead",
                        "label": f"en {dtask.fmt_lead(lead)}", "fire_at": fire_at})
    if ddt <= now:
        if "due" not in fired:
            out.append({"key": "due", "kind": "due",
                        "label": "ahora" if ddt == ddt.replace(hour=0, minute=0,
                        second=0, microsecond=0) else "ya toca",
                        "fire_at": ddt})
    elif ddt < now:  # (unreachable given above; kept for clarity)
        pass
    # Overdue re-escalation: independent of reminders_fired, throttled by overdue_min.
    if ddt < now and overdue_min:
        last = task.get("overdue_fired_at")
        stale = True
        if last:
            try:
                stale = (now - dtask._due_dt(last)) >= timedelta(minutes=overdue_min)
            except ValueError:
                stale = True
        if stale:
            late = int((now - ddt).total_seconds() / 60)
            out.append({"key": "overdue", "kind": "overdue",
                        "label": f"vencida hace {late} min",
                        "fire_at": now, "late_min": late})
    return out


def reminder_message(task, event, cfg):
    """Build the human reminder text for an event (no mention string)."""
    head = {"lead": "🔔 Recordatorio", "due": "⏰ ¡Es ahora!",
            "overdue": "⚠️ Vencida"}[event["kind"]]
    body = f"{head} #{task['id']}  {task['text']}"
    if task.get("due"):
        body += f"\n  📅 {task['due']}"
    if task.get("remind") and event["kind"] == "lead":
        body += f"\n  (aviso {event['label']} antes)"
    if event["kind"] == "overdue":
        body += f"\n  ({event['label']})"
    return body

