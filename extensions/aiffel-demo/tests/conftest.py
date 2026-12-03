"""Fixtures du cœur (base migrée avec les tables de la démo, rôle applicatif soumis à la RLS)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

pytest_plugins = ["aiffel.testing"]
