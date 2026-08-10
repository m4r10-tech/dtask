#!/usr/bin/env python3
"""dtask Discord bot — server mode with scheduled event reminders + slash commands.

Requires discord.py: `pip install "dtask[bots]"` (or `pip install discord.py`).
Enable the **Message Content** intent in the Discord Developer Portal
(Bot → Privileged Gateway Intents) before running it.

Two ways to curate events in a server:
  • text commands with the `!` prefix (as before), and
  • native **slash commands** under `/dtask` (`/dtask add`, `/dtask edit`,
    `/dtask list`, …). Slash gives channel pickers, priority choices and
    autocomplete for event ids; replies are ephemeral (no channel spam).

Environment:
  DTASK_DC_TOKEN         (required) bot token
  DTASK_DC_ADMINS        optional comma-separated Discord *user* ids who may use
                         the bot at all (global allowlist). If unset, anyone can.
  DTASK_DC_PREFIX        command prefix in servers (default '!')
  DTASK_DC_SYNC          sync strategy for the slash command tree (default:
                         per-guild, instant). Set to `global` to publish the
                         commands globally instead (spreads everywhere, but
                         Discord caches globals up to ~1h).
  DTASK_BOT_DIR          dir for per-guild stores + cfg + voice model cache
                         (default ~/.dtask-bot)
  DTASK_REMINDER_INTERVAL  seconds between scheduler sweeps (default 30)
  DTASK_DEFAULT_PRIORITY  default priority for DM smart adds (default: medium)

Per-guild files (auto-created under DTASK_BOT_DIR):
  discord-guild-<gid>.json       the event store — same JSON format as the CLI,
                                 so `dtask -f ~/.dtask-bot/discord-guild-<gid>.json
                                 list` works too.
  discord-guild-<gid>-cfg.json   server config (announce_channel, mod_roles,
                                 mention_role, default_priority, overdue_min).

Roles/permissions:
  * By default anyone who can talk to the bot may curate events. Lock it down
    with `!config set mod_roles @Moderadores @Staff` (or `/dtask config set
    mod_roles`) — then only members who hold one of those roles (or who have
    Manage Server) can add/edit/done/rm.
  * Each event can pick its own announce channel with `--channel #x`; otherwise
    the server's `announce_channel` is used; failing that, the channel the bot
    was invoked from.

DMs behave like the personal Telegram bot (free text → smart add; voice notes
transcribed). In servers, only `!`-prefixed text or `/dtask …` slash commands get
a reply (so the bot never spams). The background scheduler scans every guild
store and posts reminders to the right channels on its own.
"""

from __future__ import annotations

try:
    import discord
    from discord import app_commands
    from discord.ext import commands
except ImportError:
    import sys
    sys.exit('Discord bot needs discord.py. Install it: pip install "dtask[bots]"'
             '  (or: pip install discord.py)')

import asyncio
import glob
import json
import os
import re
import sys
import tempfile
from datetime import datetime

import dtask
import dtask_bot
import dtask_voice

AUDIO_EXT = (".ogg", ".mp3", ".wav", ".m4a", ".opus")
GUILD_STORE_RE = re.compile(r"discord-guild-(\d+)\.json$")


def _bot_dir():
    return os.path.expanduser(os.environ.get("DTASK_BOT_DIR", "~/.dtask-bot"))


def guild_store_path(gid):
    return os.path.join(_bot_dir(), f"discord-guild-{gid}.json")


def guild_cfg_path(gid):
    return os.path.join(_bot_dir(), f"discord-guild-{gid}-cfg.json")


# --------------------------------------------------------------------------- #
# Slash-command tree (/dtask group)
# --------------------------------------------------------------------------- #
# Module-level Group + callbacks. Each callback reaches the bot instance
# through `interaction.client` (the DtaskBot), reusing the offline-tested
# `dtask_bot` brain (create_event/update_event for add/edit with typed params,
# the brain functions for list/done/…) and the bot's own `_is_mod` gate.

dtask_grp = app_commands.Group(
    name="dtask",
    description="Gestionar eventos y tareas del servidor (avisos programados)",
)

PRI_CHOICES = [
    app_commands.Choice(name="Alta", value="high"),
    app_commands.Choice(name="Media", value="medium"),
    app_commands.Choice(name="Baja", value="low"),
]
SORT_CHOICES = [app_commands.Choice(name=s, value=s)
                for s in ("id", "created", "priority", "due")]
