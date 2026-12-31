import discord
import asyncio
import random
import re
from discord.ext import commands
from discord import app_commands
from MogiBot import MogiBot
from MogiQueue import MogiQueue, MogiPlayer
from ChannelSettings import ChannelSettings
from utils import has_channel_config, has_queue, pluralize, pid_to_fc, fc_to_pid
from datetime import datetime


import logging
log = logging.getLogger(__name__)

background_async_tasks: set[asyncio.Task] = set()
FORMAT_TEAM_SIZES = {"2v2": 2, "3v3": 3, "4v4": 4, "6v6": 6}


class CanHostButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="I Can Host", style=discord.ButtonStyle.success)

    async def callback(self, interaction: discord.Interaction):
        await self.view.can_host(interaction)


class CanHostView(discord.ui.View):
    def __init__(self, cog: "Participation", queue: MogiQueue, channel_settings: ChannelSettings, main_lu: list[MogiPlayer]):
        super().__init__(timeout=None)
        self.cog = cog
        self.queue = queue
        self.channel_settings = channel_settings
        self.main_lu = main_lu
        self.add_item(CanHostButton())

    async def can_host(self, interaction: discord.Interaction):
        player = None
        for main_player in self.main_lu:
            if main_player.discord_id == interaction.user.id:
                player = main_player

        if player is None:
            await interaction.response.send_message("Only the players of the main lineup can host.", ephemeral=True)
            return

        blacklist_host_roles = self.channel_settings.configuration["blacklist"]["host"]
        if len(blacklist_host_roles) > 0 and any(role.id in blacklist_host_roles for role in interaction.user.roles):
            await interaction.response.send_message("You are not allowed to host this mogi. (You have a blacklisted role)", ephemeral=True)
            return

        async with self.queue.mutex:
            if self.queue.host is not None:
                await interaction.response.send_message("Someone else is already the host.", ephemeral=True)
                return

            player.is_host = True
            self.queue.host = player
            self.queue.save_to_file()

        players_text, host_view, _ = self.cog.get_players_text(self.queue, self.channel_settings, self.main_lu)
        await interaction.response.edit_message(content=players_text, view=host_view)


class SetFCModal(discord.ui.Modal, title="Set Friend Code"):
    friend_code = discord.ui.TextInput(
        label="Friend Code",
        placeholder="XXXX-XXXX-XXXX",
        required=True,
        max_length=14,
        min_length=14
    )

    def __init__(self, view: "SetFCView"):
        super().__init__()
        self.set_fc_view = view

    async def on_submit(self, interaction: discord.Interaction):
        bot: MogiBot = interaction.client
        if not re.match(r"^\d{4}-\d{4}-\d{4}$", self.friend_code.value):
            await interaction.response.send_message("Invalid Friend Code format. Please use the format: `XXXX-XXXX-XXXX`.", ephemeral=True)
            return

        pid = fc_to_pid(self.friend_code.value)
        fc = pid_to_fc(pid)

        if fc != self.friend_code.value:
            await interaction.response.send_message("The provided Friend Code is not a valid Mario Kart Wii Friend Code. Please check and try again.", ephemeral=True)
            return

        bot.set_fc(interaction.guild.id, interaction.user.id, self.friend_code.value)

        view = self.set_fc_view
        view.player.fc = self.friend_code.value
        view.queue.save_to_file()

        players_text, host_view, _ = view.cog.get_players_text(view.queue, view.channel_settings, view.main_lu)
        await interaction.response.edit_message(content=players_text, view=host_view)
        await interaction.followup.send(f"Your Friend Code has been registered as **{self.friend_code.value}**", ephemeral=True)


class SetFCButton(discord.ui.Button):
    def __init__(self, label: str, custom_id: str, player: MogiPlayer):
        super().__init__(label=label, custom_id=custom_id, style=discord.ButtonStyle.primary)
        self.player = player

    async def callback(self, interaction: discord.Interaction):
        if self.player.discord_id != interaction.user.id:
            await interaction.response.send_message("Only the declared host can set their Friend Code.", ephemeral=True)
            return

        await interaction.response.send_modal(SetFCModal(self.view))


