import discord
from discord.ext import commands
from discord import app_commands
from MogiBot import MogiBot
from utils import fc_to_pid, pid_to_fc
import re


class SetFCModal(discord.ui.Modal, title="Set Friend Code"):
    friend_code = discord.ui.TextInput(
        label="Friend Code",
        placeholder="XXXX-XXXX-XXXX",
        required=True,
        max_length=14,
        min_length=14
    )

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
        await interaction.response.send_message(f"Your Friend Code has been registered as {self.friend_code.value}.", ephemeral=True)


class SetFCButton(discord.ui.Button):
    def __init__(self, label: str, custom_id: str):
        super().__init__(label=label, custom_id=custom_id, style=discord.ButtonStyle.primary)

    async def callback(self, interaction: discord.Interaction):
        bot: MogiBot = interaction.client
        await interaction.response.send_modal(SetFCModal())


class SetFCView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(SetFCButton("Set Friend Code", "set_fc_button"))


class Database(commands.Cog):
    def __init__(self, bot: MogiBot):
        self.bot = bot

    @app_commands.command(description="Get a user's registered Friend Code")
    async def fc(self, interaction: discord.Interaction, member: discord.Member = None):
        if member is None:
            member = interaction.user

        fc = self.bot.get_fc(interaction.guild.id, member.id)
        if fc:
            await interaction.response.send_message(f"{member.display_name}'s Friend Code: **{fc}**", allowed_mentions=discord.AllowedMentions.none())
        else:
            if interaction.user.id == member.id:
                await interaction.response.send_message("You don't have a registered Friend Code.", ephemeral=True, view=SetFCView())
            else:
                await interaction.response.send_message(f"{member.mention} doesn't have a registered Friend Code.", ephemeral=True)

    @app_commands.command(description="Register your Friend Code")
    async def setfc(self, interaction: discord.Interaction, friend_code: str):
        if not re.match(r"^\d{4}-\d{4}-\d{4}$", friend_code):
            await interaction.response.send_message("Invalid Friend Code format. Please use the format: `XXXX-XXXX-XXXX`.")
            return

        pid = fc_to_pid(friend_code)
        fc = pid_to_fc(pid)

        if fc != friend_code:
            await interaction.response.send_message("The provided Friend Code is not a valid Mario Kart Wii Friend Code. Please check and try again.")
            return

        self.bot.set_fc(interaction.guild.id, interaction.user.id, friend_code)
        await interaction.response.send_message(f"Your Friend Code has been registered as **{friend_code}**.", ephemeral=True)

    async def cog_load(self):
        self.bot.add_view(SetFCView())


async def setup(bot: MogiBot):
    await bot.add_cog(Database(bot))
