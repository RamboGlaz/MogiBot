from tokenize import group

from aiohttp.web_routedef import options
import discord
import copy
from typing import Literal
from dataclasses import dataclass
from collections.abc import Callable
from discord import app_commands
from MogiBot import MogiBot
from ChannelSettings import ChannelSettings
from utils import has_admin_config_role, has_config, has_channel_config, split_discord_message, deep_merge
from textwrap import TextWrapper


def format_boolean(value: bool) -> str:
    return "✅" if value else "❌"


def format_channel(value: discord.TextChannel) -> str:
    return f"<#{value.id}>" if value else "not set"


def format_role_list(value: list[discord.Role]) -> str:
    if not value:
        return "not set"
    return ", ".join(f"<@&{role.id}>" for role in value)


def format_default(value: any) -> str:
    return str(value) if value is not None else "not set"


@dataclass(frozen=True)
class Setting:
    description: str
    value_range: tuple[int, int] | None = None


@dataclass(frozen=True)
class Section:
    name: str
    description: str
    value_type: type | None = None
    value_help: str | None = None
    fmt: Callable[[any], str] | None = format_default
    settings: dict[str, Setting] = None

    def display_name(self, guild: discord.Guild, value: any) -> str:
        if self.fmt:
            return self.fmt(value)

        return str(value)

    def detailed_display_name(self, guild: discord.Guild, value: any) -> str:
        return self.display_name(guild, value)


@dataclass(frozen=True)
class SectionRoleList(Section):
    value_type: type = list
    value_help: str = "List of roles"
    fmt: Callable[[any], str] = format_role_list

    def display_name(self, guild: discord.Guild, value: any) -> str:
        return f"{len(value)} role(s)" if value else "not set"

    def detailed_display_name(self, guild: discord.Guild, value: any) -> str:
        if not value:
            return "not set"
        return ", ".join(f"<@&{role_id}>" for role_id in value)


SECTIONS: list[Section] = [
    Section(
        name="num",
        description="Queue sizes",
        value_type=int,
        value_help="Number of players/subs allowed in a queue",
        settings={
            "player": Setting("Number of players in a queue", (1, 24)),
            "sub": Setting("Number of subs allowed in a queue", (1, 24)),
        },
    ),
    Section(
        name="max",
        description="Maximum amount of each player type per queue",
        value_type=int,
        value_help="The new maximum (0 = no limit)",
        settings={
            "regular": Setting("Max players per queue (0 = no limit)", (0, 24)),
            "bagger": Setting("Max baggers per queue (0 = no limit)", (0, 24)),
            "host": Setting("Max hosts per queue (0 = no limit)", (0, 24)),
        },
    ),
    SectionRoleList(
        name="role",
        description="Roles with special permissions",
        settings={
            "administrator": Setting("Roles allowed to change the bot configuration"),
            "moderator": Setting("Roles with moderator powers (starting/ending mogis, removing players...)"),
            "pingable": Setting("Roles pinged when a mogi opens"),
        },
    ),
    SectionRoleList(
        name="blacklist",
        description="Roles banned from joining as a given player type",
        settings={
            "regular": Setting("Roles that cannot join as a player"),
            "bagger": Setting("Roles that cannot join as a bagger"),
            "host": Setting("Roles that cannot join as a host"),
        },
    ),
    SectionRoleList(
        name="whitelist",
        description="Roles required to join as a given player type",
        settings={
            "regular": Setting("If not empty, only these roles can join as a regular player"),
            "bagger": Setting("If not empty, only these roles can join as a bagger"),
            "host": Setting("If not empty, only these roles can join as a host"),
        },
    ),
    Section(
        name="toggle",
        description="Turn features on or off",
        value_type=bool,
        value_help="Enable or disable",
        fmt=format_boolean,
        settings={
            "regular": Setting("Allow players to join as regular players"),
            "bagger": Setting("Allow players to join as baggers"),
            "host": Setting("Allow players to join as hosts"),
            "randomize_host": Setting("Pick the host randomly among volunteers"),
            "moderator_can_start": Setting("Moderators can start a mogi"),
            "everyone_can_start": Setting("Anyone can start a mogi"),
            "moderator_can_end": Setting("Moderators can end a mogi"),
            "everyone_can_end": Setting("Anyone can end a mogi"),
            "anonymous_voting": Setting("Hide who voted for what during voting"),
            "voting1_decides_format": Setting("Results from voting decides the match format"),
        },
    ),
    Section(
        name="timer",
        description="Delays and durations (in minutes)",
        value_type=int,
        value_help="The new duration in minutes",
        settings={
            "inactive_message": Setting("Minutes of inactivity before a player gets an inactivity warning", (0, 1440)),
            "inactive_remove": Setting("Minutes after the warning before an inactive player is removed", (0, 1440)),
            "minimum_inside_lu_end_delay": Setting("Minimum minutes before someone inside the lineup can end the current mogi", (0, 1440)),
            "minimum_outside_lu_end_delay": Setting("Minimum minutes before someone outside the lineup can end the current mogi", (0, 1440)),
            "voting": Setting("Minutes players have to vote", (0, 5)),
        },
    ),
    Section(
        name="rating",
        description="Player rating system",
        value_type=str,
        value_help="The new rating system to use",
        settings={
            "name": Setting("Name of the rating system"),
            "source": Setting("Source of the rating system (none, rt, ct, rr, rr_ct, rr_tt)"),
        },
    ),
]


