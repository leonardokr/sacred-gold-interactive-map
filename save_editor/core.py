"""Subsistema de leitura e gravacao binaria dos saves do Sacred Gold."""

import struct
import zlib
import math
import statistics
from pathlib import Path
from typing import Dict, List, Optional

from .data import (
    CLASS_NAMES, DIFFICULTIES, ATTRIBUTE_NAMES, COMBAT_ARTS,
    CLASS_STARTING_SKILLS, CLASS_AVAILABLE_SKILLS
)

HERO_MAGIC_UW = 0x1B484D41
HERO_MAGIC_VANILLA = 0x07484D41
SAVE_MAGIC_UW = 0x1B534D41
SAVE_MAGIC_VANILLA = 0x07534D41

COMPRESSED_MAGIC = 0xBAADC0DE
ISO_MINOR = 0.44721359

SECTION_HERO_AT_A_GLANCE = 0xC3
SECTION_HERO_EXTRA = 0xC4
SECTION_HERO_DATA_PAX = 0xC7
SECTION_HERO_DATA_PAK = 0xA0
SECTION_GLOBAL_VARIABLES_PAK = 0xA1
SECTION_MAP_EXPLORATION_PAK = 0x81
SECTION_INVENTORY = 0xC8
SECTION_PLACEMENT_BP = 0xCA
SECTION_PLACEMENT_CH = 0xCB
SECTION_MAP_EXPLORATION = 0xCD
SECTION_QUESTS_FLAGS = 0xCE


class CombatArt:
    """Representa uma arte marcial ou magia do heroi."""

    def __init__(self, art_id: int, level: int, guts: bytes = b""):
        self.art_id = art_id
        self.level = level
        if not guts or len(guts) < 19 or bytes(guts[7:11]) != b"\x00\x00\x80\x3f":
            flag1 = 1 if art_id in (17, 1019) else 0
            i4 = 0x02000004 if art_id in (17, 1070) else (2 if art_id in (15, 18, 1020, 1072) else 1)
            self.guts = struct.pack("<BHffII", flag1, 0, float(max(15, level * 5)), 1.0, 0, i4)
        else:
            self.guts = bytes(guts[:19])

    @property
    def name(self) -> str:
        """Nome da arte de combate."""
        return COMBAT_ARTS.get(self.art_id, f"Combat Art {self.art_id}")

    def __repr__(self):
        return f"<CombatArt id={self.art_id} name='{self.name}' level={self.level}>"


class Section:
    """Representa uma secao de dados indexada no save."""

    def __init__(self, sec_type: int, offset: int = 0, table_size: int = 0, is_compressed: bool = False, data: bytes = b"", raw_comp: bytes = b""):
        self.type = sec_type
        self.offset = offset
        self.table_size = table_size
        self.is_compressed = is_compressed
        self.data = bytearray(data)
        self.raw_comp = bytes(raw_comp) if raw_comp else None
        self.orig_hash = hash(bytes(data)) if data else None
        self.has_offset = (offset != 0)

    @property
    def inflated_size(self) -> int:
        """Tamanho descompactado do conteudo em bytes."""
        return len(self.data)

    @inflated_size.setter
    def inflated_size(self, val: int):
        self.table_size = val

    def __repr__(self):
        return f"<Section type=0x{self.type:02X} offset=0x{self.offset:06X} size={len(self.data)} compressed={self.is_compressed}>"


