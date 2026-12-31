"""Requests to Telegram that survive a short connection drop.

About once an hour the server can't open a connection to Telegram for a moment (httpx.ConnectError)
and the player's tap got no answer at all. Nothing was sent when connecting failed, so trying again can't
do anything twice. A timeout is NOT retried: that request may already have arrived."""
from __future__ import annotations

import asyncio

import httpx
from telegram.error import NetworkError
from telegram.request import HTTPXRequest

PAUSES = (0.3, 1.0, 2.5)


def install_connect_retry() -> None:
    original = HTTPXRequest.do_request
    if getattr(original, "_retries_connect", False):
        return

    async def do_request(self, *args, **kwargs):
        for pause in PAUSES:
            try:
                return await original(self, *args, **kwargs)
            except NetworkError as exc:
                if not isinstance(exc.__cause__, httpx.ConnectError):
                    raise
                await asyncio.sleep(pause)
        return await original(self, *args, **kwargs)

    do_request._retries_connect = True
    HTTPXRequest.do_request = do_request
