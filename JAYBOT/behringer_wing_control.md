# Behringer Wing Rack Control Skill

## Description
Control a Behringer Wing / Wing Rack digital mixer over OSC/UDP. This skill provides full remote control of the mixer including faders, mutes, EQ, dynamics, bus sends, DCA groups, effects, scenes, and real-time monitoring.

## Configuration
- **Wing IP**: 192.168.5.129
- **OSC Port**: 2223

## Connection
The Wing communicates over OSC/UDP on port 2223. A 5-byte `WING\x00` handshake initiates the session. The Wing supports only 1 OSC subscription client at a time, and subscriptions time out after 10 seconds.

## Available Commands

### Discovery & Connection
| Command | Description |
|---|---|
| `vault wing discover` | Scan the local network for Wing consoles |
| `vault wing --ip 192.168.5.129 ping` | Test connection to the Wing |

### Fader Control
| Command | Description |
|---|---|
| `vault wing --ip 192.168.5.129 fader /ch/1 0.75` | Set channel 1 fader to 75% |
| `vault wing --ip 192.168.5.129 fader /bus/3 0.5` | Set bus 3 fader to 50% |
| `vault wing --ip 192.168.5.129 fader /main/1 0.8` | Set main 1 fader to 80% |
| `vault wing --ip 192.168.5.129 fader /mtx/2 0.6` | Set matrix 2 fader to 60% |
| `vault wing --ip 192.168.5.129 fader /dca/1 0.9` | Set DCA 1 fader to 90% |
| `vault wing --ip 192.168.5.129 fader-db /ch/1 -6.0` | Set channel 1 fader to -6 dB |

### Mute Control
| Command | Description |
|---|---|
| `vault wing --ip 192.168.5.129 mute /ch/1 on` | Mute channel 1 |
| `vault wing --ip 192.168.5.129 mute /ch/1 off` | Unmute channel 1 |
| `vault wing --ip 192.168.5.129 mute /ch/1 toggle` | Toggle channel 1 mute |

### Naming
| Command | Description |
|---|---|
| `vault wing --ip 192.168.5.129 name /ch/1 "Vocals"` | Name channel 1 |
| `vault wing --ip 192.168.5.129 name /src/1 "SM58"` | Name source 1 |
| `vault wing --ip 192.168.5.129 name /bus/3 "Monitors"` | Name bus 3 |

### Source / Headamp
| Command | Description |
|---|---|
| `vault wing --ip 192.168.5.129 headamp 1 24.0` | Set source 1 gain to 24 dB |
| `vault wing --ip 192.168.5.129 headamp 1 24.0 --phantom` | Enable phantom power |
| `vault wing --ip 192.168.5.129 headamp 1 24.0 --no-phantom` | Disable phantom power |

### EQ
| Command | Description |
|---|---|
| `vault wing --ip 192.168.5.129 eq /ch/1 3 --freq 1000 --gain 3.0 --q 1.5` | Set EQ band 3 |
| `vault wing --ip 192.168.5.129 eq /ch/1 1 --on` | Enable EQ |
| `vault wing --ip 192.168.5.129 eq /ch/1 1 --off` | Disable EQ |

### Bus Sends
| Command | Description |
|---|---|
| `vault wing --ip 192.168.5.129 send 1 3 0.6` | Ch 1 → Bus 3 at 60% |
| `vault wing --ip 192.168.5.129 send 1 3 0.6 --on` | Enable send |
| `vault wing --ip 192.168.5.129 send 1 3 0.6 --off` | Disable send |

### Scenes
| Command | Description |
|---|---|
| `vault wing --ip 192.168.5.129 scene 5` | Load scene 5 |
| `vault wing --ip 192.168.5.129 scene 3 --save` | Save to scene 3 |

### Effects
| Command | Description |
|---|---|
| `vault wing --ip 192.168.5.129 fx 1 time 500` | Set FX slot 1 time to 500ms |
| `vault wing --ip 192.168.5.129 fx 2 pdel 26` | Set FX slot 2 pre-delay to 26ms |
| `vault wing --ip 192.168.5.129 fx 2 dcy 1.7` | Set FX slot 2 decay to 1.7s |

### Query & Monitor
| Command | Description |
|---|---|
| `vault wing --ip 192.168.5.129 get /ch/1/fdr` | Query channel 1 fader value |
| `vault wing --ip 192.168.5.129 get /ch/1/name` | Query channel 1 name |
| `vault wing --ip 192.168.5.129 monitor` | Live-monitor all changes |
| `vault wing --ip 192.168.5.129 monitor --filter /ch/` | Monitor only channel changes |

## Python API

