"""The one legal notice every human-readable output ends with (text, markdown and HTML).

JSON outputs stay machine data; their consumers carry this notice when they show results.
"""

LEGAL_NOTICE = ("Not legal advice: workflow evidence for a named reviewer, who decides and is responsible. "
                "Provided without warranty; see LICENSE and NOTICE.")


def counted(count: int, noun: str) -> str:
    """'1 act', '3 acts': a count with its noun, for text a person reads."""
    return f"{count} {noun}{'' if count == 1 else 's'}"
