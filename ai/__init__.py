"""Moect AI: local-first assistant, knowledge base, analytics and reports.

The package is deliberately independent from ``core``: it only consumes a
read-only message source through a small adapter, so a failure here can never
stop the original archive, export or task features from working.
"""

__all__ = ['service']
