import os
import sys
import asyncio
import logging
from logging.handlers import RotatingFileHandler
from MogiBot import MogiBot
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv('DISCORD_BOT_TOKEN')
if TOKEN is None:
    print("DISCORD_BOT_TOKEN is not set in the environment file.\nCreate your Discord application and bot, then add the token to the .env file.\n(refer to the README for further instructions)")
    sys.exit(1)

# Create data directory if it doesn't exist
if not os.path.exists('data'):
    os.makedirs('data')

bot = MogiBot()


async def main():
    if TOKEN is not None:
        async with bot:
            await bot.start(TOKEN)

import logging
import os
from logging.handlers import RotatingFileHandler


def setup_logging():
    os.makedirs("logs", exist_ok=True)

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        "logs/bot.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=2,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(file_handler)
    root.addHandler(console_handler)


if __name__ == "__main__":
    setup_logging()
    asyncio.run(main())
