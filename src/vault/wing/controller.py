"""Behringer Wing Rack controller.

Communicates with the Wing over OSC/UDP on port 2223. Provides methods for
common mixing operations: fader levels, mute, EQ, channel naming, bus sends,
effects, scenes, and real-time metering.

Protocol reference: WING Remote Protocols v3.0.6 by Patrick-Gilles Maillot.

Connection lifecycle:
    1. Send b"WING?" to port 2223 to discover/handshake
    2. Wing responds with console info
    3. Send OSC messages for control; poll or subscribe for updates
    4. Subscriptions time out after 10 seconds -- must be renewed

The Wing supports exactly 1 OSC subscription client at a time.
"""

from __future__ import annotations

import logging
import select
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from vault.wing.osc import OscMessage

logger = logging.getLogger(__name__)

# Wing default OSC port
WING_OSC_PORT = 2223

# Discovery payload
WING_DISCOVERY = b"WING\x00"

# Subscription renewal interval (Wing times out after 10s)
SUBSCRIPTION_INTERVAL = 8.0

# Default receive timeout in seconds
RECV_TIMEOUT = 2.0


@dataclass
class WingInfo:
    """Information about a discovered Wing console."""

    ip: str
    name: str = ""
    firmware: str = ""
    model: str = ""


@dataclass
class WingController:
    """Control a Behringer Wing / Wing Rack mixer over OSC/UDP.

    Args:
        ip: IP address of the Wing console.
        port: OSC port (default 2223).
        timeout: Socket receive timeout in seconds.
    """

    ip: str
    port: int = WING_OSC_PORT
    timeout: float = RECV_TIMEOUT

    _sock: socket.socket | None = field(default=None, init=False, repr=False)
    _connected: bool = field(default=False, init=False, repr=False)
    _subscription_thread: threading.Thread | None = field(
        default=None, init=False, repr=False
    )
    _subscription_active: bool = field(default=False, init=False, repr=False)
    _state: dict[str, int | float | str] = field(
        default_factory=dict, init=False, repr=False
    )
    _callbacks: list[Callable[[str, int | float | str], None]] = field(
        default_factory=list, init=False, repr=False
    )

    # ── Connection ──────────────────────────────────────────────────

    def connect(self) -> WingInfo:
        """Open a UDP socket and handshake with the Wing.

        Returns:
            WingInfo with console details.

        Raises:
            ConnectionError: If the Wing does not respond.
        """
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.settimeout(self.timeout)

        # Send discovery / handshake
        self._sock.sendto(WING_DISCOVERY, (self.ip, self.port))

        try:
            data, addr = self._sock.recvfrom(4096)
        except socket.timeout:
            self._sock.close()
            self._sock = None
            raise ConnectionError(
                f"No response from Wing at {self.ip}:{self.port}. "
                "Check the IP address and that the Wing is powered on."
            )

        self._connected = True
        info = WingInfo(ip=addr[0])

        # Wing responds with its identity info
        try:
            msg = OscMessage.decode(data)
            if msg.args:
                parts = [str(v) for _, v in msg.args]
                if len(parts) >= 1:
                    info.model = parts[0]
                if len(parts) >= 2:
                    info.firmware = parts[1]
                if len(parts) >= 3:
                    info.name = parts[2]
            logger.info("Connected to Wing: %s", info)
        except Exception:
            # Some firmware versions respond with raw bytes instead of OSC
            logger.info("Connected to Wing at %s (raw handshake)", addr[0])

        return info

    def close(self) -> None:
        """Close the connection and stop any subscription thread."""
        self._subscription_active = False
        if self._subscription_thread and self._subscription_thread.is_alive():
            self._subscription_thread.join(timeout=3.0)
        self._subscription_thread = None

        if self._sock:
            self._sock.close()
            self._sock = None
        self._connected = False

    @property
    def connected(self) -> bool:
        """Whether the controller has an active connection."""
        return self._connected

    def _ensure_connected(self) -> None:
        if not self._connected or not self._sock:
            raise ConnectionError("Not connected to Wing. Call connect() first.")

    # ── Low-level send/receive ──────────────────────────────────────

    def send(self, msg: OscMessage) -> None:
        """Send a raw OSC message to the Wing."""
        self._ensure_connected()
        assert self._sock is not None
        self._sock.sendto(msg.encode(), (self.ip, self.port))

    def send_and_receive(self, msg: OscMessage, timeout: float | None = None) -> OscMessage | None:
        """Send an OSC message and wait for a response.

        Returns:
            The response OscMessage, or None on timeout.
        """
        self._ensure_connected()
        assert self._sock is not None

        self._sock.sendto(msg.encode(), (self.ip, self.port))

        t = timeout or self.timeout
        ready, _, _ = select.select([self._sock], [], [], t)
        if ready:
            data, _ = self._sock.recvfrom(32768)
            try:
                return OscMessage.decode(data)
            except Exception:
                logger.debug("Could not decode response: %d bytes", len(data))
                return None
        return None

    def query(self, address: str) -> OscMessage | None:
        """Query the current value at an OSC address.

        Send the address with no arguments to request the current value.
        The Wing responds with the same address and the current value(s).
        """
        return self.send_and_receive(OscMessage(address))

    # ── Fader control ───────────────────────────────────────────────

    def set_fader(self, target: str, level: float) -> None:
        """Set a fader level.

        Args:
            target: Path prefix, e.g. "/ch/1", "/bus/3", "/main/1", "/mtx/2".
            level: Fader position from 0.0 (off / -inf) to 1.0 (unity / +10).
        """
        level = max(0.0, min(1.0, level))
        msg = OscMessage(f"{target}/fdr").add_float(level)
        self.send(msg)
        self._state[f"{target}/fdr"] = level

    def get_fader(self, target: str) -> float | None:
        """Query the current fader level (0.0 to 1.0)."""
        resp = self.query(f"{target}/fdr")
        if resp and resp.args:
            # Wing returns (string_repr, raw_float, db_float) -- we want the raw float
            for tag, val in resp.args:
                if tag == "f":
                    return float(val)
        return None

    def set_fader_db(self, target: str, db: float) -> None:
        """Set a fader level in dB.

        Args:
            target: Path prefix, e.g. "/ch/1".
            db: Level in dB (e.g. -6.0, 0.0, +10.0).
        """
        msg = OscMessage(f"{target}/fdr").add_string(str(db))
        self.send(msg)

    # ── Mute control ────────────────────────────────────────────────

    def set_mute(self, target: str, muted: bool) -> None:
        """Mute or unmute a channel/bus/main/matrix.

        Args:
            target: Path prefix, e.g. "/ch/1", "/bus/3".
            muted: True to mute, False to unmute.
        """
        msg = OscMessage(f"{target}/mute").add_int(1 if muted else 0)
        self.send(msg)
        self._state[f"{target}/mute"] = 1 if muted else 0

    def get_mute(self, target: str) -> bool | None:
        """Query the mute state. Returns True if muted, False if not, None on error."""
        resp = self.query(f"{target}/mute")
        if resp and resp.args:
            for tag, val in resp.args:
                if tag == "i":
                    return bool(val)
        return None

    def toggle_mute(self, target: str) -> bool | None:
        """Toggle the mute state. Returns the new mute state."""
        current = self.get_mute(target)
        if current is not None:
            new_state = not current
            self.set_mute(target, new_state)
            return new_state
        return None

    # ── Channel naming ──────────────────────────────────────────────

    def set_name(self, target: str, name: str) -> None:
        """Set the display name of a channel/bus/main/source.

        Args:
            target: Path prefix, e.g. "/ch/1", "/src/1", "/bus/3".
            name: Display name (up to ~12 characters shown on console).
        """
        msg = OscMessage(f"{target}/name").add_string(name)
        self.send(msg)
        self._state[f"{target}/name"] = name

    def get_name(self, target: str) -> str | None:
        """Query the display name of a channel/bus/main/source."""
        resp = self.query(f"{target}/name")
        if resp and resp.args:
            for tag, val in resp.args:
                if tag == "s":
                    return str(val)
        return None

    # ── Channel color ───────────────────────────────────────────────

    def set_color(self, target: str, color: int) -> None:
        """Set the scribble-strip color index.

        Args:
            target: Path prefix, e.g. "/ch/1".
            color: Color index (0-15, console-dependent mapping).
        """
        msg = OscMessage(f"{target}/col").add_int(color)
        self.send(msg)

    # ── Source / headamp control ────────────────────────────────────

    def set_source_gain(self, source: int, gain_db: float) -> None:
        """Set the preamp gain for a physical source input.

        Args:
            source: Source number (1-48).
            gain_db: Gain in dB (typically -6 to +60 depending on source type).
        """
        msg = OscMessage(f"/src/{source}/ha/gain").add_string(str(gain_db))
        self.send(msg)

    def set_phantom(self, source: int, enabled: bool) -> None:
        """Enable or disable +48V phantom power on a source.

        Args:
            source: Source number (1-48).
            enabled: True to enable phantom power.
        """
        msg = OscMessage(f"/src/{source}/ha/phantom").add_int(1 if enabled else 0)
        self.send(msg)

    # ── EQ control ──────────────────────────────────────────────────

    def set_eq_on(self, target: str, enabled: bool) -> None:
        """Enable or disable the EQ on a channel/bus.

        Args:
            target: Path prefix, e.g. "/ch/1", "/bus/3".
            enabled: True to enable EQ.
        """
        msg = OscMessage(f"{target}/eq/on").add_int(1 if enabled else 0)
        self.send(msg)

    def set_eq_band(
        self,
        target: str,
        band: int,
        *,
        freq: float | None = None,
        gain: float | None = None,
        q: float | None = None,
        band_type: int | None = None,
    ) -> None:
        """Set parameters on an EQ band.

        Channels have 6 parametric bands (1-6).
        Buses, mains, and matrices have 8 parametric bands (1-8).

        Args:
            target: Path prefix, e.g. "/ch/1".
            band: Band number (1-based).
            freq: Frequency in Hz.
            gain: Gain in dB.
            q: Q factor / bandwidth.
            band_type: Band type index (0=parametric, etc.).
        """
        base = f"{target}/eq/{band}"
        if freq is not None:
            self.send(OscMessage(f"{base}/f").add_float(freq))
        if gain is not None:
            self.send(OscMessage(f"{base}/g").add_float(gain))
        if q is not None:
            self.send(OscMessage(f"{base}/q").add_float(q))
        if band_type is not None:
            self.send(OscMessage(f"{base}/typ").add_int(band_type))

    def set_lowcut(self, target: str, freq: float, enabled: bool = True) -> None:
        """Set the low-cut (high-pass) filter.

        Args:
            target: Path prefix, e.g. "/ch/1".
            freq: Cutoff frequency in Hz.
            enabled: True to enable the filter.
        """
        self.send(OscMessage(f"{target}/eq/lc/on").add_int(1 if enabled else 0))
        self.send(OscMessage(f"{target}/eq/lc/f").add_float(freq))

    def set_highcut(self, target: str, freq: float, enabled: bool = True) -> None:
        """Set the high-cut (low-pass) filter.

        Args:
            target: Path prefix, e.g. "/ch/1".
            freq: Cutoff frequency in Hz.
            enabled: True to enable the filter.
        """
        self.send(OscMessage(f"{target}/eq/hc/on").add_int(1 if enabled else 0))
        self.send(OscMessage(f"{target}/eq/hc/f").add_float(freq))

    # ── Bus sends ───────────────────────────────────────────────────

    def set_send_level(self, channel: int, bus: int, level: float) -> None:
        """Set the send level from a channel to a bus.

        Args:
            channel: Input channel number (1-40).
            bus: Bus number (1-16).
            level: Send level 0.0 to 1.0.
        """
        level = max(0.0, min(1.0, level))
        msg = OscMessage(f"/ch/{channel}/send/{bus}/lvl").add_float(level)
        self.send(msg)

    def set_send_on(self, channel: int, bus: int, enabled: bool) -> None:
        """Enable or disable a channel-to-bus send.

        Args:
            channel: Input channel number (1-40).
            bus: Bus number (1-16).
            enabled: True to enable the send.
        """
        msg = OscMessage(f"/ch/{channel}/send/{bus}/on").add_int(1 if enabled else 0)
        self.send(msg)

    def set_send_pan(self, channel: int, bus: int, pan: float) -> None:
        """Set the send pan from a channel to a stereo bus.

        Args:
            channel: Input channel number (1-40).
            bus: Bus number (1-16).
            pan: Pan position from -1.0 (left) to +1.0 (right).
        """
        pan = max(-1.0, min(1.0, pan))
        msg = OscMessage(f"/ch/{channel}/send/{bus}/pan").add_float(pan)
        self.send(msg)

    # ── DCA control ─────────────────────────────────────────────────

    def set_dca_fader(self, dca: int, level: float) -> None:
        """Set a DCA group fader level.

        Args:
            dca: DCA number (1-8).
            level: Fader position 0.0 to 1.0.
        """
        self.set_fader(f"/dca/{dca}", level)

    def set_dca_mute(self, dca: int, muted: bool) -> None:
        """Mute or unmute a DCA group."""
        self.set_mute(f"/dca/{dca}", muted)

    # ── Effects ─────────────────────────────────────────────────────

    def set_fx_param(self, slot: int, param: str, value: float | int | str) -> None:
        """Set an effect parameter by name.

        The Wing uses descriptive parameter names (not numbered like the X32).
        E.g., "time", "pdel", "dcy", "mix", "lvl".

        Args:
            slot: FX slot number (1-16; slots 1-8 are premium, 9-16 standard).
            param: Parameter name (e.g. "time", "pdel", "dcy").
            value: Parameter value.
        """
        msg = OscMessage(f"/fx/{slot}/{param}")
        if isinstance(value, int):
            msg.add_int(value)
        elif isinstance(value, float):
            msg.add_float(value)
        else:
            msg.add_string(str(value))
        self.send(msg)

    def set_fx_mute(self, slot: int, muted: bool) -> None:
        """Mute/unmute an FX slot."""
        self.set_mute(f"/fx/{slot}", muted)

    # ── Scenes ──────────────────────────────────────────────────────

    def load_scene(self, scene_number: int) -> None:
        """Load (recall) a scene by number.

        Args:
            scene_number: Scene index (0-based in some firmware, 1-based in others).
        """
        msg = OscMessage("/-snap/load").add_int(scene_number)
        self.send(msg)

    def save_scene(self, scene_number: int) -> None:
        """Save the current state to a scene slot."""
        msg = OscMessage("/-snap/save").add_int(scene_number)
        self.send(msg)

    # ── Pan ─────────────────────────────────────────────────────────

    def set_pan(self, target: str, pan: float) -> None:
        """Set the pan position of a channel/bus.

        Args:
            target: Path prefix, e.g. "/ch/1".
            pan: Pan position from -1.0 (left) to +1.0 (right).
        """
        pan = max(-1.0, min(1.0, pan))
        msg = OscMessage(f"{target}/pan").add_float(pan)
        self.send(msg)

    # ── Solo ────────────────────────────────────────────────────────

    def set_solo(self, target: str, soloed: bool) -> None:
        """Set the solo state of a channel/bus.

        Args:
            target: Path prefix, e.g. "/ch/1".
            soloed: True to solo, False to unsolo.
        """
        msg = OscMessage(f"{target}/solo").add_int(1 if soloed else 0)
        self.send(msg)

    # ── Gate / Dynamics ─────────────────────────────────────────────

    def set_gate_on(self, target: str, enabled: bool) -> None:
        """Enable or disable the noise gate on a channel."""
        msg = OscMessage(f"{target}/gate/on").add_int(1 if enabled else 0)
        self.send(msg)

    def set_gate_threshold(self, target: str, threshold_db: float) -> None:
        """Set the gate threshold in dB."""
        msg = OscMessage(f"{target}/gate/thr").add_float(threshold_db)
        self.send(msg)

    def set_comp_on(self, target: str, enabled: bool) -> None:
        """Enable or disable the compressor on a channel."""
        msg = OscMessage(f"{target}/dyn/on").add_int(1 if enabled else 0)
        self.send(msg)

    def set_comp_threshold(self, target: str, threshold_db: float) -> None:
        """Set the compressor threshold in dB."""
        msg = OscMessage(f"{target}/dyn/thr").add_float(threshold_db)
        self.send(msg)

    def set_comp_ratio(self, target: str, ratio: float) -> None:
        """Set the compressor ratio (e.g. 4.0 for 4:1)."""
        msg = OscMessage(f"{target}/dyn/ratio").add_float(ratio)
        self.send(msg)

    # ── Subscription / real-time updates ────────────────────────────

    def subscribe(self, callback: Callable[[str, int | float | str], None]) -> None:
        """Register a callback for real-time parameter changes.

        The callback receives (address, value) whenever the Wing reports
        a parameter change. Only 1 OSC subscription client is supported
        by the Wing at a time.

        The subscription is renewed automatically every 8 seconds.
        """
        self._callbacks.append(callback)

        if not self._subscription_active:
            self._subscription_active = True
            self._subscription_thread = threading.Thread(
                target=self._subscription_loop, daemon=True
            )
            self._subscription_thread.start()

    def unsubscribe(self, callback: Callable[[str, int | float | str], None]) -> None:
        """Remove a callback."""
        self._callbacks = [cb for cb in self._callbacks if cb is not callback]
        if not self._callbacks:
            self._subscription_active = False

    def _subscription_loop(self) -> None:
        """Background thread that renews subscriptions and dispatches updates."""
        last_renew = 0.0

        while self._subscription_active and self._sock:
            now = time.monotonic()

            # Renew subscription every SUBSCRIPTION_INTERVAL seconds
            if now - last_renew >= SUBSCRIPTION_INTERVAL:
                try:
                    renew_msg = OscMessage("/#456/*S")
                    self._sock.sendto(renew_msg.encode(), (self.ip, self.port))
                    last_renew = now
                except OSError:
                    break

            # Check for incoming messages
            try:
                ready, _, _ = select.select([self._sock], [], [], 0.5)
                if ready:
                    data, _ = self._sock.recvfrom(32768)
                    try:
                        msg = OscMessage.decode(data)
                        if msg.args:
                            value = msg.args[0][1]
                            self._state[msg.address] = value
                            for cb in self._callbacks:
                                try:
                                    cb(msg.address, value)
                                except Exception:
                                    logger.exception("Callback error")
                    except Exception:
                        pass
            except (OSError, ValueError):
                break

    # ── Batch operations ────────────────────────────────────────────

    def set_node(self, **params: int | float | str) -> None:
        """Set multiple parameters in a single OSC node message.

        The Wing supports batch parameter setting using the node system.
        Params keys use dots instead of slashes, e.g.:
            wing.set_node(**{"ch.1.fdr": 0.75, "ch.1.mute": 0})

        Args:
            params: Mapping of dot-separated paths to values.
        """
        parts = []
        for path, value in params.items():
            if isinstance(value, bool):
                parts.append(f"{path},{1 if value else 0}")
            else:
                parts.append(f"{path},{value}")

        payload = ",".join(parts)
        msg = OscMessage("/").add_string(payload)
        self.send(msg)

    # ── Convenience: bulk mute/unmute ───────────────────────────────

    def mute_all_channels(self, channels: range | list[int] | None = None) -> None:
        """Mute a range of input channels.

        Args:
            channels: Channel numbers to mute. Defaults to all 40 channels.
        """
        if channels is None:
            channels = range(1, 41)
        for ch in channels:
            self.set_mute(f"/ch/{ch}", True)

    def unmute_all_channels(self, channels: range | list[int] | None = None) -> None:
        """Unmute a range of input channels."""
        if channels is None:
            channels = range(1, 41)
        for ch in channels:
            self.set_mute(f"/ch/{ch}", False)

    # ── State cache ─────────────────────────────────────────────────

    @property
    def state(self) -> dict[str, int | float | str]:
        """Return the local state cache of known parameter values.

        This cache is populated by set_* calls and subscription updates.
        It does not query the Wing -- use query() for live values.
        """
        return dict(self._state)

    # ── Discovery (static) ──────────────────────────────────────────

    @staticmethod
    def discover(timeout: float = 3.0, port: int = WING_OSC_PORT) -> list[WingInfo]:
        """Discover Wing consoles on the local network via UDP broadcast.

        Args:
            timeout: How long to listen for responses.
            port: UDP port to broadcast on.

        Returns:
            List of discovered WingInfo objects.
        """
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(timeout)

        sock.sendto(WING_DISCOVERY, ("<broadcast>", port))

        found: list[WingInfo] = []
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            sock.settimeout(remaining)
            try:
                data, addr = sock.recvfrom(4096)
                info = WingInfo(ip=addr[0])
                try:
                    msg = OscMessage.decode(data)
                    if msg.args:
                        parts = [str(v) for _, v in msg.args]
                        if len(parts) >= 1:
                            info.model = parts[0]
                        if len(parts) >= 2:
                            info.firmware = parts[1]
                        if len(parts) >= 3:
                            info.name = parts[2]
                except Exception:
                    pass
                found.append(info)
            except socket.timeout:
                break

        sock.close()
        return found

    # ── String representation ───────────────────────────────────────

    def __repr__(self) -> str:
        status = "connected" if self._connected else "disconnected"
        return f"WingController({self.ip}:{self.port}, {status})"
