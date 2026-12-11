from mmr_fetch.MMRFetcher import MMRFetcher
import aiohttp
import asyncio

import logging
log = logging.getLogger(__name__)


""" 
{
    "category": "CT",
    "season": {
        "id": "hlorenzi_Bu5C_D",
        "name": "Retro Rewind CT Season 2",
        "isActive": true
    },
    "playerCount": 137,
    "players": [
        {
            "rank": 1,
            "id": "hlp_5f0e62751fc48a82",
            "name": "owen",
            "mmr": 7170
        },
        ...
    ]
}
"""


class RetroRewindLoungeMMRFetcher(MMRFetcher):
    def __init__(self, ladder_type: str):
        self.mmr_data = {}
        self.ladder_type = ladder_type if ladder_type == "rr" else ladder_type[3:]
        self.lock = asyncio.Lock()

    async def fetch_mmr(self) -> None:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"https://rr-lounge.com/api/leaderboard?category={self.ladder_type}") as response:
                if response.status == 200:
                    data = await response.json()
                    if "players" in data:
                        async with self.lock:
                            self.mmr_data = {player["name"]: int(player["mmr"]) for player in data["players"]}
                    else:
                        log.error(f"Error retrieving ladder players: 'players' key not found in response")

    async def get_mmr(self, player_name: str) -> int | None:
        async with self.lock:
            return self.mmr_data.get(player_name)
