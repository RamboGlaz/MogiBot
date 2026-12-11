from mmr_fetch.MMRFetcher import MMRFetcher
import aiohttp
import asyncio

import logging
log = logging.getLogger(__name__)


class LoungePlayer:
    def __init__(self, json_obj: dict, player_id: int, discord_id: int | None, name: str, division: str | None, class_name: str | None, ranking: int, is_placement: bool):
        self.player_id = player_id
        self.discord_id = discord_id
        self.name = name
        self.division = division
        self.class_name = class_name
        self.ranking = ranking
        self.is_placement = is_placement
        self.__obj__: dict = json_obj

    def __str__(self):
        return f"LoungePlayer(player_id={self.player_id}, discord_id={self.discord_id}, name='{self.name}', division='{self.division}', class_name='{self.class_name}', ranking={self.ranking}, is_placement={self.is_placement})"

    def __getitem__(self, key):
        return self.__obj__.get(key)

    @staticmethod
    def from_json_obj(obj: dict):
        return LoungePlayer(
            obj,
            player_id=obj.get("player_id"),
            discord_id=int(obj.get("discord_user_id")) if obj.get("discord_user_id") else None,
            name=obj.get("player_name"),
            division=obj.get("current_division"),
            class_name=obj.get("current_class"),
            ranking=obj.get("ranking"),
            is_placement=True if obj.get("is_placement") == 1 else False
        )


async def api_retrieve_ladder_players(ladder_type: str | int, fields: list[str] = None, filters: dict[str, str] = None) -> list[LoungePlayer] | str | None:
    url = f"https://mkwlounge.gg/api/ladderplayer.php"
    params = {
        "ladder_type": ladder_type,
        "all": "1",
        "fields": ",".join(fields) if fields else None,
    } if type(ladder_type) == str else {
        "ladder_id": ladder_type,
        "all": "1",
        "fields": ",".join(fields) if fields else None,
    }

    if fields is None:
        params.pop("fields")

    if filters:
        for key, value in filters.items():
            if type(value) == list and len(value) > 0:
                tval0 = type(value[0])
                if tval0 == str:
                    params[key] = ",".join(value)
                else:
                    params[key] = ",".join(str(v) for v in value)
            elif type(value) == str or type(value) == int:
                params[key] = value
            else:
                raise ValueError(f"Invalid filter value type: {type(value)} for key: {key}")

        # Remove all "None" values from params
        params = {k: v for k, v in params.items() if v is not None}

    async with aiohttp.ClientSession() as session:
        async with session.get(url, params=params) as response:
            if response.status == 200:
                data = await response.json()
                if data["status"] == "success":
                    return [LoungePlayer.from_json_obj(obj) for obj in data["results"]]
                else:
                    log.error(f"Error retrieving ladder players: {data.get("reason", "Unknown error")}")
                    return data.get("reason", "Unknown error")
            else:
                log.error(f"Error retrieving ladder players: {response.status}")
                return None


class RegularLoungeMMRFetcher(MMRFetcher):
    def __init__(self, ladder_type: str):
        self.mmr_data = {}
        self.ladder_type = ladder_type
        self.lock = asyncio.Lock()

    async def fetch_mmr(self) -> None:
        players = await api_retrieve_ladder_players(self.ladder_type, fields=["player_name", "current_mmr"])
        if isinstance(players, str) or players is None:
            log.error(f"Failed to fetch MMR data: {players}")
            return

        async with self.lock:
            self.mmr_data = {player.name: int(player.__obj__["current_mmr"]) for player in players}

    async def get_mmr(self, player_name: str) -> int | None:
        async with self.lock:
            return self.mmr_data.get(player_name)
