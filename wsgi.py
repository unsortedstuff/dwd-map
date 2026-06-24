"""WSGI entrypoint for PythonAnywhere.

In the PythonAnywhere web tab, point the WSGI configuration file's import
at this module's `application`, e.g.:

    import sys
    path = "/home/hitzetage/dwd-app"
    if path not in sys.path:
        sys.path.insert(0, path)
    from wsgi import application
"""
from app import app as application

if __name__ == "__main__":
    application.run()
