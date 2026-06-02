#!/usr/bin/env python3
"""
trader_app.py – Professional alert display for receiving arbitrage/quotation alerts.

Listens on a TCP port, validates a shared secret, shows the last 10 alerts
in a slick CustomTkinter GUI, flashes new alerts 5 times, and optionally
reads them aloud.
"""

import logging
import queue
import socket
import threading
import time
from collections import deque
from datetime import datetime
from typing import Optional

import customtkinter as ctk

# ----------------------------------------------------------------------
# Configuration – adjust per receiver machine
# ----------------------------------------------------------------------
LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = 11000
SHARED_SECRET = "s3cret1"          # Must match dispatcher whitelist
MAX_ALERTS = 10                    # Number of alerts to keep in the list
FLASH_COUNT = 5
FLASH_INTERVAL_MS = 150            # milliseconds between flash toggles

# TTS – cross‑platform, using OS‑native engines
try:
    import platform
    import subprocess

    def speak(text: str):
        """Speak text using the system's default voice."""
        system = platform.system()
        try:
            if system == "Darwin":
                subprocess.run(["say", text], check=True, timeout=10)
            elif system == "Linux":
                subprocess.run(["espeak", "-v", "en", text], check=True, timeout=10)
            elif system == "Windows":
                # Requires pywin32; fallback if not installed
                import win32com.client  # type: ignore
                speaker = win32com.client.Dispatch("SAPI.SpVoice")
                speaker.Speak(text)
        except Exception:
            logging.getLogger("trader_app").warning("TTS failed", exc_info=True)
except ImportError:
    speak = lambda text: None       # Noop if dependencies missing

# ----------------------------------------------------------------------
# Thread‑safe queue for incoming alerts
# ----------------------------------------------------------------------
alert_queue: queue.Queue = queue.Queue()

# ----------------------------------------------------------------------
# Alert Server (runs in a background thread)
# ----------------------------------------------------------------------
logger = logging.getLogger("trader_app.server")


