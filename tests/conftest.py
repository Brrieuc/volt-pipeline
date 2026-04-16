"""
Pytest configuration — ensures tests run from the project root
so relative paths (config/, output/, storage/) resolve correctly.
"""
import os
from pathlib import Path
import pytest


@pytest.fixture(autouse=True)
def project_root(monkeypatch):
    """Change cwd to project root for every test."""
    root = Path(__file__).parent.parent
    monkeypatch.chdir(root)
