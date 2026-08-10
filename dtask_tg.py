#!/usr/bin/env python3
"""dtask Telegram bot — stdlib only (urllib), no extra pip packages.

Get a token from @BotFather, then:
  export DTASK_TG_TOKEN=123456:ABC...
  python3 bot_telegram.py

Environment:
  DTASK_TG_TOKEN        (required) bot token from @BotFather
  DTASK_TG_ADMINS       optional comma-separated Telegram user ids allowed to use
                        the bot. If unset, anyone who finds the bot can use it.
  DTASK_STORE           optional shared store path (default: the CLI ~/.dtask.json,
                        so tasks sync between your phone and your computer).
  DTASK_MULTIUSER       if '1', each user gets ~/.dtask-bot/telegram-<uid>.json
  DTASK_BOT_DIR         dir for per-user stores (default ~/.dtask-bot)
  DTASK_DEFAULT_PRIORITY default priority for smart adds (default: medium)

Usage from Telegram:
  /add comprar pan mañana urgente   → task with due tomorrow, priority high
  /list, /list all, /list done, /list overdue, /list #work
  /done 1-3, /undone 1, /rm 2, /show 3, /next, /tags, /stats, /help
  free text (no slash) → added as a task (priority/due guessed)
  🗣️ send a voice note → transcribed via Vosk and added as a task
"""

import json
import os
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import dtask_bot
import dtask
import dtask_voice

TG_API = "https://api.telegram.org/bot"


def _env(k, d=None):
    return os.environ.get(k, d)


def tg(token, method, **params):
    url = TG_API + token + "/" + method
    data = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(url, data=data)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def send(token, chat_id, text):
    try:
        tg(token, "sendMessage", chat_id=chat_id, text=text[:4000])
    except (urllib.error.HTTPError, urllib.error.URLError) as e:
        print(f"dtask: sendMessage failed: {e}", file=sys.stderr)


def download_file(token, file_id, dest):
    res = tg(token, "getFile", file_id=file_id)
    fp = res["result"]["file_path"]
    url = f"https://api.telegram.org/file/bot{token}/{fp}"
    urllib.request.urlretrieve(url, dest)


def admins_set():
    raw = _env("DTASK_TG_ADMINS", "")
    return {s for s in raw.replace(";", ",").split(",") if s.strip()}


def store_for(uid, default_store, multi):
    if multi:
        base = os.path.expanduser(_env("DTASK_BOT_DIR", "~/.dtask-bot"))
        os.makedirs(base, exist_ok=True)
        return os.path.join(base, f"telegram-{uid}.json")
    return default_store


def handle_voice(token, chat_id, voice, store, default_pri):
    send(token, chat_id, "🎧 Transcribiendo…")
    fd, tmp = tempfile.mkstemp(suffix=".ogg")
    os.close(fd)
    try:
        download_file(token, voice["file_id"], tmp)
        try:
            text = transcribe.transcribe(tmp)
        except RuntimeError as e:
            send(token, chat_id, f"⚠️ {e}")
            return
        if not text:
            send(token, chat_id, "No entendí el audio 😶 (¿silencio o ruido?)")
            return
        reply = bot_brain.dispatch(text, store, default_pri)
        send(token, chat_id, f'🗣️ "{text}"\n{reply}')
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def main():
    token = _env("DTASK_TG_TOKEN")
    if not token:
        sys.exit("Set DTASK_TG_TOKEN (get it from @BotFather).")
    default_store = (_env("DTASK_STORE") or
                     dtask.default_data_file(dtask.load_config(dtask.default_config_file())))
    multi = _env("DTASK_MULTIUSER", "0") in ("1", "true", "yes", "on")
    default_pri = _env("DTASK_DEFAULT_PRIORITY", "medium")
    admins = admins_set()
    who = tg(token, "getMe")["result"]
    print(f"dtask Telegram bot online as @{who.get('username')} "
          f"(multiuser={multi}, admins={len(admins)})", file=sys.stderr)
    offset = 0
    while True:
        try:
            res = tg(token, "getUpdates", offset=offset, timeout=30)
        except Exception as e:  # network blips → keep going
            print(f"dtask: getUpdates error: {e}", file=sys.stderr)
            continue
        for upd in res.get("result", []):
            offset = upd["update_id"] + 1
            msg = upd.get("message") or upd.get("edited_message")
            if not msg:
                continue
            chat_id = msg["chat"]["id"]
            uid = str((msg.get("from") or {}).get("id", ""))
            if admins and uid not in admins:
                send(token, chat_id, "⛔ No estás autorizado a usar este bot.")
                continue
            store = store_for(uid, default_store, multi)
            text = msg.get("text")
            if text:
                send(token, chat_id, bot_brain.dispatch(text, store, default_pri))
                continue
            voice = msg.get("voice") or msg.get("audio")
            if voice:
                handle_voice(token, chat_id, voice, store, default_pri)
            # stickers, photos, etc. → ignored


if __name__ == "__main__":
    main()
