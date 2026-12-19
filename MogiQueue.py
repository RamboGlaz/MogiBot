from dataclasses import dataclass, asdict
from datetime import datetime

from discord import channel
from ChannelSettings import ChannelSettings
from utils import pluralize
import asyncio
import pickle
import discord
import os
import json


@dataclass
class NotifiedPlayer:
    discord_id: int
    name: str


class NotificationManager:
    def __init__(self):
        self.notify_next: dict[int, dict[int, list[NotifiedPlayer]]] = {}

    def get_notify_next(self, guild_id: int, channel_id: int) -> list[NotifiedPlayer]:
        if guild_id not in self.notify_next:
            self.notify_next[guild_id] = {}
        if channel_id not in self.notify_next[guild_id]:
            self.notify_next[guild_id][channel_id] = []
        return self.notify_next[guild_id][channel_id]

    def do_notify_next(self, guild_id: int, channel_id: int, user: discord.User) -> bool:
        notify_list = self.get_notify_next(guild_id, channel_id)
        if any(player.discord_id == user.id for player in notify_list):
            return True

        notify_list.append(NotifiedPlayer(discord_id=user.id, name=user.display_name))
        self.save_notify_next(guild_id)
        return False

    def do_unnotify_next(self, guild_id: int, channel_id: int, user: discord.User) -> bool:
        notify_list = self.get_notify_next(guild_id, channel_id)
        player = next((player for player in notify_list if player.discord_id == user.id), None)
        if player:
            notify_list.remove(player)
            self.save_notify_next(guild_id)
            return True

        return False

    def clear_notify_next(self, guild_id: int, channel_id: int):
        if guild_id in self.notify_next and channel_id in self.notify_next[guild_id]:
            self.notify_next[guild_id][channel_id] = []

    def save_notify_next(self, guild_id: int):
        notify_file = f"data/{guild_id}/notify_next.pkl"
        os.makedirs(os.path.dirname(notify_file), exist_ok=True)
        with open(notify_file, "wb") as f:
            pickle.dump(self.notify_next.get(guild_id, {}), f)

    def load_notify_next(self, guild_id: int):
        notify_file = f"data/{guild_id}/notify_next.pkl"
        if os.path.exists(notify_file):
            with open(notify_file, "rb") as f:
                self.notify_next[guild_id] = pickle.load(f)
        else:
            self.notify_next[guild_id] = {}


@dataclass
class MogiPlayer:
    id: int
    discord_id: int
    name: str
    join_time: datetime
    last_active_time: datetime
    fc: str | None = None
    was_warned: bool = False
    rating: int | None = None
    is_bagger: bool = False
    is_host: bool = False
    is_sub: bool = False


