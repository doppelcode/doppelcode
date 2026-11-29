"""Falcon link telemetry demo: deterministic output, used to compare original and twin runs."""

import os.path
import sys

from falcon_link import FalconCodec, FalconPacket
from falcon_link.codec import FalconError


def build_packets(count):
    packets = []
    for index in range(count):
        readings = [((index + 1) * k) % 7 / 2 for k in range(5)]
        packets.append(FalconPacket(channel=index % 3, readings=readings))
    return packets


def main(argv=None):
    codec = FalconCodec(station_name="FALCON-7", digest_length=10)
    lines = [codec.encode(p) for p in build_packets(6)]
    for line in lines:
        print(line)
    print("busiest:", codec.busiest_channel())
    print("peaks:", [p.peak() for p in build_packets(3)])
    try:
        codec.encode(FalconPacket(channel=-1))
    except FalconError as err:
        print(err)
    print("module:", os.path.basename(__file__).endswith(".py"), len(sys.argv) >= 1)
    handler = getattr(codec, "busiest_channel")
    print("dynamic:", handler())
    return 0


if __name__ == "__main__":
    sys.exit(main())