def key_autocomplete(section: Section):
    async def autocomplete(interaction: discord.Interaction, current: str):
        settings: ChannelSettings = interaction.client.get_channel_settings(interaction.guild.id, interaction.channel.id)
        if settings is None:
            return []

        text_wrapper = TextWrapper(width=100, max_lines=1, replace_whitespace=True, placeholder='…')
        data = settings.configuration[section.name]
        return [
            app_commands.Choice(
                name=text_wrapper.fill(f"{key} (current: {section.display_name(interaction.guild, data[key])}) - {setting.description}"),
                value=key
            )
            for key, setting in section.settings.items()
            if current.lower() in key.lower()
        ]
    return autocomplete


def role_autocomplete(section: Section):
    async def role_autocomplete(interaction: discord.Interaction, current: str):
        settings: ChannelSettings = interaction.client.get_channel_settings(interaction.guild.id, interaction.channel.id)
        text_wrapper = TextWrapper(width=100, max_lines=1, replace_whitespace=True, placeholder='…')
        key = getattr(interaction.namespace, "key", None)
        if settings is None or key not in section.settings:
            return []

        choices = []
        for role_id in settings.configuration[section.name][key]:
            role = interaction.guild.get_role(role_id)
            name = role.name if role else f"Deleted role ({role_id})"
            if current.lower() in name.lower():
                choices.append(app_commands.Choice(name=text_wrapper.fill(name), value=str(role_id)))

        return choices[:25]
    return role_autocomplete


def add_completed_command_to_group(
    group: app_commands.Group,
    name: str,
    description: str,
    callback: Callable,
    describe: dict[str, str] | None = None,
    autocomplete: dict[str, Callable] | None = None,
    needs_channel_config: bool = True,
):
    callback = has_admin_config_role()(callback)
    callback = has_config()(callback)
    if needs_channel_config:
        callback = has_channel_config()(callback)
    if describe:
        callback = app_commands.describe(**describe)(callback)
    if autocomplete:
        callback = app_commands.autocomplete(**autocomplete)(callback)
    group.add_command(app_commands.Command(name=name, description=description, callback=callback))


def make_view(section: Section):
    async def view(interaction: discord.Interaction):
        settings: ChannelSettings = interaction.client.get_channel_settings(interaction.guild.id, interaction.channel.id)
        if settings is None:
            await interaction.response.send_message("No configuration found for this channel.", ephemeral=True)
            return

        data = settings.configuration[section.name]
        lines = [
            f"`{section.name}.{key}`: {section.detailed_display_name(interaction.guild, data[key])}\n-# {setting.description}"
            for key, setting in section.settings.items()
        ]
        await interaction.response.send_message("\n".join(lines), allowed_mentions=discord.AllowedMentions.none())
    return view


async def resolve(interaction: discord.Interaction, section: Section, key: str) -> tuple[ChannelSettings, dict] | None:
    if key not in section.settings:
        valid = ", ".join(f"`{k}`" for k in section.settings)
        await interaction.response.send_message(f"Unknown setting `{key}`. Valid settings: {valid}", ephemeral=True)
        return None
    settings: ChannelSettings = interaction.client.get_channel_settings(interaction.guild.id, interaction.channel.id)
    if settings is None:
        return None
    return settings, settings.configuration[section.name]


