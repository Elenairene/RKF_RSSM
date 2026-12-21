#!/usr/bin/env python3
"""Download one NaviDrive archive from Google Drive on a GitHub Actions runner,
verify sha256, split into <2GiB parts and upload to a GitHub release."""
import hashlib, os, subprocess, sys, time

def log(*a): print(*a, flush=True)

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(32 << 20), b""):
            h.update(b)
    return h.hexdigest()

def main():
    name = os.environ["NAME"]; tag = os.environ["TAG"]; drive_id = os.environ["DRIVE_ID"]
    want_sha = os.environ["SHA"]; want_bytes = int(os.environ["BYTES"])
    os.makedirs("dl", exist_ok=True)
    for f in os.listdir("dl"): os.remove(os.path.join("dl", f))
    path = os.path.join("dl", name)
    ok = False
    for attempt in range(1, 6):
        url = f"https://drive.usercontent.google.com/download?id={drive_id}&export=download&confirm=t"
        r = subprocess.run(["curl", "-L", "-sS", "--fail", "--retry", "3", "-o", path, url],
                           capture_output=True, text=True, timeout=1800)
        log("curl rc", r.returncode, r.stderr[-300:])
        if r.returncode == 0 and os.path.exists(path):
            size = os.path.getsize(path); log("downloaded", name, size)
            if size == want_bytes:
                got = sha256(path); log("sha", got)
                if got == want_sha:
                    ok = True; break
                log("sha mismatch")
            else:
                log("size mismatch", size, want_bytes)
        if os.path.exists(path): os.remove(path)
        time.sleep(10)
    if not ok:
        log("DOWNLOAD FAILED", name); sys.exit(1)
    # split into 1900 MiB parts
    for f in os.listdir("dl"):
        if f.endswith(".tar"): pass
    parts_prefix = os.path.join("dl", name + ".part")
    r = subprocess.run(["split", "-b", "1992294400", "-d", "-a", "2", path, parts_prefix],
                       capture_output=True, text=True)
    if r.returncode != 0:
        log("split failed", r.stderr); sys.exit(1)
    os.remove(path)
    parts = sorted(os.path.join("dl", f) for f in os.listdir("dl") if f.startswith(name + ".part"))
    log("parts", len(parts), [os.path.getsize(p) for p in parts])
    # recreate release
    subprocess.run(["gh", "release", "delete", tag, "--yes", "--cleanup-tag"], capture_output=True)
    r = subprocess.run(["gh", "release", "create", tag, "--target", "navi-relay",
                        "--title", f"navi relay {tag}", "--notes", f"temp relay {name} sha256 {want_sha} bytes {want_bytes}"],
                       capture_output=True, text=True)
    log("release create", r.returncode, r.stdout[-300:], r.stderr[-300:])
    if r.returncode != 0:
        subprocess.run(["gh", "release", "create", tag, "--target", "navi-relay",
                        "--title", f"navi relay {tag}", "--notes", f"temp relay {name} sha256 {want_sha} bytes {want_bytes}"], check=True)
    for p in parts:
        r = subprocess.run(["gh", "release", "upload", tag, p, "--clobber"], capture_output=True, text=True)
        log("upload", os.path.basename(p), r.returncode, r.stdout[-200:], r.stderr[-300:])
        if r.returncode != 0:
            sys.exit(1)
    log("DONE", name, tag)

if __name__ == "__main__":
    main()
