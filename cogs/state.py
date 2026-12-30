import discord
from discord.ext import commands
from discord import app_commands
from MogiBot import MogiBot
from MogiQueue import MogiQueue
from ChannelSettings import ChannelSettings
from GuildSettings import GuildSettings
from utils import has_channel_config, has_queue, has_config
from datetime import datetime

import logging
log = logging.getLogger(__name__)


class JoinButton(discord.ui.Button):
    def __init__(self, label: str, custom_id: str, cog_command: str):
        super().__init__(label=label, custom_id=custom_id, style=discord.ButtonStyle.primary)
        self.cog_command = cog_command

    async def callback(self, interaction: discord.Interaction):
        bot: MogiBot = interaction.client
        participation = bot.get_cog("Participation")
        if participation is None or bot.get_channel_settings(interaction.guild.id, interaction.channel.id) is None or bot.get_mogi_queue(interaction) is None:
            await interaction.response.send_message("This button is not available right now.", ephemeral=True)
            return

        command = getattr(participation, self.cog_command)
        await command.callback(participation, interaction)


class JoinQueueView(discord.ui.View):
    def __init__(self, channel_settings: ChannelSettings | None = None):
        super().__init__(timeout=None)
        toggle = {} if channel_settings is None else channel_settings.configuration["toggle"]

        if toggle.get("regular", True):
            self.add_item(JoinButton("Can", "mogi:c", "c"))
        if toggle.get("host", True):
            self.add_item(JoinButton("Can host", "mogi:ch", "ch"))
        if toggle.get("bagger", False):
            self.add_item(JoinButton("Can bag", "mogi:cb", "cb"))