FILTER_CHOICES = [
    app_commands.Choice(name="todas", value="all"),
    app_commands.Choice(name="hechas", value="done"),
    app_commands.Choice(name="vencidas", value="overdue"),
]
ACTION_CHOICES = [
    app_commands.Choice(name="establecer", value="set"),
    app_commands.Choice(name="borrar", value="unset"),
    app_commands.Choice(name="listar", value="list"),
    app_commands.Choice(name="ver", value="get"),
]
CFG_KEY_CHOICES = [app_commands.Choice(name=k, value=k)
                   for k in dtask_bot.GUILD_CFG_KEYS]


def _guild_ctx(interaction: discord.Interaction):
    """Resolve (bot, gid, store, cfg_path, cfg) for an in-guild slash call.
    Returns (None, …) and the caller bails out when not in a guild."""
    bot = interaction.client
    if interaction.guild is None:
        return bot, None, None, None, None
    gid = str(interaction.guild.id)
    cfg_path = guild_cfg_path(gid)
    return (bot, gid, guild_store_path(gid), cfg_path,
            dtask_bot.load_guild_cfg(cfg_path))


async def _reply(interaction, text, ephemeral=True):
    text = (text or "")
    await interaction.response.send_message(text[:1900] or "·", ephemeral=ephemeral)


async def _guild_only(interaction):
    if interaction.guild is None:
        await _reply(interaction, "⛔ Usa `/dtask` dentro de un servidor.",
                     ephemeral=True)
        return True
    return False


def _member_roles(member):
    return ({str(r.id) for r in member.roles}
            | {r.name for r in member.roles}
            | {"@" + r.name for r in member.roles})


async def _ac_task_id(interaction: discord.Interaction, current: str):
    """Autocomplete: pending events in this guild, formatted `#id texto`."""
    bot = interaction.client
    if interaction.guild is None:
        return []
    tasks = dtask.load(guild_store_path(str(interaction.guild.id)))
    want = (current or "").lower()
    out = []
    for t in tasks:
        if t.get("done"):
            continue
        label = f"#{t['id']} {t['text'][:45]}"
        if want:
            hay = label.lower()
            if want not in hay and want.lstrip("#") != str(t["id"]):
                continue
        out.append(app_commands.Choice(name=label[:100], value=t["id"]))
        if len(out) >= 25:
            break
    return out


async def _ac_task_ids(interaction: discord.Interaction, current: str):
    """Autocomplete for the free-form `ids: str` param (single picks; the user
    can also type ranges like `1-3` themselves)."""
    picks = await _ac_task_id(interaction, current)
    return [app_commands.Choice(name=c.name, value=str(c.value)) for c in picks]


@dtask_grp.command(name="add", description="Añadir un evento con fecha, recordatorios, canal y mención")
@app_commands.describe(
    text="Texto del evento (literal; los #tags se capturan)",
    due="Fecha/hora: hoy, mañana, viernes, +3d, 2026-07-20T20:00, «viernes 20:00»",
    remind="Anticipos a avisar, separados por comas: 1d,2h,30m  (opcional)",
    priority="Prioridad (opcional)",
    channel="Canal donde avisar (opcional; si no, el del servidor)",
    mention="A quién mencionar: rol, @rol, #canal o @here (opcional)",
    add_tag="Etiquetas extra a añadir, separadas por comas (opcional)",
)
@app_commands.choices(priority=PRI_CHOICES)
async def slash_add(interaction: discord.Interaction, text: str,
                    due: str | None = None, remind: str | None = None,
                    priority: app_commands.Choice[str] | None = None,
                    channel: discord.TextChannel | None = None,
                    mention: str | None = None,
                    add_tag: str | None = None):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    if not bot._is_mod(interaction.user, cfg):
        await _reply(interaction, "⛔ Solo los moderadores pueden añadir eventos.")
        return
    add_tags = [t.strip().lstrip("#").lower() for t in (add_tag or "").split(",")
                if t.strip()] or ()
    try:
        heading = dtask_bot.create_event(
            store, text,
            due=due, remind=remind,
            priority=priority.value if priority else None,
            channel=channel_id_str(channel) if channel else None,
            mention=mention,
            add_tags=add_tags,
            default_pri=dtask_bot._guild_get("default_priority", cfg),
            channel_id=str(interaction.channel_id),
            announce_channel=dtask_bot._guild_get("announce_channel", cfg),
            mention_default=dtask_bot._guild_get("mention_role", cfg),
        )
    except ValueError as e:
        await _reply(interaction, f"⚠️ {e}")
        return
    await _reply(interaction, heading)