class SetFCView(discord.ui.View):
    def __init__(self, cog: commands.Cog, queue: MogiQueue, channel_settings: ChannelSettings, main_lu: list[MogiPlayer], player: MogiPlayer):
        super().__init__(timeout=None)
        self.cog = cog
        self.queue = queue
        self.channel_settings = channel_settings
        self.main_lu = main_lu
        self.player = player
        self.add_item(SetFCButton("Set Friend Code", "set_fc_button", player))


class PollButton(discord.ui.Button):
    def __init__(self, index: int, option: str):
        super().__init__(label=f"{option[:75]} (0)", style=discord.ButtonStyle.secondary)
        self.index = index

    async def callback(self, interaction: discord.Interaction):
        await self.view.vote(interaction, self.index)


class PollView(discord.ui.View):
    def __init__(self, title: str, options: list[str], voter_names: dict[int, str]):
        super().__init__(timeout=None)
        self.title = title
        self.poll_options = options
        self.voter_names = voter_names
        self.votes: dict[int, int] = {}
        self.winner: str | None = None

        for index, option in enumerate(options):
            self.add_item(PollButton(index, option))

    def get_counts(self) -> list[int]:
        counts = [0] * len(self.poll_options)
        for index in self.votes.values():
            counts[index] += 1
        return counts

    def is_over(self) -> bool:
        num_voters = len(self.voter_names)
        if len(self.votes) == num_voters:
            return True
        return max(self.get_counts()) >= num_voters / 2

    def pick_winner(self) -> str:
        counts = self.get_counts()
        best = [index for index, count in enumerate(counts) if count == max(counts)]
        return self.poll_options[random.choice(best)]  # ties are broken randomly

    def get_text(self) -> str | None:
        return f"Vote for: **{self.title}**\n" if self.title != "" else None

    def update_buttons(self):
        counts = self.get_counts()
        for index, button in enumerate(self.children):
            button.label = f"{self.poll_options[index][:75]} ({counts[index]})"

    async def vote(self, interaction: discord.Interaction, index: int):
        if interaction.user.id not in self.voter_names:
            await interaction.response.send_message("Only the players of the main lineup can vote.", ephemeral=True)
            return

        self.votes[interaction.user.id] = index

        self.update_buttons()
        await interaction.response.edit_message(view=self)

        if self.is_over():
            self.stop()


def run_in_background(func):
    task = asyncio.create_task(func)
    background_async_tasks.add(task)

    def done(t: asyncio.Task):
        background_async_tasks.discard(t)
        if not t.cancelled() and t.exception():
            log.error("Background task failed:", exc_info=t.exception())

    task.add_done_callback(done)


