"""Telemetria independente de save produzida pelo mod carregado no Sacred."""

import ctypes
import hashlib
import json
import math
import os
import shutil
import struct
import threading
import time
from pathlib import Path
from typing import Set

from save_parser import (
    DEFAULT_SAVE_DIR,
    MAP_HEIGHT,
    MAP_WIDTH,
    SacredSaveMapReader,
)
from map_projection import world_to_tile

GAME_DIR = DEFAULT_SAVE_DIR.parent
TELEMETRY_PATH = GAME_DIR / "sacred_map_live.json"
BUILT_PROBE_PATH = Path(__file__).parent / "tools" / "sacred-map-probe" / "bin" / "sacred-map-probe.dll"
INSTALLED_PROBE_PATH = GAME_DIR / "mods" / "sacred-map-probe.dll"
PROBE_BACKUP_PATH = GAME_DIR / "mods" / "sacred-map-probe.pre-live.bak"
HEARTBEAT_TIMEOUT_SECONDS = 2.5
_install_lock = threading.Lock()


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def probe_update_required() -> bool:
    if not BUILT_PROBE_PATH.is_file():
        return False
    if not INSTALLED_PROBE_PATH.is_file():
        return True
    try:
        return _file_digest(BUILT_PROBE_PATH) != _file_digest(INSTALLED_PROBE_PATH)
    except OSError:
        return True


def install_probe_update() -> bool:
    """Instala a DLL compilada somente quando Sacred.exe nao a mantem carregada."""
    if not probe_update_required():
        return False
    with _install_lock:
        if not probe_update_required():
            return False
        INSTALLED_PROBE_PATH.parent.mkdir(parents=True, exist_ok=True)
        if INSTALLED_PROBE_PATH.is_file() and not PROBE_BACKUP_PATH.exists():
            shutil.copy2(INSTALLED_PROBE_PATH, PROBE_BACKUP_PATH)
        temporary = INSTALLED_PROBE_PATH.with_suffix(".dll.live-update")
        shutil.copy2(BUILT_PROBE_PATH, temporary)
        os.replace(temporary, INSTALLED_PROBE_PATH)
        return True


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def sacred_process_ids() -> Set[int]:
    """Enumera Sacred.exe sem depender de psutil ou de comandos externos."""
    if not hasattr(ctypes, "windll"):
        return set()
    kernel32 = ctypes.windll.kernel32
    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    invalid_handle = ctypes.c_void_p(-1).value
    if snapshot == invalid_handle:
        return set()
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(entry)
    result = set()
    try:
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() == "sacred.exe":
                result.add(int(entry.th32ProcessID))
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return result


def sacred_process_has_active_hero(pid: int) -> bool:
    """Consulta a mesma cadeia de ponteiros do probe para distinguir menu e partida."""
    if not hasattr(ctypes, "windll"):
        return False
    kernel32 = ctypes.windll.kernel32
    process = kernel32.OpenProcess(0x0010 | 0x0400, False, int(pid))
    if not process:
        return False

    def read_u32(address: int) -> int:
        buffer = ctypes.create_string_buffer(4)
        received = ctypes.c_size_t()
        ok = kernel32.ReadProcessMemory(
            process, ctypes.c_void_p(address), buffer, 4, ctypes.byref(received)
        )
        if not ok or received.value != 4:
            return 0
        return struct.unpack("<I", buffer.raw)[0]

    try:
        object_manager = read_u32(0x00AD5C40)
        context = read_u32(0x0182EBE8)
        if not object_manager or not context:
            return False
        index = read_u32(context + 0x14)
        objects_begin = read_u32(object_manager + 4)
        objects_end = read_u32(object_manager + 8)
        if (
            not objects_begin
            or not index
            or objects_begin + index * 4 >= objects_end
        ):
            return False
        return read_u32(objects_begin + index * 4) != 0
    finally:
        kernel32.CloseHandle(process)


