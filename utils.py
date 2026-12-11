import discord
import hashlib
from discord import app_commands


class MissingPermissions(app_commands.CheckFailure):
    """User has none of the roles configured for this command."""


class MissingConfig(app_commands.CheckFailure):
    """Server has no configuration file."""


def has_admin_config_role():
    async def predicate(interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage()

        perms = interaction.permissions
        if perms.administrator or perms.manage_guild:
            return True

        bot = interaction.client  # type: ignore
        if interaction.guild.id not in bot.guild_settings:
            raise MissingPermissions(
                "This server has not been configured yet. You must have `Administrator` or `Manage Server` permissions to use this command.\nDo `/guildconfig generate` to set the bot up for this server.")

        admin_roles: list[int] = bot.guild_settings[interaction.guild.id].configuration["role"]["administrator"]
        if any(role.id in admin_roles for role in interaction.user.roles):  # type: ignore
            return True

        raise MissingPermissions("You don't have a role that's allowed to use this.")

    return app_commands.check(predicate)


def has_mod_config_role():
    async def predicate(interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage()

        perms = interaction.permissions
        if perms.administrator or perms.manage_guild:
            return True

        bot: "MogiBot" = interaction.client  # type: ignore
        channel_settings = bot.get_channel_settings(interaction.guild.id, interaction.channel.id)

        if channel_settings is None:
            raise MissingPermissions("This channel has no configuration.")

        mod_roles: list[int] = channel_settings.configuration["role"]["moderator"]
        if any(role.id in mod_roles for role in interaction.user.roles):  # type: ignore
            return True

        raise MissingPermissions("You are not allowed to use this command.")

    return app_commands.check(predicate)


def has_config():
    async def predicate(interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage()

        bot: MogiBot = interaction.client  # type: ignore
        if interaction.guild.id in bot.guild_settings:
            return True

        raise MissingConfig("This server has not been configured yet. Do `/guildconfig generate` to set the bot up for this server.")

    return app_commands.check(predicate)


def has_channel_config():
    async def predicate(interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage()

        bot: MogiBot = interaction.client  # type: ignore
        guild_settings = bot.get_guild_settings(interaction.guild.id)
        if guild_settings is None:
            raise MissingConfig(
                "This server has not been configured yet. Do `/guildconfig generate` to set the bot up for this server.")

        channel_settings = bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
        if channel_settings is not None:
            return True

        raise MissingConfig("This channel has not been configured.")

    return app_commands.check(predicate)


def has_queue():
    async def predicate(interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage()

        bot: MogiBot = interaction.client  # type: ignore
        queue = bot.get_mogi_queue(interaction)
        if queue is not None:
            return True

        raise MissingConfig("There is no Mogi queue in this channel.")

    return app_commands.check(predicate)


def deep_merge(base: dict, new: dict) -> dict:
    for key, value in new.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def split_discord_message(message: str, max_length: int = 2000) -> list[str]:
    if len(message) <= max_length:
        return [message]

    # Make sure to cut at a newline
    lines = message.splitlines(keepends=False)
    chunks = []
    current_chunk = ""

    for line in lines:
        if len(current_chunk) + len(line) + 1 > max_length:
            chunks.append(current_chunk)
            current_chunk = line
        else:
            if current_chunk:
                current_chunk += "\n" + line
            else:
                current_chunk = line

    if current_chunk:
        chunks.append(current_chunk)

    return chunks


def pluralize(n, singular, plural=None):
    return f"{singular if n == 1 else plural or singular + 's'}"


def pid_to_fc40(pid: int) -> int:
    if pid == 0:
        return 0

    buffer = bytearray(8)
    buffer[0] = (pid >> 0) & 0xFF
    buffer[1] = (pid >> 8) & 0xFF
    buffer[2] = (pid >> 16) & 0xFF
    buffer[3] = (pid >> 24) & 0xFF

    buffer[4] = ord('J')
    buffer[5] = ord('C')
    buffer[6] = ord('M')
    buffer[7] = ord('R')

    md5 = hashlib.md5(buffer).digest()
    return ((md5[0] >> 1) << 32) | pid


def pid_to_fc(pid: int) -> str:
    """Calculates a Mario Kart Wii Friend Code from a 32-bit PID

    Args:
        pid (int): The PID to transform into a Friend Code

    Returns:
        str: The Friend Code in the format XXXX-XXXX-XXXX
    """
    fc40 = pid_to_fc40(pid)
    s = str(fc40).zfill(12)
    return f"{s[:4]}-{s[4:8]}-{s[8:12]}"


def fc_to_pid(fc: str) -> int:
    """Calculates a 32-bit PID from a Mario Kart Wii Friend Code

    Args:
        fc (str): The Friend Code in the format XXXX-XXXX-XXXX

    Returns:
        int: The PID corresponding to the Friend Code
    """
    pid_str = fc.replace("-", "")
    fc40 = int(pid_str)
    return fc40 & 0xffffffff
