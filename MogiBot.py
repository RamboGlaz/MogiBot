import discord
import os
from discord import app_commands
from discord.ext import commands
from GuildSettings import GuildSettings
from ChannelSettings import ChannelSettings
from utils import MissingPermissions, MissingConfig
from MogiQueue import MogiQueue

import logging
log = logging.getLogger(__name__)


class MogiBot(commands.Bot):
    def __init__(self, ):
        super().__init__(command_prefix="?", intents=discord.Intents.default())
        self.guild_settings: dict[int, GuildSettings] = {}  # Key: guild_id, Value: GuildSettings for that guild
        self.channel_settings: dict[int, list[ChannelSettings]] = {}  # Key: guild_id, Value: list of ChannelSettings for that guild
        self.mogi_queues: dict[int, MogiQueue] = {}  # Key: channel_id, Value: MogiQueue for that channel

    def get_guild_settings(self, guild_id: int) -> GuildSettings | None:
        return self.guild_settings.get(guild_id)

    def get_channel_settings(self, guild_id: int, channel_id: int) -> ChannelSettings | None:
        channel_settings_list = self.channel_settings.get(guild_id, [])
        for channel_settings in channel_settings_list:
            if channel_settings.channel_id == channel_id:
                return channel_settings
        return None

    def get_mogi_queue(self, interaction: discord.Interaction) -> MogiQueue | None:
        if interaction.guild is None:
            return None
        return self.mogi_queues.get(interaction.channel.id)

    async def on_tree_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.CommandInvokeError):
            error = error.original  # type: ignore

        ephemeral = True
        if isinstance(error, (MissingPermissions, MissingConfig)):
            msg = str(error)
            if isinstance(error, MissingConfig):
                ephemeral = True
        elif isinstance(error, app_commands.NoPrivateMessage):
            msg = "This command can only be used inside of a server."
        elif isinstance(error, app_commands.CommandOnCooldown):
            num_seconds = error.retry_after
            if num_seconds < 60:
                msg = f"This command is on cooldown, try again in {num_seconds:.1f}s."
            elif num_seconds < 3600:
                minutes = num_seconds / 60
                msg = f"This command is on cooldown, try again in {minutes:.1f}m."
            else:
                hours = num_seconds / 3600
                msg = f"This command is on cooldown, try again in {hours:.1f}h."
        elif isinstance(error, app_commands.MissingPermissions):
            msg = "You don't have permission to use this."
        elif isinstance(error, app_commands.CheckFailure):
            msg = "You can't use this command."
        else:
            cmd = interaction.command.qualified_name if interaction.command else "unknown"
            print(f"Unhandled error in /{cmd}: {error}")
            log.exception("Unhandled error in /%s", cmd, exc_info=error)
            msg = "Something went wrong. If this happens again, please contact the bot owner/developer."

        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=ephemeral)
        else:
            await interaction.response.send_message(msg, ephemeral=ephemeral)

    async def on_error(self, event_method: str, *args, **kwargs):
        log.exception("Unhandled error in event %s", event_method)

    async def setup_hook(self):
        self.tree.on_error = self.on_tree_error

        # Load guild settings for all guilds (data/<guild_id>/guild_settings.json)
        for guild_id in os.listdir("data"):
            if os.path.isdir(f"data/{guild_id}"):
                self.guild_settings[int(guild_id)] = GuildSettings(int(guild_id))

        # Load channel settings for all guilds (data/<guild_id>/<channel_id>.json)
        for guild_id in os.listdir("data"):
            if os.path.isdir(f"data/{guild_id}"):
                self.channel_settings[int(guild_id)] = []
                for filename in os.listdir(f"data/{guild_id}"):
                    if filename.endswith(".json") and filename != "guild_settings.json" and not filename.endswith("_mogi.json"):
                        channel_id = int(filename[:-5])  # Remove .json
                        self.channel_settings[int(guild_id)].append(ChannelSettings(int(guild_id), channel_id))
                    elif filename.endswith("_mogi.json"):
                        channel_id = int(filename[:-10])  # Remove _mogi.json
                        queue = MogiQueue(int(guild_id), channel_id)
                        self.mogi_queues[channel_id] = queue
                        try:
                            self.mogi_queues[channel_id].load_from_file()
                        except:
                            log.exception(f"Failed to load MogiQueue from file for channel {channel_id} in guild {guild_id}, it will be deleted.")
                            del self.mogi_queues[channel_id]
                            queue.delete_file()

        # Load all cogs from the cogs directory
        for filename in os.listdir("./cogs"):
            if filename.endswith(".py"):
                await self.load_extension(f"cogs.{filename[:-3]}")

        await self.tree.sync()

    async def on_ready(self):
        if self.user:
            print(f"Logged in as {self.user} (ID: {self.user.id})")
        else:
            print("Not logged in as a user. Please check your bot token.")
