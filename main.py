# on screen timer that increases based on followers, bits, and subs

import asyncio
import logging
import os
from pathlib import Path

from aiohttp import web
from dotenv import load_dotenv
from twitchio import web as twitchioweb
from twitchio import eventsub
from twitchio.ext import commands

from timer import SubathonTimer, subscription_time_seconds

load_dotenv()

# http://localhost:4344/oauth?scopes=channel%3Abot%20channel%3Aread%3Asubscriptions%20user%3Abot%20user%3Aread%3Achat%20moderator%3Aread%3Afollowers%20bits%3Aread&force_verify=true

LOGGER = logging.getLogger(__name__)
OVERLAY_HOST = "127.0.0.1"
OVERLAY_PORT = 8002
OVERLAY_FILE = Path(__file__).with_name("overlay.html")
TIMER_STATE_FILE = Path(__file__).with_name("timer_state.json")
TIMER_APP_KEY = web.AppKey("timer", SubathonTimer)
overlay_clients: set[web.WebSocketResponse] = set()

def setting(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing {name} in .env")
    return value


CLIENT_ID = setting("TWITCH_CLIENT_ID")
CLIENT_SECRET = setting("TWITCH_CLIENT_SECRET")
BOT_ID = setting("TWITCH_BOT_ID")
CHANNEL_ID = setting("TWITCH_CHANNEL_ID")

async def serve_overlay(_: web.Request) -> web.FileResponse:
    return web.FileResponse(OVERLAY_FILE)


async def overlay_websocket(request: web.Request) -> web.WebSocketResponse:
    websocket = web.WebSocketResponse(heartbeat=30)
    await websocket.prepare(request)
    overlay_clients.add(websocket)
    try:
        timer = request.app[TIMER_APP_KEY]
        await websocket.send_json({
            "type": "timer_update",
            "remaining_seconds": timer.remaining_seconds,
        })
        async for _ in websocket:
            pass
    finally:
        overlay_clients.discard(websocket)
    return websocket

async def broadcast_control(payload: dict) -> None:
    for websocket in tuple(overlay_clients):
        if websocket.closed:
            overlay_clients.discard(websocket)
            continue
        try:
            await websocket.send_json(payload)
        except ConnectionResetError:
            LOGGER.info("OBS overlay disconnected while sending an update.")
            overlay_clients.discard(websocket)


async def add_time(timer: SubathonTimer, seconds: int, source: str) -> None:
    timer.add_seconds(seconds)
    timer.save()
    await broadcast_control({
        "type": "timer_update",
        "remaining_seconds": timer.remaining_seconds,
        "added_seconds": seconds,
        "source": source,
    })
    LOGGER.info("Added %s seconds to the timer for %s", seconds, source)


async def run_timer(timer: SubathonTimer) -> None:
    loop = asyncio.get_running_loop()
    last_saved = loop.time()
    while True:
        await broadcast_control({
            "type": "timer_update",
            "remaining_seconds": timer.remaining_seconds,
        })
        if loop.time() - last_saved >= 30:
            timer.save()
            last_saved = loop.time()
        await asyncio.sleep(1)


class ChatBot(commands.AutoBot):
    def __init__(self, timer: SubathonTimer) -> None:
        self.timer = timer
        super().__init__(
            client_id=CLIENT_ID,
            client_secret=CLIENT_SECRET,
            bot_id=BOT_ID,
            owner_id=CHANNEL_ID,
            prefix="!",
            subscriptions=[
                eventsub.ChannelBitsUseSubscription(
                    broadcaster_user_id=CHANNEL_ID
                ),
                eventsub.ChannelFollowSubscription(
                    broadcaster_user_id=CHANNEL_ID,
                    moderator_user_id=BOT_ID,
                ),
                eventsub.ChannelSubscribeSubscription(
                    broadcaster_user_id=CHANNEL_ID
                ),
                eventsub.ChannelSubscribeMessageSubscription(
                    broadcaster_user_id=CHANNEL_ID
                ),
                eventsub.ChannelSubscriptionGiftSubscription(
                    broadcaster_user_id=CHANNEL_ID
                ),
            ],
            force_subscribe=True,
            adapter=twitchioweb.AiohttpAdapter(port=4344)
        )

    async def event_chat_clear_user(self, payload) -> None:
        await broadcast_control({
            "type": "delete_user",
            "user_id": payload.user.id,
        })

    async def event_bits_use(self, payload) -> None:
        await add_time(self.timer, payload.bits * 3, "bits")

    async def event_follow(self, payload) -> None:
        if not self.timer.claim_follow_reward(payload.user.id):
            return
        await add_time(self.timer, 5 * 60, "follow")

    async def event_subscription(self, payload) -> None:
        if not payload.gift:
            await add_time(
                self.timer,
                subscription_time_seconds(payload.tier),
                "subscription",
            )

    async def event_subscription_message(self, payload) -> None:
        await add_time(
            self.timer,
            subscription_time_seconds(payload.tier),
            "resubscription",
        )

    async def event_subscription_gift(self, payload) -> None:
        await add_time(
            self.timer,
            subscription_time_seconds(payload.tier, payload.total),
            "gifted subscriptions",
        )


async def main() -> None:
    timer = SubathonTimer(TIMER_STATE_FILE)
    app = web.Application()
    app.router.add_get("/", serve_overlay)
    app.router.add_get("/ws", overlay_websocket)
    app[TIMER_APP_KEY] = timer
    runner = web.AppRunner(app)
    await runner.setup()
    timer_task = asyncio.create_task(run_timer(timer))
    try:
        site = web.TCPSite(runner, OVERLAY_HOST, OVERLAY_PORT)
        await site.start()
        LOGGER.info("OBS timer overlay available at http://%s:%s", OVERLAY_HOST, OVERLAY_PORT)
        async with ChatBot(timer) as bot:
            await bot.login()
            await bot.start(
                with_adapter=True,
                load_tokens=True,
                save_tokens=True,
            )
    finally:
        timer_task.cancel()
        try:
            await timer_task
        except asyncio.CancelledError:
            pass
        finally:
            timer.save()
            await runner.cleanup()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
