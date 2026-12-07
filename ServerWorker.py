from random import randint
import socket
import sys
import threading
import traceback

from RtpPacket import RtpPacket
from VideoStream import VideoStream


class ServerWorker:
    SETUP = "SETUP"
    PLAY = "PLAY"
    PAUSE = "PAUSE"
    TEARDOWN = "TEARDOWN"

    INIT = 0
    READY = 1
    PLAYING = 2

    OK_200 = 0
    FILE_NOT_FOUND_404 = 1
    CON_ERR_500 = 2

    def __init__(self, clientInfo):
        self.clientInfo = dict(clientInfo)
        self.state = self.INIT

    def run(self):
        threading.Thread(target=self.recvRtspRequest, daemon=True).start()

    def recvRtspRequest(self):
        """Receive RTSP request from the client."""
        connSocket = self.clientInfo["rtspSocket"][0]
        while True:
            try:
                data = connSocket.recv(256)
            except OSError:
                break
            if not data:
                break
            message = data.decode("utf-8", errors="replace")
            print("Data received:\n" + message)
            self.processRtspRequest(message)

    def processRtspRequest(self, data):
        """Process RTSP request sent from the client."""
        request = [line.rstrip("\r") for line in data.strip().split("\n")]
        if not request or not request[0]:
            return

        line1 = request[0].split(" ")
        if len(line1) < 2:
            return
        requestType = line1[0]
        filename = line1[1]

        seq = request[1].split(" ") if len(request) > 1 else ["CSeq:", "0"]
        seqNum = seq[1] if len(seq) > 1 else "0"

        # Process SETUP request
        if requestType == self.SETUP:
            if self.state == self.INIT:
                print("processing SETUP\n")
                try:
                    self.clientInfo["videoStream"] = VideoStream(filename)
                    self.state = self.READY
                except OSError:
                    self.replyRtsp(self.FILE_NOT_FOUND_404, seqNum)
                    return

                self.clientInfo["session"] = randint(100000, 999999)

                # Extract RTP port cleanly (handles "client_port= 25000" or "client_port=25000")
                if len(request) > 2 and "client_port" in request[2]:
                    port_tail = request[2].split("client_port", 1)[1]
                    digits = "".join(ch for ch in port_tail if ch.isdigit())
                    if digits:
                        self.clientInfo["rtpPort"] = int(digits)

                self.replyRtsp(self.OK_200, seqNum)

        # Process PLAY request
        elif requestType == self.PLAY:
            if self.state == self.READY:
                print("processing PLAY\n")
                self.state = self.PLAYING

                if "rtpSocket" not in self.clientInfo:
                    self.clientInfo["rtpSocket"] = socket.socket(
                        socket.AF_INET, socket.SOCK_DGRAM
                    )

                self.replyRtsp(self.OK_200, seqNum)

                if "event" in self.clientInfo:
                    self.clientInfo["event"].set()

                self.clientInfo["event"] = threading.Event()
                self.clientInfo["worker"] = threading.Thread(
                    target=self.sendRtp, daemon=True
                )
                self.clientInfo["worker"].start()

        # Process PAUSE request
        elif requestType == self.PAUSE:
            if self.state == self.PLAYING:
                print("processing PAUSE\n")
                self.state = self.READY

                if "event" in self.clientInfo:
                    self.clientInfo["event"].set()

                self.replyRtsp(self.OK_200, seqNum)

        # Process TEARDOWN request
        elif requestType == self.TEARDOWN:
            print("processing TEARDOWN\n")
            self.state = self.INIT

            if "event" in self.clientInfo:
                self.clientInfo["event"].set()

            self.replyRtsp(self.OK_200, seqNum)

            if "rtpSocket" in self.clientInfo:
                try:
                    self.clientInfo["rtpSocket"].close()
                except OSError:
                    pass
                del self.clientInfo["rtpSocket"]

    def sendRtp(self):
        """Send RTP packets over UDP."""
        chunk_size = 4096
        while True:
            event = self.clientInfo.get("event")
            if event is None:
                break
            event.wait(0.05)

            # Stop sending if request is PAUSE or TEARDOWN
            if event.is_set():
                break

            data = self.clientInfo["videoStream"].nextFrame()
            if data:
                frameNumber = self.clientInfo["videoStream"].frameNbr()
                address = self.clientInfo["rtspSocket"][1][0]
                port = int(self.clientInfo["rtpPort"])
                try:
                    for offset in range(0, len(data), chunk_size):
                        chunk = data[offset : offset + chunk_size]
                        packet = self.makeRtp(chunk, frameNumber)
                        self.clientInfo["rtpSocket"].sendto(packet, (address, port))
                except Exception as exc:
                    print(f"Connection Error: {exc}")
                    traceback.print_exc(file=sys.stdout)
                    break

    def makeRtp(self, payload, frameNbr):
        """RTP-packetize the video data."""
        version = 2
        padding = 0
        extension = 0
        cc = 0
        marker = 0
        pt = 26  # MJPEG type
        seqnum = frameNbr
        ssrc = 123456

        rtpPacket = RtpPacket()
        rtpPacket.encode(
            version, padding, extension, cc, seqnum, marker, pt, ssrc, payload
        )
        return rtpPacket.getPacket()

    def replyRtsp(self, code, seq):
        """Send RTSP reply to the client."""
        if code == self.OK_200:
            reply = (
                f"RTSP/1.0 200 OK\r\n"
                f"CSeq: {seq}\r\n"
                f"Session: {self.clientInfo['session']}\r\n"
            )
            connSocket = self.clientInfo["rtspSocket"][0]
            connSocket.send(reply.encode("utf-8"))

        elif code == self.FILE_NOT_FOUND_404:
            print("404 NOT FOUND")
        elif code == self.CON_ERR_500:
            print("500 CONNECTION ERROR")