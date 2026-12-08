#!/usr/bin/env python3
"""Inspect only the requested USB device. Never read reports or detach a driver."""

import glob
import os
import pathlib
import subprocess


def read(path):
    try:
        return pathlib.Path(path).read_text().strip()
    except OSError:
        return ""


usb_nodes = []
for path in sorted(pathlib.Path("/sys/bus/usb/devices").glob("*")):
    if read(path / "idVendor") != "0fd9" or read(path / "idProduct") != "0080":
        continue
    node = f"/dev/bus/usb/{int(read(path / 'busnum')):03d}/{int(read(path / 'devnum')):03d}"
    usb_nodes.append(node)
    access = f"read={os.access(node, os.R_OK)} write={os.access(node, os.W_OK)}"
    print(f"USB {path.name}: {node}; {access}", flush=True)
    subprocess.run(["getfacl", "-p", node], check=False)
    for interface in sorted(glob.glob(f"{path}:*")):
        driver = pathlib.Path(interface, "driver")
        bound = driver.resolve().name if driver.exists() else "unbound"
        print(f"  {pathlib.Path(interface).name}: driver={bound}", flush=True)

found = False
for path in sorted(pathlib.Path("/sys/class/hidraw").glob("*")):
    if "HID_ID=0003:00000FD9:00000080" not in read(path / "device/uevent").upper():
        continue
    found = True
    node = f"/dev/{path.name}"
    print(f"HID {node}: {path.resolve()}", flush=True)
    subprocess.run(["getfacl", "-p", node], check=False)
    subprocess.run(["udevadm", "info", "--query=property", f"--path={path}"], check=False)
    try:
        fd = os.open(node, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        os.close(fd)
        print("HID O_RDWR open: OK (no reports read or written)", flush=True)
    except OSError as exc:
        print(f"HID O_RDWR open: FAILED: {exc}", flush=True)
if not found:
    print("No matching hidraw: check whether a userspace USB owner detached usbhid.", flush=True)
if not usb_nodes:
    print("Stream Deck MK.2 0fd9:0080 is not connected.", flush=True)
for proc in pathlib.Path("/proc").glob("[0-9]*"):
    try:
        if proc.stat().st_uid != os.getuid():
            continue
        for fd in (proc / "fd").iterdir():
            if os.readlink(fd) in usb_nodes:
                print(
                    f"USB owner PID={proc.name} command={read(proc / 'comm')} fd={fd.name}",
                    flush=True,
                )
    except (OSError, PermissionError):
        pass
