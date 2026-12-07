import io
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox
import traceback

from PIL import Image, ImageTk

from RtpPacket import RtpPacket

CACHE_FILE_NAME = "cache-"
CACHE_FILE_EXT = ".jpg"


class Client:
    INIT = 0
    READY = 1
    PLAYING = 2
    state = INIT

    SETUP = 0
    PLAY = 1
    PAUSE = 2
    TEARDOWN = 3

    def __init__(self, master, serveraddr, serverport, rtpport, filename):
        self.master = master
        self.master.protocol("WM_DELETE_WINDOW", self.handler)
        self.createWidgets()

        self.serverAddr = serveraddr
        self.serverPort = int(serverport)
        self.rtpPort = int(rtpport)
        self.fileName = filename

        self.rtspSeq = 0
        self.sessionId = 0
        self.requestSent = -1
        self.teardownAcked = 0
        self.frameNbr = 0
        self.rtpSocket = None

        self.activeFrameNbr = None
        self.frameChunks = bytearray()
        self._photoRef = None

        # Streaming statistics
        self.totalBytesReceived = 0
        self.totalPacketsReceived = 0
        self.framesReceived = 0
        self.firstFrameNbr = None
        self.highestFrameNbr = 0
        self.streamStartTime = None
        self.accumulatedPlayTime = 0.0

        self.connectToServer()

    def createWidgets(self):
        """Build GUI buttons, video display label, and live statistics label."""
        self.setupButton = tk.Button(
            self.master, width=20, padx=3, pady=3, text="Setup", command=self.setupMovie
        )
        self.setupButton.grid(row=2, column=0, padx=2, pady=2)

        self.startButton = tk.Button(
            self.master, width=20, padx=3, pady=3, text="Play", command=self.playMovie
        )
        self.startButton.grid(row=2, column=1, padx=2, pady=2)

        self.pauseButton = tk.Button(
            self.master, width=20, padx=3, pady=3, text="Pause", command=self.pauseMovie
        )
        self.pauseButton.grid(row=2, column=2, padx=2, pady=2)

        self.teardownButton = tk.Button(
            self.master, width=20, padx=3, pady=3, text="Teardown", command=self.exitClient
        )
        self.teardownButton.grid(row=2, column=3, padx=2, pady=2)

        self.label = tk.Label(self.master, height=19)
        self.label.grid(
            row=0, column=0, columnspan=4, sticky=tk.W + tk.E + tk.N + tk.S, padx=5, pady=5
        )

        self.statsVar = tk.StringVar(value="Waiting for SETUP / PLAY...")
        self.statsLabel = tk.Label(
            self.master,
            textvariable=self.statsVar,
            font=("Menlo", 11),
            justify=tk.LEFT,
            anchor="w",
        )
        self.statsLabel.grid(
            row=1, column=0, columnspan=4, sticky=tk.W + tk.E, padx=8, pady=(0, 6)
        )

    def _getElapsedPlayTime(self):
        elapsed = self.accumulatedPlayTime
        if self.streamStartTime is not None:
            elapsed += time.time() - self.streamStartTime
        return max(elapsed, 1e-6)

    def _computeStats(self):
        elapsed = self._getElapsedPlayTime()
        bytes_per_sec = self.totalBytesReceived / elapsed
        bits_per_sec = bytes_per_sec * 8.0

        if self.firstFrameNbr is not None and self.highestFrameNbr >= self.firstFrameNbr:
            expected_frames = (self.highestFrameNbr - self.firstFrameNbr) + 1
            lost_frames = max(0, expected_frames - self.framesReceived)
            loss_rate = (lost_frames / expected_frames) * 100.0
        else:
            expected_frames = 0
            lost_frames = 0
            loss_rate = 0.0

        fps = self.framesReceived / elapsed
        avg_frame_bytes = (
            self.totalBytesReceived / self.framesReceived if self.framesReceived else 0.0
        )

        return {
            "elapsed": elapsed,
            "bytes_per_sec": bytes_per_sec,
            "bits_per_sec": bits_per_sec,
            "loss_rate": loss_rate,
            "lost_frames": lost_frames,
            "expected_frames": expected_frames,
            "frames_received": self.framesReceived,
            "packets_received": self.totalPacketsReceived,
            "fps": fps,
            "avg_frame_bytes": avg_frame_bytes,
        }

    def _refreshStatsDisplay(self):
        s = self._computeStats()
        summary = (
            f"Data Rate: {s['bytes_per_sec']:,.1f} B/s ({s['bits_per_sec'] / 1000:,.1f} kbps) | "
            f"Loss Rate: {s['loss_rate']:.2f}% ({s['lost_frames']}/{s['expected_frames']} frames)\n"
            f"Frames: {s['frames_received']} | RTP Packets: {s['packets_received']} | "
            f"FPS: {s['fps']:.2f} | Avg Frame: {s['avg_frame_bytes']:,.0f} B"
        )
        self.statsVar.set(summary)

    def printFinalStats(self):
        s = self._computeStats()
        print("\n--- RTP Streaming Statistics ---")
        print(f"Elapsed Play Time : {s['elapsed']:.2f} s")
        print(f"Total Bytes Recv  : {self.totalBytesReceived:,} bytes")
        print(
            f"Video Data Rate   : {s['bytes_per_sec']:,.2f} bytes/sec ({s['bits_per_sec']:,.2f} bits/sec)"
        )
        print(
            f"RTP Loss Rate     : {s['loss_rate']:.2f}% ({s['lost_frames']} lost / {s['expected_frames']} expected)"
        )
        print(f"Frames Rendered   : {s['frames_received']} frames ({s['fps']:.2f} FPS)")
        print(f"RTP Packets Recv  : {s['packets_received']} packets")
        print(f"Avg Frame Size    : {s['avg_frame_bytes']:,.1f} bytes")
        print("--------------------------------\n")

    def connectToServer(self):
        """Open TCP RTSP socket to the server."""
        self.rtspSocket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.rtspSocket.connect((self.serverAddr, self.serverPort))
        except Exception:
            messagebox.showwarning(
                "Connection Failed", f"Connection to '{self.serverAddr}' failed."
            )

    def openRtpPort(self):
        """Create a UDP socket for receiving RTP packets with a 0.5s timeout."""
        self.rtpSocket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rtpSocket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.rtpSocket.settimeout(0.5)
        try:
            self.rtpSocket.bind(("", self.rtpPort))
        except Exception:
            messagebox.showwarning("Unable to Bind", f"Unable to bind PORT={self.rtpPort}")

    def sendRtspRequest(self, requestCode):
        """Format and send an RTSP request over the RTSP socket."""
        self.rtspSeq += 1

        if requestCode == self.SETUP and self.state == self.INIT:
            threading.Thread(target=self.recvRtspReply, daemon=True).start()
            request = (
                f"SETUP {self.fileName} RTSP/1.0\r\n"
                f"CSeq: {self.rtspSeq}\r\n"
                f"Transport: RTP/UDP; client_port= {self.rtpPort}\r\n"
            )
            self.requestSent = self.SETUP

        elif requestCode == self.PLAY and self.state == self.READY:
            request = (
                f"PLAY {self.fileName} RTSP/1.0\r\n"
                f"CSeq: {self.rtspSeq}\r\n"
                f"Session: {self.sessionId}\r\n"
            )
            self.requestSent = self.PLAY

        elif requestCode == self.PAUSE and self.state == self.PLAYING:
            request = (
                f"PAUSE {self.fileName} RTSP/1.0\r\n"
                f"CSeq: {self.rtspSeq}\r\n"
                f"Session: {self.sessionId}\r\n"
            )
            self.requestSent = self.PAUSE

        elif requestCode == self.TEARDOWN and not self.state == self.INIT:
            request = (
                f"TEARDOWN {self.fileName} RTSP/1.0\r\n"
                f"CSeq: {self.rtspSeq}\r\n"
                f"Session: {self.sessionId}\r\n"
            )
            self.requestSent = self.TEARDOWN

        else:
            return

        self.rtspSocket.send(request.encode("utf-8"))

    def recvRtspReply(self):
        """Receive RTSP replies from the server."""
        while True:
            try:
                reply = self.rtspSocket.recv(1024)
                if reply:
                    self.parseRtspReply(reply.decode("utf-8"))
                if self.requestSent == self.TEARDOWN and self.teardownAcked == 1:
                    try:
                        self.rtspSocket.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    self.rtspSocket.close()
                    break
            except Exception:
                break

    def parseRtspReply(self, data):
        """Parse RTSP response headers and transition client state."""
        lines = data.strip().split("\n")
        if len(lines) < 3:
            return

        statusLine = lines[0].split(" ")
        seqNum = int(lines[1].split(" ")[1])

        if seqNum != self.rtspSeq:
            return

        code = int(statusLine[1])
        if code == 200:
            if self.requestSent == self.SETUP:
                sessionLine = lines[2].split(" ")
                self.sessionId = int(sessionLine[1])
                self.state = self.READY
                self.openRtpPort()

            elif self.requestSent == self.PLAY:
                self.state = self.PLAYING
                if self.streamStartTime is None:
                    self.streamStartTime = time.time()
                self.event = threading.Event()
                self.event.clear()
                threading.Thread(target=self.listenRtp, daemon=True).start()

            elif self.requestSent == self.PAUSE:
                self.state = self.READY
                if self.streamStartTime is not None:
                    self.accumulatedPlayTime += time.time() - self.streamStartTime
                    self.streamStartTime = None
                if hasattr(self, "event"):
                    self.event.set()
                self.printFinalStats()

            elif self.requestSent == self.TEARDOWN:
                self.state = self.INIT
                self.teardownAcked = 1
                if self.streamStartTime is not None:
                    self.accumulatedPlayTime += time.time() - self.streamStartTime
                    self.streamStartTime = None
                if hasattr(self, "event"):
                    self.event.set()
                self.printFinalStats()

    def setupMovie(self):
        if self.state == self.INIT:
            self.sendRtspRequest(self.SETUP)

    def playMovie(self):
        if self.state == self.READY:
            self.sendRtspRequest(self.PLAY)

    def pauseMovie(self):
        if self.state == self.PLAYING:
            self.sendRtspRequest(self.PAUSE)

    def exitClient(self):
        if hasattr(self, "event"):
            self.event.set()
        if self.streamStartTime is not None:
            self.accumulatedPlayTime += time.time() - self.streamStartTime
            self.streamStartTime = None
        self.printFinalStats()
        self.sendRtspRequest(self.TEARDOWN)
        self.master.destroy()

    def handler(self):
        self.pauseMovie()
        if messagebox.askokcancel("Quit?", "Are you sure you want to quit?"):
            self.exitClient()
        else:
            self.playMovie()

    def _flushFrame(self, frame_nbr, raw_bytes):
        if frame_nbr > self.frameNbr and raw_bytes:
            payload_bytes = bytes(raw_bytes)
            soi = payload_bytes.find(b"\xff\xd8")
            eoi = payload_bytes.rfind(b"\xff\xd9")
            if soi != -1 and eoi != -1 and eoi > soi:
                jpeg_bytes = payload_bytes[soi : eoi + 2]
                self.frameNbr = frame_nbr
                self.framesReceived += 1
                if self.firstFrameNbr is None:
                    self.firstFrameNbr = frame_nbr
                if frame_nbr > self.highestFrameNbr:
                    self.highestFrameNbr = frame_nbr

                self.writeFrame(jpeg_bytes)
                try:
                    self.master.after(0, self.updateMovie, jpeg_bytes)
                except tk.TclError:
                    pass

    def listenRtp(self):
        """Listen for incoming RTP packets over UDP and reassemble fragmented frames."""
        while True:
            try:
                data = self.rtpSocket.recv(20480)
                if data:
                    rtpPacket = RtpPacket()
                    rtpPacket.decode(data)
                    currFrameNbr = rtpPacket.seqNum()
                    payload = rtpPacket.getPayload()

                    self.totalPacketsReceived += 1
                    self.totalBytesReceived += len(payload)

                    if self.activeFrameNbr is None:
                        self.activeFrameNbr = currFrameNbr
                        self.frameChunks = bytearray(payload)
                    elif currFrameNbr == self.activeFrameNbr:
                        self.frameChunks.extend(payload)
                    elif currFrameNbr > self.activeFrameNbr:
                        self._flushFrame(self.activeFrameNbr, self.frameChunks)
                        self.activeFrameNbr = currFrameNbr
                        self.frameChunks = bytearray(payload)
            except socket.timeout:
                if hasattr(self, "event") and self.event.is_set():
                    self._flushFrame(self.activeFrameNbr or 0, self.frameChunks)
                    self.frameChunks.clear()
                    break
                if self.teardownAcked == 1:
                    break
            except Exception as exc:
                if (hasattr(self, "event") and self.event.is_set()) or self.teardownAcked == 1:
                    break
                print(f"RTP receive error: {exc}")
                traceback.print_exc(file=sys.stdout)

    def writeFrame(self, data):
        """Write received JPEG frame to a temporary cache file."""
        cacheName = CACHE_FILE_NAME + str(self.sessionId) + CACHE_FILE_EXT
        with open(cacheName, "wb") as f:
            f.write(data)
        return cacheName

    def updateMovie(self, jpeg_bytes):
        """Update the image and statistics displayed in the GUI on the main thread."""
        try:
            with Image.open(io.BytesIO(jpeg_bytes)) as img:
                photo = ImageTk.PhotoImage(img.copy())
            self._photoRef = photo
            self.label.configure(image=photo, width=photo.width(), height=photo.height())
            self.label.image = photo
            self._refreshStatsDisplay()
        except Exception as exc:
            print(f"Frame render error: {exc}")
