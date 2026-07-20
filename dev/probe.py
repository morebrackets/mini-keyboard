#!/usr/bin/env python3
import os
import sys
import struct
import select

def discover_devices():
    base_dir = "/sys/class/input"
    matching_devices = []
    if not os.path.exists(base_dir):
        return matching_devices

    for name in os.listdir(base_dir):
        if not name.startswith("event"):
            continue
        event_path = os.path.join(base_dir, name)
        vendor_path = os.path.join(event_path, "device/id/vendor")
        product_path = os.path.join(event_path, "device/id/product")
        
        if os.path.exists(vendor_path) and os.path.exists(product_path):
            try:
                with open(vendor_path, 'r') as vf, open(product_path, 'r') as pf:
                    vendor = vf.read().strip()
                    product = pf.read().strip()
                    if vendor == "1189" and product == "8890":
                        matching_devices.append(os.path.join("/dev/input", name))
            except Exception:
                continue
    return matching_devices

def main():
    print("Scanning for mini-keyboard devices (VID 1189, PID 8890)...")
    devices = discover_devices()
    if not devices:
        print("No matching devices found under /sys/class/input/event*!")
        print("Please ensure the keyboard is plugged in.")
        sys.exit(1)

    print(f"Found matching device nodes: {devices}")
    
    # Open all device files
    fds = {}
    for dev in devices:
        try:
            # Open without buffering (buffering=0)
            fd = open(dev, 'rb', buffering=0)
            fds[fd.fileno()] = (fd, dev)
            print(f"Successfully opened {dev} for listening.")
        except PermissionError:
            print(f"Permission denied to open {dev}!")
            print("Please run this script as root or add your user to the 'input' group:")
            print("  sudo usermod -aG input $USER")
            print("Then log out and log back in.")
            sys.exit(1)
        except Exception as e:
            print(f"Failed to open {dev}: {e}")

    if not fds:
        print("No devices could be opened.")
        sys.exit(1)

    # Struct size for 64-bit Linux input_event is 24 bytes:
    # 2x 8-byte ints for timeval (seconds, microseconds)
    # 2x 2-byte unsigned shorts for type, code
    # 1x 4-byte signed int for value
    # Format: 'qqHHi' or 'llHHi' (both are 24 bytes)
    EVENT_FORMAT = 'llHHi'
    EVENT_SIZE = struct.calcsize(EVENT_FORMAT)
    
    print("\nListening for events. Press keys or spin the knob on the mini-keyboard...")
    print("Press Ctrl+C to exit.\n")
    print(f"{'Device':<18} | {'Type':<6} | {'Code':<6} | {'Value':<6} | Interpretation")
    print("-" * 70)

    try:
        while True:
            r, w, x = select.select(fds.keys(), [], [])
            for fd_no in r:
                fd, dev_name = fds[fd_no]
                data = os.read(fd_no, EVENT_SIZE)
                if len(data) < EVENT_SIZE:
                    continue
                
                # Unpack fields
                sec, usec, ev_type, ev_code, ev_value = struct.unpack(EVENT_FORMAT, data)
                
                # Interpret types
                # EV_KEY = 1, EV_REL = 2, EV_SYN = 0
                if ev_type == 0: # SYN event, skip to keep output clean
                    continue
                
                type_str = f"KEY({ev_type})" if ev_type == 1 else (f"REL({ev_type})" if ev_type == 2 else str(ev_type))
                
                interpretation = ""
                if ev_type == 1: # EV_KEY
                    action = "PRESSED" if ev_value == 1 else ("RELEASED" if ev_value == 0 else f"REPEAT({ev_value})")
                    interpretation = f"Key {ev_code} {action}"
                elif ev_type == 2: # EV_REL
                    interpretation = f"Relative move on axis {ev_code}: delta {ev_value}"
                    if ev_code == 8: # Wheel/Knob
                        direction = "CW (Clockwise)" if ev_value > 0 else "CCW (Counter-clockwise)"
                        interpretation = f"Knob spin: {direction} (delta {ev_value})"
                
                print(f"{os.path.basename(dev_name):<18} | {type_str:<6} | {ev_code:<6} | {ev_value:<6} | {interpretation}")
                
    except KeyboardInterrupt:
        print("\nExiting.")
    finally:
        for fd, _ in fds.values():
            fd.close()

if __name__ == "__main__":
    main()
