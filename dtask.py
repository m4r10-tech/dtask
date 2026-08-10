#!/usr/bin/env python3
"""
dtask — a tiny terminal task manager.

Tasks are stored as JSON (default ~/.dtask.json). Atomic writes (temp file +
os.replace) keep the store safe even when the process is interrupted.

Subcommands:
  add        Add a task.              dtask add "Buy milk" -p high --due tomorrow
  list       Show tasks.              dtask list [--all] [--grep T] [--tag T]
                                       [--overdue] [--done] [-s id|created|priority|due]
  done       Mark task(s) finished.   dtask done 3 5   (or a range: dtask done 1-5)
  undone     Mark task(s) pending.    dtask undone 3
  edit       Change a task.           dtask edit 3 -p high --due +2d --add-tag work
  rm         Delete task(s).          dtask rm 7        (or dtask rm 1-3 9)
  clear      Remove finished tasks.   dtask clear [--yes]
  today      Due today or overdue.    dtask today
  next       Top actionable task(s).  dtask next [--limit 3]
  show       Full detail of one task. dtask show 3
  tags       List tags with counts.   dtask tags [--pending]
  stats      Show counts.             dtask stats
  config     User defaults.          dtask config set default_priority high
  completion Print completion script. dtask completion bash

Due dates: today | tomorrow | +Nd | +Nw | YYYY-MM-DD. They are shown relative
when near (today, tomorrow, in 3d, 2d ago) and as an ISO date once a week out.
Tags: any "#word" in text becomes a tag; manage them with edit --add-tag /
--remove-tag. Colors are enabled on a TTY and disabled otherwise (also:
NO_COLOR, --no-color, or config `prefer_color`). Pass --json on read commands
for machine output pipeable to jq.
"""

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta

DATA_FILE_ENV = "DTASK_FILE"
CONFIG_FILE_ENV = "DTASK_CONFIG"
VERSION = "0.6.0"
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}
PRIORITY_LABELS = {"high": "HIGH", "medium": "MED", "low": "LOW"}
SORT_CHOICES = ("id", "created", "priority", "due")
VALID_CONFIG_KEYS = ("default_priority", "default_sort", "data_file",
                     "prefer_color", "show_tags")
COLOR_TRUE = {"true", "yes", "on", "1"}
COLOR_FALSE = {"false", "no", "off", "0"}
NO_DUE = "9999-12-31"  # sentinel sorts tasks with no due date last

# Matches "#word"; the lookbehind ignores "#" preceded by a word char (e.g. C#).
TAG_RE = re.compile(r"(?<!\w)#([A-Za-z0-9_-]+)")
DUE_RE = re.compile(r"^\+(\d+)([dw])$")
# Lead offset for reminders: "1d", "2h", "30m", "1d2h" → timedelta before due.
LEAD_RE = re.compile(r"^(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?$", re.IGNORECASE)
TIME_RE = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?$")


def parse_lead(s):
    """Parse a reminder lead like '1d', '2h', '30m', '1d2h' into a timedelta."""
    if s is None:
        raise ValueError("empty lead")
    s = str(s).strip().lower().replace(" ", "")
    if s in ("0", "0d", "0h", "0m", "now"):
        return timedelta(0)
    m = LEAD_RE.fullmatch(s)
    if not m or not any(m.groups()):
        raise ValueError(f"invalid remind lead {s!r}; use e.g. 1d, 2h, 30m, 1d2h")
    d = int(m.group(1)) if m.group(1) else 0
    h = int(m.group(2)) if m.group(2) else 0
    mm = int(m.group(3)) if m.group(3) else 0
    return timedelta(days=d, hours=h, minutes=mm)


def _due_dt(s):
    """Tolerant accessor: 'YYYY-MM-DD' or 'YYYY-MM-DDTHH:MM[:SS]' → datetime."""
    s = s.strip()
    if "T" not in s:
        return datetime.combine(date.fromisoformat(s), datetime.min.time())
    dp, _, tp = s.partition("T")
    if tp.count(":") == 1:
        tp += ":00"
    return datetime.fromisoformat(dp + "T" + tp)


