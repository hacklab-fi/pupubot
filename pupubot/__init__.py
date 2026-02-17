from typing import Type

import asyncio
from mautrix.errors.request import MNotFound, MatrixStandardRequestError
from mautrix.types import Format, MessageType, TextMessageEventContent
from mautrix.util import markdown
from mautrix.util.config import BaseProxyConfig, ConfigUpdateHelper
from maubot.handlers import command, web
from maubot.matrix import MaubotHTMLParser
from maubot import Plugin, MessageEvent
from aiohttp.web import Request, Response, json_response
import json

class Config(BaseProxyConfig):
    def do_update(self, helper: ConfigUpdateHelper) -> None:
        helper.copy("tokens")

class BotException(Exception):
    pass

class Pupubot(Plugin):
    async def start(self) -> None:
        self.config.load_and_update()
        self.log.debug("Webapp URL is %s", self.webapp_url)

    async def stop(self) -> None:
        pass

    @classmethod
    def get_config_class(cls) -> Type[BaseProxyConfig]:
        return Config

    async def find_matrix_pm(self, mxid: str) -> str:
        all_dms = await self.client.get_account_data('m.direct')
        dm_list = all_dms.get(mxid)
        if not dm_list:
            return None
        else:
            # Of many, pick the last (most likely newest)
            return dm_list[-1]

    async def craft_message(self, data, typ: MessageType = MessageType.TEXT):
        plain = data.get('plain')
        md = data.get('md')
        html = data.get('html')

        if md is not None:
            if html is not None:
                raise BotException("Do not provide both md and html")
            html = markdown.render(md)
        elif html is None and plain is None:
            raise BotException("Invalid combination of inputs")

        if plain is None:
            plain = (await MaubotHTMLParser().parse(html)).text

        if html is None:
            content = TextMessageEventContent(typ)
            content.body = plain
        else:
            content = TextMessageEventContent(typ, format=Format.HTML)
            content.formatted_body = html
            content.body = plain

        # Link previews
        if not self.config["link_previews"]:
            content["com.beeper.linkpreviews"] = []

        return content

    def auth(self, req: Request) -> None:
        key = req.headers.get("authorization")
        valids = self.config["tokens"]
        if key is None:
            raise BotException("Authorization header missing")
        if not valids:
            raise BotException("No authentication tokens configured")
        if key not in valids:
            raise BotException("Unauthorized")

    @web.get("/directs")
    async def web_directs(self, req: Request) -> Response:
        try:
            self.auth(req)
            dms = await self.client.get_account_data('m.direct')
            return json_response(dms)
        except BotException as e:
            return json_response({"error": str(e), "source": "bot"})

    @web.post("/post/matrix/pm/{id}")
    async def web_matrix_pm(self, req: Request) -> Response:
        try:
            self.auth(req)

            # Preparing message contents
            try:
                data = await req.json()
            except json.JSONDecodeError as e:
                raise BotException("Invalid JSON given")
            content = await self.craft_message(data)

            # Finding the room and posting the message
            room_id = await self.find_matrix_pm(req.match_info["id"])
            if room_id is None:
                raise BotException("No PM open")

            event_id = await self.client.send_message(room_id, content)
            return json_response({"room": room_id, "event": event_id})
        except MatrixStandardRequestError as e:
            return json_response({"error": e.message, "source": "matrix"})
        except BotException as e:
            return json_response({"error": str(e), "source": "bot"})

    @web.post("/post/matrix/room/{alias}")
    async def web_matrix_alias(self, req: Request) -> Response:
        try:
            self.auth(req)

            # Preparing message contents
            try:
                data = await req.json()
            except json.JSONDecodeError as e:
                raise BotException("Invalid JSON given")
            content = await self.craft_message(data)

            # Finding the room and posting the message
            room_id = await self.client.join_room(req.match_info["alias"])
            if room_id is None:
                raise BotException("Unable to find room ID")

            event_id = await self.client.send_message(room_id, content)
            return json_response({"room": room_id, "event": event_id})
        except MatrixStandardRequestError as e:
            return json_response({"error": e.message, "source": "matrix"})
        except BotException as e:
            return json_response({"error": str(e), "source": "bot"})
