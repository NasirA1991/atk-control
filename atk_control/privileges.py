"""Construct the root-only helper that installs the udev rule.

The rule text is embedded in the command passed to pkexec.  It is never copied
through a user-writable temporary file, so another process cannot swap the rule
between the time the app prepares it and the time root installs it.
"""

from __future__ import annotations

import os
import shlex

RULE_NAME = "71-atk-control.rules"
RULE_PATH = f"/etc/udev/rules.d/{RULE_NAME}"


def udev_install_script(rule_text: str, rule_path: str = RULE_PATH) -> str:
    """Return the shell script pkexec runs to install ``rule_text``."""
    directory = os.path.dirname(rule_path) or "."
    temporary = os.path.join(
        directory, f".{os.path.basename(rule_path)}.XXXXXX"
    )
    return (
        "set -eu\n"
        "umask 077\n"
        f"tmp=$(mktemp {shlex.quote(temporary)})\n"
        "trap 'rm -f \"$tmp\"' EXIT\n"
        f"printf '%s' {shlex.quote(rule_text)} > \"$tmp\"\n"
        "chmod 0644 \"$tmp\"\n"
        f"mv -f \"$tmp\" {shlex.quote(rule_path)}\n"
        "trap - EXIT\n"
        "udevadm control --reload-rules\n"
        "udevadm trigger --subsystem-match=hidraw\n"
    )
