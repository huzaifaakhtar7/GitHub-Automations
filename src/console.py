import sys


def utf8_output() -> None:
    """Write UTF-8 to stdout/stderr even when they are redirected.

    On Windows a redirected stream (a pipe, a log file, the scheduled task) defaults to the
    ANSI code page (cp1252), which cannot encode the ✅/❌/⚠️ the app prints – every print
    would raise UnicodeEncodeError. Characters that still cannot be written are replaced.
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