@dtask_grp.command(name="edit", description="Editar un evento existente")
@app_commands.describe(
    id="ID del evento a editar",
    text="Nuevo texto (opcional)",
    due="Nueva fecha/hora (opcional)",
    clear_due="Quitar la fecha límite",
    remind="Nuevos anticipos (opcional, sustituye)",
    clear_remind="Quitar los recordatorios",
    priority="Nueva prioridad (opcional)",
    channel="Nuevo canal de aviso (opcional)",
    mention="Nueva mención (opcional)",
    add_tag="Etiquetas a añadir, separadas por comas (opcional)",
    remove_tag="Etiquetas a quitar, separadas por comas (opcional)",
)
@app_commands.choices(priority=PRI_CHOICES)
@app_commands.autocomplete(id=_ac_task_id)
async def slash_edit(interaction: discord.Interaction, id: int,
                     text: str | None = None, due: str | None = None,
                     clear_due: bool = False, remind: str | None = None,
                     clear_remind: bool = False,
                     priority: app_commands.Choice[str] | None = None,
                     channel: discord.TextChannel | None = None,
                     mention: str | None = None,
                     add_tag: str | None = None, remove_tag: str | None = None):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    if not bot._is_mod(interaction.user, cfg):
        await _reply(interaction, "⛔ Solo los moderadores pueden editar eventos.")
        return
    adds = [t.strip().lstrip("#").lower() for t in (add_tag or "").split(",")
            if t.strip()] or ()
    dels = [t.strip().lstrip("#").lower() for t in (remove_tag or "").split(",")
            if t.strip()] or ()
    try:
        heading = dtask_bot.update_event(
            store, id,
            text=text, due=due, clear_due=clear_due,
            remind=remind, clear_remind=clear_remind,
            priority=priority.value if priority else None,
            channel=channel_id_str(channel) if channel else None,
            mention=mention, add_tags=adds, remove_tags=dels,
            default_pri=dtask_bot._guild_get("default_priority", cfg),
        )
    except ValueError as e:
        await _reply(interaction, f"⚠️ {e}")
        return
    await _reply(interaction, heading or f"No hay evento #{id}")


@dtask_grp.command(name="done", description="Marcar evento(s) como hecho(s) (admite rangos: 1-3 5)")
@app_commands.describe(ids="IDs y/o rangos, ej: 1 3 5-7")
@app_commands.autocomplete(ids=_ac_task_ids)
async def slash_done(interaction: discord.Interaction, ids: str):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    if not bot._is_mod(interaction.user, cfg):
        await _reply(interaction, "⛔ Solo los moderadores pueden gestionar eventos.")
        return
    await _reply(interaction, dtask_bot._toggle(ids, store, True))


@dtask_grp.command(name="undone", description="Reabrir evento(s) (admite rangos)")
@app_commands.autocomplete(ids=_ac_task_ids)
async def slash_undone(interaction: discord.Interaction, ids: str):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    if not bot._is_mod(interaction.user, cfg):
        await _reply(interaction, "⛔ Solo los moderadores pueden gestionar eventos.")
        return
    await _reply(interaction, dtask_bot._toggle(ids, store, False))


@dtask_grp.command(name="rm", description="Borrar evento(s) (admite rangos)")
@app_commands.autocomplete(ids=_ac_task_ids)
async def slash_rm(interaction: discord.Interaction, ids: str):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    if not bot._is_mod(interaction.user, cfg):
        await _reply(interaction, "⛔ Solo los moderadores pueden borrar eventos.")
        return
    await _reply(interaction, dtask_bot._rm(ids, store))