def make_set(section: Section):
    async def set_value(interaction: discord.Interaction, key: str, value):
        resolved = await resolve(interaction, section, key)
        if resolved is None:
            return
        settings, data = resolved

        bounds = section.settings[key].value_range
        if bounds and not bounds[0] <= value <= bounds[1]:
            await interaction.response.send_message(f"`{section.name}.{key}` must be between {bounds[0]} and {bounds[1]}.")
            return

        old = data[key]
        new = getattr(value, "id", value)  # In case it is a discord.py object, we want the ID, not the object itself.
        data[key] = new
        settings.save_settings()

        await interaction.response.send_message(f"Channel configuration was changed: `{section.name}.{key}` {section.display_name(interaction.guild, old)} -> {section.display_name(interaction.guild, new)}")

    # The param type depends on the section, so it is injected here (discord.py reads it from the function signature)
    set_value.__annotations__["value"] = section.value_type
    return set_value


def make_add(section: Section):
    async def add(interaction: discord.Interaction, key: str, role: discord.Role):
        resolved = await resolve(interaction, section, key)
        if resolved is None:
            return
        settings, data = resolved

        if role.id in data[key]:
            await interaction.response.send_message(f"{role.mention} is already in `{section.name}.{key}`.", allowed_mentions=discord.AllowedMentions.none())
            return

        data[key].append(role.id)
        settings.save_settings()

        await interaction.response.send_message(f"Channel configuration was changed: added {role.mention} to `{section.name}.{key}`", allowed_mentions=discord.AllowedMentions.none())
    return add


def make_remove(section: Section):
    async def remove(interaction: discord.Interaction, key: str, role: str):
        resolved = await resolve(interaction, section, key)
        if resolved is None:
            return
        settings, data = resolved

        try:
            role_id = int(role)
        except ValueError:
            await interaction.response.send_message("Please pick a role from the suggestions.")
            return

        if role_id not in data[key]:
            await interaction.response.send_message(f"That role is not in `{section.name}.{key}`.")
            return

        data[key].remove(role_id)
        settings.save_settings()

        # The role may have been deleted from the guild, then use the raw ID
        found = interaction.guild.get_role(role_id)
        mention = found.mention if found else f"`{role_id}`"
        await interaction.response.send_message(f"Channel configuration was changed: removed {mention} from `{section.name}.{key}`", allowed_mentions=discord.AllowedMentions.none())

    return remove


def make_removeall(section: Section):
    async def removeall(interaction: discord.Interaction, key: str):
        resolved = await resolve(interaction, section, key)
        if resolved is None:
            return
        settings, data = resolved

        count = len(data[key])
        if count == 0:
            await interaction.response.send_message(f"`{section.name}.{key}` is already empty.")
            return

        data[key].clear()
        settings.save_settings()

        await interaction.response.send_message(f"Channel configuration was changed: removed all roles from `{section.name}.{key}` ({count} removed)")
    return removeall


def create_section_command_group(section: Section) -> app_commands.Group:
    group = app_commands.Group(
        name=section.name,
        description=section.description,
        guild_only=True,
    )

    key_ac = {"key": key_autocomplete(section)}
    key_help = "Which setting to change"

    add_completed_command_to_group(group, "view", f"View the current {section.name} settings", make_view(section))
    if type(section) is SectionRoleList:
        add_completed_command_to_group(group, "add", "Add a role to a list", make_add(section),
                                       describe={"key": key_help, "role": "The role to add"},
                                       autocomplete=key_ac)
        add_completed_command_to_group(group, "remove", "Remove a role from a list", make_remove(section),
                                       describe={"key": key_help, "role": "The role to remove"},
                                       autocomplete={**key_ac, "role": role_autocomplete(section)})
        add_completed_command_to_group(group, "removeall", "Remove every role from a list", make_removeall(section),
                                       describe={"key": key_help},
                                       autocomplete=key_ac)
        pass
    else:
        add_completed_command_to_group(group, "set", f"Change a {section.name} setting", make_set(section),
                                       describe={"key": key_help, "value": section.value_help},
                                       autocomplete=key_ac)

    return group


def create_voting_command_group() -> app_commands.Group:
    group = app_commands.Group(
        name="voting",
        description="Polls shown when a queue has filled",
        guild_only=True,
    )

    add_completed_command_to_group(group, "view", "View the voting options", voting_view)
    add_completed_command_to_group(group, "set", "Set the options of a poll", voting_set,
                                   describe={"key": "Which poll to change",
                                             "value": "Comma-separated options, e.g. FFA, 2v2, 3v3 (or none to disable)"})
    add_completed_command_to_group(group, "title", "Set the title of a poll", voting_title,
                                   describe={"key": "Which poll to change", "value": "The new title"})
    add_completed_command_to_group(group, "preset", "Use a preset for a poll", voting_preset,
                                   describe={"key": "Which poll to change", "preset": "The preset to use"},
                                   autocomplete={"preset": voting_preset_autocomplete})
    return group


