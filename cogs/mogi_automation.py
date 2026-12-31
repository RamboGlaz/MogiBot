import discord
import re
from discord.ext import commands
from MogiBot import MogiBot


import logging
log = logging.getLogger(__name__)

PLAYER_NAME_REGEX = r"^.*[`] (.*) [(].*$"


class MogiStateAutomation(commands.Cog):
    def __init__(self, bot: MogiBot):
        self.bot = bot

    @commands.Cog.listener("on_message")
    async def remove_players_if_main_queue_fills(self, message: discord.Message):
        if not message.author.bot or message.guild.id != 387347467332485122:
            return

        display_name = message.author.display_name
        if "Queue" in display_name:
            lines = message.content.splitlines()
            if len(lines) < 12:
                return

            room_name = lines[0].strip()
            if not room_name.endswith(" - Player List`"):
                return

            players = lines[1:]
            members = []
            for player_line in players:
                match = re.match(PLAYER_NAME_REGEX, player_line)
                if match:
                    player_name = match.group(1)
                    member = discord.utils.get(message.guild.members, display_name=player_name)
                    if member:
                        members.append(member)
                else:
                    log.warning(f"Could not extract player name from line: {player_line}")

            for queue in self.bot.mogi_queues.values():
                async with queue.mutex:
                    if queue.has_filled or not queue.has_started:
                        continue

                    queue_channel = self.bot.get_channel(queue.channel_id)
                    for member in members:
                        queue_player = next((p for p in queue.players if p.discord_id == member.id), None)
                        if queue_player:
                            queue.players.remove(queue_player)
                            queue.save_to_file()
                            await queue_channel.send(f"{queue_player.name} has been removed from the queue because another mogi in {message.channel.mention} ({message.channel.name}) has filled.")

    @commands.Cog.listener("on_member_remove")
    async def remove_players_if_member_leaves(self, member: discord.Member):
        for queue in self.bot.mogi_queues.values():
            async with queue.mutex:
                if queue.has_filled or not queue.has_started:
                    continue

                queue_channel = self.bot.get_channel(queue.channel_id)
                queue_player = next((p for p in queue.players if p.discord_id == member.id), None)
                if queue_player:
                    queue.players.remove(queue_player)
                    queue.save_to_file()
                    await queue_channel.send(f"{queue_player.name} has been removed from the queue because they left the server.")


async def setup(bot: MogiBot):
    await bot.add_cog(MogiStateAutomation(bot))
