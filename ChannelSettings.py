import os
import json
import discord
from utils import deep_merge

DEPRECATED_SETTINGS = []


class ChannelSettings:
    def __init__(self, guild_id: int, channel_id: int):
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.configuration: dict = {
            "guild_id": self.guild_id,
            "channel_id": self.channel_id,
            "num": {
                "player": 12,
                "sub": 3,
            },
            # 0 means no limit
            "max": {
                "regular": 0,
                "bagger": 0,
                "host": 0
            },
            "role": {
                "administrator": [],
                "moderator": [],
                "pingable": []
            },
            "blacklist": {
                "regular": [],
                "bagger": [],
                "host": []
            },
            "whitelist": {
                "regular": [],
                "bagger": [],
                "host": []
            },
            "toggle": {
                "regular": True,
                "bagger": False,
                "host": True,
                "randomize_host": True,
                "moderator_can_start": True,
                "everyone_can_start": False,
                "moderator_can_end": True,
                "everyone_can_end": False,
                "anonymous_voting": False,
                "voting1_randomize_teams_from_format": True,
            },
            "timer": {
                "inactive_message": 25,
                "inactive_remove": 5,
                "minimum_inside_lu_end_delay": 50,
                "minimum_outside_lu_end_delay": 60,
                "voting": 2
            },
            "rating_name": "MMR",
            "voting": {
                "voting1": ["FFA", "2v2", "3v3", "4v4", "6v6"],
                "voting2": [],
                "voting3": [],
            }
        }

        self.load_settings()

    def load_settings(self):
        settings_file = f"data/{self.guild_id}/{self.channel_id}.json"
        if os.path.exists(settings_file):
            os.makedirs(os.path.dirname(settings_file), exist_ok=True)
            with open(settings_file, "r") as f:
                loaded = json.load(f)
                deep_merge(self.configuration, loaded)

        self.save_settings()

    def save_settings(self):
        settings_file = f"data/{self.guild_id}/{self.channel_id}.json"
        os.makedirs(os.path.dirname(settings_file), exist_ok=True)
        with open(settings_file, "w") as f:
            json.dump(self.configuration, f, indent=4)

    def delete_settings(self):
        settings_file = f"data/{self.guild_id}/{self.channel_id}.json"
        if os.path.exists(settings_file):
            os.remove(settings_file)

    def is_administrator(self, user: discord.User | discord.Member) -> bool:
        admin_roles = self.configuration["role"]["administrator"]
        admin_perms = user.guild_permissions.administrator or user.guild_permissions.manage_guild
        return any(role.id in admin_roles for role in user.roles) or admin_perms

    def is_at_least_moderator(self, user: discord.User | discord.Member) -> bool:
        moderator_roles = self.configuration["role"]["moderator"]
        return self.is_administrator(user) or any(role.id in moderator_roles for role in user.roles)

    def is_allowed_to_start(self, user: discord.User | discord.Member) -> bool:
        if self.configuration["toggle"]["everyone_can_start"]:
            return True
        if self.is_administrator(user):
            return True
        if self.configuration["toggle"]["moderator_can_start"] and self.is_at_least_moderator(user):
            return True
        return False

    def is_allowed_to_end(self, user: discord.User | discord.Member) -> bool:
        if self.configuration["toggle"]["everyone_can_end"]:
            return True
        if self.is_administrator(user):
            return True
        if self.configuration["toggle"]["moderator_can_end"] and self.is_at_least_moderator(user):
            return True

        return False

    def get_ping_text(self, queue) -> str:
        msg = "@here"
        if self.configuration["role"]["pingable"]:
            msg += " " + " ".join(f"<@&{role_id}>" for role_id in self.configuration["role"]["pingable"])
        return msg + f" +{self.configuration["num"]["player"] - len(queue.players)}"
