from dataclasses import dataclass
from datetime import datetime
from ChannelSettings import ChannelSettings
from utils import pluralize
import asyncio


@dataclass
class MogiPlayer:
    id: int
    discord_id: int
    name: str
    join_time: datetime
    last_active_time: datetime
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
        self.last_ping_time: datetime | None = None
        self.mutex: asyncio.Lock = asyncio.Lock()
        self.players: list[MogiPlayer] = []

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

    def save_to_file(self):
        # Implement the logic to save the queue state to a file (JSON)
        pass

    def load_from_file(self):
        # Implement the logic to load the queue state from a file (JSON)
        pass
