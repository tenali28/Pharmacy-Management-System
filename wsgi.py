"""WSGI entry point for the rebuilt application (not yet the deployment target)."""

from pharmacy import create_app

app = create_app()
