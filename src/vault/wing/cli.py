"""CLI commands for Behringer Wing Rack control.

Adds a `vault wing` command group with subcommands for discovering,
connecting to, and controlling Wing consoles.
"""

from __future__ import annotations

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from vault.wing.controller import WingController

console = Console()


@click.group()
@click.option("--ip", envvar="WING_IP", default=None, help="Wing IP address (or set WING_IP env)")
@click.option("--port", default=2223, help="Wing OSC port (default 2223)")
@click.pass_context
def wing(ctx: click.Context, ip: str | None, port: int) -> None:
    """Control a Behringer Wing / Wing Rack mixer."""
    ctx.ensure_object(dict)
    ctx.obj["wing_ip"] = ip
    ctx.obj["wing_port"] = port


def _get_controller(ctx: click.Context) -> WingController:
    """Get a connected WingController from the Click context."""
    ip = ctx.obj.get("wing_ip")
    if not ip:
        console.print("[red]Error:[/] No Wing IP address. Use --ip or set WING_IP env variable.")
        raise SystemExit(1)
    return WingController(ip=ip, port=ctx.obj.get("wing_port", 2223))


# ── Discovery ──────────────────────────────────────────────────────

@wing.command()
@click.option("--timeout", default=3.0, help="Discovery timeout in seconds")
def discover(timeout: float) -> None:
    """Discover Wing consoles on the local network."""
    console.print("[dim]Scanning for Wing consoles...[/]")
    found = WingController.discover(timeout=timeout)

    if not found:
        console.print("[yellow]No Wing consoles found.[/] Check network connectivity.")
        return

    table = Table(title="Discovered Wing Consoles")
    table.add_column("IP Address", style="bold")
    table.add_column("Model")
    table.add_column("Firmware")
    table.add_column("Name")

    for info in found:
        table.add_row(info.ip, info.model, info.firmware, info.name)

    console.print(table)


# ── Connection test ────────────────────────────────────────────────

@wing.command()
@click.pass_context
def ping(ctx: click.Context) -> None:
    """Test connection to the Wing."""
    ctrl = _get_controller(ctx)
    try:
        info = ctrl.connect()
        console.print(
            Panel(
                f"[green]Connected![/]\n"
                f"  IP:       {info.ip}\n"
                f"  Model:    {info.model or 'N/A'}\n"
                f"  Firmware: {info.firmware or 'N/A'}\n"
                f"  Name:     {info.name or 'N/A'}",
                title="Wing Connection",
                border_style="green",
            )
        )
        ctrl.close()
    except ConnectionError as e:
        console.print(f"[red]Connection failed:[/] {e}")


# ── Fader control ──────────────────────────────────────────────────

@wing.command()
@click.argument("target")
@click.argument("level", type=float)
@click.pass_context
def fader(ctx: click.Context, target: str, level: float) -> None:
    """Set a fader level (0.0 to 1.0).

    TARGET is the path like /ch/1, /bus/3, /main/1, /mtx/2, /dca/1.
    """
    ctrl = _get_controller(ctx)
    ctrl.connect()
    ctrl.set_fader(target, level)
    console.print(f"[green]Set {target} fader to {level:.2f}[/]")
    ctrl.close()


@wing.command()
@click.argument("target")
@click.argument("db", type=float)
@click.pass_context
def fader_db(ctx: click.Context, target: str, db: float) -> None:
    """Set a fader level in dB.

    TARGET is the path like /ch/1, /bus/3, /main/1.
    """
    ctrl = _get_controller(ctx)
    ctrl.connect()
    ctrl.set_fader_db(target, db)
    console.print(f"[green]Set {target} fader to {db} dB[/]")
    ctrl.close()


# ── Mute control ───────────────────────────────────────────────────

