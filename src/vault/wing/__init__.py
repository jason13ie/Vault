"""Behringer Wing Rack control module.

Provides OSC-based remote control of Behringer Wing/Wing Rack digital mixers
over UDP. No external dependencies required beyond Python's standard library.

Usage:
    from vault.wing import WingController

    wing = WingController("192.168.1.100")
    wing.connect()
    wing.set_fader("/ch/1", 0.75)
    wing.set_mute("/ch/1", True)
    wing.close()
"""

from vault.wing.controller import WingController
from vault.wing.osc import OscMessage

__all__ = ["WingController", "OscMessage"]
