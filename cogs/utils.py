import discord
import random
from discord.ext import commands
from discord import app_commands
from MogiBot import MogiBot

RT_TRACK_LIST = ['rYF', 'MT', 'DC', 'RR',
                 'MG', 'rPG', 'rGV2', 'rSGB',
                 'MH', 'KC', 'LC', 'DKS',
                 'MMM', 'BC', 'rMC', 'rSL',
                 'rDKM', 'rPB', 'rMR', 'DDR',
                 'rDH', 'rWS', 'rBC3', 'MC',
                 'rDKJP', 'WGM', 'rBC', 'CM',
                 'GV', 'TF', 'rMC3', 'rDS']

RT_CUP_LIST = ["Mushroom Cup",
               "Flower Cup",
               "Star Cup",
               "Special Cup",
               "Shell Cup",
               "Banana Cup",
               "Leaf Cup",
               "Lightning Cup"]


def cooldown_factory(interaction: discord.Interaction):
    settings = interaction.client.get_channel_settings(interaction.guild.id, interaction.channel.id)
    if settings is not None:
        bypass_roles = settings.configuration["role"]["administrator"] + settings.configuration["role"]["moderator"]
        if any(role.id in bypass_roles for role in interaction.user.roles):
            return None

    if interaction.user.guild_permissions.administrator or interaction.user.guild_permissions.manage_guild:
        return None

    return app_commands.Cooldown(1, 150 * 60)


class Utils(commands.Cog):
    def __init__(self, bot: MogiBot):
        self.bot = bot

    @app_commands.command(description="Randomize the order for RT 32-track events")
    @app_commands.checks.dynamic_cooldown(cooldown_factory, key=lambda interaction: interaction.channel.id)
    async def randomize_32t(self, interaction: discord.Interaction, cups: bool = False):
        queue = self.bot.get_mogi_queue(interaction)
        has_filled = queue.has_filled if queue else False

        # If the category name is "Squad Queue", then count as it filled (for Lounge, RR Lounge purposes)
        if not has_filled:
            category = interaction.channel.category
            if category and category.name.lower() == "squad queue":
                has_filled = True

        if cups:
            cup_list = RT_CUP_LIST.copy()
            random.shuffle(cup_list)
            text = ""
            for idx, cup in enumerate(cup_list, start=1):
                text += f"``GP{idx}``: {cup}\n"
        else:
            track_list = RT_TRACK_LIST.copy()
            random.shuffle(track_list)
            text = ""
            for i in range(0, len(track_list), 4):
                gp_number = (i // 4) + 1
                text += f"``GP{gp_number}``: {track_list[i]}, {track_list[i + 1]}, {track_list[i + 2]}, {track_list[i + 3]}\n"

        if has_filled:
            try:
                async for message in interaction.channel.pins():
                    if message.author == self.bot.user:
                        await message.unpin()
            except:
                pass

        await interaction.response.send_message(text)

        if has_filled:
            response = await interaction.original_response()
            await response.pin()


async def setup(bot: MogiBot):
    await bot.add_cog(Utils(bot))
