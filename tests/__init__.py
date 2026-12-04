"""Test package.

An ``__init__.py`` makes ``tests`` importable, so modules can share the fixtures
and sample API payloads defined in ``tests.conftest`` when pytest is started as
an installed console script (as it is in CI) rather than via ``python -m pytest``.
"""