class AlertServer(threading.Thread):
    """Accepts TCP connections, validates secret, and pushes alerts to the queue."""

    def __init__(self, host: str, port: int, secret: str):
        super().__init__(daemon=True)
        self.host = host
        self.port = port
        self.secret = secret

    def run(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.listen(5)
            logger.info("Listening on %s:%d", self.host, self.port)

            while True:
                try:
                    conn, addr = sock.accept()
                    logger.info("Connection from %s", addr)
                    threading.Thread(
                        target=self._handle_connection,
                        args=(conn, addr),
                        daemon=True,
                    ).start()
                except Exception:
                    logger.exception("Accept error")

    def _handle_connection(self, conn: socket.socket, addr):
        """Read lines, check secret, enqueue valid alerts."""
        try:
            with conn:
                buffer = b""
                while True:
                    data = conn.recv(4096)
                    if not data:
                        break
                    buffer += data
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        self._process_line(line.decode().strip(), addr)
        except Exception:
            logger.exception("Error reading from %s", addr)

    def _process_line(self, line: str, addr):
        if not line:
            return
        # Verify secret prefix "SECRET:message"
        if not line.startswith(self.secret + ":"):
            logger.warning("Invalid secret from %s, ignored", addr)
            return
        # Extract alert text
        alert_text = line[len(self.secret) + 1:]
        if not alert_text:
            return
        timestamp = datetime.now().strftime("%H:%M:%S")
        logger.info("Alert from %s: %s", addr, alert_text)
        alert_queue.put((alert_text, timestamp))

# ----------------------------------------------------------------------
# GUI Application
# ----------------------------------------------------------------------
class AlertApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Trader Alerts")
        self.geometry("700x500")
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        # Internal state
        self.alerts: deque = deque(maxlen=MAX_ALERTS)
        self.tts_enabled = ctk.BooleanVar(value=True)
        self.flash_ids = []          # after() ids for flash animation

        # Build UI
        self._build_ui()

        # Start alert server thread
        self.server = AlertServer(LISTEN_HOST, LISTEN_PORT, SHARED_SECRET)
        self.server.start()

        # Start polling the queue on the GUI thread
        self.after(100, self._poll_queue)

        # Graceful shutdown
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        """Construct the sleek, professional‑looking layout."""
        # ---------- Top bar ----------
        top_frame = ctk.CTkFrame(self, corner_radius=0)
        top_frame.pack(fill="x", padx=0, pady=0)

        title_label = ctk.CTkLabel(
            top_frame,
            text="🔔 Live Alert Feed",
            font=ctk.CTkFont(size=20, weight="bold"),
        )
        title_label.pack(side="left", padx=20, pady=15)

        # TTS toggle
        tts_switch = ctk.CTkSwitch(
            top_frame,
            text="Text‑to‑Speech",
            variable=self.tts_enabled,
            command=self._toggle_tts,
            font=ctk.CTkFont(size=14),
        )
        tts_switch.pack(side="right", padx=20, pady=15)

        # ---------- Alert list area ----------
        list_frame = ctk.CTkFrame(self, corner_radius=8)
        list_frame.pack(fill="both", expand=True, padx=20, pady=(0, 20))

        # Scrollable text box for alerts (read‑only)
        self.alert_textbox = ctk.CTkTextbox(
            list_frame,
            font=ctk.CTkFont(family="Segoe UI", size=14),
            wrap="word",
            state="disabled",
            corner_radius=6,
            border_width=1,
            border_color="#3a3a3a",
        )
        self.alert_textbox.pack(fill="both", expand=True, padx=5, pady=5)

        # Configure tags for flashing
        self.alert_textbox.tag_config("normal", foreground="#cfcfcf")
        self.alert_textbox.tag_config("flash_on", foreground="#ffcc00", background="#333333")
        self.alert_textbox.tag_config("flash_off", foreground="#ffffff")

    def _toggle_tts(self):
        """Log the TTS state change; speech is checked at alert time."""
        state = "ON" if self.tts_enabled.get() else "OFF"
        logger.info("Text‑to‑Speech toggled %s", state)

    def _poll_queue(self):
        """Process any alerts waiting in the thread‑safe queue."""
        try:
            while True:
                alert_text, timestamp = alert_queue.get_nowait()
                self._add_alert(alert_text, timestamp)
        except queue.Empty:
            pass
        finally:
            self.after(100, self._poll_queue)   # keep polling

    def _add_alert(self, text: str, timestamp: str):
        """Add a new alert, update the display, flash it, and speak if enabled."""
        # Store alert
        self.alerts.append((text, timestamp))

        # Refresh the text box with last MAX_ALERTS
        self._refresh_display()

        # Flash the newly inserted line (last line in textbox)
        if self.alerts:
            self._flash_last_line()

        # Speak if enabled
        if self.tts_enabled.get():
            speak(text)

    def _refresh_display(self):
        """Rewrite the entire textbox with the stored alerts."""
        self.alert_textbox.configure(state="normal")
        self.alert_textbox.delete("1.0", "end")

        for text, ts in self.alerts:
            line = f"[{ts}] {text}\n"
            self.alert_textbox.insert("end", line, "normal")

        self.alert_textbox.see("end")
        self.alert_textbox.configure(state="disabled")

    def _flash_last_line(self):
        """Make the last line in the textbox flash FLASH_COUNT times."""
        # Cancel any ongoing flash
        for after_id in self.flash_ids:
            self.after_cancel(after_id)
        self.flash_ids.clear()

        # Get the line number of the last alert
        # Since each alert occupies one line, line count = number of alerts + 1 (for trailing newline)
        line_count = len(self.alerts)
        if line_count == 0:
            return

        # Coordinates: "line.0" to "line.end"
        start_idx = f"{line_count}.0"
        end_idx = f"{line_count}.end"

        # Toggle between tags to create the flashing effect
        def toggle(remaining):
            if remaining <= 0:
                # Restore normal tag
                self.alert_textbox.tag_add("normal", start_idx, end_idx)
                self.flash_ids.clear()
                return
            if remaining % 2 == 0:
                self.alert_textbox.tag_add("flash_on", start_idx, end_idx)
            else:
                self.alert_textbox.tag_add("flash_off", start_idx, end_idx)

            after_id = self.after(FLASH_INTERVAL_MS, toggle, remaining - 1)
            self.flash_ids.append(after_id)

        toggle(FLASH_COUNT * 2)   # 5 full on‑off cycles = 10 toggles

    def _on_close(self):
        """Clean shutdown."""
        logger.info("Shutting down application")
        self.server = None   # Daemon thread will exit when process ends
        self.destroy()


# ----------------------------------------------------------------------
# Main entry point
# ----------------------------------------------------------------------
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    logger.info("Starting Trader Alert App")
    app = AlertApp()
    app.mainloop()