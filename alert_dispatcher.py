#!/usr/bin/env python3
"""
alert_dispatcher.py from server xyz.

Reads plain‑text alerts from a local Unix socket (or TCP) and broadcasts
them to a static list of pre‑approved receiver machines over TCP.
"""

import asyncio
import json
import logging
import os
import signal
import socket
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set

# ----------------------------------------------------------------------
# Configuration – edit these or load from a file / environment
# ----------------------------------------------------------------------
LISTEN_ADDRESS = "/tmp/alert_dispatcher.sock"  # Unix domain socket
# LISTEN_ADDRESS = ("127.0.0.1", 9999)          # Alternative: TCP on localhost
RECEIVERS = [
    {"host": "192.168.10.11", "port": 11000, "secret": "s3cret1"},
    {"host": "192.168.10.12", "port": 11000, "secret": "s3cret2"},
]
RECONNECT_BASE_DELAY = 1.0       # seconds
RECONNECT_MAX_DELAY = 60.0       # seconds
LOG_LEVEL = logging.INFO

# ----------------------------------------------------------------------
# Logging
# ----------------------------------------------------------------------
logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("alert_dispatcher")

# ----------------------------------------------------------------------
# Core
# ----------------------------------------------------------------------
class AlertDispatcher:
    """Maintains persistent connections to all receivers and broadcasts alerts."""

    def __init__(self, receivers: List[dict]):
        self._receivers = receivers
        self._connections: Dict[str, asyncio.StreamWriter] = {}
        self._tasks: Set[asyncio.Task] = set()
        self._shutdown = False

    async def start(self):
        """Launch a persistent connection task for every receiver."""
        for recv in self._receivers:
            key = f"{recv['host']}:{recv['port']}"
            task = asyncio.create_task(self._maintain_connection(recv, key))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def stop(self):
        """Cancel all connection tasks and close open sockets."""
        self._shutdown = True
        for task in list(self._tasks):
            task.cancel()
        # Wait for tasks to finish cancelling
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for writer in self._connections.values():
            writer.close()
            await writer.wait_closed()
        self._connections.clear()

    async def broadcast(self, message: str):
        """Send a raw message to all currently connected receivers."""
        if not message.endswith("\n"):
            message += "\n"
        dead = []
        for key, writer in self._connections.items():
            try:
                writer.write(message.encode())
                await writer.drain()
            except (ConnectionError, OSError) as exc:
                logger.warning("Failed to send to %s: %s", key, exc)
                dead.append(key)
        # Clean up dead connections – they will be re‑established by the
        # background task.
        for key in dead:
            writer = self._connections.pop(key, None)
            if writer:
                writer.close()

    async def _maintain_connection(self, receiver: dict, key: str):
        """Keep a single TCP connection alive forever, with backoff."""
        host, port, secret = receiver["host"], receiver["port"], receiver["secret"]
        delay = RECONNECT_BASE_DELAY
        while not self._shutdown:
            try:
                reader, writer = await asyncio.open_connection(host, port)
                logger.info("Connected to %s", key)
                self._connections[key] = writer
                delay = RECONNECT_BASE_DELAY  # reset backoff after success
                # Wait until the connection is closed by the remote or an error
                while True:
                    # We don't expect data back; just keep the connection alive
                    # by reading a little to detect closure.
                    data = await reader.read(1024)
                    if not data:
                        break  # EOF – connection closed
                    # Optionally log unexpected data
                    logger.debug("Unexpected data from %s: %r", key, data)
            except (ConnectionError, OSError, asyncio.TimeoutError) as exc:
                logger.warning("Connection to %s failed: %s", exc)
            finally:
                if key in self._connections:
                    writer = self._connections.pop(key)
                    writer.close()
                if self._shutdown:
                    break
                # Backoff before next attempt
                logger.info("Reconnecting to %s in %.1fs", key, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, RECONNECT_MAX_DELAY)

# ----------------------------------------------------------------------
# Alert ingestion (local socket – detection scripts write here)
# ----------------------------------------------------------------------
async def handle_local_client(reader: asyncio.StreamReader,
                              writer: asyncio.StreamWriter,
                              dispatcher: AlertDispatcher):
    """Read lines from a local script and broadcast them."""
    try:
        while True:
            line = await reader.readline()
            if not line:
                break
            alert = line.decode().strip()
            if alert:
                logger.info("Relaying alert: %s", alert)
                await dispatcher.broadcast(alert)
    except Exception:
        logger.exception("Error handling local client")
    finally:
        writer.close()
        await writer.wait_closed()

async def serve_local(dispatcher: AlertDispatcher, address):
    """Start the local listener (Unix socket or TCP)."""
    if isinstance(address, (str, Path)):
        # Unix domain socket
        path = Path(address)
        if path.exists():
            path.unlink()
        server = await asyncio.start_unix_server(
            lambda r, w: handle_local_client(r, w, dispatcher),
            path=str(path)
        )
        logger.info("Listening on Unix socket %s", path)
    else:
        host, port = address
        server = await asyncio.start_server(
            lambda r, w: handle_local_client(r, w, dispatcher),
            host, port
        )
        logger.info("Listening on %s:%d", host, port)
    async with server:
        await server.serve_forever()

# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------
async def main():
    dispatcher = AlertDispatcher(RECEIVERS)
    await dispatcher.start()

    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def shutdown():
        logger.info("Shutdown signal received")
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, shutdown)
        except NotImplementedError:
            # Windows fallback
            signal.signal(sig, lambda s, f: shutdown())

    # Run the local server and the dispatcher concurrently
    server_task = asyncio.create_task(serve_local(dispatcher, LISTEN_ADDRESS))
    await stop_event.wait()
    server_task.cancel()
    await asyncio.gather(server_task, return_exceptions=True)
    await dispatcher.stop()
    logger.info("Dispatcher shut down cleanly")

if __name__ == "__main__":
    asyncio.run(main())