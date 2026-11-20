"""Modulo de leitura e interpretacao de saves do Sacred Gold para o mapa interativo."""

import io
import json
import os
import struct
import zlib
import math
import statistics
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from map_projection import (
    ISO_MINOR,
    MAP_ISO_CENTER_X,
    WORLD_UNITS_PER_TILE,
    tile_to_map,
    world_to_tile,
)

DEFAULT_SAVE_DIR = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Sacred Gold\save")
CLASS_NAMES = {
    0: "Gladiator",
    1: "Seraphim",
    2: "Wood Elf",
    3: "Battle Mage",
    4: "Dark Elf",
    5: "Vampiress",
    6: "Daemon",
    7: "Dwarf"
}
MAP_WIDTH = 51200
MAP_HEIGHT = 25600
FOG_CELL_SIZE = 16
FOG_GRID_WIDTH = MAP_WIDTH // FOG_CELL_SIZE
FOG_GRID_HEIGHT = MAP_HEIGHT // FOG_CELL_SIZE
ISO_MAJOR = 0.89442718
# Ordem dos 20 marcadores do atlas -> bit da variavel Teleporter_WP.
# A ordem foi confirmada nos blocos OMO-1Wegpunkte_* de StartCode/Vectoren.
PORTAL_BITS = (12, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 14, 15, 16, 17, 18, 19, 20)

# Calibracao visual antiga do mapa publicado. Ela fica restrita ao fog porque
# essa camada ja foi validada setor a setor contra os tiles existentes. Posicao
# do heroi e teleporte usam a projecao isometrica exata de map_projection.py.
FOG_MAP_TO_GAME_X = (
    0xDA8502C5370 / 0x6F41352D44CF,
    938534421815 / 3783273888141,
    5260160 / 0x6F41352D44CF,
    3986215 / 22699643328846,
    -0x6E3D68637B80 / 38214887759,
)
FOG_MAP_TO_GAME_Y = (
    -0xE2A02BBB370 / 0x6F41352D44CF,
    937394558519 / 3783273888141,
    5616256 / 0x6F41352D44CF,
    4256069 / 22699643328846,
    0x704432A0FB80 / 38214887759,
)


def create_png_rgba(width: int, height: int, raw_rgba: bytes) -> bytes:
    """Gera imagem PNG no formato RGBA sem dependencias externas."""
    def chunk(chunk_type: bytes, chunk_data: bytes) -> bytes:
        length = struct.pack(">I", len(chunk_data))
        crc = struct.pack(">I", zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF)
        return length + chunk_type + chunk_data + crc

    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    ihdr_chunk = chunk(b"IHDR", ihdr)

    stride = width * 4
    scanlines = bytearray()
    for y in range(height):
        scanlines.append(0)
        row = raw_rgba[y * stride : (y + 1) * stride]
        scanlines.extend(row)

    compressed = zlib.compress(bytes(scanlines), level=6)
    idat_chunk = chunk(b"IDAT", compressed)
    iend_chunk = chunk(b"IEND", b"")

    return signature + ihdr_chunk + idat_chunk + iend_chunk


