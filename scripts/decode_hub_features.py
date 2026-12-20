"""Inspect a captured Bitmouse feature reply offline. No device access."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from atk_control import protocol  # noqa: E402


def decode_features(reply: bytes) -> dict[str, bool]:
    try:
        data = protocol.decode_v2_reply(reply, protocol.V2_CMD_READ_FEATURES)
    except protocol.ProtocolError as exc:
        raise ValueError(str(exc)) from exc
    if not data:
        raise ValueError("Expected a successful Bitmouse 0xb1 reply with one feature byte")
    return protocol.feature_bits(data[0])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reply", help="one hex HID reply, including the header")
    args = parser.parse_args()
    try:
        flags = decode_features(bytes.fromhex(args.reply))
    except ValueError as exc:
        parser.error(str(exc))
    for name, present in flags.items():
        print(f"{name}: {'advertised' if present else 'not advertised'}")


if __name__ == "__main__":
    main()
