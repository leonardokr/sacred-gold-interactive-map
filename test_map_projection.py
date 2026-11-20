"""Testes da projecao isometrica documentada pelo formato do mundo."""

import unittest

from map_projection import map_to_tile, map_to_world, tile_to_map, world_to_map


class MapProjectionTests(unittest.TestCase):
    def test_four_full_map_corners(self):
        cases = (
            ((0.0, 0.0), (25600.0, 0.0)),
            ((0.0, 6400.0), (0.0, 12800.0)),
            ((6400.0, 0.0), (51200.0, 12800.0)),
            ((6400.0, 6400.0), (25600.0, 25600.0)),
        )
        for tile, expected_map in cases:
            with self.subTest(tile=tile):
                self.assertEqual(tile_to_map(*tile), expected_map)
                self.assertEqual(map_to_tile(*expected_map), tile)

    def test_dcay_coordinates_from_game_script(self):
        self.assertEqual(tile_to_map(3565.0, 3743.0), (24888.0, 14616.0))

    def test_round_trip(self):
        for point in ((0.0, 0.0), (24888.0, 14616.0), (51200.0, 25600.0)):
            with self.subTest(point=point):
                self.assertEqual(tile_to_map(*map_to_tile(*point)), point)

    def test_world_round_trip(self):
        for point in ((25600.0, 12800.0), (24888.0, 14616.0)):
            with self.subTest(point=point):
                world = map_to_world(*point)
                projected = world_to_map(*world)
                self.assertAlmostEqual(projected[0], point[0], places=7)
                self.assertAlmostEqual(projected[1], point[1], places=7)


if __name__ == "__main__":
    unittest.main()
