#!/usr/bin/env python3
"""Fetch one NaviDrive archive from Google Drive on a GitHub Actions runner and
upload it to COS via presigned PUT URLs (split into chunks)."""
import base64
import hashlib
import json
import math
import os
import subprocess
import sys
import time


def log(*a):
    print(*a, flush=True)


def b64d(s):
    return base64.b64decode(s).decode()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(16 << 20), b""):
            h.update(b)
    return h.hexdigest()


def put_file(url, path):
    r = subprocess.run(
        ["curl", "-sS", "--fail", "--retry", "5", "--retry-delay", "5",
         "--connect-timeout", "30", "--max-time", "1500", "-H", "Expect:",
         "-T", path, url, "-w", "%{http_code} %{time_total} %{speed_upload}\\n", "-o", "/dev/null"],
        capture_output=True, text=True)
    log("PUT", r.stdout.strip(), r.stderr.strip()[:300])
    if r.returncode != 0:
        raise RuntimeError("PUT failed: " + r.stderr.strip()[:300])


def main():
    name = os.environ["NAME"]
    drive_id = os.environ["DRIVE_ID"]
    want_sha = os.environ["SHA"]
    want_bytes = int(os.environ["BYTES"])
    chunk_bytes = int(os.environ["CHUNK_BYTES"])
    put_urls = [b64d(x) for x in os.environ["PUT_URLS"].split(",")]
    marker_url = b64d(os.environ["MARKER_URL"])
    log("job", name, "bytes", want_bytes, "chunks", len(put_urls), "chunk_bytes", chunk_bytes)
    os.makedirs("dl", exist_ok=True)
    for f in os.listdir("dl"):
        os.remove(os.path.join("dl", f))
    path = os.path.join("dl", name)
    ok = False
    err = ""
    t_start = time.time()

    def stage(txt):
        try:
            with open("dl/stage.txt", "w") as f:
                f.write("stage " + name + " " + txt + "\n")
            subprocess.run(["curl", "-sS", "--max-time", "20", "-X", "PUT", "--data-binary", "@dl/stage.txt",
                            marker_url, "-o", "/dev/null"], capture_output=True)
        except Exception:
            pass
    stage("start")
    try:
        for attempt in range(1, 6):
            try:
                t0 = time.time()
                if attempt % 2 == 1:
                    url = "https://drive.usercontent.google.com/download?id=%s&export=download&confirm=t" % drive_id
                    r = subprocess.run(["curl", "-L", "-sS", "--fail", "--retry", "3", "-o", path, url],
                                       capture_output=True, text=True, timeout=1800)
                    log("curl rc", r.returncode, (r.stderr or "")[-800:])
                    if r.returncode != 0:
                        raise RuntimeError("curl rc %d: %s" % (r.returncode, (r.stderr or "")[-600:]))
                else:
                    r = subprocess.run(["gdown", "--id", drive_id, "-O", path],
                                       capture_output=True, text=True, timeout=900)
                    log("gdown rc", r.returncode, (r.stdout or "")[-800:], (r.stderr or "")[-800:])
                    if r.returncode != 0:
                        raise RuntimeError("gdown rc %d: %s" % (r.returncode, ((r.stderr or "") + (r.stdout or ""))[-600:]))
                t1 = time.time()
                log("download ok %.1fs size %d" % (t1 - t0, os.path.getsize(path) if os.path.exists(path) else -1))
                if os.path.exists(path) and os.path.getsize(path) == want_bytes:
                    break
                err = "size mismatch: %s" % (
                    os.path.getsize(path) if os.path.exists(path) else None)
            except Exception as e:  # noqa: BLE001
                err = repr(e)
                log("download attempt", attempt, "failed", err)
            if os.path.exists(path):
                os.remove(path)
            time.sleep(10)
        size = os.path.getsize(path) if os.path.exists(path) else -1
        if size != want_bytes:
            raise RuntimeError("size %s != %s" % (size, want_bytes))
        got = sha256(path)
        if got != want_sha:
            raise RuntimeError("sha256 %s != %s" % (got, want_sha))
        log("sha256 ok")
        stage("sha-ok")
        n = len(put_urls)
        if n != math.ceil(size / chunk_bytes):
            raise RuntimeError("chunk count %d != %d" % (n, math.ceil(size / chunk_bytes)))
        tmp = os.path.join("dl", "chunk.tmp")
        for i, url in enumerate(put_urls):
            off = i * chunk_bytes
            length = min(chunk_bytes, size - off)
            t0 = time.time()
            with open(path, "rb") as fin, open(tmp, "wb") as fout:
                fin.seek(off)
                left = length
                while left > 0:
                    b = fin.read(min(128 << 20, left))
                    if not b:
                        raise RuntimeError("short read")
                    fout.write(b)
                    left -= len(b)
            t1 = time.time()
            stage("chunk %d prep %.1fs" % (i, t1 - t0))
            put_file(url, tmp)
            t2 = time.time()
            log("chunk %d/%d %d bytes prep %.1fs put %.1fs" % (i + 1, n, length, t1 - t0, t2 - t1))
            os.remove(tmp)
        ok = True
        log("DONE %s total %.1fs" % (name, time.time() - t_start))
    except Exception as e:  # noqa: BLE001
        err = repr(e)
        log("ERROR", err)
    try:
        mpath = os.path.join("dl", "marker.txt")
        with open(mpath, "w") as f:
            f.write(("ok " if ok else "err ") + name + " " + err[:1800] + "\n")
        r = subprocess.run(
            ["curl", "-sS", "--fail", "--retry", "5", "-X", "PUT", "--data-binary", "@" + mpath,
             marker_url, "-w", "%{http_code}\\n", "-o", "/dev/null"],
            capture_output=True, text=True)
        log("marker", r.stdout.strip(), r.stderr.strip()[:200])
    except Exception as e:  # noqa: BLE001
        log("marker fail", e)
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