class SacredHero:
    """Manipulador principal de arquivos de save e heroi do Sacred."""

    def __init__(self):
        self.version: int = HERO_MAGIC_UW
        self.fluff_header: bytes = b"\x00" * 0xF8
        self.sections: List[Section] = []
        self.file_path: Optional[Path] = None
        self.slot_skills: Dict[int, int] = {}

    @property
    def is_underworld(self) -> bool:
        """Indica se o save pertence a expansao Underworld."""
        return self.version in (HERO_MAGIC_UW, SAVE_MAGIC_UW)

    @property
    def is_campaign_save(self) -> bool:
        """Indica se o arquivo e um save de campanha (.pak)."""
        return self.version in (SAVE_MAGIC_UW, SAVE_MAGIC_VANILLA)

    def get_section(self, sec_type: int) -> Optional[Section]:
        """Retorna a secao correspondente ao identificador fornecido."""
        for sec in self.sections:
            if sec.type == sec_type:
                return sec
        return None

    def _global_int_offset(self, variable_name: str) -> Optional[int]:
        """Localiza um inteiro na tabela global da secao 0xA1 de campanha."""
        sec = self.get_section(SECTION_GLOBAL_VARIABLES_PAK)
        if not sec:
            return None
        name = variable_name.encode("ascii")
        pos = sec.data.find(name)
        while pos >= 0:
            if (
                pos >= 4
                and pos + 36 <= len(sec.data)
                and struct.unpack_from("<I", sec.data, pos - 4)[0] == 6
            ):
                return pos + 32
            pos = sec.data.find(name, pos + 1)
        return None

    def get_global_int(self, variable_name: str) -> Optional[int]:
        """Le uma variavel inteira global de um save de campanha."""
        sec = self.get_section(SECTION_GLOBAL_VARIABLES_PAK)
        offset = self._global_int_offset(variable_name)
        if not sec or offset is None:
            return None
        return struct.unpack_from("<I", sec.data, offset)[0]

    def set_global_int(self, variable_name: str, value: int):
        """Atualiza uma variavel inteira global sem alterar o restante do registro."""
        sec = self.get_section(SECTION_GLOBAL_VARIABLES_PAK)
        offset = self._global_int_offset(variable_name)
        if not sec or offset is None:
            raise ValueError(f"Variavel global nao encontrada: {variable_name}")
        struct.pack_into("<I", sec.data, offset, int(value) & 0xFFFFFFFF)

    @property
    def portal_mask(self) -> Optional[int]:
        """Mascara original dos portais armazenada em Teleporter_WP."""
        return self.get_global_int("Teleporter_WP")

    @portal_mask.setter
    def portal_mask(self, value: int):
        self.set_global_int("Teleporter_WP", value)

    def set_fog_exploration(self, sector_ids, explored: bool) -> int:
        """Marca os 1.024 bits de fog dos setores informados como vistos ou ocultos."""
        sec = self.get_section(SECTION_MAP_EXPLORATION_PAK)
        if not sec:
            raise ValueError("Este arquivo nao possui dados de nevoa de guerra")
        marker = b"\xde\xc0\xad\xde\xa3\x17\x00\x00"
        pos = sec.data.find(marker)
        if pos < 0:
            raise ValueError("Tabela de nevoa de guerra nao encontrada")

        selected = {int(sector_id) for sector_id in sector_ids}
        fill = b"\xff" * 128 if explored else b"\x00" * 128
        curr = pos + len(marker)
        changed = 0
        for record_index in range(6051):
            if curr + 4 > len(sec.data):
                break
            if struct.unpack_from("<I", sec.data, curr)[0] == 0x01234321:
                if curr + 12 > len(sec.data):
                    break
                extra_count = struct.unpack_from("<I", sec.data, curr + 8)[0]
                curr += 12 + extra_count * 48
            if curr + 140 > len(sec.data):
                break

            sector_id = record_index + 1
            if sector_id in selected:
                sec.data[curr + 4 : curr + 132] = fill
                changed += 1
            spawn_count = struct.unpack_from("<I", sec.data, curr + 136)[0]
            curr += 140 + spawn_count * 76
        return changed

    @property
    def hero_data_section(self) -> Optional[Section]:
        """Retorna a secao de dados detalhados do personagem."""
        sec = self.get_section(SECTION_HERO_DATA_PAX)
        if sec:
            return sec
        sec = self.get_section(SECTION_HERO_DATA_PAK)
        if sec:
            return sec
        return None

    @property
    def hero_data_offset_shift(self) -> int:
        """Deslocamento de alinhamento em saves de campanha."""
        if not self.get_section(SECTION_HERO_DATA_PAX) and self.get_section(SECTION_HERO_DATA_PAK):
            return 4
        return 0

    def _hd_offset(self, vanilla_offset: int) -> int:
        """Calcula o endereco do campo na secao de dados do heroi."""
        return vanilla_offset + (0x48 if self.is_underworld else 0x00) + self.hero_data_offset_shift

    def load(self, path: str | Path):
        """Carrega e decodifica a estrutura de secoes do arquivo."""
        self.file_path = Path(path)
        self.slot_skills = {}
        with open(self.file_path, "rb") as f:
            file_bytes = f.read()

        if len(file_bytes) < 0x100:
            raise ValueError("Arquivo corrompido ou truncado: tamanho insuficiente.")

        self.version, total_sections = struct.unpack("<II", file_bytes[:8])
        if self.version not in (HERO_MAGIC_UW, HERO_MAGIC_VANILLA, SAVE_MAGIC_UW, SAVE_MAGIC_VANILLA):
            raise ValueError(f"Formato invalido ou versao nao reconhecida: 0x{self.version:08X}")

        self.fluff_header = file_bytes[8:0x100]

        desc_list = []
        for i in range(total_sections):
            stype, offset, sz = struct.unpack("<III", file_bytes[0x100+i*12:0x100+(i+1)*12])
            desc_list.append((stype, offset, sz))

        sorted_by_off = sorted([(idx, st, off, sz) for idx, (st, off, sz) in enumerate(desc_list) if off != 0], key=lambda x: x[2])
        spans = {}
        for k, (idx, st, off, sz) in enumerate(sorted_by_off):
            next_off = sorted_by_off[k+1][2] if k+1 < len(sorted_by_off) else len(file_bytes)
            spans[idx] = next_off - off

        self.sections = []
        for idx, (stype, offset, sz) in enumerate(desc_list):
            if offset == 0:
                self.sections.append(Section(stype, offset=0, table_size=sz, is_compressed=False, data=b""))
                continue

            span = spans[idx]
            chunk = file_bytes[offset:offset+span]
            code = struct.unpack("<I", chunk[:4])[0] if len(chunk) >= 4 else 0
            if code == COMPRESSED_MAGIC and len(chunk) >= 32:
                comp_sz = struct.unpack("<I", chunk[4:8])[0]
                comp_bytes = chunk[32:32+comp_sz]
                decomp = zlib.decompress(comp_bytes)
                self.sections.append(Section(stype, offset=offset, table_size=sz, is_compressed=True, data=decomp, raw_comp=comp_bytes))
            else:
                self.sections.append(Section(stype, offset=offset, table_size=sz, is_compressed=False, data=chunk))

    def save(self, path: Optional[str | Path] = None):
        """Serializa e grava a estrutura de secoes no disco."""
        out_path = Path(path) if path else self.file_path
        if not out_path:
            raise ValueError("Nenhum caminho especificado para salvar.")

        if out_path.exists():
            bak_path = out_path.with_suffix(out_path.suffix + ".bak")
            if not bak_path.exists():
                bak_path.write_bytes(out_path.read_bytes())

        out = bytearray()
        out.extend(struct.pack("<II", self.version, len(self.sections)))
        out.extend(self.fluff_header)

        table_start = len(out)
        table_size = len(self.sections) * 12
        out.extend(b"\x00" * table_size)

        new_table = []
        for sec in self.sections:
            if not sec.has_offset and len(sec.data) == 0:
                new_table.append((sec.type, 0, sec.table_size))
                continue

            sec.offset = len(out)
            if sec.is_compressed:
                if sec.raw_comp and sec.orig_hash == hash(bytes(sec.data)):
                    comp_b = sec.raw_comp
                else:
                    comp_b = zlib.compress(bytes(sec.data), level=9)
                out.extend(struct.pack("<I", COMPRESSED_MAGIC))
                out.extend(struct.pack("<I", len(comp_b)))
                out.extend(b"\x00" * 24)
                out.extend(comp_b)
                new_table.append((sec.type, sec.offset, len(sec.data)))
            else:
                out.extend(sec.data)
                new_table.append((sec.type, sec.offset, sec.table_size))

        for idx, (st, off, sz) in enumerate(new_table):
            out[table_start+idx*12:table_start+(idx+1)*12] = struct.pack("<III", st, off, sz)

        out_path.write_bytes(out)

    @property
    def name(self) -> str:
        """Nome do heroi."""
        sec = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if not sec or len(sec.data) < 72:
            return "Unknown"
        raw = bytes(sec.data[8:72])
        try:
            return raw.decode("utf-16le").split("\x00")[0]
        except Exception:
            return "Unknown"

    @name.setter
    def name(self, value: str):
        sec = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if not sec or len(sec.data) < 72:
            return
        encoded = value.encode("utf-16le")[:62] + b"\x00\x00"
        padded = encoded.ljust(64, b"\x00")
        sec.data[8:8+len(padded)] = padded

    @property
    def character_class_id(self) -> int:
        """Identificador numerico da classe do heroi."""
        sec = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if not sec or len(sec.data) < 8:
            return 0
        return struct.unpack("<I", sec.data[4:8])[0]

    @character_class_id.setter
    def character_class_id(self, val: int):
        sec = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if sec and len(sec.data) >= 8:
            sec.data[4:8] = struct.pack("<I", val)

    @property
    def character_class_name(self) -> str:
        """Nome da classe do heroi."""
        return CLASS_NAMES.get(self.character_class_id, f"Classe Desconhecida ({self.character_class_id})")

    @property
    def level(self) -> int:
        """Nivel atual do heroi."""
        sec_hd = self.hero_data_section
        if sec_hd:
            off = self._hd_offset(0x3E3)
            if len(sec_hd.data) >= off + 2:
                lvl = struct.unpack("<H", sec_hd.data[off:off+2])[0]
                if lvl > 0:
                    return lvl
        sec_c3 = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if sec_c3 and len(sec_c3.data) >= 4:
            return struct.unpack("<I", sec_c3.data[0:4])[0]
        return 1

    @level.setter
    def level(self, val: int):
        val = max(1, min(255, val))
        sec_hd = self.hero_data_section
        if sec_hd:
            off = self._hd_offset(0x3E3)
            if len(sec_hd.data) >= off + 2:
                sec_hd.data[off:off+2] = struct.pack("<H", val)
        sec_c3 = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if sec_c3 and len(sec_c3.data) >= 4:
            sec_c3.data[0:4] = struct.pack("<I", val)

    @property
    def experience(self) -> int:
        """Pontos de experiencia acumulados."""
        sec_hd = self.hero_data_section
        if sec_hd:
            off = self._hd_offset(0x399)
            if len(sec_hd.data) >= off + 4:
                return struct.unpack("<i", sec_hd.data[off:off+4])[0]
        sec_c3 = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if sec_c3 and len(sec_c3.data) >= 0x100:
            return struct.unpack("<I", sec_c3.data[0xFC:0x100])[0]
        return 0

    @experience.setter
    def experience(self, val: int):
        val = max(0, val)
        sec_hd = self.hero_data_section
        if sec_hd:
            off = self._hd_offset(0x399)
            if len(sec_hd.data) >= off + 4:
                sec_hd.data[off:off+4] = struct.pack("<i", val)
        sec_c3 = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if sec_c3 and len(sec_c3.data) >= 0x100:
            sec_c3.data[0xFC:0x100] = struct.pack("<I", min(0xFFFFFFFF, val))

    @property
    def gold(self) -> int:
        """Quantidade de ouro disponivel."""
        sec_hd = self.hero_data_section
        if sec_hd:
            off = self._hd_offset(0x3D3)
            if len(sec_hd.data) >= off + 4:
                return struct.unpack("<I", sec_hd.data[off:off+4])[0]
        sec_c3 = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if sec_c3 and len(sec_c3.data) >= 0x104:
            return struct.unpack("<I", sec_c3.data[0x100:0x104])[0]
        return 0

    @gold.setter
    def gold(self, val: int):
        val = max(0, min(0x7FFFFFFF, val))
        sec_hd = self.hero_data_section
        if sec_hd:
            off = self._hd_offset(0x3D3)
            if len(sec_hd.data) >= off + 4:
                sec_hd.data[off:off+4] = struct.pack("<I", val)
        sec_c3 = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if sec_c3 and len(sec_c3.data) >= 0x104:
            sec_c3.data[0x100:0x104] = struct.pack("<I", val)

    @property
    def free_stat_points(self) -> int:
        """Pontos disponiveis para atributos."""
        sec_hd = self.hero_data_section
        if not sec_hd:
            return 0
        off = self._hd_offset(0x3B0)
        return sec_hd.data[off] if len(sec_hd.data) > off else 0

    @free_stat_points.setter
    def free_stat_points(self, val: int):
        sec_hd = self.hero_data_section
        if sec_hd:
            off = self._hd_offset(0x3B0)
            if len(sec_hd.data) > off:
                sec_hd.data[off] = max(0, min(255, val))

    @property
    def free_skill_points(self) -> int:
        """Pontos disponiveis para pericias."""
        sec_hd = self.hero_data_section
        if not sec_hd:
            return 0
        off = self._hd_offset(0x3CF)
        if len(sec_hd.data) < off + 2:
            return 0
        return struct.unpack("<H", sec_hd.data[off:off+2])[0]

    @free_skill_points.setter
    def free_skill_points(self, val: int):
        sec_hd = self.hero_data_section
        if sec_hd:
            off = self._hd_offset(0x3CF)
            if len(sec_hd.data) >= off + 2:
                sec_hd.data[off:off+2] = struct.pack("<H", max(0, min(65535, val)))

    def get_skill_level(self, slot_idx: int) -> int:
        """Retorna o nivel da pericia no slot especificado (0 a 7)."""
        if not (0 <= slot_idx < 8):
            return 0
        sec_hd = self.hero_data_section
        if not sec_hd:
            return 0
        off = 0x2DC + self.hero_data_offset_shift + slot_idx * 2
        if len(sec_hd.data) < off + 2:
            return 0
        return struct.unpack("<H", sec_hd.data[off:off+2])[0]

    def set_skill_level(self, slot_idx: int, level: int):
        """Define o nivel da pericia no slot especificado."""
        if not (0 <= slot_idx < 8):
            return
        sec_hd = self.hero_data_section
        if not sec_hd:
            return
        off = 0x2DC + self.hero_data_offset_shift + slot_idx * 2
        if len(sec_hd.data) >= off + 2:
            val = max(0, min(255, level))
            sec_hd.data[off:off+2] = struct.pack("<H", val)

    def get_skill_levels(self) -> List[int]:
        """Retorna os niveis dos 8 slots de pericias do personagem."""
        return [self.get_skill_level(i) for i in range(8)]

    def get_skill_id(self, slot_idx: int) -> int:
        """Identifica a pericia correspondente ao slot considerando classe e configuracao ativa."""
        if slot_idx in self.slot_skills:
            return self.slot_skills[slot_idx]
        start_skills = CLASS_STARTING_SKILLS.get(self.character_class_id, (601, 600))
        if slot_idx == 0:
            return start_skills[0]
        if slot_idx == 1:
            return start_skills[1]
        avail = [s for s in CLASS_AVAILABLE_SKILLS.get(self.character_class_id, []) if s not in start_skills]
        pick_idx = slot_idx - 2
        return avail[pick_idx] if 0 <= pick_idx < len(avail) else 0

    def set_skill_id(self, slot_idx: int, skill_id: int):
        """Registra o identificador da pericia alocada no slot informado."""
        self.slot_skills[slot_idx] = skill_id

    @property
    def attributes(self) -> Dict[str, int]:
        """Valores atuais dos atributos fundamentais."""
        sec_hd = self.hero_data_section
        if not sec_hd:
            return {}
        shift = self.hero_data_offset_shift
        off_active = (0x3E5 if self.is_underworld else 0x39D) + shift
        off_base = (0x41F if self.is_underworld else 0x3D7) + shift
        attr_keys = [a[0] for a in ATTRIBUTE_NAMES]
        result = {}
        for i, name in enumerate(attr_keys):
            p = off_active + i * 2
            val = struct.unpack("<H", sec_hd.data[p:p+2])[0] if len(sec_hd.data) >= p + 2 else 0
            if val == 0:
                p_b = off_base + i * 2
                val = struct.unpack("<H", sec_hd.data[p_b:p_b+2])[0] if len(sec_hd.data) >= p_b + 2 else 0
            result[name] = val
        return result

    def set_attribute(self, attr_name: str, value: int):
        """Atualiza o valor de um atributo fundamental preservando a coerencia de nivel."""
        sec_hd = self.hero_data_section
        if not sec_hd:
            return
        attr_keys = [a[0] for a in ATTRIBUTE_NAMES]
        if attr_name not in attr_keys:
            return
        idx = attr_keys.index(attr_name)
        value = max(0, min(65535, value))
        shift = self.hero_data_offset_shift

        off_active = (0x3E5 if self.is_underworld else 0x39D) + shift
        off_base = (0x41F if self.is_underworld else 0x3D7) + shift

        p_act = off_active + idx * 2
        p_base = off_base + idx * 2

        if len(sec_hd.data) >= p_act + 2:
            sec_hd.data[p_act:p_act+2] = struct.pack("<H", value)

        lvl = self.level
        mult = 1.0 + max(0, lvl - 1) * 0.1
        base_val = value if lvl <= 1 else max(1, min(65535, int(value / mult)))

        if len(sec_hd.data) >= p_base + 2:
            sec_hd.data[p_base:p_base+2] = struct.pack("<H", base_val)

    def unstick_hero(self, offset_x: float = 0.0, offset_y: float = 0.0, target_z: Optional[float] = None) -> bool:
        """Restaura o estado ocioso e as coordenadas fisicas do heroi para destravar movimentacao."""
        sec_hd = self.hero_data_section
        if not sec_hd or len(sec_hd.data) < 0x100:
            return False

        sec_hd.data[0x4B:0x4F] = struct.pack("<I", 0xA9)
        sec_hd.data[0x4F:0x53] = struct.pack("<f", 0.0)
        sec_hd.data[0x63:0x6B] = struct.pack("<ff", 1.0, -1.0)

        cur_x, cur_y, cur_z = struct.unpack("<fff", sec_hd.data[0xDB:0xE7])
        min_x, min_y, min_z = struct.unpack("<fff", sec_hd.data[0x93:0x9F])
        max_x, max_y, max_z = struct.unpack("<fff", sec_hd.data[0x9F:0xAB])

        if target_z is not None:
            new_z = target_z
        elif cur_z < min_z or (max_z - cur_z) > 40.0 or (max_z - cur_z) < 20.0:
            new_z = max_z - 32.93 + 1.0
        else:
            new_z = cur_z + 1.0

        new_x = cur_x + offset_x
        new_y = cur_y + offset_y

        sec_hd.data[0x93:0x9F] = struct.pack("<fff", new_x - 8.0, new_y - 8.0, new_z - 27.0)
        sec_hd.data[0x9F:0xAB] = struct.pack("<fff", new_x + 8.0, new_y + 8.0, new_z + 33.0)
        sec_hd.data[0xDB:0xE7] = struct.pack("<fff", new_x, new_y, new_z)

        off_handle_start = 0x2FC + self.hero_data_offset_shift + 16
        if len(sec_hd.data) >= off_handle_start + 48:
            sec_hd.data[off_handle_start:off_handle_start+48] = b"\x00" * 48

        sec_a2 = self.get_section(0xA2)
        if sec_a2 and sec_a2.data:
            magic = b"\xde\xc0\xad\xde\xef\xbe\x0d\xf0"
            idx = sec_a2.data.find(magic)
            while idx != -1:
                ent_x, ent_y, ent_z = struct.unpack("<fff", sec_a2.data[idx+12:idx+24])
                if abs(ent_x - cur_x) < 5.0 and abs(ent_y - cur_y) < 5.0:
                    sec_a2.data[idx+12:idx+24] = struct.pack("<fff", new_x, new_y, 0.0)
                idx = sec_a2.data.find(magic, idx + 1)

        return True

    @property
    def position(self) -> tuple[float, float, float]:
        """Coordenadas isometricas persistidas na secao do heroi."""
        sec_hd = self.hero_data_section
        if not sec_hd or len(sec_hd.data) < 0xE7:
            return (0.0, 0.0, 0.0)
        return struct.unpack("<fff", sec_hd.data[0xDB:0xE7])

    @property
    def position_projection_offset(self) -> tuple[float, float]:
        """Origem da projecao local do nivel ativo; zero no mapa de superficie."""
        sec_hd = self.hero_data_section
        if not sec_hd or len(sec_hd.data) < 0xE7:
            return (0.0, 0.0)
        screen_x, screen_y, _ = self.position
        anchors = []
        magic = b"\xde\xc0\xad\xde\x0a\x00\x00\x00"
        pos = sec_hd.data.find(magic)
        while pos != -1:
            if pos + 0xA3 <= len(sec_hd.data):
                world = struct.unpack_from("<fff", sec_hd.data, pos + 0x7F)
                box_min = struct.unpack_from("<fff", sec_hd.data, pos + 0x8B)
                box_max = struct.unpack_from("<fff", sec_hd.data, pos + 0x97)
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
            pos = sec_hd.data.find(magic, pos + 1)
        if not anchors:
            return (0.0, 0.0)
        nearest = sorted(anchors)[:8]
        return (
            statistics.median(anchor[1] for anchor in nearest),
            statistics.median(anchor[2] for anchor in nearest),
        )

    def teleport_to_screen(self, screen_x: float, screen_y: float, target_z: Optional[float] = None) -> bool:
        """Move o heroi para coordenadas isometricas e restaura seu estado de movimento."""
        current_x, current_y, current_z = self.position
        if target_z is None:
            target_z = current_z
        return self.unstick_hero(
            offset_x=float(screen_x) - current_x,
            offset_y=float(screen_y) - current_y,
            target_z=float(target_z),
        )

    def teleport_to_world(self, world_x: float, world_y: float, target_z: Optional[float] = None) -> bool:
        """Atualiza as coordenadas fisicas usadas pelo jogo ao restaurar a campanha."""
        sec_hd = self.hero_data_section
        if not sec_hd or len(sec_hd.data) < 0x310:
            return False
        old_x, old_y, old_z = struct.unpack_from("<iii", sec_hd.data, 0x2C)
        new_x = int(round(world_x))
        new_y = int(round(world_y))
        new_z = old_z if target_z is None else int(round(target_z))
        second_x, second_y = struct.unpack_from("<ii", sec_hd.data, 0x308)

        # A mesma posicao do heroi aparece no cabecalho, no estado de spawn e
        # em referencias da entidade. Substitui somente pares XY exatos para
        # nao atingir outros objetos que compartilhem apenas um dos eixos.
        old_pair = struct.pack("<ii", old_x, old_y)
        new_pair = struct.pack("<ii", new_x, new_y)
        pos = sec_hd.data.find(old_pair)
        replaced = 0
        while pos >= 0:
            sec_hd.data[pos : pos + 8] = new_pair
            replaced += 1
            pos = sec_hd.data.find(old_pair, pos + 8)

        # 0x300..0x30F guarda um retangulo de spawn. O primeiro ponto ja foi
        # substituido acima; translada o segundo preservando suas dimensoes.
        sec_hd.data[0x308:0x310] = struct.pack(
            "<ii", second_x + (new_x - old_x), second_y + (new_y - old_y)
        )
        struct.pack_into("<i", sec_hd.data, 0x34, new_z)
        return replaced > 0

    @property
    def difficulty_unlocked(self) -> int:
        """Dificuldade liberada na campanha."""
        sec = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if not sec or len(sec.data) < 0xEC + 4:
            return 0
        return struct.unpack("<I", sec.data[0xEC:0xEC+4])[0]

    @difficulty_unlocked.setter
    def difficulty_unlocked(self, val: int):
        sec = self.get_section(SECTION_HERO_AT_A_GLANCE)
        if sec and len(sec.data) >= 0xEC + 4:
            sec.data[0xEC:0xEC+4] = struct.pack("<I", val)

    def get_combat_arts(self) -> List[CombatArt]:
        """Lista as habilidades marciais e magias do heroi."""
        sec_hd = self.hero_data_section
        if not sec_hd:
            return []
        shift = self.hero_data_offset_shift
        count_off = (0x4CB if self.is_underworld else 0x483) + shift
        spells_off = (0x4D1 if self.is_underworld else 0x489) + shift
        if len(sec_hd.data) <= count_off + 1:
            return []

        count = struct.unpack("<H", sec_hd.data[count_off:count_off+2])[0]
        arts = []
        for i in range(count):
            base = spells_off + i * 22
            if len(sec_hd.data) < base + 22:
                break
            art_id = struct.unpack("<H", sec_hd.data[base:base+2])[0]
            level = sec_hd.data[base+2]
            guts = bytes(sec_hd.data[base+3:base+22])
            ca = CombatArt(art_id, level, guts)
            if guts != ca.guts:
                sec_hd.data[base+3:base+22] = ca.guts
            arts.append(ca)
        return arts

    def set_combat_art_level(self, art_id: int, new_level: int):
        """Define o nivel de uma habilidade marcial."""
        sec_hd = self.hero_data_section
        if not sec_hd:
            return
        shift = self.hero_data_offset_shift
        count_off = (0x4CB if self.is_underworld else 0x483) + shift
        spells_off = (0x4D1 if self.is_underworld else 0x489) + shift
        if len(sec_hd.data) <= count_off + 1:
            return

        count = struct.unpack("<H", sec_hd.data[count_off:count_off+2])[0]
        new_level = max(1, min(255, new_level))
        for i in range(count):
            base = spells_off + i * 22
            if len(sec_hd.data) < base + 22:
                break
            aid = struct.unpack("<H", sec_hd.data[base:base+2])[0]
            if aid == art_id:
                sec_hd.data[base+2] = new_level
                if bytes(sec_hd.data[base+10:base+14]) != b"\x00\x00\x80\x3f":
                    art = CombatArt(aid, new_level)
                    sec_hd.data[base+3:base+22] = art.guts
                return

    def add_combat_art(self, art_id: int, level: int = 1):
        """Adiciona uma nova habilidade marcial ao heroi."""
        sec_hd = self.hero_data_section
        if not sec_hd:
            return
        shift = self.hero_data_offset_shift
        count_off = (0x4CB if self.is_underworld else 0x483) + shift
        spells_off = (0x4D1 if self.is_underworld else 0x489) + shift
        if len(sec_hd.data) <= count_off + 1:
            return

        for ca in self.get_combat_arts():
            if ca.art_id == art_id:
                self.set_combat_art_level(art_id, level)
                return

        count = struct.unpack("<H", sec_hd.data[count_off:count_off+2])[0]
        insert_pos = spells_off + count * 22
        art = CombatArt(art_id, level)
        new_entry = struct.pack("<HB", art.art_id, max(1, min(255, art.level))) + art.guts

        sec_hd.data[insert_pos:insert_pos] = new_entry
        sec_hd.data[count_off:count_off+2] = struct.pack("<H", count + 1)

    def remove_combat_art(self, art_id: int):
        """Remove uma habilidade marcial da lista do heroi."""
        sec_hd = self.hero_data_section
        if not sec_hd:
            return
        shift = self.hero_data_offset_shift
        count_off = (0x4CB if self.is_underworld else 0x483) + shift
        spells_off = (0x4D1 if self.is_underworld else 0x489) + shift
        if len(sec_hd.data) <= count_off + 1:
            return

        count = struct.unpack("<H", sec_hd.data[count_off:count_off+2])[0]
        for i in range(count):
            base = spells_off + i * 22
            if len(sec_hd.data) < base + 2:
                break
            aid = struct.unpack("<H", sec_hd.data[base:base+2])[0]
            if aid == art_id:
                del sec_hd.data[base:base+22]
                sec_hd.data[count_off:count_off+2] = struct.pack("<H", count - 1)
                return