VOTING_PRESETS: dict[str, dict] = {
    "Mogi Formats": {
        "title": "Format",
        "options": ["FFA", "2v2", "3v3", "4v4", "6v6"]
    },
    "RT/CT Lounge Formats": {
        "title": "Format",
        "options": ["FFA", "2v2", "3v3", "4v4"]
    },
    "RT 32T Track Order": {
        "title": "Track order",
        "options": ["Normal", "Normal (Reverse)", "Vanilla", "Vanilla (Reverse)", "Random Order", "Random Cups"]
    },
    "FFA": {
        "title": "Format",
        "options": ["FFA"]
    },
}


def get_voting_section(settings: ChannelSettings) -> dict:
    return settings.configuration["voting"]


async def voting_view(interaction: discord.Interaction):
    settings = interaction.client.get_channel_settings(interaction.guild.id, interaction.channel.id)
    voting = get_voting_section(settings)
    lines = [f"`voting.{key}`: **{voting[f'{key}_title']}** - {', '.join(voting[key]) or 'disabled'}" for key in ("voting1", "voting2", "voting3")]
    await interaction.response.send_message("\n".join(lines), allowed_mentions=discord.AllowedMentions.none())


async def voting_set(interaction: discord.Interaction, key: Literal["voting1", "voting2", "voting3"], value: str):
    settings = interaction.client.get_channel_settings(interaction.guild.id, interaction.channel.id)
    voting = get_voting_section(settings)

    if value.strip().lower() == "none":
        options = []
    else:
        options = [option.strip() for option in value.split(",")]
        if any(not option for option in options):
            await interaction.response.send_message("Options can't be empty (check for a double or trailing comma).", ephemeral=True)
            return

        if not 2 <= len(options) <= 25 or any(len(option) > 100 for option in options):
            await interaction.response.send_message("Give 2 to 25 options (max 100 characters each) separated by commas, or `none` to disable the poll.", ephemeral=True)
            return

    old = voting[key]
    voting[key] = options
    settings.save_settings()
    await interaction.response.send_message(f"Channel configuration was changed: `voting.{key}` {', '.join(old) or 'disabled'} -> {', '.join(options) or 'disabled'}")


async def voting_title(interaction: discord.Interaction, key: Literal["voting1", "voting2", "voting3"], value: app_commands.Range[str, 1, 100]):
    settings = interaction.client.get_channel_settings(interaction.guild.id, interaction.channel.id)
    voting = get_voting_section(settings)

    title_key = f"{key}_title"
    old = voting[title_key]
    voting[title_key] = value.strip()
    settings.save_settings()
    await interaction.response.send_message(f"Channel configuration was changed: `voting.{title_key}` {old} -> {voting[title_key]}")


async def voting_preset(interaction: discord.Interaction, key: Literal["voting1", "voting2", "voting3"], preset: str):
    if preset not in VOTING_PRESETS:
        await interaction.response.send_message("Please pick a preset from the suggestions.", ephemeral=True)
        return

    settings = interaction.client.get_channel_settings(interaction.guild.id, interaction.channel.id)
    voting = get_voting_section(settings)
    preset_data = VOTING_PRESETS[preset]
    old = voting[key]
    voting[key] = list(preset_data["options"])
    voting[f"{key}_title"] = preset_data["title"]
    settings.save_settings()
    await interaction.response.send_message(f"Channel configuration was changed: `voting.{key}` {', '.join(old) or 'disabled'} -> {', '.join(voting[key])} (preset **{preset}**, title **{preset_data['title']}**)")


async def voting_preset_autocomplete(interaction: discord.Interaction, current: str):
    return [
        app_commands.Choice(
            name=f"{name} ({data['title']}) - {', '.join(data['options'])}"[:100],
            value=name
        ) for name, data in VOTING_PRESETS.items() if current.lower() in name.lower()]


