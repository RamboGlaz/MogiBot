import os
import json
from utils import deep_merge

DEPRECATED_SETTINGS = []


class GuildSettings:
    def __init__(self, guild_id: int):
        self.guild_id = guild_id
        self.configuration: dict = {
            "guild_id": self.guild_id,
            "num": {
                "player": 12,
                "sub": 3,
            },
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
                "voting1_decides_format": True,
            },
            "channel": {
                "mogilist": 0,
                "mogilist_lineup": 0,
            },
            "timer": {
                "inactive_message": 25,
                "inactive_remove": 30,
                "minimum_inside_lu_end_delay": 50,
                "minimum_outside_lu_end_delay": 60,
                "voting": 2
            },
            "rating": {
                "name": "MMR",
                "source": "rt"
            }
        }

        self.load_settings()

    def load_settings(self):
        settings_file = f"data/{self.guild_id}/guild_settings.json"
        if os.path.exists(settings_file):
            os.makedirs(os.path.dirname(settings_file), exist_ok=True)
            with open(settings_file, "r") as f:
                loaded = json.load(f)
                deep_merge(self.configuration, loaded)

        self.save_settings()

    def save_settings(self):
        settings_file = f"data/{self.guild_id}/guild_settings.json"
        os.makedirs(os.path.dirname(settings_file), exist_ok=True)
        with open(settings_file, "w") as f:
            json.dump(self.configuration, f, indent=4)
