import sys
import time

HEADER_SIZE = 12


class RtpPacket:
    header = bytearray(HEADER_SIZE)

    def __init__(self):
        self.header = bytearray(HEADER_SIZE)
        self.payload = b""

    def encode(self, version, padding, extension, cc, seqnum, marker, pt, ssrc, payload):
        """Encode the RTP packet with header fields and payload."""
        timestamp = int(time.time()) & 0xFFFFFFFF
        header = bytearray(HEADER_SIZE)

        header[0] = (
            ((version & 0x03) << 6)
            | ((padding & 0x01) << 5)
            | ((extension & 0x01) << 4)
            | (cc & 0x0F)
        )
        header[1] = ((marker & 0x01) << 7) | (pt & 0x7F)
        header[2] = (seqnum >> 8) & 0xFF
        header[3] = seqnum & 0xFF
        header[4] = (timestamp >> 24) & 0xFF
        header[5] = (timestamp >> 16) & 0xFF
        header[6] = (timestamp >> 8) & 0xFF
        header[7] = timestamp & 0xFF
        header[8] = (ssrc >> 24) & 0xFF
        header[9] = (ssrc >> 16) & 0xFF
        header[10] = (ssrc >> 8) & 0xFF
        header[11] = ssrc & 0xFF

        self.header = header
        self.payload = bytes(payload) if payload is not None else b""

    def decode(self, byteStream):
        """Decode the RTP packet from raw bytes."""
        raw = bytes(byteStream)
        self.header = bytearray(raw[:HEADER_SIZE])
        self.payload = raw[HEADER_SIZE:]

    def version(self):
        """Return RTP version."""
        return int(self.header[0] >> 6)

    def seqNum(self):
        """Return sequence (frame) number."""
        seqNum = (self.header[2] << 8) | self.header[3]
        return int(seqNum)

    def timestamp(self):
        """Return timestamp."""
        timestamp = (
            (self.header[4] << 24)
            | (self.header[5] << 16)
            | (self.header[6] << 8)
            | self.header[7]
        )
        return int(timestamp)

    def payloadType(self):
        """Return payload type."""
        pt = self.header[1] & 0x7F
        return int(pt)

    def getPayload(self):
        """Return RTP payload bytes without the 12-byte header."""
        return self.payload

    def getPacket(self):
        """Return complete RTP packet bytes (header + payload)."""
        return bytes(self.header) + self.payload