async def generate(interaction: discord.Interaction):
    bot: MogiBot = interaction.client
    if bot.get_channel_settings(interaction.guild.id, interaction.channel.id):
        await interaction.response.send_message("This channel already has a configuration. Use `/config view` to see it.")
        return

    if interaction.guild.id not in bot.channel_settings:
        bot.channel_settings[interaction.guild.id] = []

    guild_settings = bot.get_guild_settings(interaction.guild.id)
    channel_settings = ChannelSettings(interaction.guild.id, interaction.channel.id)
    channel_settings.configuration = deep_merge(channel_settings.configuration, copy.deepcopy(guild_settings.configuration))

    bot.channel_settings[interaction.guild.id].append(channel_settings)
    channel_settings.save_settings()

    await interaction.response.send_message("A new configuration has been generated for this channel.")


async def view(interaction: discord.Interaction):
    await interaction.response.defer()

    settings: ChannelSettings = interaction.client.get_channel_settings(interaction.guild.id, interaction.channel.id)
    msg = "# Channel-wide configuration\n\n"
    for section in SECTIONS:
        msg += f"**{section.name}**: {section.description} - `/config {section.name}`\n"
        data = settings.configuration[section.name]
        for key, _ in section.settings.items():
            msg += f"- `{section.name}.{key}`: {section.detailed_display_name(interaction.guild, data[key])}\n"

        msg += "\n"

    # Show vote options
    voting = get_voting_section(settings)
    msg += "**voting**: Polls shown when a queue has filled - `/config voting`\n"
    for key in ("voting1", "voting2", "voting3"):
        msg += f"- `voting.{key}`: **{voting[f'{key}_title']}** - {', '.join(voting[key]) or 'disabled'}\n"

    for chunk in split_discord_message(msg):
        await interaction.followup.send(chunk, allowed_mentions=discord.AllowedMentions.none())


async def import_from(interaction: discord.Interaction, source_channel: discord.TextChannel):
    bot: MogiBot = interaction.client
    source_settings: ChannelSettings = bot.get_channel_settings(interaction.guild.id, source_channel.id)
    if source_settings is None:
        await interaction.response.send_message(f"The channel {source_channel.mention} does not have a configuration to import from.", ephemeral=True)
        return

    target_settings: ChannelSettings = ChannelSettings(interaction.guild.id, interaction.channel.id)
    target_settings.configuration = copy.deepcopy(source_settings.configuration)
    target_settings.configuration["guild_id"] = interaction.guild.id
    target_settings.configuration["channel_id"] = interaction.channel.id
    target_settings.save_settings()

    bot.channel_settings[interaction.guild.id].append(target_settings)

    await interaction.response.send_message(f"Configuration imported from {source_channel.mention} into this channel.", allowed_mentions=discord.AllowedMentions.none())


async def delete(interaction: discord.Interaction):
    bot: MogiBot = interaction.client
    settings: ChannelSettings = bot.get_channel_settings(interaction.guild.id, interaction.channel.id)
    if settings is None:
        await interaction.response.send_message("This channel does not have a configuration to delete.", ephemeral=True)
        return

    bot.channel_settings[interaction.guild.id].remove(settings)
    settings.delete_settings()

    await interaction.response.send_message("Channel configuration deleted.", allowed_mentions=discord.AllowedMentions.none())


async def help(interaction: discord.Interaction):
    await interaction.response.defer()

    msg = "This bot channel-wide options can be configured using the `/config` command group. Individual channels can override server-wide settings.\nHere are the available configuration options:\n\n"
    for section in SECTIONS:
        msg += f"**{section.name}**: {section.description}\n"
        for key, setting in section.settings.items():
            msg += f"- `{section.name}.{key}`: {setting.description}\n"

        msg += "\n"

    for chunk in split_discord_message(msg):
        await interaction.followup.send(chunk, allowed_mentions=discord.AllowedMentions.none())


def build_config_group() -> app_commands.Group:
    config = app_commands.Group(
        name="config",
        description="Bot settings for this current channel",
        default_permissions=discord.Permissions(manage_guild=True),
        guild_only=True,
    )

    for section in SECTIONS:
        config.add_command(create_section_command_group(section))

    add_completed_command_to_group(config, "generate", "Generate a new configuration for this channel", generate, needs_channel_config=False)
    add_completed_command_to_group(config, "import_from", "Import a configuration from another channel", import_from, needs_channel_config=False)
    add_completed_command_to_group(config, "delete", "Delete the configuration for this channel", delete)
    add_completed_command_to_group(config, "view", "View the current configuration for this channel", view)

    add_completed_command_to_group(config, "help", "View help for the /config command", help)

    config.add_command(create_voting_command_group())

    return config


async def setup(bot: MogiBot):
    bot.tree.add_command(build_config_group())


async def teardown(bot: MogiBot):
    bot.tree.remove_command("config")
