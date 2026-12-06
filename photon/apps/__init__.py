"""App registry. Order here is the order on the home screen."""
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
