import discord
from dataclasses import dataclass
from collections.abc import Callable
from discord import app_commands
from MogiBot import MogiBot
from GuildSettings import GuildSettings
from utils import has_admin_config_role, has_config, split_discord_message
from textwrap import TextWrapper


def format_boolean(value: bool) -> str:
    return "✅" if value else "❌"


def format_channel(value: discord.TextChannel | int) -> str:
    if isinstance(value, int):
        return f"<#{value}>" if value != 0 else "not set"
    elif isinstance(value, discord.abc.Messageable):
        return f"<#{value.id}>" if value else "not set"
    else:
        return ""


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
        },
    ),
    Section(
        name="channel",
        description="Channels used by the bot",
        value_type=discord.TextChannel,
        value_help="The channel to use",
        fmt=format_channel,
        settings={
            "mogilist": Setting("Channel where the mogi list is posted"),
            "mogilist_lineup": Setting("Channel where the final lineup is posted"),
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
        settings: GuildSettings = interaction.client.get_guild_settings(interaction.guild.id)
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
        settings: GuildSettings = interaction.client.get_guild_settings(interaction.guild.id)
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
    needs_config: bool = True,
):
    callback = has_admin_config_role()(callback)
    if needs_config:
        callback = has_config()(callback)
    if describe:
        callback = app_commands.describe(**describe)(callback)
    if autocomplete:
        callback = app_commands.autocomplete(**autocomplete)(callback)
    group.add_command(app_commands.Command(name=name, description=description, callback=callback))


def make_view(section: Section):
    async def view(interaction: discord.Interaction):
        settings: GuildSettings = interaction.client.get_guild_settings(interaction.guild.id)
        if settings is None:
            await interaction.response.send_message("No configuration found for this server.", ephemeral=True)
            return

        data = settings.configuration[section.name]
        lines = [
            f"`{section.name}.{key}`: {section.detailed_display_name(interaction.guild, data[key])}\n-# {setting.description}"
            for key, setting in section.settings.items()
        ]
        await interaction.response.send_message("\n".join(lines), allowed_mentions=discord.AllowedMentions.none())
    return view


async def resolve(interaction: discord.Interaction, section: Section, key: str) -> tuple[GuildSettings, dict] | None:
    if key not in section.settings:
        valid = ", ".join(f"`{k}`" for k in section.settings)
        await interaction.response.send_message(f"Unknown setting `{key}`. Valid settings: {valid}", ephemeral=True)
        return None
    settings: GuildSettings = interaction.client.get_guild_settings(interaction.guild.id)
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

        await interaction.response.send_message(f"Guild configuration was changed: `{section.name}.{key}` {section.display_name(interaction.guild, old)} -> {section.display_name(interaction.guild, new)}")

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

        await interaction.response.send_message(f"Guild configuration was changed: added {role.mention} to `{section.name}.{key}`", allowed_mentions=discord.AllowedMentions.none())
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

        # The role may have been deleted from the guild, then usethe raw ID
        found = interaction.guild.get_role(role_id)
        mention = found.mention if found else f"`{role_id}`"
        await interaction.response.send_message(f"Guild configuration was changed: removed {mention} from `{section.name}.{key}`", allowed_mentions=discord.AllowedMentions.none())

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

        await interaction.response.send_message(f"Guild configuration was changed: removed all roles from `{section.name}.{key}` ({count} removed)")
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


async def generate(interaction: discord.Interaction):
    bot: MogiBot = interaction.client
    if bot.get_guild_settings(interaction.guild.id):
        await interaction.response.send_message("This server already has a configuration. Use `/guildconfig view` to see it.")
        return

    bot.guild_settings[interaction.guild.id] = GuildSettings(interaction.guild.id)
    await interaction.response.send_message("A new configuration has been generated for this server.")


async def view(interaction: discord.Interaction):
    await interaction.response.defer()

    settings: GuildSettings = interaction.client.get_guild_settings(interaction.guild.id)
    msg = "# Guild-wide configuration\n\n"
    for section in SECTIONS:
        msg += f"**{section.name}**: {section.description} - `/guildconfig {section.name}`\n"
        data = settings.configuration[section.name]
        for key, _ in section.settings.items():
            msg += f"- `{section.name}.{key}`: {section.detailed_display_name(interaction.guild, data[key])}\n"

        msg += "\n"

    for chunk in split_discord_message(msg):
        await interaction.followup.send(chunk, allowed_mentions=discord.AllowedMentions.none())


async def help(interaction: discord.Interaction):
    await interaction.response.defer()

    msg = "This bot server-wide options can be configured using the `/guildconfig` command group. Inidividual channels can override these settings.\nHere are the available configuration options:\n\n"
    for section in SECTIONS:
        msg += f"**{section.name}**: {section.description}\n"
        for key, setting in section.settings.items():
            msg += f"- `{section.name}.{key}`: {setting.description}\n"

        msg += "\n"

    for chunk in split_discord_message(msg):
        await interaction.followup.send(chunk, allowed_mentions=discord.AllowedMentions.none())


async def propagate(interaction: discord.Interaction, setting: str):
    tree = setting.split(".")
    if len(tree) < 2:
        await interaction.response.send_message("Please specify a setting to propagate in the format `section.key`.")
        return

    # Make sure the key exists
    config = interaction.client.get_guild_settings(interaction.guild.id)
    section = tree[0]
    key = tree[1]

    if section not in config.configuration or key not in config.configuration[section]:
        await interaction.response.send_message(f"Unknown setting `{section}.{key}`.")
        return

    value = config.configuration[section][key]
    bot: MogiBot = interaction.client

    channel_list = []
    for channel_config in bot.channel_settings[interaction.guild.id]:
        channel_config.configuration[section][key] = value
        channel_config.save_settings()
        channel_list.append(interaction.guild.get_channel(channel_config.channel_id))

    channel_list.sort(key=lambda channel: channel.position)
    await interaction.response.send_message(f"Propagated `{section}.{key}` to {len(channel_list)} channels:\n{'\n'.join(channel.mention for channel in channel_list)}")


def build_guildconfig_group() -> app_commands.Group:
    guildconfig = app_commands.Group(
        name="guildconfig",
        description="Bot settings for this current guild",
        default_permissions=discord.Permissions(manage_guild=True),
        guild_only=True,
    )

    for section in SECTIONS:
        guildconfig.add_command(create_section_command_group(section))

    add_completed_command_to_group(guildconfig, "generate", "Generate a new configuration for this guild", generate, needs_config=False)
    add_completed_command_to_group(guildconfig, "view", "View the current configuration for this guild", view)
    add_completed_command_to_group(guildconfig, "help", "View help for the /guildconfig command", help)
    add_completed_command_to_group(guildconfig, "propagate", "Propagate a single setting to all channels", propagate,
                                   describe={"setting": "The setting to propagate"})
    return guildconfig


async def setup(bot: MogiBot):
    bot.tree.add_command(build_guildconfig_group())


async def teardown(bot: MogiBot):
    bot.tree.remove_command("guildconfig")