class MogiQueue:
    def __init__(self, guild_id: int, channel_id: int):
        self.guild_id: int = guild_id
        self.channel_id: int = channel_id
        self.has_started: bool = False
        self.has_filled: bool = False
        self.start_time: datetime | None = None
        self.fill_time: datetime | None = None
        self.last_public_list_time: datetime | None = None
        self.last_ping_time: datetime | None = None
        self.mutex: asyncio.Lock = asyncio.Lock()
        self.players: list[MogiPlayer] = []
        self.format = None
        self.teams: list[list[MogiPlayer]] = []
        self.host: MogiPlayer | None = None

    def format_room_size(self, channel_settings: ChannelSettings) -> str:
        num_players = channel_settings.configuration["num"]["player"]
        max_baggers = channel_settings.configuration["max"]["bagger"]
        total_regular = num_players - max_baggers
        total_baggers = max_baggers

        num_active_regular = sum(1 for player in self.players if not player.is_bagger)
        num_active_baggers = sum(1 for player in self.players if player.is_bagger)

        if total_baggers > 0:
            return f"{num_active_regular}/{total_regular} {pluralize(total_regular, "runner")}, {num_active_baggers}/{total_baggers} {pluralize(total_baggers, "bagger")}"
        else:
            return f"{num_active_regular}/{total_regular} {pluralize(total_regular, "player")}"

    def format_expected_room_size(self, channel_settings: ChannelSettings) -> str:
        num_players = channel_settings.configuration["num"]["player"]
        max_baggers = channel_settings.configuration["max"]["bagger"]
        total_regular = num_players - max_baggers
        total_baggers = max_baggers

        if total_baggers > 0:
            return f"{total_regular} {pluralize(total_regular, "runner")}, {total_baggers} {pluralize(total_baggers, "bagger")}"
        else:
            return f"{total_regular} {pluralize(total_regular, "player")}"

    @staticmethod
    def get_average_for_players(players: list[MogiPlayer]) -> int | None:
        ratings = [player.rating for player in players if player.rating is not None]
        if not ratings:
            return None
        return sum(ratings) // len(ratings)

    def get_mogi_average_rating(self) -> int | None:
        players = [player for player in self.players if not player.is_sub]
        return self.get_average_for_players(players)

    def sort_teams_by_average_rating(self):
        self.teams.sort(key=lambda team: self.get_average_for_players(team) or -99999, reverse=True)

    def get_teams_text(self, channel_settings: ChannelSettings, show_average_rating: bool = True) -> str | None:
        if not self.teams or not self.format:
            return None

        average_rating = self.get_mogi_average_rating()
        text = ""
        if average_rating is not None and show_average_rating:
            text += f"**Room Average: {average_rating} {channel_settings.configuration["rating"]["name"]}**\n"

        for idx, team in enumerate(self.teams, start=1):
            text += f"``Team {idx}``: "
            text += ", ".join(player.name for player in team)

            team_average = self.get_average_for_players(team)
            if team_average is not None:
                text += f" ({channel_settings.configuration["rating"]["name"]}: {team_average})"

            text += "\n"

        return text

    def get_mogilist_text(self, channel_settings: ChannelSettings, main_lu: bool = False, sort: bool = False) -> str:
        average_rating = self.get_mogi_average_rating()
        text = ""

        player_list = self.players if not main_lu else [player for player in self.players if not player.is_sub]
        if sort:
            player_list.sort(key=lambda player: player.rating if player.rating is not None else -99999, reverse=True)

        for idx, player in enumerate(player_list, start=1):
            special_indicators = []
            if player.is_bagger:
                special_indicators.append("*bagger*")
            if player.is_host:
                special_indicators.append("*host*")
            if player.is_sub:
                special_indicators.append("*sub*")
            if player.rating is not None:
                special_indicators.append(f"{channel_settings.configuration["rating"]["name"]}: {player.rating}")

            if special_indicators:
                text += f"``{idx}``. {player.name} ({', '.join(special_indicators)})\n"
            else:
                text += f"``{idx}``. {player.name}\n"

        if average_rating is not None:
            text += f"**Room Average: {average_rating} {channel_settings.configuration["rating"]["name"]}**\n"

        return text

    def get_ping_text(self, channel_settings: ChannelSettings) -> str:
        msg = "@here"
        if channel_settings.configuration["role"]["pingable"]:
            msg += " " + " ".join(f"<@&{role_id}>" for role_id in channel_settings.configuration["role"]["pingable"])

        if len(self.players) < channel_settings.configuration["num"]["player"] // 2:
            added_message = f"do `/c` to join if you're not already playing!"
        else:
            added_message = f"+{channel_settings.configuration["num"]["player"] - len(self.players)}"
        return msg + " " + added_message

    def save_to_file(self):
        try:
            queue_file = f"data/{self.guild_id}/{self.channel_id}_mogi.json"
            os.makedirs(os.path.dirname(queue_file), exist_ok=True)

            data = {
                "has_started": self.has_started,
                "has_filled": self.has_filled,
                "start_time": self.start_time.isoformat() if self.start_time else None,
                "fill_time": self.fill_time.isoformat() if self.fill_time else None,
                "last_ping_time": self.last_ping_time.isoformat() if self.last_ping_time else None,
                "last_public_list_time": self.last_public_list_time.isoformat() if self.last_public_list_time else None,
                "players": [{
                    **asdict(player),
                    "join_time": player.join_time.isoformat(),
                    "last_active_time": player.last_active_time.isoformat(),
                } for player in self.players],
                "format": self.format,
                "host": {
                    **asdict(self.host),
                    "join_time": self.host.join_time.isoformat(),
                    "last_active_time": self.host.last_active_time.isoformat(),
                } if self.host else None,
                "teams": [[{
                    **asdict(player),
                    "join_time": player.join_time.isoformat(),
                    "last_active_time": player.last_active_time.isoformat(),
                } for player in team] for team in self.teams]
            }

            with open(queue_file, "w") as f:
                json.dump(data, f, indent=4)
        except AttributeError as e:
            for team in self.teams:
                for player in team:
                    print(player.join_time, type(player.join_time))

    def load_from_file(self):
        queue_file = f"data/{self.guild_id}/{self.channel_id}_mogi.json"
        if os.path.exists(queue_file):
            with open(queue_file, "r") as f:
                loaded = json.load(f)

            self.has_started = loaded["has_started"]
            self.has_filled = loaded["has_filled"]
            self.start_time = datetime.fromisoformat(loaded["start_time"]) if loaded["start_time"] else None
            self.fill_time = datetime.fromisoformat(loaded["fill_time"]) if loaded["fill_time"] else None
            self.last_ping_time = datetime.fromisoformat(loaded["last_ping_time"]) if loaded["last_ping_time"] else None
            self.last_public_list_time = datetime.fromisoformat(loaded["last_public_list_time"]) if loaded["last_public_list_time"] else None
            self.players = [MogiPlayer(**{
                **player,
                "join_time": datetime.fromisoformat(player["join_time"]),
                "last_active_time": datetime.fromisoformat(player["last_active_time"]),
            }) for player in loaded["players"]]
            self.format = loaded["format"]
            self.host = MogiPlayer(**{
                **loaded["host"],
                "join_time": datetime.fromisoformat(loaded["host"]["join_time"]),
                "last_active_time": datetime.fromisoformat(loaded["host"]["last_active_time"]),
            }) if loaded["host"] else None
            self.teams = [[MogiPlayer(**{
                **player,
                "join_time": datetime.fromisoformat(player["join_time"]),
                "last_active_time": datetime.fromisoformat(player["last_active_time"]),
            }) for player in team] for team in loaded["teams"]]

    def delete_file(self):
        queue_file = f"data/{self.guild_id}/{self.channel_id}_mogi.json"
        if os.path.exists(queue_file):
            os.remove(queue_file)