class SacredSaveMapReader:
    """Extrai informacoes de exploracao cartografica e estado de missoes de arquivos .PAK."""

    def __init__(self, source: str | Path | bytes | io.BytesIO, filename: str = "save.PAK"):
        self.filename = filename
        self.sections: Dict[int, bytearray] = {}
        self.hero_name = "Heroi"
        self.character_class = "Seraphim"
        self.character_class_id = -1
        self.level = 1
        self.gold = 0
        self.player_pos: Tuple[float, float, float] = (25000.0, 12000.0, 0.0)
        # Indice do registro no save -> origem (x, y), em tiles KompassPos.
        self.mapped_sectors: Dict[int, Tuple[int, int]] = {}
        self.interior_sectors: Set[int] = set()
        self.explored_sectors: Dict[int, bytes] = {}
        self.explored_ratio: float = 0.0
        self.quest_summary: Dict[str, int] = {"completed": 0, "active": 0, "available": 0}
        self.quest_states: Dict[str, str] = {}
        self.unlocked_portals: List[int] = []
        self.unlocked_portal_bits: List[int] = []
        self.portal_mask: int = 0

        if isinstance(source, (str, Path)):
            self.file_path = Path(source)
            self.filename = self.file_path.name
            raw_bytes = self.file_path.read_bytes()
        elif isinstance(source, io.BytesIO):
            self.file_path = None
            raw_bytes = source.getvalue()
        elif isinstance(source, bytes):
            self.file_path = None
            raw_bytes = source
        else:
            raise TypeError("Fonte de dados de save invalida.")

        self._load_world_sectors()
        self._load(raw_bytes)

    def _load_world_sectors(self):
        """Carrega a ordem real dos 6.050 setores usada pelo bloco de fog do save."""
        possible_paths = [
            Path("data/sectors.keyx"),
            Path(__file__).parent / "data" / "sectors.keyx",
            Path(r"C:\Program Files (x86)\Steam\steamapps\common\Sacred Gold\World\sectors.keyx")
        ]
        for p in possible_paths:
            if p.exists():
                try:
                    raw = p.read_bytes()
                    header_size = 0x100
                    record_size = 0x300
                    count = min(struct.unpack_from("<H", raw, 4)[0], (len(raw) - header_size) // record_size)
                    for record_index in range(count):
                        off = header_size + record_index * record_size
                        sector_id = struct.unpack_from("<I", raw, off + 0x24)[0]
                        pos_x, pos_y = struct.unpack_from("<ii", raw, off + 0x3C)
                        grid_x = round((pos_x + 25.0) / WORLD_UNITS_PER_TILE / 64.0)
                        grid_y = round((pos_y + 25.0) / WORLD_UNITS_PER_TILE / 64.0)
                        if 1 <= sector_id <= 6050 and 0 <= grid_x < 100 and 0 <= grid_y < 100:
                            # A ordem fisica do KEYX e arbitraria. A secao
                            # 0x81 do save e indexada pelo sector_id (+0x24).
                            self.mapped_sectors[sector_id] = (grid_x * 64, grid_y * 64)
                    if self.mapped_sectors:
                        self._classify_interior_sectors()
                        break
                except Exception:
                    pass

    def _classify_interior_sectors(self):
        """Separa ilhas de cavernas da superficie pelos pares de entradas."""
        marker_paths = [
            Path("data/markers.json"),
            Path(__file__).parent / "data" / "markers.json",
        ]
        markers = None
        for marker_path in marker_paths:
            if marker_path.exists():
                try:
                    with open(marker_path, "r", encoding="utf-8") as marker_file:
                        markers = json.load(marker_file)
                    break
                except Exception:
                    pass
        if not markers:
            return

        caves = ((markers.get("caves") or {}).get("markers") or [])
        inside = [
            (float(marker["x"]), float(marker["y"]))
            for marker in caves
            if str(marker.get("id", "")).endswith("-inside")
        ]
        outside = [
            (float(marker["x"]), float(marker["y"]))
            for marker in caves
            if not str(marker.get("id", "")).endswith("-inside")
        ]
        if not inside or not outside:
            return

        for sector_id, (tile_x, tile_y) in self.mapped_sectors.items():
            map_x, map_y = self._fog_kompass_to_map(tile_x + 32.0, tile_y + 32.0)
            inside_sq = min(
                (map_x - marker_x) ** 2 + (map_y - marker_y) ** 2
                for marker_x, marker_y in inside
            )
            outside_sq = min(
                (map_x - marker_x) ** 2 + (map_y - marker_y) ** 2
                for marker_x, marker_y in outside
            )
            if inside_sq < outside_sq:
                self.interior_sectors.add(sector_id)

    @staticmethod
    @lru_cache(maxsize=262144)
    def _kompass_to_map(tile_x: float, tile_y: float) -> Tuple[float, float]:
        """Aplica a projecao isometrica exata do mundo no atlas."""
        return tile_to_map(tile_x, tile_y)

    @staticmethod
    @lru_cache(maxsize=262144)
    def _fog_kompass_to_map(tile_x: float, tile_y: float) -> Tuple[float, float]:
        """Mantem a calibracao visual ja aprovada exclusivamente para o fog."""
        map_x = MAP_ISO_CENTER_X + 4.0 * (tile_x - tile_y)
        map_y = 2.0 * (tile_x + tile_y)
        ax, bx, qx, rx, cx = FOG_MAP_TO_GAME_X
        ay, by, qy, ry, cy = FOG_MAP_TO_GAME_Y

        # Newton converge em poucas iteracoes porque a estimativa isometrica
        # linear acima ja fica proxima da solucao em todo o atlas.
        for _ in range(5):
            error_x = ax * map_x + bx * map_y + qx * map_x * map_x + rx * map_y * map_y + cx - tile_x
            error_y = ay * map_x + by * map_y + qy * map_x * map_x + ry * map_y * map_y + cy - tile_y
            j00 = ax + 2.0 * qx * map_x
            j01 = bx + 2.0 * rx * map_y
            j10 = ay + 2.0 * qy * map_x
            j11 = by + 2.0 * ry * map_y
            determinant = j00 * j11 - j01 * j10
            if abs(determinant) < 1e-12:
                break
            map_x -= (j11 * error_x - j01 * error_y) / determinant
            map_y -= (-j10 * error_x + j00 * error_y) / determinant
        return map_x, map_y

    def _load(self, file_bytes: bytes):
        """Carrega o save de campanha e decodifica as secoes indexadas."""
        if len(file_bytes) < 0x100:
            raise ValueError("Arquivo de save invalido ou corrompido.")

        version, total_sections = struct.unpack("<II", file_bytes[:8])
        desc_list = []
        for i in range(total_sections):
            stype, offset, sz = struct.unpack("<III", file_bytes[0x100 + i * 12 : 0x100 + (i + 1) * 12])
            desc_list.append((stype, offset, sz))

        sorted_by_off = sorted([(idx, st, off, sz) for idx, (st, off, sz) in enumerate(desc_list) if off != 0], key=lambda x: x[2])
        spans = {}
        for k, (idx, st, off, sz) in enumerate(sorted_by_off):
            next_off = sorted_by_off[k + 1][2] if k + 1 < len(sorted_by_off) else len(file_bytes)
            spans[idx] = next_off - off

        for idx, (stype, offset, sz) in enumerate(desc_list):
            if offset == 0:
                continue
            span = spans[idx]
            chunk = file_bytes[offset : offset + span]
            if len(chunk) >= 4 and struct.unpack("<I", chunk[:4])[0] == 0xBAADC0DE and len(chunk) >= 32:
                comp_sz = struct.unpack("<I", chunk[4:8])[0]
                decomp = zlib.decompress(chunk[32 : 32 + comp_sz])
                self.sections[stype] = bytearray(decomp)
            else:
                self.sections[stype] = bytearray(chunk)

        self._parse_hero_at_a_glance()
        self._parse_hero_position()
        self._parse_fog_of_war()
        self._parse_quests()
        self._parse_portals()

    def _parse_hero_at_a_glance(self):
        """Extrai metadados basicos de identificacao do heroi."""
        sec = self.sections.get(0xC3)
        if not sec or len(sec) < 0x100:
            return
        lvl, cid = struct.unpack("<II", sec[:8])
        self.level = lvl
        self.character_class_id = cid
        self.character_class = CLASS_NAMES.get(cid, f"Classe {cid}")
        raw_name = sec[8:0x88]
        try:
            null_term = raw_name.find(b"\x00\x00")
            name_bytes = raw_name[:null_term] if null_term != -1 else raw_name
            decoded = name_bytes.decode("utf-16-le").strip()
            if decoded:
                self.hero_name = decoded
        except Exception:
            self.hero_name = "Heroi"
        if len(sec) >= 0x100:
            self.gold = struct.unpack("<I", sec[0xFC:0x100])[0]

    def _parse_hero_position(self):
        """Converte a posicao persistida, incluindo a origem local de interiores."""
        sec = self.sections.get(0xA0)
        if not sec or len(sec) < 0xDB + 12:
            return

        # A campanha restaura o heroi pelas coordenadas fisicas inteiras do
        # cabecalho. A copia float em +0xDB e usada pela representacao local,
        # mas isoladamente pode fazer o mapa mostrar um teleporte que o jogo
        # ignora ao carregar.
        if len(sec) >= 0x38:
            physical_x, physical_y, physical_z = struct.unpack_from("<iii", sec, 0x2C)
            if physical_x or physical_y:
                tile_x, tile_y = world_to_tile(physical_x, physical_y)
                map_x, map_y = self._kompass_to_map(tile_x, tile_y)
                sector_origin = (
                    math.floor(tile_x / 64.0) * 64,
                    math.floor(tile_y / 64.0) * 64,
                )
                sector_id = next(
                    (sid for sid, origin in self.mapped_sectors.items() if origin == sector_origin),
                    None,
                )
                self.player_pos = (
                    max(0.0, min(float(MAP_WIDTH), map_x)),
                    max(0.0, min(float(MAP_HEIGHT), map_y)),
                    float(physical_z),
                )
                return

        screen_x, screen_y, _ = struct.unpack("<fff", sec[0xDB : 0xDB + 12])

        # Os objetos tag 0x0A do nivel ativo guardam simultaneamente a
        # coordenada Kompass global (+0x7F) e sua caixa na projecao local
        # (+0x8B/+0x97). Em cavernas essa projecao possui uma translacao
        # propria. Os objetos mais proximos do heroi fornecem a origem exata.
        offset_x = 0.0
        offset_y = 0.0
        anchors = []
        magic = b"\xde\xc0\xad\xde\x0a\x00\x00\x00"
        pos = sec.find(magic)
        while pos != -1:
            if pos + 0xA3 <= len(sec):
                world = struct.unpack_from("<fff", sec, pos + 0x7F)
                box_min = struct.unpack_from("<fff", sec, pos + 0x8B)
                box_max = struct.unpack_from("<fff", sec, pos + 0x97)
                values = world[:2] + box_min[:2] + box_max[:2]
                if all(math.isfinite(value) for value in values):
                    projected_x = (box_min[0] + box_max[0]) * 0.5
                    projected_y = (box_min[1] + box_max[1]) * 0.5
                    distance = math.hypot(projected_x - screen_x, projected_y - screen_y)
                    if distance < 5000.0:
                        anchors.append((
                            distance,
                            projected_x - ISO_MINOR * (world[0] - world[1]),
                            projected_y - ISO_MINOR * (world[0] + world[1]),
                        ))
            pos = sec.find(magic, pos + 1)

        if anchors:
            nearest = sorted(anchors)[:8]
            offset_x = statistics.median(anchor[1] for anchor in nearest)
            offset_y = statistics.median(anchor[2] for anchor in nearest)

        # A projecao comprovada pelos pares acima usa ISO_MINOR nos dois
        # eixos: sx=b(wx-wy)+ox, sy=b(wx+wy)+oy.
        difference = (screen_x - offset_x) / ISO_MINOR
        total = (screen_y - offset_y) / ISO_MINOR
        world_x = (total + difference) * 0.5
        world_y = (total - difference) * 0.5
        tile_x, tile_y = world_to_tile(world_x, world_y)
        map_x, map_y = self._kompass_to_map(tile_x, tile_y)
        self.player_pos = (
            max(0.0, min(float(MAP_WIDTH), map_x)),
            max(0.0, min(float(MAP_HEIGHT), map_y)),
            0.0
        )

    def _parse_fog_of_war(self):
        """Associa os bits de exploracao da secao 0x81 aos setores de Ancaria."""
        sec = self.sections.get(0x81)
        if not sec:
            return

        marker = b"\xde\xc0\xad\xde\xa3\x17\x00\x00"
        pos = sec.find(marker)
        if pos == -1:
            return

        curr = pos + len(marker)
        mapped_explored_bits = 0
        record_count = 6051

        for record_index in range(record_count):
            if curr + 4 > len(sec):
                break
            if struct.unpack_from("<I", sec, curr)[0] == 0x01234321:
                if curr + 12 > len(sec):
                    break
                extra_count = struct.unpack_from("<I", sec, curr + 8)[0]
                curr += 12 + extra_count * 48
            if curr + 140 > len(sec):
                break

            fog_bytes = bytes(sec[curr + 4 : curr + 132])
            spawn_count = struct.unpack_from("<I", sec, curr + 136)[0]
            curr += 140 + spawn_count * 76

            # O bloco 0x81 armazena os 6.050 setores reais a partir do
            # primeiro registro, enquanto sectors.keyx numera esses setores
            # de 1 a 6050. Usar o indice zero-based deslocava toda a mascara
            # para o setor anterior (tipicamente 256 px para a esquerda e
            # 128 px para cima no atlas).
            sector_id = record_index + 1
            if sector_id not in self.mapped_sectors:
                continue
            if any(fog_bytes):
                self.explored_sectors[sector_id] = fog_bytes
                mapped_explored_bits += sum(byte.bit_count() for byte in fog_bytes)

        total_bits = max(1, len(self.mapped_sectors) * 1024)
        self.explored_ratio = round(mapped_explored_bits * 100.0 / total_bits, 1)

    def _parse_quests(self):
        """Cataloga o progresso das missoes na tabela de registros alinhados da secao 0xA1."""
        sec = self.sections.get(0xA1)
        if not sec:
            return

        pos = sec.find(b"\x34\x12\x34\x12\x5a\x02\x00\x00")
        if pos == -1:
            return

        base = pos + 8
        count = 602
        if base + count * 292 > len(sec):
            return

        save_by_trig = {}
        comp_count = 0
        act_count = 0
        avail_count = 0

        for i in range(count):
            rec = sec[base + i * 292 : base + (i + 1) * 292]
            qid = struct.unpack("<I", rec[0:4])[0]
            title = rec[4:68].split(b"\x00")[0].decode("latin-1", "ignore").strip()
            status = struct.unpack("<I", rec[0x120:0x124])[0]
            save_by_trig[qid] = {"status": status, "title": title}

            if status & 0x02:
                comp_count += 1
            elif status & 0x04:
                act_count += 1
            else:
                avail_count += 1

        self.quest_summary = {
            "completed": comp_count,
            "active": act_count,
            "available": avail_count
        }

        catalog = self._load_quest_catalog()
        for marker_id, info in catalog.items():
            trig = info.get("trig")
            by_class = info.get("trigsByClass")
            if by_class:
                trig = by_class.get(
                    str(self.character_class_id),
                    by_class.get("default"),
                )
            sq = save_by_trig.get(trig)
            if sq:
                st = sq.get("status", 0)
                if st & 0x02:
                    self.quest_states[marker_id] = "completed"
                elif st & 0x04:
                    self.quest_states[marker_id] = "active"
                else:
                    self.quest_states[marker_id] = "available"
            else:
                # O ID e conhecido e esta vinculado ao marcador, mas certas
                # missoes (principalmente Underworld) so sao instanciadas na
                # tabela quando pertencem a campanha atual. Isso nao e um ID
                # desconhecido nem prova de que a missao foi iniciada.
                self.quest_states[marker_id] = "unavailable"

    def _load_quest_catalog(self) -> dict:
        """Carrega a relacao de mapeamento de missoes do catalogo JSON."""
        possible_paths = [
            Path("data/quest_catalog.json"),
            Path(__file__).parent / "data" / "quest_catalog.json"
        ]
        for p in possible_paths:
            if p.exists():
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        return json.load(f)
                except Exception:
                    pass
        return {}

    def _parse_portals(self):
        """Le os bits reais dos portais na variavel global Teleporter_WP."""
        sec = self.sections.get(0xA1)
        if not sec:
            return
        name = b"Teleporter_WP"
        # O mesmo texto tambem aparece mais adiante no bytecode das missoes.
        # Na tabela global, o nome e precedido pelo tipo 6; o valor inteiro do
        # registro fica 32 bytes depois do inicio do nome. Selecionar o registro
        # tipado impede que uma referencia do bytecode seja confundida com ele.
        pos = sec.find(name)
        while pos >= 0:
            if (
                pos >= 4
                and pos + 36 <= len(sec)
                and struct.unpack_from("<I", sec, pos - 4)[0] == 6
            ):
                break
            pos = sec.find(name, pos + 1)
        if pos < 0:
            return
        value = struct.unpack_from("<I", sec, pos + 32)[0]
        self.portal_mask = value
        self.unlocked_portal_bits = [bit for bit in PORTAL_BITS if value & (1 << bit)]
        self.unlocked_portals = [
            marker_index
            for marker_index, bit in enumerate(PORTAL_BITS, start=1)
            if value & (1 << bit)
        ]

    def generate_fog_mask_png(
        self,
        target_width: int = FOG_GRID_WIDTH,
        target_height: int = FOG_GRID_HEIGHT
    ) -> bytes:
        """Renderiza os bits do fog na posicao de cada registro de sectors.keyx."""
        base_pixel = bytes([10, 13, 18, 220])
        rgba = bytearray(base_pixel * (target_width * target_height))

        if not self.explored_sectors:
            return create_png_rgba(target_width, target_height, bytes(rgba))

        scale_x = target_width / float(MAP_WIDTH)
        scale_y = target_height / float(MAP_HEIGHT)

        for sector_id, fog_bytes in self.explored_sectors.items():
            sector_tile_x, sector_tile_y = self.mapped_sectors[sector_id]
            is_interior = sector_id in self.interior_sectors

            for source_y in range(32):
                row_bits = struct.unpack_from("<I", fog_bytes, source_y * 4)[0]
                if row_bits == 0:
                    continue

                for source_x in range(32):
                    if not ((row_bits >> source_x) & 1):
                        continue
                    tile_x = sector_tile_x + source_x * 2
                    tile_y = sector_tile_y + source_y * 2
                    # Cada bit representa um quadrado 2x2 em KompassPos. No
                    # atlas ele e um losango 2:1, nunca uma faixa ortogonal.
                    tile_corners = (
                        (tile_x, tile_y),
                        (tile_x + 2, tile_y),
                        (tile_x + 2, tile_y + 2),
                        (tile_x, tile_y + 2),
                    )
                    corners = []
                    for corner_x, corner_y in tile_corners:
                        map_x, map_y = self._fog_kompass_to_map(corner_x, corner_y)
                        # O continente no atlas possui a calibracao curva
                        # acima. As ilhas de interiores, contudo, mantem a
                        # ordenada isometrica nativa. Essa diferenca e
                        # continua (nao uma divisao arbitraria em quadrantes).
                        if is_interior:
                            map_y = 2.0 * (corner_x + corner_y)
                        corners.append((map_x, map_y))
                    xs = [point[0] * scale_x for point in corners]
                    ys = [point[1] * scale_y for point in corners]
                    left = max(0, int(min(xs)))
                    right = min(target_width, int(max(xs) + 0.999999))
                    top = max(0, int(min(ys)))
                    bottom = min(target_height, int(max(ys) + 0.999999))
                    # Na mascara padrao o losango tem menos de um pixel de
                    # altura. Inclui o pixel central para preservar trilhas.
                    if right <= left:
                        right = min(target_width, left + 1)
                    if bottom <= top:
                        bottom = min(target_height, top + 1)
                    if left >= right or top >= bottom:
                        continue
                    for py in range(top, bottom):
                        alpha_index = (py * target_width + left) * 4 + 3
                        for _ in range(left, right):
                            rgba[alpha_index] = 0
                            alpha_index += 4

        return create_png_rgba(target_width, target_height, bytes(rgba))

    def to_dict(self) -> dict:
        """Exporta um sumario serializavel em JSON com o progresso do personagem."""
        return {
            "file": self.filename,
            "path": str(self.file_path) if self.file_path else self.filename,
            "hero_name": self.hero_name,
            "character_class": self.character_class,
            "level": self.level,
            "gold": self.gold,
            "player_pos": {
                "x": self.player_pos[0],
                "y": self.player_pos[1],
                "z": self.player_pos[2]
            },
            "explored_ratio": self.explored_ratio,
            "quest_summary": self.quest_summary,
            "quest_states": self.quest_states,
            "unlocked_portals": self.unlocked_portals,
            "unlocked_portal_bits": self.unlocked_portal_bits,
            "portal_mask": self.portal_mask
        }


def list_available_saves(directory: Path = DEFAULT_SAVE_DIR) -> List[dict]:
    """Lista todos os saves de campanha disponiveis no diretorio do jogo."""
    results = []
    if not directory.exists():
        return results
    files = sorted(directory.glob("*.PAK"), key=lambda f: f.stat().st_mtime, reverse=True)
    for f in files:
        if f.name.endswith(".bak"):
            continue
        try:
            reader = SacredSaveMapReader(f)
            info = reader.to_dict()
            info["mtime"] = f.stat().st_mtime
            results.append(info)
        except Exception:
            results.append({
                "file": f.name,
                "path": str(f),
                "hero_name": f.name,
                "character_class": "Save",
                "level": 1,
                "gold": 0,
                "mtime": f.stat().st_mtime,
                "explored_ratio": 0.0,
                "quest_summary": {
                    "completed": 0,
                    "active": 0,
                    "available": 0
                },
                "quest_states": {},
                "unlocked_portals": []
            })
    return results
