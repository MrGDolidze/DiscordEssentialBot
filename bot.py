import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Dict, List, Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv
import imageio_ffmpeg
import yt_dlp


BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

POINTS_FILE = DATA_DIR / "ticket_points.json"
CLAIMS_FILE = DATA_DIR / "ticket_claims.json"

BANNED_WORDS = {
    "yle",
    "bandzo",
    "muteli",
    "mutelo",
    "nabozvaro",
    "fuck",
    "shit",
    "bitch",
    "asshole",
    "nigger",
    "faggot",
    "cunt",
    "retard",
    "motherfucker",
    "dick",
    "pussy",
    "whore",
    "slut",
}
INVITE_REGEX = re.compile(r"(discord\.gg|discord(app)?\.com\/invite)\/[A-Za-z0-9-]+", re.IGNORECASE)
MUTE_MINUTES = 10


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def save_json(path: Path, data):
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


ticket_points: Dict[str, Dict[str, int]] = load_json(POINTS_FILE, {})
ticket_claims: Dict[str, str] = load_json(CLAIMS_FILE, {})


def add_points(guild_id: int, user_id: int, amount: int = 1):
    g_id = str(guild_id)
    u_id = str(user_id)
    ticket_points.setdefault(g_id, {})
    ticket_points[g_id][u_id] = ticket_points[g_id].get(u_id, 0) + amount
    save_json(POINTS_FILE, ticket_points)


def get_points(guild_id: int, user_id: int) -> int:
    return ticket_points.get(str(guild_id), {}).get(str(user_id), 0)


intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True
intents.voice_states = True


class AutoModTicketBot(commands.Bot):
    async def setup_hook(self):
        self.add_view(TicketView())
        await self.tree.sync()
        print("Slash commands synced.")


bot = AutoModTicketBot(command_prefix="!", intents=intents)


@dataclass
class GuildMusicState:
    queue: List[dict] = field(default_factory=list)
    voice_client: Optional[discord.VoiceClient] = None
    is_playing: bool = False
    text_channel_id: Optional[int] = None


music_states: Dict[int, GuildMusicState] = {}


def get_music_state(guild_id: int) -> GuildMusicState:
    if guild_id not in music_states:
        music_states[guild_id] = GuildMusicState()
    return music_states[guild_id]


async def extract_track(query: str):
    ydl_opts = {
        "format": "bestaudio/best",
        "noplaylist": True,
        "quiet": True,
    }
    loop = asyncio.get_running_loop()

    def _extract():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            if query.startswith("http://") or query.startswith("https://"):
                info = ydl.extract_info(query, download=False)
            else:
                info = ydl.extract_info(f"ytsearch1:{query}", download=False)["entries"][0]
        return {
            "title": info.get("title", "Unknown title"),
            "url": info["url"],
            "webpage_url": info.get("webpage_url"),
        }

    return await loop.run_in_executor(None, _extract)


async def play_next(guild: discord.Guild):
    state = get_music_state(guild.id)
    if not state.voice_client or not state.queue:
        state.is_playing = False
        return

    state.is_playing = True
    track = state.queue.pop(0)
    ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()
    audio_source = discord.FFmpegPCMAudio(track["url"], executable=ffmpeg_path)

    def _after_play(error):
        if error:
            print(f"Playback error in guild {guild.id}: {error}")
        fut = asyncio.run_coroutine_threadsafe(play_next(guild), bot.loop)
        try:
            fut.result()
        except Exception as ex:
            print(f"Error scheduling next track: {ex}")

    state.voice_client.play(audio_source, after=_after_play)

    if state.text_channel_id:
        channel = guild.get_channel(state.text_channel_id)
        if isinstance(channel, discord.TextChannel):
            await channel.send(f"Now playing: **{track['title']}**")


async def timeout_user(member: discord.Member, reason: str):
    until = discord.utils.utcnow() + timedelta(minutes=MUTE_MINUTES)
    await member.timeout(until, reason=reason)