```python
from vault.wing import WingController

wing = WingController("192.168.5.129")
info = wing.connect()

# Faders
wing.set_fader("/ch/1", 0.75)          # 0.0–1.0 range
wing.set_fader_db("/ch/1", -6.0)       # dB
level = wing.get_fader("/ch/1")        # Query current

# Mute
wing.set_mute("/ch/1", True)
wing.toggle_mute("/ch/1")
is_muted = wing.get_mute("/ch/1")

# Naming
wing.set_name("/ch/1", "Vocals")
name = wing.get_name("/ch/1")

# Source / headamp
wing.set_source_gain(1, 24.0)
wing.set_phantom(1, True)

# EQ (6 bands on channels, 8 on buses/mains)
wing.set_eq_on("/ch/1", True)
wing.set_eq_band("/ch/1", 3, freq=1000.0, gain=3.0, q=1.5)
wing.set_lowcut("/ch/1", 80.0)
wing.set_highcut("/ch/1", 12000.0)

# Dynamics
wing.set_gate_on("/ch/1", True)
wing.set_gate_threshold("/ch/1", -40.0)
wing.set_comp_on("/ch/1", True)
wing.set_comp_threshold("/ch/1", -20.0)
wing.set_comp_ratio("/ch/1", 4.0)

# Bus sends
wing.set_send_level(1, 3, 0.6)        # Ch 1 → Bus 3 at 60%
wing.set_send_on(1, 3, True)
wing.set_send_pan(1, 3, -0.5)

# DCA groups
wing.set_dca_fader(1, 0.8)
wing.set_dca_mute(2, True)

# Effects (descriptive param names, not numbered)
wing.set_fx_param(1, "time", 500.0)
wing.set_fx_mute(1, True)

# Scenes
wing.load_scene(5)
wing.save_scene(3)

# Pan, solo, color
wing.set_pan("/ch/1", -0.5)
wing.set_solo("/ch/1", True)
wing.set_color("/ch/1", 5)

# Bulk operations
wing.mute_all_channels()               # Mute ch 1–40
wing.unmute_all_channels([1, 2, 3])    # Unmute specific channels
wing.set_node(**{"ch.1.fdr": 0.75, "ch.1.mute": 0})  # Batch set

# Real-time subscription (Wing allows only 1 subscriber)
wing.subscribe(lambda addr, val: print(f"{addr} = {val}"))

# Network discovery
found = WingController.discover(timeout=3.0)

# State cache (populated by set_* calls and subscriptions)
state = wing.state

wing.close()
```

## OSC Address Map

### Target Prefixes
| Prefix | Range | Description |
|---|---|---|
| `/ch/{n}` | 1–40 | Input channels |
| `/aux/{n}` | 1–8 | Aux inputs |
| `/bus/{n}` | 1–16 | Mix buses |
| `/main/{n}` | 1–4 | Main outputs |
| `/mtx/{n}` | 1–8 | Matrix outputs |
| `/dca/{n}` | 1–8 | DCA groups |
| `/fx/{n}` | 1–16 | FX slots (1–8 premium, 9–16 standard) |
| `/src/{n}` | 1–48 | Physical source inputs |

### Common Parameter Suffixes
| Suffix | Type | Description |
|---|---|---|
| `/fdr` | float 0.0–1.0 | Fader level |
| `/mute` | int 0/1 | Mute state |
| `/name` | string | Display name |
| `/col` | int 0–15 | Scribble strip color |
| `/pan` | float -1.0–1.0 | Pan position |
| `/solo` | int 0/1 | Solo state |
| `/eq/on` | int 0/1 | EQ enable |
| `/eq/{band}/f` | float | EQ band frequency (Hz) |
| `/eq/{band}/g` | float | EQ band gain (dB) |
| `/eq/{band}/q` | float | EQ band Q factor |
| `/eq/lc/f` | float | Low-cut frequency (Hz) |
| `/eq/hc/f` | float | High-cut frequency (Hz) |
| `/gate/on` | int 0/1 | Gate enable |
| `/gate/thr` | float | Gate threshold (dB) |
| `/dyn/on` | int 0/1 | Compressor enable |
| `/dyn/thr` | float | Compressor threshold (dB) |
| `/dyn/ratio` | float | Compressor ratio |
| `/send/{bus}/lvl` | float 0.0–1.0 | Send level to bus |
| `/send/{bus}/on` | int 0/1 | Send enable |
| `/send/{bus}/pan` | float -1.0–1.0 | Send pan |
| `/ha/gain` | string (dB) | Source preamp gain |
| `/ha/phantom` | int 0/1 | +48V phantom power |

## Environment Variable
Set `WING_IP=192.168.5.129` to skip the `--ip` flag on all CLI commands.

## Notes
- Wing supports only **1 OSC subscription client** at a time
- Subscriptions time out after **10 seconds** and are auto-renewed every 8 seconds
- The Wing uses **descriptive FX parameter names** (e.g. `time`, `pdel`, `dcy`) unlike the X32's numbered parameters
- Sources (`/src/`) own headamp, name, and color; channels (`/ch/`) are mixing strips
- Input channels have **6-band parametric EQ**; buses/mains/matrices have **8-band**
- Module source code: `src/vault/wing/` in the Vault project
