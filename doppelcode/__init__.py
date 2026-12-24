"""DoppelCode - a private twin of a code project for working with AI agents."""

import sys as _sys


def _leave_start_folder() -> None:
    """``python -m doppelcode`` puts the folder the user stands in first on Python's search list, so a file json.py in
    a project would be used in place of Python's own. That entry goes, before the package imports anything that is not
    built in. With -P it is not there. Nothing is changed for another program that imports this package.

    Not covered: a folder doppelcode in the project, which Python finds before any line here runs; what Python itself
    imports until then, types for example; and an entry of PYTHONPATH. ``python -P -m doppelcode`` or ``doppel``
    closes the first two."""
    argv, whole = _sys.argv, _sys.orig_argv
    # while Python looks for the module of -m, argv is "-m" and the arguments; the module's name stands before them
    if _sys.flags.safe_path or not argv or argv[0] != "-m" or len(whole) < len(argv):
        return
    name = whole[-len(argv)]
    if name.startswith("-"):                    # in one word with the option: -mdoppelcode
        name = name.partition("m")[2]
    system = _sys.modules.get("os")             # loaded since Python started
    if name.split(".")[0] != __name__ or system is None or not _sys.path:
        return
    try:
        here = system.getcwd()
    except OSError:
        return
    if _sys.path[0].lower() in ("", here.lower()):
        del _sys.path[0]


_leave_start_folder()

__version__ = "0.7.0b15.post2"
