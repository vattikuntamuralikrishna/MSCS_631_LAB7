import socket
import tkinter as tk
from tkinter import messagebox
from PIL import Image, ImageTk
import io
import threading
import sys
import traceback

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

        self.connectToServer()

    def createWidgets(self):
        """Build GUI buttons and video display label."""
        self.setupButton = tk.Button(self.master, width=20, padx=3, pady=3, text="Setup", command=self.setupMovie)
        self.setupButton.grid(row=1, column=0, padx=2, pady=2)

        self.startButton = tk.Button(self.master, width=20, padx=3, pady=3, text="Play", command=self.playMovie)
        self.startButton.grid(row=1, column=1, padx=2, pady=2)

        self.pauseButton = tk.Button(self.master, width=20, padx=3, pady=3, text="Pause", command=self.pauseMovie)
        self.pauseButton.grid(row=1, column=2, padx=2, pady=2)

        self.teardownButton = tk.Button(self.master, width=20, padx=3, pady=3, text="Teardown", command=self.exitClient)
        self.teardownButton.grid(row=1, column=3, padx=2, pady=2)

        self.label = tk.Label(self.master, height=19)
        self.label.grid(row=0, column=0, columnspan=4, sticky=tk.W + tk.E + tk.N + tk.S, padx=5, pady=5)

    def connectToServer(self):
        """Open TCP RTSP socket to the server."""
        self.rtspSocket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.rtspSocket.connect((self.serverAddr, self.serverPort))
        except Exception:
            messagebox.showwarning("Connection Failed", f"Connection to '{self.serverAddr}' failed.")

    def openRtpPort(self):
        """Create a UDP socket for receiving RTP packets with a 0.5s timeout."""
        self.rtpSocket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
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
                self.event = threading.Event()
                self.event.clear()
                threading.Thread(target=self.listenRtp, daemon=True).start()

            elif self.requestSent == self.PAUSE:
                self.state = self.READY
                if hasattr(self, "event"):
                    self.event.set()

            elif self.requestSent == self.TEARDOWN:
                self.state = self.INIT
                self.teardownAcked = 1
                if hasattr(self, "event"):
                    self.event.set()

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
        self.sendRtspRequest(self.TEARDOWN)
        self.master.destroy()

    def handler(self):
        self.pauseMovie()
        if messagebox.askokcancel("Quit?", "Are you sure you want to quit?"):
            self.exitClient()
        else:
            self.playMovie()

    def listenRtp(self):
        """Listen for incoming RTP packets over UDP."""
        while True:
            try:
                data = self.rtpSocket.recv(20480)
                if data:
                    rtpPacket = RtpPacket()
                    rtpPacket.decode(data)
                    currFrameNbr = rtpPacket.seqNum()
                    if currFrameNbr > self.frameNbr:
                        self.frameNbr = currFrameNbr
                        self.updateMovie(self.writeFrame(rtpPacket.getPayload()))
            except socket.timeout:
                if hasattr(self, "event") and self.event.is_set():
                    break
                if self.teardownAcked == 1:
                    break
            except Exception:
                if hasattr(self, "event") and self.event.is_set():
                    break
                if self.teardownAcked == 1:
                    break

    def writeFrame(self, data):
        """Write received JPEG frame to a temporary cache file."""
        cacheName = CACHE_FILE_NAME + str(self.sessionId) + CACHE_FILE_EXT
        with open(cacheName, "wb") as f:
            f.write(data)
        return cacheName

    def updateMovie(self, imageFile):
        """Update the image displayed in the GUI."""
        photo = ImageTk.PhotoImage(Image.open(imageFile))
        self.label.configure(image=photo, height=288)
        self.label.image = photo