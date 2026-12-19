"""Check legacy Roborock packages without extracting files to disk."""
import csv
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tarfile
import wave


def inspect(path):
    raw = subprocess.check_output(["ccrypt", "-c", "-K", "r0ckrobo#23456", str(path)])
    formats = set()
    names = set()
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for entry in archive:
            if entry.isdir():
                continue
            if not entry.isfile() or entry.name in names:
                raise ValueError(entry.name)
            names.add(entry.name)
            with wave.open(io.BytesIO(archive.extractfile(entry).read())) as wav:
                formats.add((wav.getframerate(), wav.getnchannels(), wav.getsampwidth()*8))
                frames = wav.getnframes()
                if not frames or len(wav.readframes(frames)) != frames*wav.getnchannels()*wav.getsampwidth():
                    raise ValueError(entry.name)
    print(path, hashlib.md5(path.read_bytes()).hexdigest(), len(names), '(Hz, channels, bits)', sorted(formats))
    return names


if __name__ == "__main__":
    with open("audio.csv", encoding="utf-8-sig", newline="") as source:
        expected = {row[0] for row in csv.reader(source) if row and row[0].endswith(".wav")}
    failed = False
    for path in list(map(Path, sys.argv[1:])) or sorted(Path().glob("fi_roborock*.pkg")):
        actual = inspect(path)
        if actual != expected:
            print("Missing", sorted(expected-actual), "Extra", sorted(actual-expected))
            failed = True
    sys.exit(int(failed))