class LiveMapProjection:
    """Converte as coordenadas fisicas emitidas pelo jogo para o atlas."""

    def __init__(self):
        reader = SacredSaveMapReader.__new__(SacredSaveMapReader)
        reader.mapped_sectors = {}
        reader.interior_sectors = set()
        reader._load_world_sectors()
        self.reader = reader
        self.origin_to_sector = {
            origin: sector_id for sector_id, origin in reader.mapped_sectors.items()
        }

    def convert(self, world_x: float, world_y: float) -> dict:
        tile_x, tile_y = world_to_tile(world_x, world_y)
        map_x, map_y = self.reader._kompass_to_map(tile_x, tile_y)
        origin = (math.floor(tile_x / 64.0) * 64, math.floor(tile_y / 64.0) * 64)
        sector_id = self.origin_to_sector.get(origin)
        is_interior = sector_id in self.reader.interior_sectors if sector_id else False
        return {
            "x": max(0.0, min(float(MAP_WIDTH), map_x)),
            "y": max(0.0, min(float(MAP_HEIGHT), map_y)),
            "z": 0.0,
            "interior": is_interior,
            "sector_id": sector_id,
        }


class LiveTelemetryService:
    def __init__(self):
        self.projection = LiveMapProjection()

    def status(self) -> dict:
        pids = sacred_process_ids()
        if not pids:
            installed = False
            try:
                installed = install_probe_update()
            except OSError:
                installed = False
            return {
                "status": "game_closed",
                "message": (
                    "Mod ao vivo atualizado. Abra o Sacred Gold para conectar."
                    if installed else "Sacred Gold nao esta aberto."
                ),
                "game_running": False,
                "mod_connected": False,
                "probe_updated": installed,
            }

        if probe_update_required():
            return {
                "status": "mod_restart_required",
                "message": "A atualizacao do mod ao vivo esta pronta. Feche e abra o Sacred para carrega-la.",
                "game_running": True,
                "mod_connected": False,
            }

        if not TELEMETRY_PATH.is_file():
            return {
                "status": "mod_unavailable",
                "message": "Jogo aberto, mas o mod ao vivo nao foi carregado ou nao esta instalado.",
                "game_running": True,
                "mod_connected": False,
            }

        try:
            stat = TELEMETRY_PATH.stat()
            age = max(0.0, time.time() - stat.st_mtime)
            data = json.loads(TELEMETRY_PATH.read_text(encoding="utf-8"))
            pid = int(data.get("pid", 0))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            age = HEARTBEAT_TIMEOUT_SECONDS + 1.0
            data = {}
            pid = 0

        if age > HEARTBEAT_TIMEOUT_SECONDS or pid not in pids:
            return {
                "status": "mod_unavailable",
                "message": "Jogo aberto, mas o mod ao vivo nao respondeu. Ele pode nao estar presente ou exige reiniciar o jogo.",
                "game_running": True,
                "mod_connected": False,
                "heartbeat_age_ms": round(age * 1000),
            }

        if not data.get("hero_present"):
            return {
                "status": "waiting_hero",
                "message": "Mod ao vivo conectado. Aguardando um personagem entrar no mundo.",
                "game_running": True,
                "mod_connected": True,
                "pid": pid,
                "sequence": data.get("sequence"),
                "heartbeat_age_ms": round(age * 1000),
            }

        raw_x = float(data["x"])
        raw_y = float(data["y"])
        raw_z = float(data.get("z", 0.0))
        position = self.projection.convert(raw_x, raw_y)
        position["z"] = raw_z
        return {
            "status": "connected",
            "message": "Posicao do jogador recebida em tempo real.",
            "game_running": True,
            "mod_connected": True,
            "pid": pid,
            "sequence": data.get("sequence"),
            "heartbeat_age_ms": round(age * 1000),
            "player_pos": position,
            "raw_position": {"x": raw_x, "y": raw_y, "z": raw_z},
        }


live_telemetry = LiveTelemetryService()
