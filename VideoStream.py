class VideoStream:
    def __init__(self, filename):
        self.filename = filename
        try:
            self.file = open(filename, "rb")
        except OSError as exc:
            raise IOError(f"Could not open video file '{filename}'") from exc
        self.frameNum = 0

    def nextFrame(self):
        """Get next frame."""
        data = self.file.read(5)  # Get the frame length from the first 5 bytes
        if data:
            framelength = int(data.strip())
            # Read the current frame
            data = self.file.read(framelength)
            self.frameNum += 1
        return data

    def frameNbr(self):
        """Get frame number."""
        return self.frameNum