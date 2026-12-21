#!/usr/bin/env python3
"""Download one NaviDrive archive from Google Drive on a GitHub Actions runner,
verify sha256, split into 400MiB parts and upload them + READY.txt to a GitHub release."""
import hashlib, os, subprocess, sys, time

PART = 400 * 1024 * 1024

def log(*a): print(*a, flush=True)

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(32 << 20), b""):
            h.update(b)
    return h.hexdigest()

def gh(*args, check=False):
    r = subprocess.run(["gh"] + list(args), capture_output=True, text=True)
    log("gh", args[:2], r.returncode, (r.stdout or "")[-200:], (r.stderr or "")[-300:])
    if check and r.returncode != 0:
        raise RuntimeError("gh failed: " + r.stderr[-300:])
    return r

def main():
    name = os.environ["NAME"]; tag = os.environ["TAG"]; drive_id = os.environ["DRIVE_ID"]
    want_sha = os.environ["SHA"]; want_bytes = int(os.environ["BYTES"])
    os.makedirs("dl", exist_ok=True)
    path = os.path.join("dl", name)
    fail = os.path.join("dl", "FAIL.txt")
    gh("release", "delete", tag, "--yes", "--cleanup-tag")
    gh("release", "create", tag, "--target", "navi-relay",
       "--title", f"navi relay {tag}", "--notes", f"temp relay {name} sha256 {want_sha} bytes {want_bytes}", check=True)
    ok = False
    err = "unknown"
    for attempt in range(1, 6):
        url = f"https://drive.usercontent.google.com/download?id={drive_id}&export=download&confirm=t"
        r = subprocess.run(["curl", "-L", "-sS", "--fail", "--retry", "2", "-o", path, url],
                           capture_output=True, text=True, timeout=1800)
        log("curl rc", r.returncode, r.stderr[-200:])
        if r.returncode == 0 and os.path.exists(path):
            size = os.path.getsize(path); log("downloaded", name, size)
            if size == want_bytes:
                got = sha256(path); log("sha", got)
                if got == want_sha:
                    ok = True; break
                log("sha mismatch"); err = "sha_mismatch"
            else:
                log("size mismatch", size, want_bytes); err = "size_%s" % size
        else:
            err = "curl_rc_%s" % r.returncode
        if os.path.exists(path): os.remove(path)
        time.sleep(15)
    if not ok:
        open(fail, "w").write("fail %s %s\n" % (name, err))
        gh("release", "upload", tag, fail, "--clobber")
        log("DOWNLOAD FAILED", name, err)
        sys.exit(1)
    prefix = os.path.join("dl", name + ".part")
    r = subprocess.run(["split", "-b", str(PART), "-d", "-a", "3", path, prefix],
                       capture_output=True, text=True)
    if r.returncode != 0:
        log("split failed", r.stderr); sys.exit(1)
    os.remove(path)
    parts = sorted(os.path.join("dl", f) for f in os.listdir("dl") if f.startswith(name + ".part"))
    log("parts", len(parts), [os.path.getsize(p) for p in parts])
    for p in parts:
        up_ok = False
        for attempt in range(1, 6):
            r = gh("release", "upload", tag, p, "--clobber")
            if r.returncode == 0:
                up_ok = True; break
            time.sleep(8)
        if not up_ok:
            open(fail, "w").write("fail %s upload_%s\n" % (name, os.path.basename(p)))
            gh("release", "upload", tag, fail, "--clobber")
            log("UPLOAD FAILED", p); sys.exit(1)
    ready = os.path.join("dl", "READY.txt")
    with open(ready, "w") as f:
        f.write(f"ok {name} {want_sha} {want_bytes}\n")
    gh("release", "upload", tag, ready, "--clobber", check=True)
    log("DONE", name, tag)

if __name__ == "__main__":
    main()
