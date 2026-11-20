"""Servidor local para o mapa interativo do Sacred Gold."""

import base64
import io
import json
import mimetypes
import os
import re
import shutil
import struct
import time
import urllib.parse
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HTTPServer = ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from save_parser import (
    DEFAULT_SAVE_DIR,
    FOG_GRID_HEIGHT,
    FOG_GRID_WIDTH,
    SacredSaveMapReader,
    list_available_saves,
    PORTAL_BITS,
)
from map_projection import map_to_screen, map_to_world
from save_editor import SacredHero
from live import live_telemetry, sacred_process_has_active_hero, sacred_process_ids
from save_editor.data import (
    ATTRIBUTE_NAMES,
    CLASS_AVAILABLE_SKILLS,
    CLASS_COMBAT_ARTS,
    CLASS_NAMES,
    COMBAT_ARTS,
    DIFFICULTIES,
    SKILLS,
)

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
WEB_DIR = BASE_DIR / "web"
TILES_DIR = DATA_DIR / "tiles"
UPLOADS_DIR = DATA_DIR / "uploads"
EXPORTS_DIR = DATA_DIR / "exports"
CATALOG_PATH = DATA_DIR / "tile_catalog.json"
MARKERS_PATH = DATA_DIR / "markers.json"
QUEST_CATALOG_PATH = DATA_DIR / "quest_catalog.json"
REGIONS_PATH = DATA_DIR / "regions.json"

tile_catalog_cache = None
uploaded_saves_cache = {}


def get_tile_catalog() -> dict:
    """Carrega o catalogo de chunks de tiles disponiveis."""
    global tile_catalog_cache
    if tile_catalog_cache is None and CATALOG_PATH.exists():
        with open(CATALOG_PATH, "r", encoding="utf-8") as f:
            tile_catalog_cache = json.load(f)
    return tile_catalog_cache or {}