class State(commands.Cog):
    def __init__(self, bot: MogiBot):
        self.bot = bot

    @app_commands.command(description="Start a Mogi queue")
    @has_channel_config()
    async def start(self, interaction: discord.Interaction):
        queue: MogiQueue | None = self.bot.get_mogi_queue(interaction)
        if queue is not None and (queue.has_started or queue.has_filled):
            await interaction.response.send_message("A Mogi queue has already started in this channel.", ephemeral=True)
            return
        else:
            channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
            if not channel_settings.is_allowed_to_start(interaction.user):
                await interaction.response.send_message("You do not have permission to start a Mogi queue.", ephemeral=True)
                return

            queue = MogiQueue(interaction.guild.id, interaction.channel.id)
            queue.has_started = True
            queue.start_time = datetime.now()

            queue.save_to_file()

            list_notify = self.bot.notification_mgr.get_notify_next(interaction.guild.id, interaction.channel.id)
            self.bot.notification_mgr.clear_notify_next(interaction.guild.id, interaction.channel.id)
            self.bot.mogi_queues[interaction.channel.id] = queue
            await interaction.response.send_message(f"{interaction.user.display_name} has started a mogi -- type `/c`, `/ch`, `/d` or `/l`! (**{queue.format_expected_room_size(channel_settings)}**)", view=JoinQueueView(channel_settings))
            if list_notify:
                mentions_list = [f"<@{player.discord_id}>" for player in list_notify]
                await interaction.followup.send(f"{", ".join(mentions_list)} -- a new Mogi queue has started!")

    @app_commands.command(description="End a Mogi queue")
    @has_channel_config()
    @has_queue()
    async def end(self, interaction: discord.Interaction):
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)

        if not queue.has_started:
            await interaction.response.send_message("The Mogi queue has not started yet.", ephemeral=True)
            return

        can_end = False
        if channel_settings.is_allowed_to_end(interaction.user):
            can_end = True
        else:
            # Check time since last filled
            is_inside_lu = any(player.discord_id == interaction.user.id and not player.is_sub for player in queue.players)
            if queue.has_filled:
                minutes_since_filled = (datetime.now() - queue.fill_time).total_seconds() / 60
                if is_inside_lu and minutes_since_filled >= channel_settings.configuration["timer"]["minimum_inside_lu_end_delay"]:
                    can_end = True
                elif not is_inside_lu and minutes_since_filled >= channel_settings.configuration["timer"]["minimum_outside_lu_end_delay"]:
                    can_end = True

        if can_end:
            queue = MogiQueue(interaction.guild.id, interaction.channel.id)
            self.bot.mogi_queues[interaction.channel.id] = queue
            queue.save_to_file()
            await interaction.response.send_message(f"{interaction.user.display_name} has ended the mogi")
        else:
            await interaction.response.send_message("You do not have permission to end the Mogi queue.", ephemeral=True)

    @app_commands.command(description="Ping @here to fill the next Mogi queue")
    @app_commands.checks.cooldown(1, 300, key=lambda interaction: interaction.channel.id)
    @has_channel_config()
    @has_queue()
    async def ping(self, interaction: discord.Interaction):
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
        if not channel_settings.is_at_least_moderator(interaction.user):
            await interaction.response.send_message("You do not have permission to ping @here.", ephemeral=True)
            return

        queue: MogiQueue = self.bot.get_mogi_queue(interaction)
        if not queue.has_started:
            await interaction.response.send_message("The Mogi queue has not started yet.", ephemeral=True)
            return

        if queue.has_filled:
            await interaction.response.send_message("The Mogi queue has already filled. Ping manually if needed.", ephemeral=True)
            return

        last_time_pinged_minutes = (datetime.now() - queue.last_ping_time).total_seconds() / 60 if queue.last_ping_time else None
        if last_time_pinged_minutes is not None and last_time_pinged_minutes < 5:
            await interaction.response.send_message(f"You can only ping @here once every 5 minutes. Please wait {5 - last_time_pinged_minutes:.0f} more minutes.", ephemeral=True)
            return

        queue.last_ping_time = datetime.now()
        queue.save_to_file()

        await interaction.response.defer(ephemeral=True)
        await interaction.channel.send(queue.get_ping_text(channel_settings))
        await interaction.delete_original_response()

    @app_commands.command(description="End/Start/Next Mogi queue")
    @has_channel_config()
    @has_queue()
    async def esn(self, interaction: discord.Interaction):
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)

        if not queue.has_started:
            await interaction.response.send_message("The Mogi queue has not started yet.", ephemeral=True)
            return

        can_end = channel_settings.is_allowed_to_end(interaction.user)
        if not can_end and queue.has_filled:
            is_inside_lu = any(player.discord_id == interaction.user.id and not player.is_sub for player in queue.players)
            minutes_since_filled = (datetime.now() - queue.fill_time).total_seconds() / 60
            minutes_inside_lu_end_delay = channel_settings.configuration["timer"]["minimum_inside_lu_end_delay"]
            minutes_outside_lu_end_delay = channel_settings.configuration["timer"]["minimum_outside_lu_end_delay"]
            if is_inside_lu and minutes_since_filled >= minutes_inside_lu_end_delay:
                can_end = True
            elif minutes_since_filled >= minutes_outside_lu_end_delay:
                can_end = True
            else:
                remaining_time = minutes_inside_lu_end_delay - minutes_since_filled if is_inside_lu else minutes_outside_lu_end_delay - minutes_since_filled
                log.error(
                    f"User {interaction.user.display_name} tried to end the Mogi queue but does not have permission. Remaining time: {remaining_time:.2f} minutes.")

        if not can_end:
            await interaction.response.send_message("You do not have permission to end the Mogi queue.", ephemeral=True)
            return

        new_queue = MogiQueue(interaction.guild.id, interaction.channel.id)
        new_queue.has_started = True
        new_queue.start_time = datetime.now()
        new_queue.last_ping_time = datetime.now()
        self.bot.mogi_queues[interaction.channel.id] = new_queue

        new_queue.save_to_file()

        list_notify = self.bot.notification_mgr.get_notify_next(interaction.guild.id, interaction.channel.id)
        self.bot.notification_mgr.clear_notify_next(interaction.guild.id, interaction.channel.id)

        await interaction.response.send_message(f"{interaction.user.display_name} has ended the previous mogi and started a new one -- type `/c`, `/ch`, `/d` or `/l`! (**{new_queue.format_expected_room_size(channel_settings)}**)", view=JoinQueueView(channel_settings))
        await interaction.channel.send(new_queue.get_ping_text(channel_settings))

        if list_notify:
            mentions_list = [f"<@{player.discord_id}>" for player in list_notify]
            await interaction.followup.send(f"{', '.join(mentions_list)} -- a new Mogi queue has started!")

    @app_commands.command(description="Get the list of active and full mogis in the server")
    @has_config()
    async def mllu(self, interaction: discord.Interaction):
        bot: MogiBot = interaction.client
        settings: GuildSettings = bot.get_guild_settings(interaction.guild.id)
        text = await bot.get_ml_mllu_text(settings, show_lineup=True)
        await interaction.response.send_message(text, ephemeral=True)

    @app_commands.command(description="Notify me when the next Mogi queue starts")
    @has_channel_config()
    @has_queue()
    async def notifyme(self, interaction: discord.Interaction):
        bot: MogiBot = interaction.client
        already_registered = bot.notification_mgr.do_notify_next(interaction.guild.id, interaction.channel.id, interaction.user)
        if not already_registered:
            await interaction.response.send_message(f"{interaction.user.display_name} will be notified when the next Mogi queue starts.")
        else:
            await interaction.response.send_message(f"You are already registered to be notified when the next Mogi queue starts.", ephemeral=True)

    @app_commands.command(description="Do not notify me when the next Mogi queue starts")
    @has_channel_config()
    @has_queue()
    async def unnotifyme(self, interaction: discord.Interaction):
        bot: MogiBot = interaction.client
        already_registered = bot.notification_mgr.do_unnotify_next(interaction.guild.id, interaction.channel.id, interaction.user)
        if already_registered:
            await interaction.response.send_message(f"{interaction.user.display_name} will **not** be notified when the next Mogi queue starts.")
        else:
            await interaction.response.send_message(f"You are not registered to be notified when the next Mogi queue starts.", ephemeral=True)

    @app_commands.command(description="List the users who will be notified when the next Mogi queue starts")
    @has_channel_config()
    @has_queue()
    async def listnotifyme(self, interaction: discord.Interaction):
        bot: MogiBot = interaction.client
        notify_list = bot.notification_mgr.get_notify_next(interaction.guild.id, interaction.channel.id)
        if notify_list:
            name_list = [player.name for player in notify_list]

            await interaction.response.send_message(f"The following users will be notified when the next Mogi queue starts: {", ".join(name_list)}")
        else:
            await interaction.response.send_message("No users are registered to be notified when the next Mogi queue starts.", ephemeral=True)

    async def cog_load(self):
        self.bot.add_view(JoinQueueView())


async def setup(bot: MogiBot):
    await bot.add_cog(State(bot))
