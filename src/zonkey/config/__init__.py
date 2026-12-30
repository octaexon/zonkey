"""Loading cars from YAML (docs/design.md §10)."""

from zonkey.config.loader import Car, LoopConfig, load_car
from zonkey.config.registry import resolve

__all__ = ["Car", "LoopConfig", "load_car", "resolve"]