@dtask_grp.command(name="list", description="Listar eventos del servidor")
@app_commands.describe(filter="Qué mostrar", sort="Cómo ordenar")
@app_commands.choices(filter=FILTER_CHOICES, sort=SORT_CHOICES)
async def slash_list(interaction: discord.Interaction,
                     filter: app_commands.Choice[str] | None = None,
                     sort: app_commands.Choice[str] | None = None):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    parts = []
    if filter is not None:
        parts.append(filter.value)
    if sort is not None:
        parts += ["-s", sort.value]
    await _reply(interaction, dtask_bot._list(" ".join(parts), store))


@dtask_grp.command(name="show", description="Ver el detalle de un evento")
@app_commands.autocomplete(id=_ac_task_id)
async def slash_show(interaction: discord.Interaction, id: int):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    await _reply(interaction, dtask_bot._show(str(id), store))


@dtask_grp.command(name="next", description="El evento más prioritario pendiente")
async def slash_next(interaction: discord.Interaction):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    await _reply(interaction, dtask_bot._next(store))


@dtask_grp.command(name="tags", description="Etiquetas usadas y su recuento")
async def slash_tags(interaction: discord.Interaction):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    await _reply(interaction, dtask_bot._tags(store))


@dtask_grp.command(name="stats", description="Totales, vencidas y por prioridad")
async def slash_stats(interaction: discord.Interaction):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    await _reply(interaction, dtask_bot._stats(store))


@dtask_grp.command(name="config", description="Configuración del servidor (canal, moderadores, mención, vencidas)")
@app_commands.describe(action="Acción", key="Clave de configuración", value="Valor")
@app_commands.choices(action=ACTION_CHOICES, key=CFG_KEY_CHOICES)
async def slash_config(interaction: discord.Interaction,
                       action: app_commands.Choice[str],
                       key: app_commands.Choice[str] | None = None,
                       value: str | None = None):
    bot, gid, store, cfg_path, cfg = _guild_ctx(interaction)
    if await _guild_only(interaction):
        return
    is_mod = bot._is_mod(interaction.user, cfg)
    act = action.value
    arg = []
    if act != "list" and key is not None:
        arg.append(key.value)
    if act in ("set",) and value is not None:
        arg.append(value)
    await _reply(interaction,
                 dtask_bot._server_config(" ".join(arg), store, cfg_path, cfg,
                                           is_mod))


@dtask_grp.command(name="help", description="Ayuda de los comandos de eventos")
async def slash_help(interaction: discord.Interaction):
    if await _guild_only(interaction):
        return
    await _reply(interaction, dtask_bot.SERVER_HELP.replace("`", ""))


def channel_id_str(channel):
    """A TextChannel or app_commands channel value → its id as a string."""
    return str(getattr(channel, "id", channel))


class DtaskBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        # command_prefix is unused (we override on_message and define no text
        # prefix commands); pick a never-matching glyph so process_commands,
        # if it ever runs, finds nothing to invoke.
        super().__init__(command_prefix="§", intents=intents, help_command=None)
        self._reminder_task = None
        self._synced_guilds = set()
        self.tree.add_command(dtask_grp)

    # -- lifecycle ---------------------------------------------------------- #
    async def setup_hook(self):
        """Called once after connection, before on_ready — ideal for syncing commands."""
        # This is the canonical place for tree sync. It runs before the bot is
        # considered "ready", but after we're connected.

    async def on_ready(self):
        print(f"dtask Discord bot online as {self.user} "
              f"in {len(self.guilds)} guild(s)", file=sys.stderr)
        if self._reminder_task is None or self._reminder_task.done():
            self._reminder_task = self.loop.create_task(self._reminder_loop())
        await self._sync_commands()

    async def on_guild_join(self, guild):
        print(f"dtask: joined guild {guild.id} ({guild.name})", file=sys.stderr)
        await self._sync_guild(guild.id)

    async def _sync_commands(self):
        """Publish the /dtask tree. Per-guild by default (instant); set
        DTASK_DC_SYNC=global to register them globally instead."""
        try:
            if os.environ.get("DTASK_DC_SYNC", "").lower() == "global":
                synced = await self.tree.sync()
                print(f"dtask: synced {len(synced)} global command(s)",
                      file=sys.stderr)
                return
            for g in self.guilds:
                await self._sync_guild(g.id)
        except Exception as e:  # never let sync failures kill the bot
            print(f"dtask: command sync error: {e}", file=sys.stderr)

    async def _sync_guild(self, gid):
        if gid in self._synced_guilds:
            return
        obj = discord.Object(id=gid)
        self.tree.copy_global_to(guild=obj)
        try:
            await self.tree.sync(guild=obj)
            self._synced_guilds.add(gid)
            print(f"dtask: synced /dtask to guild {gid}", file=sys.stderr)
        except Exception as e:
            print(f"dtask: guild {gid} sync error: {e}", file=sys.stderr)

    # -- DM personal store (unchanged v0.4 behaviour) ----------------------- #
    def _dm_store(self, uid):
        default_store = (os.environ.get("DTASK_STORE") or
                         dtask.default_data_file(dtask.load_config(dtask.default_config_file())))
        if os.environ.get("DTASK_MULTIUSER", "0") in ("1", "true", "yes", "on"):
            base = _bot_dir()
            os.makedirs(base, exist_ok=True)
            return os.path.join(base, f"discord-{uid}.json")
        return default_store

    # -- permission check --------------------------------------------------- #
    def _is_mod(self, member, cfg):
        if member.guild_permissions.manage_guild:
            return True
        roles = ({str(r.id) for r in member.roles} | {r.name for r in member.roles} |
                 {"@" + r.name for r in member.roles})
        mods = set(map(str, dtask_bot._guild_get("mod_roles", cfg) or []))
        if not mods:
            return True  # open server until moderated
        return bool(roles & mods)

    # -- incoming messages (text `!` path + DM + voice) --------------------- #
    async def on_message(self, message):
        if message.author.bot or message.guild is None:
            if message.author.bot:
                return
            await self._handle_dm(message)
            return
        await self._handle_guild(message)

    async def _handle_dm(self, message):
        uid = str(message.author.id)
        admins = {s for s in os.environ.get("DTASK_DC_ADMINS", "")
                  .replace(";", ",").split(",") if s.strip()}
        if admins and uid not in admins:
            await message.channel.send("⛔ No estás autorizado a usar este bot.")
            return
        store = self._dm_store(uid)
        default_pri = os.environ.get("DTASK_DEFAULT_PRIORITY", "medium")
        for att in message.attachments:
            if ((att.content_type and att.content_type.startswith("audio")) or
                    att.filename.lower().endswith(AUDIO_EXT)):
                await self._voice(message, att, store, default_pri)
                return
        text = (message.content or "").strip()
        if not text:
            return
        await message.channel.send(dtask_bot.dispatch(text, store, default_pri)[:1900])

    async def _handle_guild(self, message):
        prefix = os.environ.get("DTASK_DC_PREFIX", "!")
        text = (message.content or "").strip()
        gid = str(message.guild.id)

        # Audio attachment in a server → transcribe and add as a guild event
        # (mod-gated), so moderators can dictate events too.
        for att in message.attachments:
            if ((att.content_type and att.content_type.startswith("audio")) or
                    att.filename.lower().endswith(AUDIO_EXT)):
                cfg = dtask_bot.load_guild_cfg(guild_cfg_path(gid))
                if not self._is_mod(message.author, cfg):
                    await message.channel.send("⛔ Solo los moderadores pueden añadir audio.")
                    return
                store = guild_store_path(gid)
                await self._voice(message, att, store,
                                  dtask_bot._guild_get("default_priority", cfg),
                                  is_guild=True, cfg=cfg)
                return

        if not text or not text.startswith(prefix):
            return  # stay quiet in channels unless invoked
        body = text[len(prefix):].strip()
        cfg = dtask_bot.load_guild_cfg(guild_cfg_path(gid))
        is_mod = self._is_mod(message.author, cfg)
        # Who the author represents, for mod_role matching.
        user_roles = ({str(r.id) for r in message.author.roles}
                      | {r.name for r in message.author.roles}
                      | {"@" + r.name for r in message.author.roles})
        reply = dtask_bot.dispatch_server(body, guild_store_path(gid), is_mod,
                                          str(message.channel.id), user_roles,
                                          guild_cfg_path(gid), cfg)
        if reply:
            await message.channel.send(reply[:1900])

    async def _voice(self, message, att, store, default_pri, is_guild=False, cfg=None):
        await message.channel.send("🎧 Transcribiendo…")
        ext = ("." + att.filename.rsplit(".", 1)[-1].lower()
               if "." in att.filename else ".ogg")
        fd, tmp = tempfile.mkstemp(suffix=ext)
        os.close(fd)
        try:
            await att.save(tmp)
            try:
                recognized = dtask_voice.transcribe(tmp)
            except RuntimeError as e:
                await message.channel.send(f"⚠️ {e}")
                return
            if not recognized:
                await message.channel.send("No entendí el audio 😶 (¿silencio o ruido?)")
                return
            if is_guild:
                gid = str(message.guild.id)
                reply = dtask_bot.dispatch_server(
                    "add " + recognized, guild_store_path(gid), True,
                    str(message.channel.id), [], guild_cfg_path(gid),
                    cfg or dtask_bot.load_guild_cfg(guild_cfg_path(gid)))
            else:
                reply = dtask_bot.dispatch(recognized, store, default_pri)
            await message.channel.send(f'🗣️ "{recognized}"\n{reply}'[:1900])
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    # -- reminder scheduler -------------------------------------------------- #
    async def _reminder_loop(self):
        interval = int(os.environ.get("DTASK_REMINDER_INTERVAL", "30"))
        while not self.is_closed():
            try:
                await self._sweep_reminders()
            except Exception as e:  # never let the loop die
                print(f"dtask: reminder sweep error: {e}", file=sys.stderr)
            await asyncio.sleep(interval)

    async def _sweep_reminders(self):
        now = datetime.now()
        for path in glob.glob(os.path.join(_bot_dir(), "discord-guild-*.json")):
            if path.endswith("-cfg.json"):
                continue
            m = GUILD_STORE_RE.search(os.path.basename(path))
            if not m:
                continue
            gid = m.group(1)
            cfg = dtask_bot.load_guild_cfg(guild_cfg_path(gid))
            overdue_min = dtask_bot._guild_get("overdue_min", cfg)
            changed = False
            tasks = dtask.load(path)
            for task in tasks:
                events = dtask_bot.pick_reminders(task, now, overdue_min)
                if not events:
                    continue
                for ev in events:
                    await self._post_reminder(gid, task, ev, cfg)
                    if ev["kind"] in ("lead", "due"):
                        task.setdefault("reminders_fired", []).append(ev["key"])
                    elif ev["kind"] == "overdue":
                        task["overdue_fired_at"] = now.isoformat(timespec="seconds")
                    changed = True
            if changed:
                dtask.save(path, tasks)

    async def _post_reminder(self, gid, task, event, cfg):
        channel = self._resolve_channel(gid, task.get("channel")
                                        or dtask_bot._guild_get("announce_channel", cfg))
        if channel is None:
            print(f"dtask: no announce channel for guild {gid}, event #{task.get('id')}",
                  file=sys.stderr)
            return
        body = dtask_bot.reminder_message(task, event, cfg)
        mention = self._resolve_mention(gid, task.get("mention"))
        if mention:
            body = f"{mention} {body}"
        try:
            await channel.send(body[:1900])
        except Exception as e:  # missing-perm, deleted channel, rate-limit, …
            print(f"dtask: send to #{channel} failed: {e}", file=sys.stderr)

    def _resolve_channel(self, gid, chan):
        if not chan:
            return None
        s = str(chan)
        if s.isdigit():
            return self.get_channel(int(s))
        guild = self.get_guild(int(gid)) if gid.isdigit() else None
        if guild is None:
            return None
        s = s.lstrip("#")
        return discord.utils.get(guild.text_channels, name=s)

    def _resolve_mention(self, gid, mention):
        if not mention or mention.lower() in ("none", "—"):
            return None
        if mention.lower() in ("@here", "@everyone"):
            return mention.lower()
        s = mention.strip()
        if s.isdigit():
            return f"<@&{s}>"
        s = s.lstrip("@")
        guild = self.get_guild(int(gid)) if gid.isdigit() else None
        if guild is not None:
            role = discord.utils.get(guild.roles, name=s)
            if role is not None:
                return role.mention
        return "@" + s  # fall back to plain text


def main():
    token = os.environ.get("DTASK_DC_TOKEN")
    if not token:
        sys.exit("Set DTASK_DC_TOKEN (from the Discord Developer Portal).")
    os.makedirs(_bot_dir(), exist_ok=True)
    DtaskBot().run(token)


if __name__ == "__main__":
    main()
