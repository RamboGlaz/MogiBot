from abc import ABC, abstractmethod


class MMRFetcher(ABC):
    @abstractmethod
    async def fetch_mmr(self) -> None:
        """Fetches MMR data for players. This method should be implemented by subclasses to define how MMR data is retrieved from the specific source. (HTTP GET, Google Spreadsheet, etc..)"""

    @abstractmethod
    async def get_mmr(self, player_name: str) -> int:
        """Returns the MMR for a given player name. This method should be implemented by subclasses to define how to retrieve the MMR for a specific player from the fetched data."""