# --------------------------------------------------------------------------- #
# Colors
# --------------------------------------------------------------------------- #
class Palette:
    """Thin ANSI wrapper that becomes a no-op when color is disabled."""

    def __init__(self, enabled: bool):
        self._on = enabled

    def _wrap(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self._on else text

    def bold(self, t):   return self._wrap("1", t)
    def dim(self, t):    return self._wrap("2", t)
    def red(self, t):    return self._wrap("31", t)
    def green(self, t):  return self._wrap("32", t)
    def yellow(self, t): return self._wrap("33", t)
    def cyan(self, t):   return self._wrap("36", t)
    def strike(self, t): return self._wrap("9", t)


def make_palette(args) -> Palette:
    """Precedence: --no-color > $NO_COLOR > config prefer_color > TTY."""
    if args.no_color or "NO_COLOR" in os.environ:
        return Palette(False)
    pref = args.config.get("prefer_color")
    if pref is not None:
        return Palette(bool(pref))
    return Palette(sys.stdout.isatty())


def color_priority(pal: Palette, priority: str) -> str:
    label = PRIORITY_LABELS[priority]
    if priority == "high":
        return pal.red(label)
    if priority == "medium":
        return pal.yellow(label)
    return pal.cyan(label)


def human_due(due: str, today: date) -> str:
    """Short relative label for a due date, or the ISO date when far away."""
    delta = (_due_dt(due).date() - today).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if delta == -1:
        return "yesterday"
    if 0 < delta < 7:
        return f"in {delta}d"
    if -7 < delta < 0:
        return f"{-delta}d ago"
    return due


def render_due(pal: Palette, task: dict, today_iso: str) -> str:
    """Colored, human-readable due-date suffix for one-line displays."""
    due = task.get("due")
    if not due:
        return ""
    today = date.fromisoformat(today_iso)
    if task["done"]:
        return "  " + pal.dim(human_due(due, today))
    delta = (_due_dt(due).date() - today).days
    if delta < 0:
        return "  " + pal.red(f"!{human_due(due, today)}")
    if delta == 0:
        return "  " + pal.yellow("today")
    return "  " + pal.dim(human_due(due, today))


def render_tags(pal: Palette, task: dict, show: bool) -> str:
    if not show or not task.get("tags"):
        return ""
    return "  " + pal.dim(" ".join("#" + t for t in task["tags"]))


def fmt_task_plain(task: dict, today_iso: str, show_tags: bool = True) -> str:
    """One-line, ANSI-free task view for the chat bots (reuses human_due)."""
    today = date.fromisoformat(today_iso)
    mark = "✓" if task["done"] else "○"
    pri = PRIORITY_LABELS[task["priority"]]
    text = task["text"]
    line = f"{task['id']} {mark} [{pri}] {text}"
    due = task.get("due")
    if due:
        if task["done"]:
            line += "  " + human_due(due, today)
        else:
            prefix = "!" if (_due_dt(due).date() - today).days < 0 else ""
            line += f"  {prefix}{human_due(due, today)}"
        if "T" in due:
            line += " " + _due_dt(due).strftime("%H:%M")
    if show_tags and task.get("tags"):
        line += "  " + " ".join("#" + t for t in task["tags"])
    return line


# --------------------------------------------------------------------------- #
# Dates & tags
# --------------------------------------------------------------------------- #
def _base_date(s):
    """Resolve a date-only base: today, tomorrow, +Nd, +Nw, weekday, or ISO date."""
    s = s.strip().lower()
    today = date.today()
    if s in ("today", "hoy", "td"):
        return today
    if s in ("tomorrow", "mañana", "manana", "tmrw"):
        return today + timedelta(days=1)
    m = DUE_RE.match(s)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return today + timedelta(days=n if unit == "d" else n * 7)
    if s in WEEKDAYS:
        return date.fromisoformat(_weekday_due(WEEKDAYS[s]))
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise ValueError(
            f"invalid due date {s!r}; use today, tomorrow, +Nd, +Nw, <weekday>, "
            "or YYYY-MM-DD")


def _normalize_dt(date_iso, time_str):
    hhmm = time_str.split(":")
    hh, mm = int(hhmm[0]), int(hhmm[1])
    ss = int(hhmm[2]) if len(hhmm) > 2 else 0
    if not (0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60):
        raise ValueError(f"invalid time {time_str!r}")
    return f"{date_iso}T{hh:02d}:{mm:02d}:{ss:02d}"


def parse_due(text):
    """Return an ISO date or datetime for a due expression, or raise ValueError.

    Date forms: today | tomorrow | hoy | mañana | +Nd | +Nw | <weekday> | YYYY-MM-DD.
    An optional trailing time HH:MM[:SS] turns the result into a datetime
    ('YYYY-MM-DDTHH:MM:SS'); the full ISO form 'YYYY-MM-DDTHH:MM' is accepted
    directly, and a bare 'HH:MM' means today at that time. Date-only inputs
    are returned as 'YYYY-MM-DD' (unchanged behaviour for old callers).
    """
    s = text.strip()
    if not s:
        raise ValueError("empty due date")
    low = s.lower()
    today = date.today()
    # Full ISO datetime: 'YYYY-MM-DDTHH:MM' or 'YYYY-MM-DD HH:MM'.
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[t ](\d{1,2}:\d{2}(?::\d{2})?)", low)
    if m:
        return _normalize_dt(m.group(1), m.group(2))
    # Bare time 'HH:MM' → today at that time.
    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", low):
        return _normalize_dt(today.isoformat(), low)
    # Date-ish base, optionally followed by a time.
    tm = TIME_RE.search(low)
    if tm and tm.start() > 0:
        base = _base_date(low[:tm.start()].strip())
        return _normalize_dt(base.isoformat(), tm.group(0))
    return _base_date(low).isoformat()


def fmt_lead(td):
    """Human label for a timedelta lead: '1d', '2h', '30m', '1d 2h', '0m' → '0m'."""
    secs = int(td.total_seconds())
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d}d")
    if h:
        parts.append(f"{h}h")
    if m or not parts:
        parts.append(f"{m}m")
    return "".join(parts)


def normalize_remind(value):
    """Accept a timedelta, a list of timedeltas/leads, or a string into a sorted list of leads (descending).

    Multiple leads are separated by ',', ';' or '/'. Spaces *within* a token
    combine it (so '1d 2h' → one reminder 1d2h before due, not two reminders).
    """
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        out = []
        for v in value:
            out.extend(normalize_remind(v))
        return sorted({td for td in out}, key=lambda td: -td.total_seconds())
    if isinstance(value, timedelta):
        return [value]
    s = str(value).strip()
    if not s:
        return []
    parts = [p.strip().lower() for p in re.split(r"[,;/]", s) if p.strip()]
    try:
        leads = [parse_lead(p) for p in parts]
    except ValueError as e:
        raise ValueError(f"{e}") from None
    return sorted(leads, key=lambda td: -td.total_seconds())


def extract_tags(text: str):
    return [m.lower() for m in TAG_RE.findall(text)]


# --------------------------------------------------------------------------- #
# Natural-language cues (used by `add --smart` and the chat bots)
# --------------------------------------------------------------------------- #
# Weekday names → Monday=0 .. Sunday=6. Accented and unaccented spellings.
WEEKDAYS = {
    "lunes": 0, "martes": 1, "miercoles": 2, "miércoles": 2, "jueves": 3,
    "viernes": 4, "sabado": 5, "sábado": 5, "domingo": 6,
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}
HIGH_CUES = ("urgente", "urgent", "importante", "important", "prioritario",
             "crítico", "critico", "asap", "lo antes posible")
LOW_CUES = ("sin prisa", "cuando puedas", "cuando pueda", "no es urgente",
            "no urgente", "sin urgencia", "prioridad baja", "baja prioridad",
            "low priority", "someday", "algún día", "algun dia",
            "más tarde", "mas tarde")
