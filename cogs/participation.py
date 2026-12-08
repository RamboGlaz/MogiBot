import discord
from discord.ext import commands
from discord import app_commands
from MogiBot import MogiBot
from MogiQueue import MogiQueue, MogiPlayer
from ChannelSettings import ChannelSettings
from utils import has_channel_config, has_queue
from datetime import datetime


class Participation(commands.Cog):
    def __init__(self, bot: MogiBot):
        self.bot = bot

    # This function assumes the queue mutex is already acquired, the queue has started, and the queue is not full (if it's full but still room for subs, the queue is considered not full)
    # If you ever change this code, make sure to take care of concurrency issues, they're mad frustrating for players
    async def can_to_queue(self, interaction: discord.Interaction, queue: MogiQueue, channel_settings: ChannelSettings, host: bool, bag: bool, is_sub: bool):
        if any(player.discord_id == interaction.user.id for player in queue.players):
            player = next(player for player in queue.players if player.discord_id == interaction.user.id)
            player.last_active_time = datetime.now()
            if player.is_host and not host and not bag:
                player.is_host = False
                await interaction.response.send_message("You have been removed from host status.", ephemeral=True)
                return

            await interaction.response.send_message("You are already in the queue.", ephemeral=True)
            return

        queue_size = channel_settings.configuration["num"]["player"]
        count_regular = sum(1 for player in queue.players if not player.is_bagger)
        count_bagger = sum(1 for player in queue.players if player.is_bagger)
        count_host = sum(1 for player in queue.players if player.is_host)

        if not channel_settings.configuration["toggle"]["regular"]:
            await interaction.response.send_message("Players are not allowed to join the queue.", ephemeral=True)
            return

        if channel_settings.configuration["max"]["regular"] != 0 and count_regular >= channel_settings.configuration["max"]["regular"]:
            await interaction.response.send_message("The queue is already full for normal players.", ephemeral=True)
            return

        if bag:
            if not channel_settings.configuration["toggle"]["bagger"]:
                await interaction.response.send_message("Baggers are not allowed to join the queue.", ephemeral=True)
                return

            if channel_settings.configuration["max"]["bagger"] != 0 and count_bagger >= channel_settings.configuration["max"]["bagger"]:
                await interaction.response.send_message("The queue is already full for baggers.", ephemeral=True)
                return

        if host:
            if not channel_settings.configuration["toggle"]["host"]:
                await interaction.response.send_message("Hosts are not allowed to join the queue.", ephemeral=True)
                return

            if channel_settings.configuration["max"]["host"] != 0 and count_host >= channel_settings.configuration["max"]["host"]:
                await interaction.response.send_message("The queue is already full for hosts.", ephemeral=True)
                return

        role_whitelist = channel_settings.configuration["whitelist"]["regular"]
        role_blacklist = channel_settings.configuration["blacklist"]["regular"]

        if len(role_whitelist) > 0 and not any(role.id in role_whitelist for role in interaction.user.roles):
            await interaction.response.send_message("You are not allowed to join the queue. (You need one of the allowed roles)", ephemeral=True)
            return

        if len(role_blacklist) > 0 and any(role.id in role_blacklist for role in interaction.user.roles):
            await interaction.response.send_message("You are not allowed to join the queue. (You have a blacklisted role)", ephemeral=True)
            return

        if bag:
            role_whitelist = channel_settings.configuration["whitelist"]["bagger"]
            role_blacklist = channel_settings.configuration["blacklist"]["bagger"]

            if len(role_whitelist) > 0 and not any(role.id in role_whitelist for role in interaction.user.roles):
                await interaction.response.send_message("You are not allowed to join the queue as a bagger. (You need one of the allowed roles)", ephemeral=True)
                return

            if len(role_blacklist) > 0 and any(role.id in role_blacklist for role in interaction.user.roles):
                await interaction.response.send_message("You are not allowed to join the queue as a bagger. (You have a blacklisted role)", ephemeral=True)
                return

        if host:
            role_whitelist = channel_settings.configuration["whitelist"]["host"]
            role_blacklist = channel_settings.configuration["blacklist"]["host"]

            if len(role_whitelist) > 0 and not any(role.id in role_whitelist for role in interaction.user.roles):
                await interaction.response.send_message("You are not allowed to join the queue as a host. (You need one of the allowed roles)", ephemeral=True)
                return

            if len(role_blacklist) > 0 and any(role.id in role_blacklist for role in interaction.user.roles):
                await interaction.response.send_message("You are not allowed to join the queue as a host. (You have a blacklisted role)", ephemeral=True)
                return

        player: MogiPlayer = MogiPlayer(
            len(queue.players) + 1,
            interaction.user.id,
            interaction.user.display_name,
            datetime.now(),
            datetime.now(),
            None,
            bag,
            host,
            is_sub
        )

        queue.players.append(player)
        await interaction.response.send_message(f"{player.name} has joined the mogi -- ({len(queue.players)}/{queue_size} players)")

        if len(queue.players) >= queue_size and not queue.has_filled:
            queue.has_filled = True
            queue.fill_time = datetime.now()
            # Voting etc...
            pass

    @app_commands.command(description="Join the queue")
    @has_channel_config()
    @has_queue()
    async def c(self, interaction: discord.Interaction):
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)
        if not queue.has_started:
            await interaction.response.send_message("The Mogi queue has not started yet.", ephemeral=True)
            return

        async with queue.mutex:
            queue_size = channel_settings.configuration["num"]["player"]
            num_allowed_subs = channel_settings.configuration["num"]["sub"]
            if len(queue.players) >= queue_size + num_allowed_subs:
                await interaction.response.send_message(f"The Mogi queue is full. ({len(queue.players)}/{queue_size} players)", ephemeral=True)
                return

            if not queue.has_filled:
                if len(queue.players) < queue_size:
                    await self.can_to_queue(interaction, queue, channel_settings, host=False, bag=False, is_sub=False)
                else:  # Should never happen
                    await interaction.response.send_message(f"The Mogi queue is full. Maximum number of players is {queue_size}. (this error should never happen, please contact devs)", ephemeral=True)
                    return
            else:
                if len(queue.players) >= queue_size + num_allowed_subs:
                    await interaction.response.send_message(f"The Mogi queue is full. Maximum number of players is {queue_size} and maximum number of subs is {num_allowed_subs}.", ephemeral=True)
                    return
                elif len(queue.players) >= queue_size:
                    await self.can_to_queue(interaction, queue, channel_settings, host=False, bag=False, is_sub=True)
                    pass  # normal /c command behavior, but the player will be a sub
                else:  # Should never happen
                    await interaction.response.send_message(f"The Mogi queue is not full yet. Maximum number of players is {queue_size}. (this error should never happen, please contact devs)", ephemeral=True)
                    return

    @app_commands.command(description="Join the queue as host")
    @has_channel_config()
    @has_queue()
    async def ch(self, interaction: discord.Interaction):
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)

        async with queue.mutex:
            if not queue.has_started:
                await interaction.response.send_message("The Mogi queue has not started yet.", ephemeral=True)
                return

            if queue.has_filled:
                await interaction.response.send_message("You cannot join as host because the queue already filled.", ephemeral=True)
                return

            already_player = any(player.discord_id == interaction.user.id for player in queue.players)
            if already_player:
                player = next(player for player in queue.players if player.discord_id == interaction.user.id)
                if player.is_host:
                    await interaction.response.send_message("You are already canned as host.", ephemeral=True)
                    return

                player.is_host = True
                player.last_active_time = datetime.now()
                await interaction.response.send_message("You have been changed to host status.", ephemeral=True)
            else:
                queue_size = channel_settings.configuration["num"]["player"]
                num_allowed_subs = channel_settings.configuration["num"]["sub"]
                if len(queue.players) >= queue_size + num_allowed_subs:
                    await interaction.response.send_message(f"The Mogi queue is full. ({len(queue.players)}/{queue_size} players)", ephemeral=True)
                    return

                if len(queue.players) < queue_size:
                    await self.can_to_queue(interaction, queue, channel_settings, host=True, bag=False, is_sub=False)
                else:  # Should never happen
                    await interaction.response.send_message(f"The Mogi queue is full. Maximum number of players is {queue_size}. (this error should never happen, please contact devs)", ephemeral=True)
                    return

    @app_commands.command(description="Join the queue as a bagger")
    @has_channel_config()
    @has_queue()
    async def cb(self, interaction: discord.Interaction):
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)
        if not queue.has_started:
            await interaction.response.send_message("The Mogi queue has not started yet.", ephemeral=True)
            return

        async with queue.mutex:
            queue_size = channel_settings.configuration["num"]["player"]
            num_allowed_subs = channel_settings.configuration["num"]["sub"]
            if len(queue.players) >= queue_size + num_allowed_subs:
                await interaction.response.send_message(f"The Mogi queue is full. ({len(queue.players)}/{queue_size} players)", ephemeral=True)
                return

            if not queue.has_filled:
                if len(queue.players) < queue_size:
                    await self.can_to_queue(interaction, queue, channel_settings, host=False, bag=True, is_sub=False)
                else:  # Should never happen
                    await interaction.response.send_message(f"The Mogi queue is full. Maximum number of players is {queue_size}. (this error should never happen, please contact devs)", ephemeral=True)
                    return
            else:
                if len(queue.players) >= queue_size + num_allowed_subs:
                    await interaction.response.send_message(f"The Mogi queue is full. Maximum number of players is {queue_size} and maximum number of subs is {num_allowed_subs}.", ephemeral=True)
                    return
                elif len(queue.players) >= queue_size:
                    await self.can_to_queue(interaction, queue, channel_settings, host=False, bag=True, is_sub=True)
                    pass  # normal /c command behavior, but the player will be a sub
                else:  # Should never happen
                    await interaction.response.send_message(f"The Mogi queue is not full yet. Maximum number of players is {queue_size}. (this error should never happen, please contact devs)", ephemeral=True)
                    return

    @app_commands.command(description="Drop from the queue")
    @has_channel_config()
    @has_queue()
    async def d(self, interaction: discord.Interaction):
        await interaction.response.send_message("This command is not implemented yet.", ephemeral=True)


async def setup(bot: MogiBot):
    await bot.add_cog(Participation(bot))
