"""Download the Kokoro voice model (~120 MB) into voices/.  Run: python -m voice.get_kokoro"""
import urllib.request

import config

BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = ["kokoro-v1.0.int8.onnx", "voices-v1.0.bin"]


def main():
    out = config.ROOT / "voices"
    out.mkdir(exist_ok=True)
    for name in FILES:
        dest = out / name
        if dest.exists():
            print(f"{name} already downloaded")
            continue
        print(f"Downloading {name}...")
        urllib.request.urlretrieve(BASE + name, dest)
    print("Done. Restart voice_main.py and Iris will use Kokoro.")


if __name__ == "__main__":
    main()