CURRENT = ("all", "todo")
# Remind-me / add-style prefixes to strip from the clean task text.
PREFIX_RE = re.compile(
    r"^\s*(?:ac[uúe]rdame\s+de\s+|acu[eé]rdate\s+de\s+|recu[eé]rdame\s+(?:que\s+)?"
    r"|recuerda\s+que\s+|remember\s+to\s+|remind\s+me\s+to\s+|"
    r"a[ñn]adir\s+(?:tarea|nota)\s*:?\s*|agregar\s+(?:tarea|nota)\s*:?\s*)",
    re.IGNORECASE)


def _weekday_due(target):
    """ISO date of the next occurrence of weekday `target` (next week if today)."""
    today = date.today()
    delta = (target - today.weekday()) % 7
    if delta == 0:
        delta = 7
    return (today + timedelta(days=delta)).isoformat()


def smart_parse(raw, default_priority="medium"):
    """Parse free text into (clean_text, priority, due_iso|None).

    Scans for priority cues ('urgente'→high, 'sin prisa'→low) and due-date cues
    ('hoy', 'mañana', 'pasado mañana', '+3d', 'viernes', 'YYYY-MM-DD', 'next
    week', 'in N días/semanas', 'este finde'), removes them from the text, strips
    remind-me prefixes, and returns clean task text plus the inferred fields.
    """
    if not raw or not raw.strip():
        return "", default_priority, None
    today = date.today()
    low = raw.lower()
    spans = []          # (start, end) ranges to cut out of the original text
    due = None

    # --- due-date cues (most specific first so 'pasado mañana' beats 'mañana') ---
    due_patterns = [
        (r"pasado\s+ma[ñn]ana", lambda m: (today + timedelta(days=2)).isoformat()),
        (r"\b(?:ho?y|today)\b", lambda m: today.isoformat()),
        (r"\b(?:ma[ñn]ana|tomorrow|tmrw)\b",
         lambda m: (today + timedelta(days=1)).isoformat()),
        (r"(?:la\s+)?(?:pr[oó]xima\s+semana|semana\s+que\s+viene)|\bnext\s+week\b",
         lambda m: (today + timedelta(days=7)).isoformat()),
        (r"este\s+fin(?:de)?(?:\s+semana)?|this\s+weekend",
         lambda m: (today.isoformat() if today.weekday() >= 5
                    else _weekday_due(5))),
        (r"(?:en|in)\s+(\d+)\s+(?:d[ií]as?|días?|days?)",
         lambda m: (today + timedelta(days=int(m.group(1)))).isoformat()),
        (r"(?:en|in)\s+(\d+)\s+(?:semanas?|weeks?)",
         lambda m: (today + timedelta(days=7 * int(m.group(1)))).isoformat()),
        (r"\+(\d+)([dw])",
         lambda m: (today + timedelta(days=int(m.group(1))
                  if m.group(2) == "d" else 7 * int(m.group(1)))).isoformat()),
        (r"\b(\d{4})-(\d{2})-(\d{2})\b",
         lambda m: f"{m.group(1)}-{m.group(2)}-{m.group(3)}"),
    ]
    for pat, fn in due_patterns:
        m = re.search(pat, low)
        if m:
            due = fn(m)
            spans.append((m.start(), m.end()))
            break

    # Weekday name → next occurrence (only if no other due cue matched).
    if due is None:
        alt = "|".join(sorted(WEEKDAYS, key=len, reverse=True))
        m = re.search(r"(?:(?:el|la|pr[oó]xim[ao]|este)\s+)?(" + alt + r")\b", low)
        if m:
            due = _weekday_due(WEEKDAYS[m.group(1)])
            spans.append((m.start(), m.end()))

    # --- priority cues ---
    pri = None
    for cue in HIGH_CUES:
        i = low.find(cue)
        if i != -1:
            pri = "high"
            spans.append((i, i + len(cue)))
            break
    if pri is None:
        for cue in LOW_CUES:
            i = low.find(cue)
            if i != -1:
                pri = "low"
                spans.append((i, i + len(cue)))
                break
    if pri is None:
        pri = default_priority

    # --- cut matched cues out of the text, strip prefixes, tidy whitespace ---
    spans.sort()
    out, last = [], 0
    for s, e in spans:
        out.append(raw[last:s])
        last = e
    out.append(raw[last:])
    text = PREFIX_RE.sub("", "".join(out))
    text = re.sub(r"\s{2,}", " ", text).strip(" .,;:-")
    if not text:
        text = raw.strip()
    return text, pri, due


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #
def default_data_file(cfg):
    if os.environ.get(DATA_FILE_ENV):
        return os.path.expanduser(os.environ[DATA_FILE_ENV])
    cfg_file = (cfg or {}).get("data_file")
    if cfg_file:
        return os.path.expanduser(cfg_file)
    return os.path.expanduser("~/.dtask.json")


def normalize_task(t):
    """Ensure fields added in later versions exist on older records.

    A record written before tags existed has no 'tags' key at all — that's
    distinct from a newer record whose tags list is simply empty. For the
    former we back-fill tags by parsing the text, so '#words' on old tasks
    become searchable after upgrade; the latter we leave alone.
    """
    if "due" not in t:
        t["due"] = None
    if "completed" not in t:
        t["completed"] = None
    if "created" not in t:
        t["created"] = ""
    if "tags" not in t:
        t["tags"] = extract_tags(t.get("text", ""))
    t.setdefault("remind", [])           # list of lead strings (e.g. ["1d","2h"])
    t.setdefault("reminders_fired", [])   # scheduler tokens already announced
    return t


