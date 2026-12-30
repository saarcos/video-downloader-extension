"""Native messaging helper: Chrome starts it and exchanges JSON messages over stdin and stdout.

Each message is a 4-byte length followed by UTF-8 JSON.
https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging
"""
import json
import os
import struct
import sys
import threading
from pathlib import Path

from downloads import Downloads, parse_request
from sites import probe

OUTPUT_DIR = Path(os.environ.get("VIDEO_DOWNLOADER_DIR") or Path(__file__).resolve().parents[1] / "downloads")


def read_message(stream):
    header = stream.read(4)
    if len(header) < 4:
        return None  # Chrome closed the connection
    return json.loads(stream.read(struct.unpack("=I", header)[0]))


def message_writer(stream):
    lock = threading.Lock()

    def send(message):
        data = json.dumps(message).encode()
        with lock:
            try:
                stream.write(struct.pack("=I", len(data)) + data)
                stream.flush()
            except OSError:
                pass  # Chrome is gone. The main loop sees it too and shuts down.
    return send


def main():
    send = message_writer(sys.stdout.buffer)
    downloads = Downloads(OUTPUT_DIR, lambda snapshot: send({"type": "download", "download": snapshot}))
    try:
        while (message := read_message(sys.stdin.buffer)) is not None:
            match message.get("type"):
                case "probe":
                    send({"type": "probe", "url": message["url"], **probe(message["url"])})
                case "start":
                    try:
                        started = downloads.start(parse_request(message))
                    except ValueError as error:
                        send({"type": "rejected", "id": message["id"], "reason": str(error)})
                    else:
                        if not started:
                            send({"type": "rejected", "id": message["id"], "reason": "This download is already running."})
                case "cancel":
                    downloads.cancel(message["id"])
                case "openFolder":
                    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
                    os.startfile(OUTPUT_DIR)
    finally:
        downloads.close()


if __name__ == "__main__":
    main()
