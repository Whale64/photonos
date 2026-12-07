"""App registry. Order here is the order on the home screen.

Extra app packs (more_*.py) each expose APPS = [...]; they are appended automatically,
and a pack that fails to import is skipped so one bad file never breaks the desktop.
"""
import importlib

from . import fun, net, settings, system, tools

REGISTRY = [
    # System
    system.Monitor, system.Processes, system.PiInfo, settings.GPIO, system.Services, system.Logs,
    system.Disks, system.Packages, system.Power,
    # Network
    net.Network, net.WiFi, net.NetTools, net.Weather, net.SpeedTest,
    # Tools
    tools.Files, tools.Editor, tools.Terminal, tools.Calculator, tools.Converter, tools.Notes,
    tools.Todo, tools.Calendar, tools.Clock, tools.PassGen, tools.Music,
    # Fun
    fun.Snake, fun.Blocks, fun.Mines, fun.Pong, fun.TicTacToe, fun.Life, fun.TypeTest,
    fun.Matrix, fun.Starfield, fun.Pipes, fun.Fortune,
    # Settings
    settings.Settings, settings.About,
]

PACKS = ["more_system", "more_net", "more_tools", "more_fun", "gui_setup", "web", "memory", "updater", "ai_chat"]
PACK_ERRORS = {}

for _name in PACKS:
    try:
        _mod = importlib.import_module("." + _name, __name__)
        REGISTRY.extend(getattr(_mod, "APPS", []))
    except ImportError as _e:
        if getattr(_e, "name", "") != __name__ + "." + _name:
            PACK_ERRORS[_name] = repr(_e)
    except Exception as _e:  # a broken pack must not take the desktop down
        PACK_ERRORS[_name] = repr(_e)

# keep categories grouped on the "All" tab
_ORDER = ["System", "Network", "Tools", "Fun", "GUI", "Settings"]
REGISTRY.sort(key=lambda a: _ORDER.index(a.cat) if a.cat in _ORDER else len(_ORDER))
