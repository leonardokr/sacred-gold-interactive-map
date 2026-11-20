"""Conversoes canonicas entre o mundo isometrico do Sacred e o atlas."""

from typing import Tuple


# O mapa matematico completo tem 200 x 100 blocos de 256 px. A ultima coluna
# e a ultima linha nao possuem tiles de conteudo porque ficam fora do losango.
FULL_MAP_WIDTH = 51200.0
FULL_MAP_HEIGHT = 25600.0
MAP_ISO_CENTER_X = FULL_MAP_WIDTH / 2.0

# Posicoes fisicas do executavel sao medidas nesta unidade por tile logico.
WORLD_UNITS_PER_TILE = 53.66563034057617
ISO_MINOR = 0.44721359


def tile_to_map(tile_x: float, tile_y: float) -> Tuple[float, float]:
    """Converte coordenadas de tile do jogo para pixels cartesianos do atlas."""
    return (
        MAP_ISO_CENTER_X + 4.0 * (tile_x - tile_y),
        2.0 * (tile_x + tile_y),
    )


def map_to_tile(map_x: float, map_y: float) -> Tuple[float, float]:
    """Converte pixels do atlas para coordenadas de tile do jogo."""
    return (
        (2.0 * map_y + map_x) / 8.0 - 3200.0,
        (2.0 * map_y - map_x) / 8.0 + 3200.0,
    )


def world_to_tile(world_x: float, world_y: float) -> Tuple[float, float]:
    """Converte as coordenadas fisicas inteiras do heroi para tiles."""
    return (
        world_x / WORLD_UNITS_PER_TILE - 0.5,
        world_y / WORLD_UNITS_PER_TILE - 0.5,
    )


def tile_to_world(tile_x: float, tile_y: float) -> Tuple[float, float]:
    """Converte tiles para as coordenadas fisicas restauradas pelo jogo."""
    return (
        (tile_x + 0.5) * WORLD_UNITS_PER_TILE,
        (tile_y + 0.5) * WORLD_UNITS_PER_TILE,
    )


def world_to_map(world_x: float, world_y: float) -> Tuple[float, float]:
    """Converte diretamente uma posicao fisica do jogo para o atlas."""
    return tile_to_map(*world_to_tile(world_x, world_y))


def map_to_world(map_x: float, map_y: float) -> Tuple[float, float]:
    """Converte diretamente um pixel do atlas para a posicao fisica do jogo."""
    return tile_to_world(*map_to_tile(map_x, map_y))


def tile_to_screen(
    tile_x: float,
    tile_y: float,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
) -> Tuple[float, float]:
    """Projeta tiles nas coordenadas locais persistidas na secao do heroi."""
    world_x, world_y = tile_to_world(tile_x, tile_y)
    return (
        ISO_MINOR * (world_x - world_y) + offset_x,
        ISO_MINOR * (world_x + world_y) + offset_y,
    )


def map_to_screen(
    map_x: float,
    map_y: float,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
) -> Tuple[float, float]:
    """Converte um pixel do atlas para a projecao local salva pelo jogo."""
    return tile_to_screen(*map_to_tile(map_x, map_y), offset_x, offset_y)