def fetch_tile_webp(z: str, tile_key: str) -> Optional[bytes]:
    """Obtem o arquivo de tile WebP do cache local ou busca sob demanda."""
    tile_file = TILES_DIR / z / f"{tile_key}.webp"
    if tile_file.exists():
        with open(tile_file, "rb") as f:
            return f.read()

    catalog = get_tile_catalog()
    full_key = f"{z}/{tile_key}"
    chunk_name = catalog.get(full_key)
    if not chunk_name:
        return None

    remote_chunk_url = f"https://sacredmap.netlify.app/assets/{chunk_name}"
    try:
        req = urllib.request.Request(remote_chunk_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            content = resp.read().decode("utf-8", "ignore")

        raw_webp = None
        m_base64 = re.search(r"data:image/webp;base64,([A-Za-z0-9+/=]+)", content)
        if m_base64:
            raw_webp = base64.b64decode(m_base64.group(1))
        else:
            m_url = re.search(r'[`"\'](/assets/[^`"\']+\.webp)[`"\']', content)
            if m_url:
                asset_url = f"https://sacredmap.netlify.app{m_url.group(1)}"
                req_asset = urllib.request.Request(asset_url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req_asset, timeout=10) as resp_asset:
                    raw_webp = resp_asset.read()

        if not raw_webp:
            return None

        tile_file.parent.mkdir(parents=True, exist_ok=True)
        with open(tile_file, "wb") as f:
            f.write(raw_webp)
        return raw_webp
    except Exception:
        return None


def resolve_save_file(file_name: str) -> Optional[Path]:
    """Localiza o arquivo de save no diretorio do Steam ou na pasta de envios."""
    if not file_name:
        return None
    safe_name = os.path.basename(file_name)
    p_upload = UPLOADS_DIR / safe_name
    if p_upload.exists():
        return p_upload
    p_export = EXPORTS_DIR / safe_name
    if p_export.exists():
        return p_export
    p_steam = DEFAULT_SAVE_DIR / safe_name
    if p_steam.exists():
        return p_steam
    return None


def map_to_save_position(
    map_x: float,
    map_y: float,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
) -> tuple[float, float]:
    """Converte um pixel do atlas para as coordenadas isometricas persistidas no save."""
    return map_to_screen(map_x, map_y, offset_x, offset_y)


def map_to_world_position(map_x: float, map_y: float) -> tuple[float, float]:
    """Converte o atlas para as coordenadas fisicas restauradas pelo jogo."""
    return map_to_world(map_x, map_y)


def resolve_marker_teleport(teleport: dict) -> tuple[float, float]:
    """Resolve o destino canonico; interiores apontam para sua entrada externa."""
    marker_id = str(teleport.get("marker_id", ""))
    if not marker_id:
        return float(teleport["x"]), float(teleport["y"])
    if not MARKERS_PATH.exists():
        raise ValueError("Catalogo de marcadores nao encontrado")
    with open(MARKERS_PATH, "r", encoding="utf-8") as marker_file:
        marker_data = json.load(marker_file)
    markers = {
        str(marker["id"]): marker
        for group in marker_data.values()
        if isinstance(group, dict)
        for marker in group.get("markers") or []
    }
    marker = markers.get(marker_id)
    if not marker:
        raise ValueError("Marcador de teleporte nao encontrado")
    if marker_id.endswith("-inside"):
        marker = markers.get(marker_id[:-7])
        if not marker:
            raise ValueError("A entrada externa desta masmorra nao foi encontrada")
    return float(marker["x"]), float(marker["y"])


def hero_editor_dict(hero: SacredHero, file_name: str, can_save_direct: bool = False) -> dict:
    """Normaliza os campos editaveis do save para a interface web."""
    arts = hero.get_combat_arts()
    skill_levels = hero.get_skill_levels()
    portal_mask = hero.portal_mask
    portal_markers = []
    if portal_mask is not None and MARKERS_PATH.exists():
        with open(MARKERS_PATH, "r", encoding="utf-8") as marker_file:
            marker_data = json.load(marker_file)
        for marker in (marker_data.get("portals") or {}).get("markers") or []:
            bit = int(marker["portalBit"])
            portal_markers.append({
                "id": marker["id"],
                "label": marker["label"],
                "bit": bit,
                "active": bool(portal_mask & (1 << bit)),
            })
    return {
        "file": file_name,
        "can_save_direct": can_save_direct,
        "name": hero.name,
        "class_id": hero.character_class_id,
        "class_name": hero.character_class_name,
        "classes": [{"id": key, "name": value} for key, value in CLASS_NAMES.items()],
        "level": hero.level,
        "experience": hero.experience,
        "gold": hero.gold,
        "free_stat_points": hero.free_stat_points,
        "free_skill_points": hero.free_skill_points,
        "difficulty_unlocked": hero.difficulty_unlocked,
        "difficulties": [{"id": item[0], "name": item[1]} for item in DIFFICULTIES],
        "attributes": [
            {"key": key, "label": label, "value": hero.attributes.get(key, 0)}
            for key, label, _ in ATTRIBUTE_NAMES
        ],
        "skills": [
            {
                "slot": slot,
                "id": hero.get_skill_id(slot),
                "name": SKILLS.get(hero.get_skill_id(slot), f"Skill {hero.get_skill_id(slot)}"),
                "level": skill_levels[slot],
            }
            for slot in range(8)
        ],
        "skill_options": [
            {"id": skill_id, "name": SKILLS.get(skill_id, f"Skill {skill_id}")}
            for skill_id in CLASS_AVAILABLE_SKILLS.get(hero.character_class_id, sorted(SKILLS))
        ],
        "combat_arts": [
            {"id": art.art_id, "name": art.name, "level": art.level}
            for art in arts
        ],
        "combat_art_options": [
            {"id": art_id, "name": COMBAT_ARTS.get(art_id, f"Combat Art {art_id}")}
            for art_id in CLASS_COMBAT_ARTS.get(hero.character_class_id, sorted(COMBAT_ARTS))
        ],
        "portals_available": portal_mask is not None,
        "portals": portal_markers,
        "fog_editing_available": hero.get_section(0x81) is not None,
        "position": {
            "screen_x": hero.position[0],
            "screen_y": hero.position[1],
            "z": hero.position[2],
        },
    }


def apply_editor_payload(hero: SacredHero, payload: dict):
    """Aplica os campos suportados pelo editor a um heroi carregado."""
    changes = payload.get("changes") or {}
    scalar_fields = {
        "name": "name",
        "class_id": "character_class_id",
        "level": "level",
        "experience": "experience",
        "gold": "gold",
        "free_stat_points": "free_stat_points",
        "free_skill_points": "free_skill_points",
        "difficulty_unlocked": "difficulty_unlocked",
    }
    for incoming, prop in scalar_fields.items():
        if incoming not in changes:
            continue
        value = changes[incoming]
        if incoming == "name":
            value = str(value)[:31]
        else:
            value = int(value)
        setattr(hero, prop, value)

    for key, value in (changes.get("attributes") or {}).items():
        hero.set_attribute(str(key), int(value))

    for skill in changes.get("skills") or []:
        slot = int(skill.get("slot", -1))
        if 0 <= slot < 8:
            if "id" in skill:
                hero.set_skill_id(slot, int(skill["id"]))
            if "level" in skill:
                hero.set_skill_level(slot, int(skill["level"]))

    if "combat_arts" in changes:
        desired_arts = {
            int(art["id"]): int(art.get("level", 1))
            for art in changes.get("combat_arts") or []
            if "id" in art
        }
        for existing in list(hero.get_combat_arts()):
            if existing.art_id not in desired_arts:
                hero.remove_combat_art(existing.art_id)
        existing_ids = {art.art_id for art in hero.get_combat_arts()}
        for art_id, art_level in desired_arts.items():
            if art_id in existing_ids:
                hero.set_combat_art_level(art_id, art_level)
            else:
                hero.add_combat_art(art_id, art_level)

    if "portal_bits" in changes:
        portal_mask = hero.portal_mask
        if portal_mask is None:
            raise ValueError("Este arquivo nao possui a variavel Teleporter_WP")
        requested_bits = {int(bit) for bit in changes.get("portal_bits") or []}
        known_bits = set(PORTAL_BITS)
        if not requested_bits.issubset(known_bits):
            raise ValueError("A lista contem um bit de portal desconhecido")
        known_mask = sum(1 << bit for bit in known_bits)
        active_mask = sum(1 << bit for bit in requested_bits)
        hero.portal_mask = (portal_mask & ~known_mask) | active_mask

    fog_action = str(changes.get("fog_action", "keep"))
    if fog_action not in {"keep", "reveal_surface", "reveal_interiors", "reveal_all", "hide_all"}:
        raise ValueError("Acao de nevoa de guerra desconhecida")
    if fog_action != "keep":
        if not hero.file_path:
            raise ValueError("Nao foi possivel localizar a origem do save")
        map_reader = SacredSaveMapReader(hero.file_path, filename=hero.file_path.name)
        mapped = set(map_reader.mapped_sectors)
        interiors = set(map_reader.interior_sectors)
        if fog_action == "reveal_surface":
            selected_sectors = mapped - interiors
            explored = True
        elif fog_action == "reveal_interiors":
            selected_sectors = interiors
            explored = True
        elif fog_action == "reveal_all":
            selected_sectors = mapped
            explored = True
        else:
            selected_sectors = mapped
            explored = False
        if not selected_sectors:
            raise ValueError("Nenhum setor correspondente foi encontrado")
        hero.set_fog_exploration(selected_sectors, explored)

    teleport = payload.get("teleport")
    if teleport is not None:
        map_x, map_y = resolve_marker_teleport(teleport)
        if not (0.0 <= map_x <= 51200.0 and 0.0 <= map_y <= 25600.0):
            raise ValueError("Destino fora dos limites do atlas")
        # Os marcadores representam destinos no continente. Reutilizar a
        # origem local do nivel atual desloca o alvo quando o save veio de uma
        # masmorra. Entradas internas sao redirecionadas ao par exterior.
        screen_x, screen_y = map_to_save_position(map_x, map_y, 0.0, 0.0)
        target_z = teleport.get("z")
        world_x, world_y = map_to_world_position(map_x, map_y)
        if not hero.teleport_to_world(
            world_x, world_y, None if target_z is None else float(target_z)
        ):
            raise ValueError("O save nao possui coordenadas fisicas editaveis")
        if not hero.teleport_to_screen(
            screen_x, screen_y, None if target_z is None else float(target_z)
        ):
            raise ValueError("O save nao possui uma secao de posicao editavel")


def save_and_validate(hero: SacredHero, output_file: Path) -> SacredHero:
    """Grava e exige que os dois leitores consigam reabrir o resultado."""
    hero.save(output_file)
    exported_hero = SacredHero()
    exported_hero.load(output_file)
    SacredSaveMapReader(output_file, filename=output_file.name)
    return exported_hero


class SacredMapHandler(SimpleHTTPRequestHandler):
    """Manipulador de requisicoes HTTP para APIs de save, tiles e interface web."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def do_GET(self):
        """Roteia as requisicoes de leitura da aplicacao."""
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/api/saves":
            self.handle_api_saves()
        elif path == "/api/save":
            file_name = query.get("file", [""])[0]
            self.handle_api_save(file_name)
        elif path == "/api/fog":
            file_name = query.get("file", [""])[0]
            w = int(query.get("w", [FOG_GRID_WIDTH])[0])
            h = int(query.get("h", [FOG_GRID_HEIGHT])[0])
            self.handle_api_fog(file_name, w, h)
        elif path == "/api/markers":
            self.handle_api_markers()
        elif path == "/api/regions":
            self.handle_api_regions()
        elif path == "/api/live":
            self.send_json_response(live_telemetry.status())
        elif path == "/api/editor":
            file_name = query.get("file", [""])[0]
            self.handle_api_editor(file_name)
        elif path == "/api/editor/download":
            file_name = query.get("file", [""])[0]
            self.handle_editor_download(file_name)
        elif path.startswith("/tiles/"):
            self.handle_tile_request(path)
        else:
            if path == "/" or not (WEB_DIR / path.lstrip("/")).exists():
                self.path = "/index.html"
            super().do_GET()

    def do_POST(self):
        """Roteia os envios de arquivos e dados para o servidor."""
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/save/upload":
            self.handle_api_save_upload()
        elif parsed.path == "/api/editor/export":
            self.handle_editor_export()
        elif parsed.path == "/api/editor/save":
            self.handle_editor_save_direct()
        else:
            self.send_error(404, "Rota nao encontrada")

    def handle_api_save_upload(self):
        """Processa o recebimento e analise de um arquivo de save enviado pelo usuario."""
        content_type = self.headers.get("Content-Type", "")
        content_len = int(self.headers.get("Content-Length", 0))

        if content_len <= 0:
            self.send_json_response({"error": "Arquivo vazio"}, status=400)
            return

        file_bytes = None
        file_name = "save_enviado.PAK"

        if "multipart/form-data" in content_type:
            boundary = content_type.split("boundary=")[-1].encode("utf-8")
            raw_body = self.rfile.read(content_len)
            parts = raw_body.split(b"--" + boundary)
            for part in parts:
                if b'filename="' in part:
                    m = re.search(rb'filename="([^"]+)"', part)
                    if m:
                        file_name = m.group(1).decode("utf-8", "ignore")
                    header_end = part.find(b"\r\n\r\n")
                    if header_end != -1:
                        file_bytes = part[header_end + 4 :].rstrip(b"\r\n")
                        break
        else:
            file_bytes = self.rfile.read(content_len)

        if not file_bytes:
            self.send_json_response({"error": "Falha ao extrair conteudo do arquivo"}, status=400)
            return

        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = os.path.basename(file_name)
        target_path = UPLOADS_DIR / safe_name
        target_path.write_bytes(file_bytes)

        try:
            reader = SacredSaveMapReader(target_path, filename=safe_name)
            data = reader.to_dict()
            uploaded_saves_cache[safe_name] = data
            self.send_json_response(data)
        except Exception as e:
            self.send_json_response({"error": f"Erro ao analisar save: {e}"}, status=500)

    def handle_api_saves(self):
        """Retorna a relacao de saves disponiveis com seus estados."""
        saves = list_available_saves(DEFAULT_SAVE_DIR)
        for name, data in uploaded_saves_cache.items():
            saves.insert(0, data)
        self.send_json_response(saves)

    def handle_api_save(self, file_name: str):
        """Retorna os dados analiticos do save selecionado."""
        target_file = resolve_save_file(file_name)
        if not target_file:
            saves = list_available_saves(DEFAULT_SAVE_DIR)
            if saves:
                target_file = Path(saves[0]["path"])
            else:
                self.send_json_response({"error": "Nenhum save encontrado"}, status=404)
                return

        try:
            reader = SacredSaveMapReader(target_file, filename=target_file.name)
            self.send_json_response(reader.to_dict())
        except Exception as e:
            self.send_json_response({"error": str(e)}, status=500)

    def handle_api_fog(self, file_name: str, width: int, height: int):
        """Transmite a imagem PNG da mascara de nevoa do save."""
        target_file = resolve_save_file(file_name)
        if not target_file:
            saves = list_available_saves(DEFAULT_SAVE_DIR)
            if saves:
                target_file = Path(saves[0]["path"])
            else:
                self.send_error(404, "Save nao encontrado")
                return

        try:
            reader = SacredSaveMapReader(target_file, filename=target_file.name)
            png_bytes = reader.generate_fog_mask_png(width, height)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(png_bytes)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(png_bytes)
        except Exception as e:
            self.send_error(500, f"Erro ao gerar mascara: {e}")

    def handle_api_markers(self):
        """Serve a base de dados de marcadores do mapa."""
        if not MARKERS_PATH.exists():
            self.send_json_response({"error": "Catalogo de marcadores ausente"}, status=404)
            return
        with open(MARKERS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if QUEST_CATALOG_PATH.exists():
            with open(QUEST_CATALOG_PATH, "r", encoding="utf-8") as f:
                quest_catalog = json.load(f)
            quest_group = data.get("quests") or {}
            for marker in quest_group.get("markers") or []:
                quest_info = quest_catalog.get(marker.get("id"))
                if quest_info:
                    if quest_info.get("trig") is not None:
                        marker["questId"] = quest_info.get("trig")
                    elif quest_info.get("trigsByClass"):
                        marker["questIds"] = sorted(set(quest_info["trigsByClass"].values()))
                    marker["canonicalTitle"] = quest_info.get("title")
        self.send_json_response(data)

    def handle_api_regions(self):
        """Serve os contornos e rotulos das nove regioes do atlas."""
        if not REGIONS_PATH.exists():
            self.send_json_response({"error": "Catalogo de regioes ausente"}, status=404)
            return
        with open(REGIONS_PATH, "r", encoding="utf-8") as region_file:
            self.send_json_response(json.load(region_file))

    def handle_api_editor(self, file_name: str):
        """Carrega todos os campos suportados pelo editor integrado."""
        target_file = resolve_save_file(file_name)
        if not target_file:
            self.send_json_response({"error": "Save nao encontrado"}, status=404)
            return
        try:
            hero = SacredHero()
            hero.load(target_file)
            can_save_direct = target_file.parent.resolve() == DEFAULT_SAVE_DIR.resolve()
            self.send_json_response(hero_editor_dict(hero, target_file.name, can_save_direct))
        except Exception as exc:
            self.send_json_response({"error": f"Erro ao abrir editor: {exc}"}, status=500)

    def handle_editor_export(self):
        """Aplica alteracoes em memoria e exporta uma nova copia do save."""
        try:
            content_len = int(self.headers.get("Content-Length", 0))
            if content_len <= 0 or content_len > 2_000_000:
                raise ValueError("Corpo JSON vazio ou grande demais")
            payload = json.loads(self.rfile.read(content_len).decode("utf-8"))
            source_name = os.path.basename(str(payload.get("file", "")))
            source_file = resolve_save_file(source_name)
            if not source_file:
                self.send_json_response({"error": "Save de origem nao encontrado"}, status=404)
                return

            hero = SacredHero()
            hero.load(source_file)
            apply_editor_payload(hero, payload)

            EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
            stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 1_000_000:06d}"
            output_name = f"{Path(source_name).stem}-editado-{stamp}.PAK"
            output_file = EXPORTS_DIR / output_name
            exported_hero = save_and_validate(hero, output_file)
            self.send_json_response({
                "ok": True,
                "file": output_name,
                "download_url": f"/api/editor/download?file={urllib.parse.quote(output_name)}",
                "editor": hero_editor_dict(exported_hero, output_name),
            })
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            self.send_json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            self.send_json_response({"error": f"Erro ao exportar save: {exc}"}, status=500)

    def handle_editor_save_direct(self):
        """Salva no diretorio do jogo, sempre preservando backup timestampado."""
        temp_file = None
        try:
            content_len = int(self.headers.get("Content-Length", 0))
            if content_len <= 0 or content_len > 2_000_000:
                raise ValueError("Corpo JSON vazio ou grande demais")
            payload = json.loads(self.rfile.read(content_len).decode("utf-8"))
            source_name = os.path.basename(str(payload.get("file", "")))
            target_file = DEFAULT_SAVE_DIR / source_name
            if (
                not source_name
                or not target_file.is_file()
                or (UPLOADS_DIR / source_name).is_file()
            ):
                self.send_json_response({
                    "error": "Salvar no jogo esta disponivel somente para saves da pasta do Sacred"
                }, status=400)
                return

            active_game_pids = [
                pid for pid in sacred_process_ids()
                if sacred_process_has_active_hero(pid)
            ]
            if active_game_pids:
                self.send_json_response({
                    "error": "Feche o Sacred Gold antes de usar Salvar. O jogo mantem o personagem em memoria e pode ignorar ou sobrescrever a edicao."
                }, status=409)
                return

            source_stat = target_file.stat()
            hero = SacredHero()
            hero.load(target_file)
            apply_editor_payload(hero, payload)

            stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 1_000_000:06d}"
            temp_file = target_file.with_name(f".{target_file.name}.{stamp}.tmp")
            save_and_validate(hero, temp_file)

            current_stat = target_file.stat()
            if (
                current_stat.st_size != source_stat.st_size
                or current_stat.st_mtime_ns != source_stat.st_mtime_ns
            ):
                raise RuntimeError(
                    "O jogo alterou o save durante a edicao; recarregue antes de salvar"
                )

            backup_file = target_file.with_name(f"{target_file.name}.{stamp}.bak")
            shutil.copy2(target_file, backup_file)
            os.replace(temp_file, target_file)
            temp_file = None

            # Confirma novamente o arquivo que ficou no caminho usado pelo jogo.
            try:
                final_hero = SacredHero()
                final_hero.load(target_file)
                SacredSaveMapReader(target_file, filename=target_file.name)
            except Exception:
                shutil.copy2(backup_file, target_file)
                raise
            self.send_json_response({
                "ok": True,
                "file": target_file.name,
                "backup": backup_file.name,
                "editor": hero_editor_dict(final_hero, target_file.name, True),
            })
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            self.send_json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            self.send_json_response({"error": f"Erro ao salvar no jogo: {exc}"}, status=500)
        finally:
            if temp_file is not None and temp_file.exists():
                temp_file.unlink()

    def handle_editor_download(self, file_name: str):
        """Baixa somente arquivos previamente gerados pelo editor."""
        safe_name = os.path.basename(file_name)
        target = EXPORTS_DIR / safe_name
        if not safe_name or not target.is_file():
            self.send_error(404, "Exportacao nao encontrada")
            return
        payload = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def handle_tile_request(self, path: str):
        """Processa e entrega o fragmento WebP solicitado pelo mapa."""
        parts = path.strip("/").split("/")
        if len(parts) != 3:
            self.send_error(400, "Caminho de tile invalido")
            return
        _, z, filename = parts
        tile_key = filename.replace(".webp", "")
        tile_bytes = fetch_tile_webp(z, tile_key)
        if not tile_bytes:
            self.send_error(404, "Tile nao encontrado")
            return

        self.send_response(200)
        self.send_header("Content-Type", "image/webp")
        self.send_header("Content-Length", str(len(tile_bytes)))
        self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        self.end_headers()
        self.wfile.write(tile_bytes)

    def send_json_response(self, data: dict | list, status: int = 200):
        """Envia resposta formatada em JSON com cabecalhos apropriados."""
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(payload)


def start_server(port: int = 8080):
    """Inicia o servidor HTTP local na porta especificada."""
    server_address = ("127.0.0.1", port)
    httpd = ThreadingHTTPServer(server_address, SacredMapHandler)
    print(f"Servidor do mapa interativo em execucao em http://127.0.0.1:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor finalizado.")
        httpd.server_close()


if __name__ == "__main__":
    start_server()
