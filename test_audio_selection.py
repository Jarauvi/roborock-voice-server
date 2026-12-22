import unittest

from audio_selection import AudioClipCycler


class FixedShuffle:
    @staticmethod
    def shuffle(items):
        items.sort()


class AudioClipCyclerTest(unittest.TestCase):
    def setUp(self):
        self.cycler = AudioClipCycler(FixedShuffle())

    def test_one_choice_can_repeat(self):
        self.assertEqual([self.cycler.choose("event", ["a"]) for _ in range(3)],
                         ["a", "a", "a"])

    def test_two_choices_alternate_and_start_randomized_in_production(self):
        self.assertEqual([self.cycler.choose("event", ["a", "b"]) for _ in range(4)],
                         ["b", "a", "b", "a"])

    def test_larger_pool_uses_every_choice_before_repeat(self):
        sequence = [self.cycler.choose("event", ["a", "b", "c"]) for _ in range(6)]
        self.assertEqual(set(sequence[:3]), {"a", "b", "c"})
        self.assertEqual(set(sequence[3:]), {"a", "b", "c"})
        self.assertNotEqual(sequence[2], sequence[3])

    def test_cycle_state_survives_cleaning_job_boundaries(self):
        first = self.cycler.choose("event", ["a", "b", "c"])
        next_choice = self.cycler.choose("event", ["a", "b", "c"])
        self.assertNotEqual(first, next_choice)