@wing.command()
@click.argument("target")
@click.argument("state", type=click.Choice(["on", "off", "toggle"]))
@click.pass_context
def mute(ctx: click.Context, target: str, state: str) -> None:
    """Mute or unmute a channel/bus/main.

    TARGET is the path like /ch/1, /bus/3, /main/1.
    STATE is 'on' (mute), 'off' (unmute), or 'toggle'.
    """
    ctrl = _get_controller(ctx)
    ctrl.connect()

    if state == "toggle":
        result = ctrl.toggle_mute(target)
        label = "muted" if result else "unmuted"
        console.print(f"[green]{target} {label}[/]")
    else:
        muted = state == "on"
        ctrl.set_mute(target, muted)
        label = "muted" if muted else "unmuted"
        console.print(f"[green]{target} {label}[/]")

    ctrl.close()


# ── Naming ─────────────────────────────────────────────────────────

@wing.command()
@click.argument("target")
@click.argument("name")
@click.pass_context
def name(ctx: click.Context, target: str, name: str) -> None:
    """Set the display name of a channel/bus/source.

    TARGET is the path like /ch/1, /src/1, /bus/3.
    """
    ctrl = _get_controller(ctx)
    ctrl.connect()
    ctrl.set_name(target, name)
    console.print(f"[green]Set {target} name to '{name}'[/]")
    ctrl.close()


# ── Source / headamp ───────────────────────────────────────────────

@wing.command()
@click.argument("source", type=int)
@click.argument("gain", type=float)
@click.option("--phantom/--no-phantom", default=None, help="Set phantom power")
@click.pass_context
def headamp(ctx: click.Context, source: int, gain: float, phantom: bool | None) -> None:
    """Set source preamp gain (dB) and optionally phantom power.

    SOURCE is the source number (1-48).
    """
    ctrl = _get_controller(ctx)
    ctrl.connect()
    ctrl.set_source_gain(source, gain)
    console.print(f"[green]Set source {source} gain to {gain} dB[/]")

    if phantom is not None:
        ctrl.set_phantom(source, phantom)
        label = "enabled" if phantom else "disabled"
        console.print(f"[green]Phantom power {label} on source {source}[/]")

    ctrl.close()


# ── EQ ─────────────────────────────────────────────────────────────

@wing.command()
@click.argument("target")
@click.argument("band", type=int)
@click.option("--freq", type=float, help="Frequency in Hz")
@click.option("--gain", type=float, help="Gain in dB")
@click.option("--q", type=float, help="Q factor / bandwidth")
@click.option("--on/--off", "eq_on", default=None, help="Enable/disable EQ")
@click.pass_context
def eq(
    ctx: click.Context,
    target: str,
    band: int,
    freq: float | None,
    gain: float | None,
    q: float | None,
    eq_on: bool | None,
) -> None:
    """Set EQ parameters on a channel/bus.

    TARGET is the path like /ch/1, /bus/3.
    BAND is the EQ band number (1-6 for channels, 1-8 for buses).
    """
    ctrl = _get_controller(ctx)
    ctrl.connect()

    if eq_on is not None:
        ctrl.set_eq_on(target, eq_on)
        label = "enabled" if eq_on else "disabled"
        console.print(f"[green]EQ {label} on {target}[/]")

    ctrl.set_eq_band(target, band, freq=freq, gain=gain, q=q)

    params = []
    if freq is not None:
        params.append(f"freq={freq}Hz")
    if gain is not None:
        params.append(f"gain={gain}dB")
    if q is not None:
        params.append(f"Q={q}")
    if params:
        console.print(f"[green]Set {target} EQ band {band}: {', '.join(params)}[/]")

    ctrl.close()


# ── Bus sends ──────────────────────────────────────────────────────

