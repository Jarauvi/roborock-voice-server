"""Randomized audio choice cycling for a single monitor session."""
import random


class AudioClipCycler:
    """Shuffle audio pools without repeats until a pool has been exhausted."""

    def __init__(self, rng=None):
        self.rng = rng or random
        self._pools = {}

    def reset(self):
        self._pools.clear()

    def choose(self, key, choices):
        choices = tuple(dict.fromkeys(choices))
        if not choices:
            raise ValueError("cannot choose from an empty audio pool")
        if len(choices) == 1:
            return choices[0]
        signature = (key, choices)
        state = self._pools.get(signature)
        if state is None or not state[0]:
            bag = list(choices)
            self.rng.shuffle(bag)
            previous = state[1] if state else None
            if len(bag) > 1 and bag[-1] == previous:
                bag[0], bag[-1] = bag[-1], bag[0]
            state = (bag, previous)
            self._pools[signature] = state
        bag, _ = state
        selected = bag.pop()
        self._pools[signature] = (bag, selected)
        return selected