class TicketModal(discord.ui.Modal):
    subject = discord.ui.TextInput(
        label="Subject",
        placeholder="Ticket subject",
        max_length=100,
        required=True,
    )
    details = discord.ui.TextInput(
        label="Details",
        style=discord.TextStyle.long,
        placeholder="Provide full details",
        max_length=1500,
        required=True,
    )

    def __init__(self, ticket_type: str):
        super().__init__(title=f"{ticket_type} Form")
        self.ticket_type = ticket_type

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            return

        category = discord.utils.get(guild.categories, name="Tickets")
        if category is None:
            category = await guild.create_category("Tickets")

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
        }

        channel_name = f"{self.ticket_type.lower().replace(' ', '-')}-{interaction.user.name}".lower()
        channel = await guild.create_text_channel(
            name=channel_name[:95],
            category=category,
            overwrites=overwrites,
            topic=f"Ticket type: {self.ticket_type} | Author ID: {interaction.user.id}",
        )

        embed = discord.Embed(title=f"{self.ticket_type} Ticket", color=discord.Color.blurple())
        embed.add_field(name="User", value=interaction.user.mention, inline=False)
        embed.add_field(name="Subject", value=str(self.subject), inline=False)
        embed.add_field(name="Details", value=str(self.details), inline=False)
        embed.set_footer(text="Staff can claim with /claimticket")

        await channel.send(embed=embed)
        await interaction.response.send_message(f"Ticket created: {channel.mention}", ephemeral=True)


class TicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="General Support", style=discord.ButtonStyle.primary, custom_id="ticket_general_support")
    async def general_support(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(TicketModal("General Support"))

    @discord.ui.button(label="Player Report", style=discord.ButtonStyle.danger, custom_id="ticket_player_report")
    async def player_report(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(TicketModal("Player Report"))

    @discord.ui.button(
        label="Partnership Request", style=discord.ButtonStyle.success, custom_id="ticket_partnership_request"
    )
    async def partnership_request(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(TicketModal("Partnership Request"))


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} ({bot.user.id})")


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not isinstance(message.author, discord.Member):
        return

    content_lower = message.content.lower()
    has_bad_word = any(re.search(rf"\b{re.escape(word)}\b", content_lower) for word in BANNED_WORDS)
    has_invite = bool(INVITE_REGEX.search(content_lower))

    if has_bad_word or has_invite:
        reason = "Auto moderation: bad words/invite links are not allowed"
        try:
            await message.delete()
        except discord.Forbidden:
            pass
        try:
            await timeout_user(message.author, reason)
            await message.channel.send(
                f"{message.author.mention} was muted for {MUTE_MINUTES} minutes for violating auto-moderation rules.",
                delete_after=8,
            )
        except discord.Forbidden:
            await message.channel.send("I need `Moderate Members` permission to mute users.", delete_after=8)

    await bot.process_commands(message)


@bot.command(name="dmall")
@commands.has_permissions(administrator=True)
async def dmall(ctx: commands.Context, *, message_text: str):
    if not ctx.guild:
        await ctx.send("This command can only be used in a server.")
        return

    await ctx.send("Starting DM broadcast...")
    sent = 0
    failed = 0

    for member in ctx.guild.members:
        if member.bot:
            continue
        try:
            await member.send(message_text)
            sent += 1
        except Exception:
            failed += 1

    await ctx.send(f"DM broadcast complete. Sent: {sent}, Failed: {failed}")


@dmall.error
async def dmall_error(ctx: commands.Context, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("You need administrator permission to use `!dmall`.")


@bot.tree.command(name="ticketpanel", description="Post ticket panel with forms")
@app_commands.checks.has_permissions(manage_channels=True)
async def ticketpanel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="Support Tickets",
        description="Choose a ticket type and fill out the form.",
        color=discord.Color.green(),
    )
    await interaction.response.send_message(embed=embed, view=TicketView())


@bot.tree.command(name="claimticket", description="Claim current ticket and gain a ticket point")
async def claimticket(interaction: discord.Interaction):
    if not interaction.guild or not isinstance(interaction.channel, discord.TextChannel):
        await interaction.response.send_message("This command can only be used in a ticket channel.", ephemeral=True)
        return

    if not interaction.channel.topic or "Ticket type:" not in interaction.channel.topic:
        await interaction.response.send_message("This channel is not recognized as a ticket.", ephemeral=True)
        return

    channel_id = str(interaction.channel.id)
    if channel_id in ticket_claims:
        claimer_id = int(ticket_claims[channel_id])
        await interaction.response.send_message(f"Already claimed by <@{claimer_id}>.", ephemeral=True)
        return

    ticket_claims[channel_id] = str(interaction.user.id)
    save_json(CLAIMS_FILE, ticket_claims)
    add_points(interaction.guild.id, interaction.user.id, 1)

    points = get_points(interaction.guild.id, interaction.user.id)
    await interaction.response.send_message(
        f"{interaction.user.mention} claimed this ticket. Total ticket points: **{points}**"
    )


@bot.tree.command(name="ticketpoints", description="Check your or another user's ticket points")
async def ticketpoints(interaction: discord.Interaction, member: Optional[discord.Member] = None):
    if not interaction.guild:
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    target = member or interaction.user
    points = get_points(interaction.guild.id, target.id)
    await interaction.response.send_message(f"{target.mention} has **{points}** ticket points.")


@bot.tree.command(name="addemoji", description="Add emoji from image URL or attachment")
@app_commands.checks.has_permissions(manage_emojis_and_stickers=True)
async def addemoji(
    interaction: discord.Interaction,
    name: str,
    image_url: Optional[str] = None,
    image_file: Optional[discord.Attachment] = None,
):
    if not interaction.guild:
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    if not image_url and not image_file:
        await interaction.response.send_message("Provide either `image_url` or `image_file`.", ephemeral=True)
        return

    try:
        if image_file:
            image_bytes = await image_file.read()
        else:
            async with aiohttp.ClientSession() as session:
                async with session.get(str(image_url)) as response:
                    if response.status != 200:
                        await interaction.response.send_message("Could not download image URL.", ephemeral=True)
                        return
                    image_bytes = await response.read()

        emoji = await interaction.guild.create_custom_emoji(
            name=name,
            image=image_bytes,
            reason=f"Added by {interaction.user}",
        )
        await interaction.response.send_message(f"Emoji added: <:{emoji.name}:{emoji.id}>")
    except discord.Forbidden:
        await interaction.response.send_message("I need `Manage Emojis and Stickers` permission.", ephemeral=True)
    except discord.HTTPException as e:
        await interaction.response.send_message(f"Failed to add emoji: {e}", ephemeral=True)


@bot.tree.command(name="play", description="Play music from YouTube link or search")
async def play(interaction: discord.Interaction, query: str):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.response.send_message("Join a voice channel first.", ephemeral=True)
        return

    await interaction.response.defer()
    state = get_music_state(interaction.guild.id)
    state.text_channel_id = interaction.channel_id

    if not state.voice_client or not state.voice_client.is_connected():
        state.voice_client = await interaction.user.voice.channel.connect()
    elif state.voice_client.channel != interaction.user.voice.channel:
        await state.voice_client.move_to(interaction.user.voice.channel)

    try:
        track = await extract_track(query)
    except Exception:
        await interaction.followup.send("Could not find/play this track.")
        return

    state.queue.append(track)
    await interaction.followup.send(f"Queued: **{track['title']}**")

    if not state.voice_client.is_playing() and not state.is_playing:
        await play_next(interaction.guild)


@bot.tree.command(name="skip", description="Skip current track")
async def skip(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    state = get_music_state(interaction.guild.id)
    if not state.voice_client or not state.voice_client.is_connected():
        await interaction.response.send_message("I'm not connected to voice.", ephemeral=True)
        return
    if state.voice_client.is_playing():
        state.voice_client.stop()
        await interaction.response.send_message("Skipped.")
    else:
        await interaction.response.send_message("Nothing is playing.", ephemeral=True)


@bot.tree.command(name="stop", description="Stop music and clear queue")
async def stop(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    state = get_music_state(interaction.guild.id)
    state.queue.clear()
    state.is_playing = False
    if state.voice_client and state.voice_client.is_connected():
        await state.voice_client.disconnect()
    await interaction.response.send_message("Stopped playback and cleared queue.")


@bot.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel):
    channel_id = str(channel.id)
    if channel_id in ticket_claims:
        del ticket_claims[channel_id]
        save_json(CLAIMS_FILE, ticket_claims)


def main():
    load_dotenv()
    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token:
        raise RuntimeError("Missing DISCORD_BOT_TOKEN in .env")
    bot.run(token)


if __name__ == "__main__":
    main()
