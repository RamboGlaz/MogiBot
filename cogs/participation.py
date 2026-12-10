import discord
import asyncio
import random
from discord.ext import commands
from discord import app_commands
from MogiBot import MogiBot
from MogiQueue import MogiQueue, MogiPlayer
from ChannelSettings import ChannelSettings
from utils import has_channel_config, has_queue, pluralize
from datetime import datetime


import logging
log = logging.getLogger(__name__)

background_async_tasks: set[asyncio.Task] = set()
FORMAT_TEAM_SIZES = {"2v2": 2, "3v3": 3, "4v4": 4, "6v6": 6}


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
        return max(self.get_counts()) > num_voters / 2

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

        queue.save_to_file()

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

        text = queue.get_teams_text(channel_settings)
        if text is None:
            text = queue.get_mogilist_text(channel_settings)

        await channel.send(f"## Players\n\n{text}")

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
        queue.save_to_file()

        await interaction.response.send_message(f"{player.name} has joined the mogi -- ({len(queue.players)}/{queue_size} players)")

        if len(queue.players) >= queue_size and not queue.has_filled:
            queue.has_filled = True
            queue.fill_time = datetime.now()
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
        await interaction.response.send_message("This command is not implemented yet.", ephemeral=True)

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

        await interaction.response.send_message(f"``Teams``\n{text}", ephemeral=ephemeral)


async def setup(bot: MogiBot):
    await bot.add_cog(Participation(bot))
