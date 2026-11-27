"""Punto de entrada local y WSGI de YavoyStore."""

if __name__ == '__main__':
    from runpy import run_module

    run_module('backend.app', run_name='__main__')
else:
    from backend.app import application