@wing.command()
@click.argument("channel", type=int)
@click.argument("bus", type=int)
@click.argument("level", type=float)
@click.option("--on/--off", "send_on", default=None, help="Enable/disable send")
@click.pass_context
def send(
    ctx: click.Context, channel: int, bus: int, level: float, send_on: bool | None
) -> None:
    """Set a channel-to-bus send level (0.0 to 1.0).

    CHANNEL is 1-40, BUS is 1-16.
    """
    ctrl = _get_controller(ctx)
    ctrl.connect()

    ctrl.set_send_level(channel, bus, level)
    console.print(f"[green]Set ch {channel} -> bus {bus} send to {level:.2f}[/]")

    if send_on is not None:
        ctrl.set_send_on(channel, bus, send_on)
        label = "enabled" if send_on else "disabled"
        console.print(f"[green]Ch {channel} -> bus {bus} send {label}[/]")

    ctrl.close()


# ── Scenes ─────────────────────────────────────────────────────────

@wing.command()
@click.argument("number", type=int)
@click.option("--save", "do_save", is_flag=True, help="Save instead of load")
@click.pass_context
def scene(ctx: click.Context, number: int, do_save: bool) -> None:
    """Load or save a scene by number."""
    ctrl = _get_controller(ctx)
    ctrl.connect()

    if do_save:
        ctrl.save_scene(number)
        console.print(f"[green]Saved current state to scene {number}[/]")
    else:
        ctrl.load_scene(number)
        console.print(f"[green]Loaded scene {number}[/]")

    ctrl.close()


# ── FX ─────────────────────────────────────────────────────────────

@wing.command()
@click.argument("slot", type=int)
@click.argument("param")
@click.argument("value")
@click.pass_context
def fx(ctx: click.Context, slot: int, param: str, value: str) -> None:
    """Set an effect parameter.

    SLOT is 1-16 (1-8 premium, 9-16 standard).
    PARAM is the parameter name (e.g. time, pdel, dcy, mix).
    VALUE is the parameter value (auto-detected as int/float/string).
    """
    ctrl = _get_controller(ctx)
    ctrl.connect()

    # Auto-detect value type
    parsed_value: int | float | str
    try:
        parsed_value = int(value)
    except ValueError:
        try:
            parsed_value = float(value)
        except ValueError:
            parsed_value = value

    ctrl.set_fx_param(slot, param, parsed_value)
    console.print(f"[green]Set FX slot {slot} {param} = {value}[/]")
    ctrl.close()


# ── Query ──────────────────────────────────────────────────────────

@wing.command()
@click.argument("address")
@click.pass_context
def get(ctx: click.Context, address: str) -> None:
    """Query the current value at an OSC address.

    ADDRESS is any OSC path like /ch/1/fdr, /bus/3/mute, /ch/1/name.
    """
    ctrl = _get_controller(ctx)
    ctrl.connect()

    resp = ctrl.query(address)
    if resp and resp.args:
        table = Table(title=f"Query: {address}")
        table.add_column("Type")
        table.add_column("Value")
        for tag, val in resp.args:
            type_name = {"i": "int", "f": "float", "s": "string", "b": "blob"}.get(tag, tag)
            table.add_row(type_name, str(val))
        console.print(table)
    else:
        console.print(f"[yellow]No response for {address}[/]")

    ctrl.close()


# ── Monitor (live subscription) ────────────────────────────────────

@wing.command()
@click.option("--filter", "addr_filter", default=None, help="Filter by address prefix")
@click.pass_context
def monitor(ctx: click.Context, addr_filter: str | None) -> None:
    """Monitor real-time parameter changes from the Wing.

    Press Ctrl+C to stop. Note: Wing supports only 1 subscription client.
    """
    ctrl = _get_controller(ctx)
    ctrl.connect()

    console.print("[dim]Monitoring Wing changes (Ctrl+C to stop)...[/]\n")

    def on_change(address: str, value: int | float | str) -> None:
        if addr_filter and not address.startswith(addr_filter):
            return
        console.print(f"  [cyan]{address}[/] = [bold]{value}[/]")

    ctrl.subscribe(on_change)

    try:
        import time

        while True:
            time.sleep(0.1)
    except KeyboardInterrupt:
        console.print("\n[dim]Stopped monitoring.[/]")
    finally:
        ctrl.close()