class Participation(commands.Cog):
    def __init__(self, bot: MogiBot):
        self.bot = bot

    async def start_and_poll(self, channel: discord.abc.Messageable, queue: MogiQueue, channel_settings: ChannelSettings):
        mentions = ""
        for player in queue.players:
            mentions += f"<@{player.discord_id}> "

        main_lu = [player for player in queue.players if not player.is_sub]
        expected_num_players = channel_settings.configuration["num"]["player"]
        await channel.send(f"{mentions}\nThe mogi has filled and there are {expected_num_players} players in the mogi.\nType `/l` to see the player list.")

        voting = channel_settings.configuration["voting"]
        voting_minutes = channel_settings.configuration["timer"]["voting"]
        anonymous = channel_settings.configuration["toggle"]["anonymous_voting"]

        voter_names = {}
        for player in main_lu:
            voter_names[player.discord_id] = player.name

        # No option -> None
        # 1 option -> that option
        # 2 or more options -> poll
        results: dict[int, str | None] = {1: None, 2: None, 3: None}
        polls: dict[int, tuple[PollView, discord.Message]] = {}
        for slot in (1, 2, 3):
            options = voting[f"voting{slot}"]
            if len(options) == 1:
                results[slot] = options[0]
            elif len(options) >= 2 and voting_minutes > 0:
                if len(polls) == 0:
                    await channel.send(f"Vote in the {pluralize(len(polls), 'poll')} below, you have **{voting_minutes} {pluralize(voting_minutes, 'minute')}**.")

                view = PollView(voting[f"voting{slot}_title"], options, voter_names)
                message = await channel.send(view.get_text(), view=view)
                polls[slot] = (view, message)

        await asyncio.gather(*[self.finish_poll(view, message, voting_minutes * 60) for view, message in polls.values()])
        for slot, (view, message) in polls.items():
            results[slot] = view.winner

        if self.bot.mogi_queues.get(queue.channel_id) is not queue:
            for _, (_, message) in polls.items():
                await message.delete()
            return

        for _, (_, message) in polls.items():
            await message.delete()

        # FFA and None have no teams
        chosen_format = results[1]
        if channel_settings.configuration["toggle"]["voting1_decides_format"] and chosen_format is not None:
            success_teams = await self.randomize_teams(queue, channel_settings, chosen_format)
            if not success_teams:
                await channel.send(f"Teams could not be randomized because the number of players is not divisible by the team size for format: {chosen_format}")
        else:
            queue.teams = [[player] for player in main_lu]

        queue.sort_teams_by_average_rating()
        queue.save_to_file()

        if len(polls) > 0:
            msg = "## Voting results\n\n"
            for slot in polls:
                poll, _ = polls[slot]
                msg += f"**{voting[f'voting{slot}_title']}: {results[slot]}**\n"
                for index, option in enumerate(voting[f"voting{slot}"]):
                    count = poll.get_counts()[index]
                    option_name = f"``{index + 1}.`` {option}"
                    if poll.winner is not None and poll.winner == option:
                        option_name = f"``{index + 1}.`` **{option}**"

                    if anonymous:
                        msg += f"{option_name}: {count}\n"
                    else:
                        voters = [voter_names[voter_id] for voter_id, vote_index in poll.votes.items() if vote_index == index]
                        msg += f"{option_name}: {count}"
                        if len(voters) > 0:
                            msg += f" ({', '.join(voters)})"
                        msg += "\n"

                msg += "\n"

            await channel.send(msg)

        players_text, host_view, host_player = self.get_players_text(queue, channel_settings, main_lu)
        queue.host = host_player

        await channel.send(players_text, view=host_view)

    def get_players_text(self, queue: MogiQueue, channel_settings: ChannelSettings, main_lu: list[MogiPlayer]) -> tuple[str, discord.ui.View, MogiPlayer]:
        lu_text = queue.get_teams_text(channel_settings)
        if lu_text is None:
            lu_text = queue.get_mogilist_text(channel_settings, main_lu=True, sort=True)

        possible_hosts = [player for player in main_lu if player.is_host]
        random.shuffle(possible_hosts)
        chosen_host = possible_hosts[0] if len(possible_hosts) > 0 else None
        host_view: discord.ui.View = None
        host_text = ""
        if len(possible_hosts) > 0:
            host_text = f"**{pluralize(len(possible_hosts), "Host")}:** "
            texts = []
            for idx, host in enumerate(possible_hosts, start=1):
                text = f"`{idx}.` {host.name}"
                if idx == 1 and host.fc is not None:
                    text += f" - **{host.fc}**"

                texts.append(text)

            host_text += ", ".join(texts)
        else:
            mentions = ""
            for player in main_lu:
                mentions += f"<@{player.discord_id}> "
            host_text = f"{mentions}\nNo one has canned as host, please click the `I Can Host` button if you are able to host this mogi."
            host_view = CanHostView(self, queue, channel_settings, main_lu)

        if chosen_host is not None and chosen_host.fc is None:
            host_text += f"\n<@{chosen_host.discord_id}> is the host but needs to set their FC."
            host_view = SetFCView(self, queue, channel_settings, main_lu, chosen_host)

        return f"## Players\n\n{lu_text}\n{host_text}", host_view, chosen_host

    async def finish_poll(self, view: PollView, message: discord.Message, seconds: float):
        timer = asyncio.get_running_loop().call_later(seconds, view.stop)
        await view.wait()
        timer.cancel()

        view.winner = view.pick_winner()
        for button in view.children:
            button.disabled = True

        await message.edit(view=view)

    async def randomize_teams(self, queue: MogiQueue, channel_settings: ChannelSettings, format_name: str) -> bool:
        main_lu = [player for player in queue.players if not player.is_sub]
        if format_name is None or format_name == "FFA":
            queue.teams = [[player] for player in main_lu]
            return True

        team_size = FORMAT_TEAM_SIZES.get(format_name, None)
        if team_size is None:
            queue.teams = [[player] for player in main_lu]
            return False

        if len(main_lu) % team_size != 0:
            queue.teams = [[player] for player in main_lu]
            return False

        random.shuffle(main_lu)
        teams = []
        for i in range(0, len(main_lu), team_size):
            teams.append(main_lu[i:i + team_size])

        queue.teams = teams
        queue.format = format_name
        return True

    # This function assumes the queue mutex is already acquired, the queue has started, and the queue is not full (if it's full but still room for subs, the queue is considered not full)
    # If you ever change this code, make sure to take care of concurrency issues, they're mad frustrating for players
    async def can_to_queue(self, interaction: discord.Interaction, queue: MogiQueue, channel_settings: ChannelSettings, host: bool, bag: bool, is_sub: bool):
        if any(player.discord_id == interaction.user.id for player in queue.players):
            player = next(player for player in queue.players if player.discord_id == interaction.user.id)
            player.last_active_time = datetime.now()
            if player.is_host and not host and not bag:
                if queue.has_filled:
                    await interaction.response.send_message("You cannot change your host status after the mogi has filled.", ephemeral=True)
                    return

                player.is_host = False
                queue.save_to_file()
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

        if channel_settings.configuration["max"]["regular"] != 0 and count_regular >= channel_settings.configuration["max"]["regular"] and not bag:
            await interaction.response.send_message("The queue is already full for normal players.", ephemeral=True)
            return

        if bag:
            if not channel_settings.configuration["toggle"]["bagger"]:
                await interaction.response.send_message("Baggers are not allowed to join the queue.", ephemeral=True)
                return

            if channel_settings.configuration["max"]["bagger"] != 0 and count_bagger >= channel_settings.configuration["max"]["bagger"] and not is_sub:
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
            self.bot.get_fc(interaction.guild.id, interaction.user.id),
            False,
            await self.bot.get_rating(channel_settings.configuration["rating"]["source"], interaction.user.display_name),
            bag,
            host,
            is_sub
        )

        queue.players.append(player)
        queue.save_to_file()

        queue_has_just_filled = False
        if len(queue.players) >= queue_size and not queue.has_filled:
            queue_has_just_filled = True
            queue.has_filled = True
            queue.fill_time = datetime.now()

            main_lu = [player for player in queue.players if not player.is_sub]
            players_to_remove: dict[int, list[MogiPlayer]] = {}  # Key: channel_id, Value: player to remove

            for other_queue in self.bot.mogi_queues.values():
                if (other_queue.channel_id == queue.channel_id) or other_queue.has_filled or not other_queue.has_started:
                    continue

                if other_queue.guild_id != queue.guild_id:
                    continue

                for main_player in main_lu:
                    if any(player.discord_id == main_player.discord_id for player in other_queue.players):
                        if other_queue.channel_id not in players_to_remove:
                            players_to_remove[other_queue.channel_id] = []
                        players_to_remove[other_queue.channel_id].append(main_player)

            for other_channel_id, players in players_to_remove.items():
                other_queue = self.bot.mogi_queues.get(other_channel_id)
                if other_queue is None:
                    continue

                async with other_queue.mutex:
                    other_players_copy = other_queue.players.copy()
                    for player in players:
                        other_players_copy = [p for p in other_players_copy if p.discord_id != player.discord_id]
                    other_queue.players = other_players_copy
                    other_queue.save_to_file()

                    current_channel = interaction.channel
                    other_channel = self.bot.get_channel(other_channel_id)
                    if other_channel is not None:
                        player_names = ", ".join(player.name for player in players)
                        await other_channel.send(f"{player_names} {pluralize(len(players), 'has', 'have')} been removed from the queue because another mogi in {current_channel.mention} ({current_channel.name}) has filled.")

        await interaction.response.send_message(f"{interaction.user.display_name} has joined the mogi -- ({len(queue.players)}/{queue_size} players)\nYou can `/d` in 15 seconds")

        is_half_lu = len(queue.players) == queue_size // 2
        is_plus_one = len(queue.players) == queue_size - 1
        last_ping_time_minutes = (datetime.now() - queue.last_ping_time).total_seconds() / 60 if queue.last_ping_time else None
        if (is_half_lu or is_plus_one) and not queue.has_filled and (last_ping_time_minutes is None or last_ping_time_minutes >= 5):
            ping_text = queue.get_ping_text(channel_settings)
            queue.last_ping_time = datetime.now()
            await interaction.channel.send(ping_text)

        if queue_has_just_filled:
            run_in_background(self.start_and_poll(interaction.channel, queue, channel_settings))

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
            queue.save_to_file()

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

            queue.save_to_file()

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

            queue.save_to_file()

    @app_commands.command(description="Drop from the queue")
    @has_channel_config()
    @has_queue()
    async def d(self, interaction: discord.Interaction):
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)
        if not queue.has_started:
            await interaction.response.send_message("The Mogi queue has not started yet.", ephemeral=True)
            return

        async with queue.mutex:
            player = next((player for player in queue.players if player.discord_id == interaction.user.id), None)
            if player is None:
                await interaction.response.send_message("You are not in the queue.", ephemeral=True)
                return

            if (datetime.now() - player.join_time).total_seconds() < 15:
                await interaction.response.send_message("You cannot drop from the queue within 15 seconds of joining.", ephemeral=True)
                return

            if queue.has_filled and not player.is_sub:
                await interaction.response.send_message("You cannot drop after the mogi has filled.", ephemeral=True)
                return

            queue.players.remove(player)
            queue.save_to_file()

            queue_size = channel_settings.configuration["num"]["player"]
            await interaction.response.send_message(f"{player.name} has dropped from the mogi -- ({len(queue.players)}/{queue_size} players)")

    @app_commands.command(description="Drop from all non-full queues")
    @app_commands.checks.cooldown(1, 15, key=lambda i: (i.guild_id, i.user.id))
    async def da(self, interaction: discord.Interaction):
        queues_dropped_from = []
        for queue in self.bot.mogi_queues.values():
            async with queue.mutex:
                if not queue.has_started or queue.has_filled:
                    continue

                player = next((player for player in queue.players if player.discord_id == interaction.user.id), None)
                if player is not None:
                    queue.players.remove(player)
                    queue.save_to_file()
                    queues_dropped_from.append(queue)

        if len(queues_dropped_from) == 0:
            await interaction.response.send_message("You are not in any droppable queues.", ephemeral=True)
        else:
            await interaction.response.send_message(f"You have dropped from {len(queues_dropped_from)} {pluralize(len(queues_dropped_from), 'queue', 'queues')}.")
            for queue in queues_dropped_from:
                channel = self.bot.get_channel(queue.channel_id)
                channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, queue.channel_id)
                queue_size = channel_settings.configuration["num"]["player"]
                if channel is not None:
                    await channel.send(f"{interaction.user.display_name} has dropped from the mogi -- ({len(queue.players)}/{queue_size} players)")

    @app_commands.command(description="Remove a player from the queue (moderator+ only)")
    @has_channel_config()
    @has_queue()
    async def remove(self, interaction: discord.Interaction, member: discord.Member):
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)

        if not channel_settings.is_at_least_moderator(interaction.user):
            await interaction.response.send_message("You do not have permission to remove players from the queue.", ephemeral=True)
            return

        async with queue.mutex:
            player = next((player for player in queue.players if player.discord_id == member.id), None)
            if player is None:
                await interaction.response.send_message(f"{member.display_name} is not in the queue.", ephemeral=True)
                return

            if (not queue.has_started or queue.has_filled) and not player.is_sub:
                await interaction.response.send_message(f"You cannot remove players from the queue after it has started or filled.", ephemeral=True)
                return

            queue.players.remove(player)
            queue.save_to_file()

            queue_size = channel_settings.configuration["num"]["player"]
            await interaction.response.send_message(f"{player.name} has been removed from the mogi by staff -- ({len(queue.players)}/{queue_size} players)")

    @app_commands.command(description="List the players in the queue")
    @has_channel_config()
    @has_queue()
    async def l(self, interaction: discord.Interaction):
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)

        ephemeral = True
        async with queue.mutex:
            if not queue.players:
                await interaction.response.send_message("No players in the queue yet.", ephemeral=True)
                return

            text = queue.get_mogilist_text(channel_settings)
            if queue.last_public_list_time is None or (datetime.now() - queue.last_public_list_time).total_seconds() >= 15:
                ephemeral = False
                queue.last_public_list_time = datetime.now()
                queue.save_to_file()

        await interaction.response.send_message(f"``Mogi List``\n{text}", ephemeral=ephemeral)

    @app_commands.command(description="List the teams in the current mogi")
    @has_channel_config()
    @has_queue()
    async def teams(self, interaction: discord.Interaction):
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)

        if not queue.has_filled:
            await interaction.response.send_message("The Mogi queue has not filled yet.", ephemeral=True)
            return

        if not queue.teams:
            await interaction.response.send_message("The Mogi queue has no teams yet.", ephemeral=True)
            return

        if queue.teams and not queue.format:
            await interaction.response.send_message("There are no teams in the current format.", ephemeral=True)
            return

        text = queue.get_teams_text(channel_settings)
        if text is None:
            await interaction.response.send_message("The Mogi queue has no teams yet.", ephemeral=True)
            return

        ephemeral = True
        async with queue.mutex:
            if queue.last_public_list_time is None or (datetime.now() - queue.last_public_list_time).total_seconds() >= 15:
                ephemeral = False
                queue.last_public_list_time = datetime.now()
                queue.save_to_file()

        await interaction.response.send_message(text, ephemeral=ephemeral)

    @app_commands.command(description="Send a message to the players")
    @has_channel_config()
    @has_queue()
    async def notify(self, interaction: discord.Interaction, message: str):
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)
        channel_settings: ChannelSettings = self.bot.get_channel_settings(interaction.guild.id, interaction.channel.id)

        if not queue.has_started:
            await interaction.response.send_message("The Mogi queue has not started yet.", ephemeral=True)
            return

        if not channel_settings.is_at_least_moderator(interaction.user):
            await interaction.response.send_message("You do not have permission to notify the players.", ephemeral=True)
            return

        mentions = ""
        for player in queue.players:
            mentions += f"<@{player.discord_id}> "

        await interaction.response.send_message(f"{mentions}\n{message}")

    @app_commands.command(description="[DEBUG] Act like another user did /c")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    @has_channel_config()
    @has_queue()
    async def debug_force_c(self, interaction: discord.Interaction, member: discord.Member):
        interaction.user = member
        await self.c.callback(self, interaction=interaction)

    @app_commands.command(description="[DEBUG] Act like another user did /cb")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    @has_channel_config()
    @has_queue()
    async def debug_force_cb(self, interaction: discord.Interaction, member: discord.Member):
        interaction.user = member
        await self.cb.callback(self, interaction=interaction)

    @app_commands.command(description="[DEBUG] Act like another user did /ch")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    @has_channel_config()
    @has_queue()
    async def debug_force_ch(self, interaction: discord.Interaction, member: discord.Member):
        interaction.user = member
        await self.ch.callback(self, interaction=interaction)

    @app_commands.command(description="Get the host FC of the current mogi")
    @app_commands.checks.cooldown(1, 180.0, key=lambda interaction: (interaction.channel.id, interaction.user.id))
    @has_channel_config()
    @has_queue()
    async def host(self, interaction: discord.Interaction):
        queue: MogiQueue = self.bot.get_mogi_queue(interaction)

        if not queue.has_started:
            await interaction.response.send_message("The Mogi queue has not started yet.", ephemeral=True)
            return

        if not queue.has_filled:
            await interaction.response.send_message("The Mogi queue has not filled yet.", ephemeral=True)
            return

        if not queue.host:
            await interaction.response.send_message("There is no host in the current mogi.")
            return

        if not queue.host.fc:
            await interaction.response.send_message("The host has not set their FC.")
            return

        await interaction.response.send_message(f"Host: {queue.host.name} - **{queue.host.fc}**")


async def setup(bot: MogiBot):
    await bot.add_cog(Participation(bot))
