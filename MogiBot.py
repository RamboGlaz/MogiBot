import discord
import os
import time
import pickle
from datetime import datetime
from discord import app_commands
from discord.ext import commands, tasks
from GuildSettings import GuildSettings
from ChannelSettings import ChannelSettings
from utils import MissingPermissions, MissingConfig, pluralize
from MogiQueue import MogiQueue, NotificationManager
from mmr_fetch.MMRFetcher import MMRFetcher
from mmr_fetch.RegularLounge import RegularLoungeMMRFetcher
from mmr_fetch.RetroRewindLounge import RetroRewindLoungeMMRFetcher

import logging
log = logging.getLogger(__name__)


class MogiBot(commands.Bot):
    def __init__(self, ):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(command_prefix="?", intents=intents)
        self.guild_settings: dict[int, GuildSettings] = {}  # Key: guild_id, Value: GuildSettings for that guild
        self.channel_settings: dict[int, list[ChannelSettings]] = {}  # Key: guild_id, Value: list of ChannelSettings for that guild
        self.mogi_queues: dict[int, MogiQueue] = {}  # Key: channel_id, Value: MogiQueue for that channel
        self.last_mllu_message: dict[int, discord.Message] = {}  # Key: guild_id, Value: last MLLU message ID for that channel
        self.last_ml_message: dict[int, discord.Message] = {}  # Key: guild_id, Value: last ML message ID for that channel
        self.last_ml_mllu_update_time: dict[int, datetime] = {}  # Key: guild_id, Value: last update time for ML/MLLU messages
        self.bot_boot_time = discord.utils.utcnow()
        self.fc_database: dict[int, dict[int, str]] = {}  # Key: guild_id, Value: dict of Key: discord_id, Value: friend_code
        self.mmr_fetchers: dict[str, MMRFetcher] = {
            "rt": RegularLoungeMMRFetcher("rt"),
            "ct": RegularLoungeMMRFetcher("ct"),
            "rr": RetroRewindLoungeMMRFetcher("rr"),
            "rr_ct": RetroRewindLoungeMMRFetcher("rr_ct"),
            "rr_tt": RetroRewindLoungeMMRFetcher("rr_tt"),
        }
        self.notification_mgr: NotificationManager = NotificationManager()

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

    async def get_rating(self, source: str, player_name: str) -> int | None:
        fetcher = self.mmr_fetchers.get(source)
        if fetcher is None:
            return None
        return await fetcher.get_mmr(player_name)

    async def get_ml_mllu_text(self, settings: GuildSettings, show_lineup: bool = False) -> str:
        active_queues: list[MogiQueue] = []
        full_queues: list[MogiQueue] = []
        for queue in self.mogi_queues.values():
            if queue.guild_id == settings.guild_id and len(queue.players) > 0 and queue.has_started:
                active_queues.append(queue)
            elif queue.guild_id == settings.guild_id and queue.has_started and queue.has_filled:
                full_queues.append(queue)

        syntax_active = pluralize(len(active_queues), 'is', 'are')

        syntax_active_queues = pluralize(len(active_queues), 'active mogi', 'active mogis')
        syntax_full_queues = pluralize(len(full_queues), 'full mogi', 'full mogis')

        text = f"There {syntax_active} {len(active_queues)} {syntax_active_queues} and {len(full_queues)} {syntax_full_queues}.\n\n"

        all_queues = active_queues + full_queues
        sorted_queues = sorted(all_queues, key=lambda q: self.get_channel(q.channel_id).position if self.get_channel(q.channel_id) else 0)
        for queue in sorted_queues:
            async with queue.mutex:
                fill_channel = self.get_channel(queue.channel_id)
                if fill_channel is None:
                    continue

                channel_settings = self.get_channel_settings(queue.guild_id, queue.channel_id)
                if not channel_settings:
                    continue

                num_expected_players = channel_settings.configuration["num"]["player"]
                text += f"{fill_channel.mention} ({fill_channel.name}) - {len(queue.players)}/{num_expected_players}"

                if queue.has_filled:
                    text += f" - <t:{int(queue.fill_time.timestamp())}:R>"
                    if queue.format:
                        text += f" - {queue.format}"

                text += "\n"

                if show_lineup:
                    lu_text = queue.get_teams_text(channel_settings, show_average_rating=False)
                    if lu_text is None:
                        lu_text = ", ".join([player.name for player in queue.players])
                    else:
                        lu_text = lu_text[:-1]  # Remove the last newline character

                    text += lu_text
                    text += "\n\n"

        if not show_lineup:
            text += "\n"

        text += f"Last updated: <t:{int(discord.utils.utcnow().timestamp())}:R>\n"
        if not show_lineup:
            text += f"Bot last restarted: <t:{int(self.bot_boot_time.timestamp())}:f>"

        return text

    async def process_mogilist_channel(self, settings: GuildSettings, message: discord.Message | None, channel: discord.TextChannel, show_lineup: bool = False):
        text = await self.get_ml_mllu_text(settings, show_lineup)

        if message is None:
            message = await channel.send(text)
        else:
            await message.edit(content=text)

        if show_lineup:
            self.last_mllu_message[settings.guild_id] = message
        else:
            self.last_ml_message[settings.guild_id] = message

    async def process_ml_mllu_channels(self, guild_id: int):
        settings: GuildSettings = self.get_guild_settings(guild_id)
        if settings.configuration["channel"]["mogilist"] != 0:
            mogilist_channel = self.get_channel(settings.configuration["channel"]["mogilist"])
            if mogilist_channel is not None:
                message = None
                if guild_id not in self.last_ml_message:
                    async for msg in mogilist_channel.history():
                        if msg.author.id == self.user.id:
                            await msg.delete()
                else:
                    message = self.last_ml_message[guild_id]

                await self.process_mogilist_channel(settings, message, mogilist_channel)

        if settings.configuration["channel"]["mogilist_lineup"] != 0:
            mogilist_lineup_channel = self.get_channel(settings.configuration["channel"]["mogilist_lineup"])
            if mogilist_lineup_channel is not None:
                message = None
                if guild_id not in self.last_mllu_message:
                    async for msg in mogilist_lineup_channel.history():
                        if msg.author.id == self.user.id:
                            await msg.delete()
                else:
                    message = self.last_mllu_message[guild_id]

                await self.process_mogilist_channel(settings, message, mogilist_lineup_channel, show_lineup=True)

    # If an exception occurs in the task, the task will stop running
    # Make sure to handle exceptions if you ever change this code because inactivity checks are insanely important
    @tasks.loop(seconds=45)
    async def tick(self):
        try:
            start = time.perf_counter()
            for guild_id in self.guild_settings.keys():
                last_update_time = self.last_ml_mllu_update_time.get(guild_id)
                # Weird rate-limit bug after a reconnection (wtf???)
                if last_update_time is not None and (datetime.now() - last_update_time).total_seconds() < 40:
                    continue

                await self.process_ml_mllu_channels(guild_id)
                self.last_ml_mllu_update_time[guild_id] = datetime.now()
            end = time.perf_counter()

            log.info(f"Processed ML/MLLU channels for {len(self.guild_settings)} guilds in {end - start:.2f} seconds.")
        except Exception as e:
            log.exception("Error processing ML/MLLU updates...", exc_info=e)

        try:
            for _, queue in self.mogi_queues.items():
                async with queue.mutex:
                    if queue.has_started and not queue.has_filled:
                        for player in queue.players:
                            if player.last_active_time is not None:
                                inactive_duration = (datetime.now() - player.last_active_time).total_seconds()
                                channel_settings = self.get_channel_settings(queue.guild_id, queue.channel_id)
                                if channel_settings is not None:
                                    inactive_message_threshold = channel_settings.configuration["timer"]["inactive_message"] * 60
                                    inactive_remove_threshold = channel_settings.configuration["timer"]["inactive_remove"] * 60
                                    inactive_left_minutes = channel_settings.configuration["timer"]["inactive_remove"] - \
                                        channel_settings.configuration["timer"]["inactive_message"]

                                    if inactive_duration >= inactive_message_threshold and inactive_duration < inactive_remove_threshold:
                                        if not player.was_warned:
                                            channel = self.get_channel(queue.channel_id)
                                            if channel is not None:
                                                try:
                                                    await channel.send(f"<@{player.discord_id}>, type something in the chat in the next {inactive_left_minutes} minutes or you will be removed from the queue due to inactivity.")
                                                    player.was_warned = True
                                                    queue.save_to_file()
                                                except:
                                                    log.exception(
                                                        f"Failed to send inactivity warning to {player.name} in channel {queue.channel_id}.")
                                    elif inactive_duration >= inactive_remove_threshold:
                                        channel = self.get_channel(queue.channel_id)
                                        if channel is not None:
                                            try:
                                                await channel.send(f"{player.name} has been removed from the queue due to inactivity.")
                                                queue.players.remove(player)
                                                queue.save_to_file()
                                            except:
                                                log.exception(f"Failed to remove inactive player {player.name} from channel {queue.channel_id}.")
        except Exception as e:
            log.exception("Error processing inactivity checks...", exc_info=e)

    @tick.before_loop
    async def before_tick(self):
        await self.wait_until_ready()

    @tasks.loop(minutes=5)
    async def fetch_mmr_data(self):
        for fetcher in self.mmr_fetchers.values():
            await fetcher.fetch_mmr()

    @fetch_mmr_data.before_loop
    async def before_fetch_mmr_data(self):
        await self.wait_until_ready()

    async def close(self):
        self.tick.cancel()
        self.fetch_mmr_data.cancel()
        await super().close()

    def get_fc(self, guild_id: int, discord_id: int) -> str | None:
        guild_fc_data = self.fc_database.get(guild_id, {})
        return guild_fc_data.get(discord_id)

    def set_fc(self, guild_id: int, discord_id: int, friend_code: str):
        if guild_id not in self.fc_database:
            self.fc_database[guild_id] = {}
        self.fc_database[guild_id][discord_id] = friend_code
        self.save_fcs(guild_id)

    def load_fcs(self, guild_id: int):
        fc_file = f"data/{guild_id}/friend_codes.pkl"
        if os.path.exists(fc_file):
            with open(fc_file, "rb") as f:
                self.fc_database[guild_id] = pickle.load(f)
        else:
            self.fc_database[guild_id] = {}

    def save_fcs(self, guild_id: int):
        fc_file = f"data/{guild_id}/friend_codes.pkl"
        os.makedirs(os.path.dirname(fc_file), exist_ok=True)
        with open(fc_file, "wb") as f:
            pickle.dump(self.fc_database[guild_id], f)

    async def on_message(self, message: discord.Message, /):
        try:
            queue = self.mogi_queues.get(message.channel.id)
            if queue is not None:
                player = next((p for p in queue.players if p.discord_id == message.author.id), None)
                if player is not None:
                    player.last_active_time = datetime.now()
                    player.was_warned = False
        except:
            log.exception(f"Error processing message in channel {message.channel.id}", exc_info=True)
            pass

        return await super().on_message(message)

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
                self.load_fcs(int(guild_id))
                self.notification_mgr.load_notify_next(int(guild_id))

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
        self.tick.start()
        self.fetch_mmr_data.start()

    async def on_ready(self):
        if self.user:
            print(f"Logged in as {self.user} (ID: {self.user.id})")
        else:
            print("Not logged in as a user. Please check your bot token.")
