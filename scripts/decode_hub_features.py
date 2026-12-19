"""Inspect a captured Bitmouse feature reply offline. No device access."""
import argparse

FEATURES = (
    "DPI toggle", "Reverse scrolling", "Sensor offset V2", "13K sensor mode",
    "Turn around", "Glass mode", "LOD 26", "Frame sync",
)


def decode_features(reply: bytes) -> dict[str, bool]:
    """Accept a successful one-byte B1 reply with or without report ID 8."""
    if reply.startswith(b"\x08"):
        reply = reply[1:]
    if (len(reply) < 7 or reply[:2] != b"\x72\x00"
            or reply[4:6] != b"\xb1\x01" or reply[3] not in (0, 1)):
        raise ValueError("Expected a successful Bitmouse 0xb1 reply with one feature byte")
    return {name: bool(reply[6] & (1 << bit)) for bit, name in enumerate(FEATURES)}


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
