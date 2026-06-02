#!/usr/bin/env python3
"""
alert_receiver.py – Listens for alerts, verifies a shared secret, and shouts them.
"""

import asyncio
import logging
import os
import platform
import subprocess
import sys
from typing import Optional

# ----------------------------------------------------------------------
# Configuration – each receiver has its own secret
# ----------------------------------------------------------------------
LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = 11000
SHARED_SECRET = "s3cret1"          # Must match the dispatcher's entry for this host
LOG_LEVEL = logging.INFO

# ----------------------------------------------------------------------
# Text‑to‑speech (cross‑platform)
# ----------------------------------------------------------------------
def speak(text: str):
    """Speak the alert using the OS native TTS."""
    system = platform.system()
    try:
        if system == "Darwin":
            subprocess.run(["say", text], check=True, timeout=10)
        elif system == "Linux":
            subprocess.run(["espeak", "-v", "en", text], check=True, timeout=10)
        elif system == "Windows":
            import win32com.client  # optional; `pip install pywin32` if needed
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            speaker.Speak(text)
        else:
            logger.warning("TTS not supported on %s", system)
    except Exception as exc:
        logger.error("TTS failed: %s", exc)

# ----------------------------------------------------------------------
# Alert processing
# ----------------------------------------------------------------------
logger = logging.getLogger("alert_receiver")
logging.basicConfig(level=LOG_LEVEL, format="%(asctime)s [%(levelname)s] %(message)s")

async def handle_connection(reader: asyncio.StreamReader,
                            writer: asyncio.StreamWriter):
    """Read lines, validate secret, display and shout."""
    peer = writer.get_extra_info('peername')
    logger.info("Incoming connection from %s", peer)
    try:
        while True:
            line = await reader.readline()
            if not line:
                break
            decoded = line.decode().strip()
            # Validate shared secret prefix: "SECRET:message"
            if not decoded.startswith(SHARED_SECRET + ":"):
                logger.warning("Invalid secret from %s, message ignored", peer)
                continue
            # Extract actual alert text
            alert = decoded[len(SHARED_SECRET) + 1:]
            logger.info("ALERT: %s", alert)
            # Display (could be a GUI popup – here we print loudly)
            print(f"\n*** ALERT *** {alert}\n", flush=True)
            # Shout it
            speak(alert)
    except Exception:
        logger.exception("Error handling connection %s", peer)
    finally:
        logger.info("Closing connection from %s", peer)
        writer.close()
        await writer.wait_closed()

async def main():
    server = await asyncio.start_server(
        handle_connection, LISTEN_HOST, LISTEN_PORT
    )
    addr = server.sockets[0].getsockname()
    logger.info("Listening for alerts on %s:%d", *addr)
    async with server:
        await server.serve_forever()

if __name__ == "__main__":
    asyncio.run(main())