import socket
import sys

from ServerWorker import ServerWorker


class Server:
    def main(self):
        try:
            server_port = int(sys.argv[1])
        except (IndexError, ValueError):
            print("[Usage: Server.py Server_port]\n")
            sys.exit(1)

        rtsp_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        rtsp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        rtsp_socket.bind(("", server_port))
        rtsp_socket.listen(5)

        # Receive client info (address, port) through RTSP/TCP session
        try:
            while True:
                client_info = {}
                client_info["rtspSocket"] = rtsp_socket.accept()
                ServerWorker(client_info).run()
        except KeyboardInterrupt:
            print("\nShutting down RTSP server.")
        finally:
            rtsp_socket.close()


if __name__ == "__main__":
    Server().main()