def load(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        print(f"dtask: warning: '{path}' is unreadable; starting empty.",
              file=sys.stderr)
        return []
    if not isinstance(data, list):
        print(f"dtask: warning: '{path}' has an unexpected format; starting empty.",
              file=sys.stderr)
        return []
    return [normalize_task(t) for t in data]


def save(path, tasks):
    dirname = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(dirname, exist_ok=True)
    tmp = os.path.join(dirname, f".{os.path.basename(path)}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(tasks, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def next_id(tasks):
    return (max((t["id"] for t in tasks), default=0)) + 1


def new_task(tasks, text, priority, due=None, extra_tags=None, remind=None):
    tags = sorted(set(extract_tags(text) + [t.lower() for t in (extra_tags or [])]))
    leads = normalize_remind(remind) if remind else []
    return {
        "id": next_id(tasks),
        "text": text,
        "priority": priority,
        "done": False,
        "created": datetime.now().isoformat(timespec="seconds"),
        "completed": None,
        "due": due,
        "tags": tags,
        "remind": [fmt_lead(td) for td in leads],
        "reminders_fired": [],
    }


def expand_ids(tokens):
    """Expand id tokens, supporting ranges like '1-5'. Raises ValueError on junk."""
    out = []
    for tok in tokens:
        if "-" in tok and not tok.startswith("-"):
            lo, hi = tok.split("-", 1)
            if lo.isdigit() and hi.isdigit():
                out.extend(range(int(lo), int(hi) + 1))
                continue
        if tok.lstrip("-").isdigit():
            out.append(int(tok))
            continue
        raise ValueError(f"invalid task id or range {tok!r}")
    return sorted(set(out))


# --------------------------------------------------------------------------- #
# Config (per-user defaults)
# --------------------------------------------------------------------------- #
def default_config_file():
    env = os.environ.get(CONFIG_FILE_ENV)
    if env:
        return os.path.expanduser(env)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = os.path.expanduser(xdg) if xdg else os.path.expanduser("~/.config")
    return os.path.join(base, "dtask", "config.json")


def load_config(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except (json.JSONDecodeError, OSError):
        print(f"dtask: warning: config '{path}' unreadable; ignoring it.",
              file=sys.stderr)
        return {}
    return cfg if isinstance(cfg, dict) else {}


def save_config(path, cfg):
    dirname = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(dirname, exist_ok=True)
    tmp = os.path.join(dirname, f".config.{os.path.basename(path)}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _parse_bool(key, value):
    low = str(value).lower()
    if low in COLOR_TRUE:
        return True
    if low in COLOR_FALSE:
        return False
    raise ValueError(f"{key} must be true/false (or on/off, yes/no, 1/0)")


def validate_config_value(key, value):
    """Normalize/validate a value for the given config key; raises on bad input."""
    s = str(value)
    if key == "default_priority":
        if s not in PRIORITY_RANK:
            raise ValueError(f"priority must be one of: {', '.join(PRIORITY_RANK)}")
        return s
    if key == "default_sort":
        if s not in SORT_CHOICES:
            raise ValueError(f"sort must be one of: {', '.join(SORT_CHOICES)}")
        return s
    if key == "data_file":
        return os.path.expanduser(s)
    if key == "prefer_color":
        return _parse_bool("prefer_color", value)
    if key == "show_tags":
        return _parse_bool("show_tags", value)
    raise ValueError(f"unknown config key: {key}")


def cmd_config(args, pal):
    path = args.config_file
    cfg = load_config(path)
    act = args.config_action

    if act == "list":
        if args.json:
            print(json.dumps(cfg, ensure_ascii=False))
            return 0
        if not cfg:
            print(pal.dim("No config set (using built-in defaults)."))
            return 0
        width = max(len(k) for k in cfg)
        for k in sorted(cfg):
            print(f"{pal.bold(k.ljust(width))}  {cfg[k]}")
        return 0

    if act == "get":
        val = cfg.get(args.key)
        if args.json:
            print(json.dumps({"key": args.key, "value": val}, ensure_ascii=False))
            return 0
        if val is None:
            print(pal.dim(f"{args.key} is not set"))
            return 1
        print(val)
        return 0

    if act == "set":
        try:
            value = validate_config_value(args.key, args.value)
        except ValueError as e:
            print(f"dtask: {e}", file=sys.stderr)
            return 2
        cfg[args.key] = value
        save_config(path, cfg)
        shown = "true" if value is True else "false" if value is False else value
        print(f"{pal.green('Set')} {args.key} = {shown}")
        return 0

    if act == "unset":
        if args.key in cfg:
            del cfg[args.key]
            save_config(path, cfg)
            print(f"{pal.cyan('Unset')} {args.key}")
            return 0
        print(pal.dim(f"{args.key} was not set"))
        return 0


# --------------------------------------------------------------------------- #
# Commands — each returns an int exit code
# --------------------------------------------------------------------------- #
def cmd_add(args, pal):
    tasks = load(args.data_file)
    text = args.text
    pri = args.priority
    due_raw = args.due
    default_pri = args.config.get("default_priority", "medium")
    if args.smart:
        text, sp_pri, sp_due = smart_parse(text, default_pri)
        if pri is None:
            pri = sp_pri
        if due_raw is None and sp_due is not None:
            due_raw = sp_due
    pri = pri or default_pri
    try:
        due = parse_due(due_raw) if due_raw else None
    except ValueError as e:
        print(f"dtask: {e}", file=sys.stderr)
        return 1
    try:
        remind = normalize_remind(args.remind) if args.remind else None
    except ValueError as e:
        print(f"dtask: {e}", file=sys.stderr)
        return 1
    t = new_task(tasks, text, pri, due=due, extra_tags=args.tag, remind=remind)
    tasks.append(t)
    save(args.data_file, tasks)
    if args.json:
        print(json.dumps(t, ensure_ascii=False))
        return 0
    pri_c = color_priority(pal, t["priority"])
    line = f"{pal.green('Added')} #{t['id']} [{pri_c}] {t['text']}"
    if t["due"]:
        line += pal.dim(f"  due:{t['due']}")
    print(line)
    if t["tags"]:
        print(pal.dim("  tags: " + " ".join("#" + tg for tg in t["tags"])))
    if t.get("remind"):
        print(pal.dim("  remind: " + " ".join(t["remind"])))
    return 0


def _sort_tasks(tasks, sort):
    if sort == "priority":
        tasks.sort(key=lambda t: (PRIORITY_RANK[t["priority"]], t["id"]))
    elif sort == "created":
        tasks.sort(key=lambda t: t["created"])
    elif sort == "due":
        tasks.sort(key=lambda t: (t["done"], t.get("due") or NO_DUE, t["id"]))
    else:  # "id"
        tasks.sort(key=lambda t: t["id"])


def cmd_list(args, pal):
    tasks = load(args.data_file)
    today = date.today().isoformat()
    if args.all:
        shown = list(tasks)
    elif args.done:
        shown = [t for t in tasks if t["done"]]
    else:
        shown = [t for t in tasks if not t["done"]]
    if args.overdue:
        shown = [t for t in shown
                 if not t["done"] and t.get("due") and t["due"] < today]
    if args.due:
        shown = [t for t in shown if t.get("due")]
    if args.tag:
        wanted = args.tag.lower().lstrip("#")
        shown = [t for t in shown if wanted in t["tags"]]
    if args.grep:
        needle = args.grep.lower()
        shown = [t for t in shown if needle in t["text"].lower()]

    sort = args.sort or args.config.get("default_sort", "id")
    _sort_tasks(shown, sort)

    if args.json:
        print(json.dumps(shown, ensure_ascii=False))
        return 0

    if not shown:
        print(pal.dim('No tasks. Add one with: dtask add "..."'))
        return 0

    show_tags = args.config.get("show_tags", True)
    width = len(str(max((t["id"] for t in shown), default=0)))
    n_done = sum(1 for t in shown if t["done"])
    header = pal.bold(f"{len(shown)} task(s)") + pal.dim(f", {n_done} done")
    print(header)
    for t in shown:
        mark = pal.green("✓") if t["done"] else pal.yellow("○")
        pri = color_priority(pal, t["priority"])
        text = pal.strike(pal.dim(t["text"])) if t["done"] else t["text"]
        id_str = pal.bold(str(t["id"]).rjust(width))
        print(f"  {id_str} {mark} [{pri}] {text}{render_due(pal, t, today)}"
              f"{render_tags(pal, t, show_tags)}")
    return 0


def _toggle(args, pal, done):
    try:
        args.ids = expand_ids(args.ids)
    except ValueError as e:
        print(f"dtask: {e}", file=sys.stderr)
        return 1
    tasks = load(args.data_file)
    now = datetime.now().isoformat(timespec="seconds")
    hits = [t for t in tasks if t["id"] in args.ids]
    for t in hits:
        t["done"] = done
        t["completed"] = now if done else None
        if done:
            print(f"{pal.green('✓')} #{t['id']} done: {t['text']}")
        else:
            print(f"{pal.yellow('○')} #{t['id']} pending again: {t['text']}")
    if hits:
        save(args.data_file, tasks)
        return 0
    unknown = ", ".join(str(i) for i in args.ids)
    print(f"{pal.red('No tasks')} with id(s): {unknown}", file=sys.stderr)
    return 1


def cmd_done(args, pal):
    return _toggle(args, pal, True)


def cmd_undone(args, pal):
    return _toggle(args, pal, False)


def cmd_edit(args, pal):
    tasks = load(args.data_file)
    task = next((t for t in tasks if t["id"] == args.id), None)
    if task is None:
        print(f"{pal.red('No task')} with id {args.id}", file=sys.stderr)
        return 1

    changed = False
    if args.text:
        task["text"] = args.text
        # Merge tags parsed from the new text into the existing set.
        new_tags = extract_tags(args.text)
        task["tags"] = sorted(set(task["tags"] + new_tags))
        changed = True
    if args.priority:
        task["priority"] = args.priority
        changed = True
    if args.clear_due:
        task["due"] = None
        changed = True
    if args.due:
        try:
            task["due"] = parse_due(args.due)
        except ValueError as e:
            print(f"dtask: {e}", file=sys.stderr)
            return 1
        changed = True
    if args.add_tag:
        added = {tg.lower().lstrip("#") for tg in args.add_tag}
        task["tags"] = sorted(set(task["tags"]) | added)
        changed = True
    if args.remove_tag:
        removed = {tg.lower().lstrip("#") for tg in args.remove_tag}
        task["tags"] = sorted(set(task["tags"]) - removed)
        changed = True
    if args.clear_remind:
        task["remind"] = []
        task["reminders_fired"] = []
        changed = True
    if args.remind:
        try:
            leads = normalize_remind(args.remind)
        except ValueError as e:
            print(f"dtask: {e}", file=sys.stderr)
            return 1
        task["remind"] = [fmt_lead(td) for td in leads]
        task["reminders_fired"] = []  # new reminders → re-arm
        changed = True

    if not changed:
        print("dtask: nothing to edit — pass text, --priority, --due, --clear-due, "
              "--add-tag, --remove-tag, --remind, or --clear-remind", file=sys.stderr)
        return 2

    save(args.data_file, tasks)
    pri = color_priority(pal, task["priority"])
    line = f"{pal.cyan('Edited')} #{task['id']} [{pri}] {task['text']}"
    if task["due"]:
        line += pal.dim(f"  due:{task['due']}")
    if task["tags"]:
        line += pal.dim("  " + " ".join("#" + tg for tg in task["tags"]))
    if task.get("remind"):
        line += pal.dim("  remind:" + ",".join(task["remind"]))
    print(line)
    return 0


def cmd_rm(args, pal):
    try:
        ids = set(expand_ids(args.ids))
    except ValueError as e:
        print(f"dtask: {e}", file=sys.stderr)
        return 1
    tasks = load(args.data_file)
    removed = [t for t in tasks if t["id"] in ids]
    kept = [t for t in tasks if t["id"] not in ids]
    if not removed:
        unknown = ", ".join(str(i) for i in sorted(ids))
        print(f"{pal.red('No tasks')} with id(s): {unknown}", file=sys.stderr)
        return 1
    save(args.data_file, kept)
    for t in removed:
        print(f"{pal.red('Removed')} #{t['id']} {t['text']}")
    return 0


def cmd_clear(args, pal):
    tasks = load(args.data_file)
    finished = [t for t in tasks if t["done"]]
    if not finished:
        print(pal.dim("No finished tasks to clear."))
        return 0
    label = pal.bold(str(len(finished)))
    if not args.yes:
        print(f"About to remove {label} finished task(s):")
        for t in finished:
            print(f"  {pal.green('✓')} #{t['id']} {t['text']}")
        if not _confirm("Proceed"):
            print(pal.dim("Aborted."))
            return 0
    kept = [t for t in tasks if not t["done"]]
    save(args.data_file, kept)
    print(f"{pal.red('Cleared')} {len(finished)} finished task(s).")
    return 0


def cmd_today(args, pal):
    tasks = load(args.data_file)
    today = date.today().isoformat()
    agenda = [t for t in tasks if not t["done"] and t.get("due") and t["due"] <= today]
    agenda.sort(key=lambda t: (t["due"], PRIORITY_RANK[t["priority"]], t["id"]))
    if args.json:
        print(json.dumps(agenda, ensure_ascii=False))
        return 0
    if not agenda:
        print(pal.green("Nothing due today or overdue — enjoy your day."))
        return 0
    show_tags = args.config.get("show_tags", True)
    width = len(str(max((t["id"] for t in agenda), default=0)))
    over = sum(1 for t in agenda if t["due"] < today)
    head = pal.bold(f"{len(agenda)} task(s)") + pal.dim(
        f", {over} overdue" if over else ", due today")
    print(head)
    for t in agenda:
        pri = color_priority(pal, t["priority"])
        id_str = pal.bold(str(t["id"]).rjust(width))
        print(f"  {id_str} [{pri}] {t['text']}{render_due(pal, t, today)}"
              f"{render_tags(pal, t, show_tags)}")
    return 0


def cmd_next(args, pal):
    tasks = load(args.data_file)
    pending = [t for t in tasks if not t["done"]]
    if not pending:
        print(pal.green("Nothing pending — all done."))
        return 0
    pending.sort(key=lambda t: (PRIORITY_RANK[t["priority"]],
                                t.get("due") or NO_DUE, t["id"]))
    top = pending[:max(args.limit, 1)]
    if args.json:
        print(json.dumps(top, ensure_ascii=False))
        return 0
    today = date.today().isoformat()
    show_tags = args.config.get("show_tags", True)
    width = len(str(max((t["id"] for t in top), default=0)))
    for t in top:
        pri = color_priority(pal, t["priority"])
        id_str = pal.bold(str(t["id"]).rjust(width))
        print(f"  {id_str} [{pri}] {t['text']}{render_due(pal, t, today)}"
              f"{render_tags(pal, t, show_tags)}")
    return 0


def cmd_stats(args, pal):
    tasks = load(args.data_file)
    today = date.today().isoformat()
    total = len(tasks)
    done = sum(1 for t in tasks if t["done"])
    pending = total - done
    overdue = sum(1 for t in tasks
                  if not t["done"] and t.get("due") and t["due"] < today)
    due_today = sum(1 for t in tasks
                    if not t["done"] and t.get("due") == today)
    by_priority = {p: {"total": 0, "done": 0} for p in PRIORITY_RANK}
    for t in tasks:
        by_priority[t["priority"]]["total"] += 1
        if t["done"]:
            by_priority[t["priority"]]["done"] += 1

    if args.json:
        print(json.dumps({
            "total": total, "done": done, "pending": pending,
            "overdue": overdue, "due_today": due_today,
            "by_priority": by_priority,
        }, ensure_ascii=False))
        return 0

    if not tasks:
        print(pal.dim("No tasks yet."))
        return 0
    print(f"{pal.bold('Total')} {total}   {pal.green('done')} {done}   "
          f"{pal.yellow('pending')} {pending}")
    if overdue:
        print(f"  {pal.red('overdue')} {overdue}   "
              f"{pal.yellow('due today')} {due_today}")
    for pri in ("high", "medium", "low"):
        b = by_priority[pri]
        if b["total"] == 0:
            continue
        bar = pal.green("█" * b["done"]) + pal.dim("░" * (b["total"] - b["done"]))
        tag = color_priority(pal, pri)
        print(f"  {tag:<5} {bar} {b['done']}/{b['total']}")
    return 0


def cmd_show(args, pal):
    tasks = load(args.data_file)
    task = next((t for t in tasks if t["id"] == args.id), None)
    if task is None:
        print(f"{pal.red('No task')} with id {args.id}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(task, ensure_ascii=False))
        return 0

    today = date.today()

    def row(key, val):
        print(f"  {pal.dim(key.ljust(9))} {val}")

    print(f"{pal.bold('#' + str(task['id']))}  {task['text']}")
    row("priority:", color_priority(pal, task["priority"]))
    row("status:", pal.green("done") if task["done"] else pal.yellow("pending"))
    if task["done"] and task.get("completed"):
        row("completed:", task["completed"])
    due = task.get("due")
    if due:
        rel = human_due(due, today)
        extra = f"  ({pal.yellow(rel)})" if rel != due and not task["done"] else ""
        row("due:", f"{due}{extra}")
    else:
        row("due:", pal.dim("—"))
    tags = task.get("tags", [])
    row("tags:", " ".join(pal.cyan("#" + t) for t in tags) if tags
        else pal.dim("(none)"))
    remind = task.get("remind", [])
    row("remind:", ",".join(remind) if remind else pal.dim("(none)"))
    row("created:", task.get("created") or "?")
    return 0


def cmd_tags(args, pal):
    tasks = load(args.data_file)
    if args.pending:
        tasks = [t for t in tasks if not t["done"]]
    counts = {}
    for t in tasks:
        for tg in t.get("tags", []):
            counts[tg] = counts.get(tg, 0) + 1
    order = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    if args.json:
        print(json.dumps([{"tag": k, "count": v} for k, v in order],
                         ensure_ascii=False))
        return 0
    if not counts:
        print(pal.dim("No tags yet. Add #tags in task text, or use --tag / --add-tag."))
        return 0
    width = len(str(max(counts.values())))
    for tg, n in order:
        print(f"  {str(n).rjust(width)}  {pal.cyan('#' + tg)}")
    return 0


def _confirm(prompt):
    try:
        ans = input(f"{prompt} [y/N] ").strip().lower()
    except EOFError:
        return False
    return ans in ("y", "yes")


# --------------------------------------------------------------------------- #
# Shell completion scripts
# --------------------------------------------------------------------------- #
BASH_COMPLETION = r'''# bash completion for dtask — `source <(dtask completion bash)`
_dtask_subcommands="add list done undone edit rm clear today next show tags stats config completion"

_dtask() {
    local cur prev
    cur="${COMP_WORDS[COMP_CWORD]}"
    prev="${COMP_WORDS[COMP_CWORD-1]}"
    if [ "$COMP_CWORD" -eq 1 ]; then
        COMPREPLY=( $(compgen -W "$_dtask_subcommands --help -V --version --no-color" -- "$cur") )
        return 0
    fi
    case "$prev" in
        -f|--file) return 0 ;;  # fall back to filename completion
    esac
    local opts=""
    case "${COMP_WORDS[1]}" in
        add)        opts="-p --priority --due --tag --remind --json --smart" ;;
        list)      opts="-a --all -g --grep --tag --overdue --due --done -s --sort --json" ;;
        done|undone|rm) opts="" ;;
        edit)      opts="-p --priority --due --clear-due --remind --clear-remind --add-tag --remove-tag" ;;
        clear)     opts="-y --yes" ;;
        today)     opts="--json" ;;
        next)      opts="--limit --json" ;;
        show)      opts="--json" ;;
        tags)      opts="--pending --json" ;;
        stats)     opts="--json" ;;
        config)
            if [ "$COMP_CWORD" -eq 2 ]; then
                opts="list get set unset"
            elif [ "$COMP_CWORD" -eq 3 ]; then
                case "${COMP_WORDS[2]}" in
                    get|set|unset) opts="default_priority default_sort data_file prefer_color show_tags" ;;
                esac
            fi
            ;;
        completion) opts="bash zsh fish" ;;
    esac
    COMPREPLY=( $(compgen -W "$opts" -- "$cur") )
    return 0
}
complete -F _dtask dtask
'''

ZSH_COMPLETION = (r'''# zsh completion for dtask — `source <(dtask completion zsh)`
autoload -Uz +X bashcompinit && bashcompinit
''' + BASH_COMPLETION)

FISH_COMPLETION = r'''# fish completion for dtask — `dtask completion fish | source`
# (or save to ~/.config/fish/completions/dtask.fish)

complete -c dtask -n '__fish_use_subcommand' -a 'add' -d 'Add a task'
complete -c dtask -n '__fish_use_subcommand' -a 'list' -d 'Show tasks'
complete -c dtask -n '__fish_use_subcommand' -a 'done' -d 'Mark task(s) finished'
complete -c dtask -n '__fish_use_subcommand' -a 'undone' -d 'Mark task(s) pending'
complete -c dtask -n '__fish_use_subcommand' -a 'edit' -d 'Change a task'
complete -c dtask -n '__fish_use_subcommand' -a 'rm' -d 'Delete task(s)'
complete -c dtask -n '__fish_use_subcommand' -a 'clear' -d 'Remove finished tasks'
complete -c dtask -n '__fish_use_subcommand' -a 'today' -d 'Due today or overdue'
complete -c dtask -n '__fish_use_subcommand' -a 'next' -d 'Top actionable task(s)'
complete -c dtask -n '__fish_use_subcommand' -a 'show' -d 'Full detail of one task'
complete -c dtask -n '__fish_use_subcommand' -a 'tags' -d 'List tags with counts'
complete -c dtask -n '__fish_use_subcommand' -a 'stats' -d 'Show counts'
complete -c dtask -n '__fish_use_subcommand' -a 'config' -d 'Per-user defaults'
complete -c dtask -n '__fish_use_subcommand' -a 'completion' -d 'Print a completion script'

complete -c dtask -n '__fish_seen_subcommand_from config' -a 'list get set unset'
complete -c dtask -n '__fish_seen_subcommand_from config; and __fish_seen_subcommand_from get set unset' -a 'default_priority default_sort data_file prefer_color show_tags'
complete -c dtask -n '__fish_seen_subcommand_from completion' -a 'bash zsh fish'

complete -c dtask -n '__fish_seen_subcommand_from add list edit today next show tags stats' -l json
complete -c dtask -n '__fish_seen_subcommand_from add edit' -s p -l priority -a 'high medium low'
complete -c dtask -n '__fish_seen_subcommand_from add edit' -l due
complete -c dtask -n '__fish_seen_subcommand_from add edit' -l remind
complete -c dtask -n '__fish_seen_subcommand_from add' -l tag -l smart
complete -c dtask -n '__fish_seen_subcommand_from edit' -l clear-due -l clear-remind -l add-tag -l remove-tag
complete -c dtask -n '__fish_seen_subcommand_from list' -s a -l all -l overdue -l due -l done -l tag
complete -c dtask -n '__fish_seen_subcommand_from list' -s g -l grep
complete -c dtask -n '__fish_seen_subcommand_from list' -s s -l sort -a 'id created priority due'
complete -c dtask -n '__fish_seen_subcommand_from clear' -s y -l yes
complete -c dtask -n '__fish_seen_subcommand_from tags' -l pending
complete -c dtask -n '__fish_seen_subcommand_from next' -l limit
complete -c dtask -s f -l file -r
complete -c dtask -l no-color
'''


def cmd_completion(args, pal):
    scripts = {"bash": BASH_COMPLETION, "zsh": ZSH_COMPLETION,
               "fish": FISH_COMPLETION}
    sys.stdout.write(scripts[args.shell])
    return 0


# --------------------------------------------------------------------------- #
# Argument parsing
# --------------------------------------------------------------------------- #
def build_parser():
    p = argparse.ArgumentParser(
        prog="dtask",
        description="A tiny terminal task manager.",
        epilog="Tasks persist in a JSON file; see $DTASK_FILE / --file. "
               "Set per-user defaults with 'dtask config'. "
               "Generate a completion script with 'dtask completion <shell>'.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("-V", "--version", action="version", version=f"dtask {VERSION}")
    p.add_argument("-f", "--file", dest="data_file", default=None,
                   help="path to the task store (default: ~/.dtask.json or $DTASK_FILE)")
    p.add_argument("--no-color", action="store_true", help="disable colored output")
    sub = p.add_subparsers(dest="command", required=True, metavar="<command>")

    def add_json(parser):
        parser.add_argument("--json", action="store_true",
                            help="emit JSON for scripting (pipeable to jq)")

    sp = sub.add_parser("add", help="add a new task")
    sp.add_argument("text", nargs="+", help="task text (may be left unquoted)")
    sp.add_argument("-p", "--priority", choices=PRIORITY_RANK.keys(), default=None,
                    help="priority (default: medium, or config default_priority)")
    sp.add_argument("--due", default=None,
                    help="due date: today, tomorrow, +Nd, +Nw, or YYYY-MM-DD")
    sp.add_argument("--tag", action="append", default=None, metavar="TAG",
                    help="add a tag (repeatable); #tags in text are also captured")
    sp.add_argument("--remind", action="append", default=None,
                    help="remind before due: e.g. 1d, 2h, 30m, 1d2h ('1d,2h' for several)")
    sp.add_argument("--smart", action="store_true",
                    help="infer priority and due date from cues in the text "
                         "(urgente, hoy, mañana, +3d, viernes...)")
    add_json(sp)
    sp.set_defaults(func=cmd_add, join_text=True)

    sp = sub.add_parser("list", help="show tasks (pending only by default)")
    sp.add_argument("-a", "--all", action="store_true", help="include done tasks")
    sp.add_argument("--done", action="store_true", help="only finished tasks")
    sp.add_argument("-g", "--grep", metavar="TEXT", help="filter by substring")
    sp.add_argument("--tag", default=None, help="filter by #tag (with or without #)")
    sp.add_argument("--overdue", action="store_true", help="only overdue pending tasks")
    sp.add_argument("--due", action="store_true", help="only tasks with a due date")
    sp.add_argument("-s", "--sort", choices=SORT_CHOICES, default=None,
                    help="sort order (default: id, or config default_sort)")
    add_json(sp)
    sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("done", help="mark task(s) finished (ids and/or ranges: 1-5)")
    sp.add_argument("ids", nargs="+", help="task id(s) and/or ranges, e.g. 3 5 8-12")
    sp.set_defaults(func=cmd_done)

    sp = sub.add_parser("undone", help="mark task(s) pending again (ids and/or ranges)")
    sp.add_argument("ids", nargs="+", help="task id(s) and/or ranges, e.g. 3 5 8-12")
    sp.set_defaults(func=cmd_undone)

    sp = sub.add_parser("edit", help="change a task's text, priority, due date, or tags")
    sp.add_argument("id", type=int, help="task id")
    sp.add_argument("text", nargs="*", help="new task text (optional)")
    sp.add_argument("-p", "--priority", choices=PRIORITY_RANK.keys(), default=None)
    sp.add_argument("--due", default=None,
                    help="new due date (today, tomorrow, +Nd, +Nw, YYYY-MM-DD)")
    sp.add_argument("--clear-due", action="store_true", help="remove the due date")
    sp.add_argument("--remind", action="append", default=None,
                    help="set reminders before due: 1d, 2h, 30m, 1d2h; several with commas (repeatable)")
    sp.add_argument("--clear-remind", action="store_true", help="remove all reminders")
    sp.add_argument("--add-tag", action="append", metavar="TAG", default=None,
                    help="add a tag (repeatable; with or without #)")
    sp.add_argument("--remove-tag", action="append", metavar="TAG", default=None,
                    help="remove a tag (repeatable; with or without #)")
    sp.set_defaults(func=cmd_edit, join_text=True)

    sp = sub.add_parser("rm", help="delete task(s) (ids and/or ranges: 1-5)")
    sp.add_argument("ids", nargs="+", help="task id(s) and/or ranges, e.g. 3 5 8-12")
    sp.set_defaults(func=cmd_rm)

    sp = sub.add_parser("clear", help="remove all finished tasks")
    sp.add_argument("-y", "--yes", action="store_true",
                    help="skip the confirmation prompt")
    sp.set_defaults(func=cmd_clear)

    sp = sub.add_parser("today", help="show tasks due today or overdue")
    add_json(sp)
    sp.set_defaults(func=cmd_today)

    sp = sub.add_parser("next", help="show the top actionable task(s)")
    sp.add_argument("--limit", type=int, default=1, help="how many to show (default: 1)")
    add_json(sp)
    sp.set_defaults(func=cmd_next)

    sp = sub.add_parser("show", help="show full detail for one task")
    sp.add_argument("id", type=int, help="task id")
    add_json(sp)
    sp.set_defaults(func=cmd_show)

    sp = sub.add_parser("tags", help="list all tags with their task counts")
    sp.add_argument("--pending", action="store_true",
                    help="count only tags on pending tasks")
    add_json(sp)
    sp.set_defaults(func=cmd_tags)

    sp = sub.add_parser("stats", help="show counts")
    add_json(sp)
    sp.set_defaults(func=cmd_stats)

    sp = sub.add_parser("config", help="view/set per-user defaults")
    csub = sp.add_subparsers(dest="config_action", required=True, metavar="<action>")
    csp = csub.add_parser("list", help="show all config")
    add_json(csp)
    csp.set_defaults(config_action="list")
    csp = csub.add_parser("get", help="show one config value")
    csp.add_argument("key", choices=VALID_CONFIG_KEYS)
    add_json(csp)
    csp.set_defaults(config_action="get")
    csp = csub.add_parser("set", help="set a config value")
    csp.add_argument("key", choices=VALID_CONFIG_KEYS)
    csp.add_argument("value")
    csp.set_defaults(config_action="set")
    csp = csub.add_parser("unset", help="remove a config value")
    csp.add_argument("key", choices=VALID_CONFIG_KEYS)
    csp.set_defaults(config_action="unset")
    sp.set_defaults(func=cmd_config)

    sp = sub.add_parser("completion", help="print a shell-completion script")
    sp.add_argument("shell", choices=["bash", "zsh", "fish"], help="target shell")
    sp.set_defaults(func=cmd_completion)

    return p


def main(argv=None):
    try:
        parser = build_parser()
        args = parser.parse_args(argv)

        # Load per-user config; defaults flow through it where relevant.
        args.config = load_config(default_config_file())
        args.config_file = default_config_file()
        args.data_file = args.data_file or default_data_file(args.config)

        # Subcommands that take free-form text accept multiple unquoted words.
        if getattr(args, "join_text", False):
            args.text = " ".join(args.text)

        pal = make_palette(args)
        return args.func(args, pal)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
