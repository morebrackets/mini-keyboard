#!/usr/bin/env python3
import os
import sys
import json
import time
import struct
import select
import subprocess
import urllib.request
import base64
import threading

# Determine platform
PLATFORM = sys.platform

# Custom exception for hotplug handling on Linux
class DeviceDisconnectedException(Exception):
    pass

# Global configuration variables
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(SCRIPT_DIR, "config.json")
last_config_mtime = 0
config_data = {}
currently_pressed_keys = set()

def load_config():
    """Dynamically loads or reloads the config.json file if it has been modified."""
    global last_config_mtime, config_data
    if not os.path.exists(CONFIG_PATH):
        # Use default empty config structure if not exists
        config_data = {
            "linux": {},
            "windows": {},
            "darwin": {}
        }
        return

    try:
        mtime = os.path.getmtime(CONFIG_PATH)
        if mtime != last_config_mtime:
            with open(CONFIG_PATH, "r") as f:
                config_data = json.load(f)
            last_config_mtime = mtime
            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Loaded config configuration successfully.")
    except Exception as e:
        print(f"Error loading configuration: {e}")

def find_linux_vlc_dest():
    """Finds the DBus destination name for the active VLC instance."""
    cmd = 'dbus-send --session --dest=org.freedesktop.DBus --type=method_call --print-reply /org/freedesktop/DBus org.freedesktop.DBus.ListNames'
    try:
        output = subprocess.check_output(cmd, shell=True, stderr=subprocess.DEVNULL).decode('utf-8')
        for line in output.splitlines():
            if "string" in line:
                parts = line.strip().split('"')
                if len(parts) >= 2:
                    name = parts[1]
                    if name.startswith("org.mpris.MediaPlayer2.vlc"):
                        return name
    except Exception as e:
        print(f"Error finding VLC destination: {e}")
    return None

def get_linux_vlc_volume():
    """Gets current VLC volume (between 0.0 and 2.0) via DBus."""
    dest = find_linux_vlc_dest()
    if not dest:
        return None
    cmd = f'dbus-send --print-reply --session --dest={dest} /org/mpris/MediaPlayer2 org.freedesktop.DBus.Properties.Get string:"org.mpris.MediaPlayer2.Player" string:"Volume"'
    try:
        output = subprocess.check_output(cmd, shell=True, stderr=subprocess.DEVNULL).decode('utf-8')
        for line in output.splitlines():
            if "double" in line:
                parts = line.strip().split()
                if len(parts) >= 2:
                    return float(parts[-1])
    except Exception as e:
        print(f"Error getting VLC volume: {e}")
    return None

def set_linux_vlc_volume(dest, vol):
    """Sets VLC volume (between 0.0 and 1.0) via DBus."""
    vol = max(0.0, min(1.0, vol))
    cmd = f'dbus-send --print-reply --session --dest={dest} /org/mpris/MediaPlayer2 org.freedesktop.DBus.Properties.Set string:"org.mpris.MediaPlayer2.Player" string:"Volume" variant:double:{vol}'
    try:
        subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Set VLC volume to {vol:.2f}")
    except Exception as e:
        print(f"Error setting VLC volume: {e}")

def execute_vlc_linux(action):
    """Executes VLC control action on Linux using D-Bus MPRIS."""
    if action == "start":
        dest = find_linux_vlc_dest()
        if not dest:
            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] VLC is not running. Starting VLC...")
            try:
                settings = config_data.get("settings", {})
                default_path = os.path.expanduser("~/Music/")
                start_args = settings.get("vlc_start_args_linux", [
                    "--random", 
                    "--loop", 
                    "--qt-start-minimized", 
                    "--playlist-autostart", 
                    default_path
                ])
                # Expand tilde (~) in all start arguments
                start_args = [os.path.expanduser(arg) if isinstance(arg, str) and arg.startswith("~") else arg for arg in start_args]
                subprocess.Popen(["vlc"] + start_args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            except Exception as e:
                print(f"Error starting VLC on Linux: {e}")
        else:
            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] VLC is already running.")
        return

    dest = find_linux_vlc_dest()
    if not dest:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] VLC is not running on DBus.")
        return
        
    if action == "toggle_play":
        cmd = f'dbus-send --print-reply --session --dest={dest} /org/mpris/MediaPlayer2 org.mpris.MediaPlayer2.Player.PlayPause'
        subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif action == "next":
        cmd = f'dbus-send --print-reply --session --dest={dest} /org/mpris/MediaPlayer2 org.mpris.MediaPlayer2.Player.Next'
        subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif action == "previous":
        cmd = f'dbus-send --print-reply --session --dest={dest} /org/mpris/MediaPlayer2 org.mpris.MediaPlayer2.Player.Previous'
        subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif action == "seek_forward":
        cmd = f'dbus-send --print-reply --session --dest={dest} /org/mpris/MediaPlayer2 org.mpris.MediaPlayer2.Player.Seek int64:5000000'
        subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif action == "seek_backward":
        cmd = f'dbus-send --print-reply --session --dest={dest} /org/mpris/MediaPlayer2 org.mpris.MediaPlayer2.Player.Seek int64:-5000000'
        subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif action == "volume_up":
        vol = get_linux_vlc_volume()
        if vol is not None:
            set_linux_vlc_volume(dest, vol + 0.05)
    elif action == "volume_down":
        vol = get_linux_vlc_volume()
        if vol is not None:
            set_linux_vlc_volume(dest, vol - 0.05)

def get_http_vlc_volume(port, password):
    """Gets current VLC volume (between 0 and 512, where 256 is 100%) via Lua HTTP API."""
    url = f"http://127.0.0.1:{port}/requests/status.json"
    try:
        auth_str = f":{password}"
        auth_b64 = base64.b64encode(auth_str.encode('utf-8')).decode('utf-8')
        req = urllib.request.Request(url)
        req.add_header("Authorization", f"Basic {auth_b64}")
        req.add_header("User-Agent", "Mozilla/5.0")
        with urllib.request.urlopen(req, timeout=1.0) as response:
            data = json.loads(response.read().decode('utf-8'))
            return data.get("volume")
    except Exception as e:
        print(f"Error getting VLC volume: {e}")
    return None

def execute_vlc_http(action):
    """Executes VLC control action using Lua HTTP API."""
    settings = config_data.get("settings", {})
    password = settings.get("vlc_password", "vlc")
    port = settings.get("vlc_port", 8080)
    
    if action == "start":
        current_vol = get_http_vlc_volume(port, password)
        if current_vol is None:
            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] VLC HTTP API is not responding. Starting VLC...")
            try:
                if PLATFORM == "darwin":
                    subprocess.Popen(["open", "-a", "VLC"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                else:
                    import os
                    paths = [
                        os.path.join(os.environ.get("ProgramFiles", "C:\\Program Files"), "VideoLAN", "VLC", "vlc.exe"),
                        os.path.join(os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"), "VideoLAN", "VLC", "vlc.exe"),
                    ]
                    vlc_path = "vlc.exe"
                    for p in paths:
                        if os.path.exists(p):
                            vlc_path = p
                            break
                    default_path = os.path.join(os.environ.get("USERPROFILE", "C:\\"), "Music")
                    start_args = settings.get("vlc_start_args_windows", [
                        "--random",
                        "--loop",
                        "--qt-start-minimized",
                        "--playlist-autostart",
                        default_path
                    ])
                    # Expand environment variables in all start arguments
                    start_args = [os.path.expandvars(arg) if isinstance(arg, str) else arg for arg in start_args]
                    subprocess.Popen([vlc_path] + start_args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            except Exception as e:
                print(f"Error starting VLC: {e}")
        else:
            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] VLC HTTP API is already active.")
        return

    base_url = f"http://127.0.0.1:{port}/requests/status.json"
    params = None
    
    if action == "toggle_play":
        params = "?command=pl_pause"
    elif action == "next":
        params = "?command=pl_next"
    elif action == "previous":
        params = "?command=pl_previous"
    elif action == "seek_forward":
        params = "?command=seek&val=%2B5"
    elif action == "seek_backward":
        params = "?command=seek&val=-5"
    elif action == "volume_up" or action == "volume_down":
        current_vol = get_http_vlc_volume(port, password)
        if current_vol is not None:
            if action == "volume_up":
                new_vol = min(256, current_vol + 13)
            else:
                new_vol = max(0, current_vol - 13)
            params = f"?command=volume&val={new_vol}"
        else:
            # Fallback to relative change
            if action == "volume_up":
                params = "?command=volume&val=%2B13"
            else:
                params = "?command=volume&val=-13"
        
    if not params:
        return
        
    url = base_url + params
    try:
        auth_str = f":{password}"
        auth_b64 = base64.b64encode(auth_str.encode('utf-8')).decode('utf-8')
        
        req = urllib.request.Request(url)
        req.add_header("Authorization", f"Basic {auth_b64}")
        req.add_header("User-Agent", "Mozilla/5.0")
        
        with urllib.request.urlopen(req, timeout=2.0) as response:
            response.read()
    except Exception as e:
        print(f"Error communicating with VLC HTTP API: {e}")

def execute_vlc_command(cmd_str):
    """Dispatches the vlc action to the platform-specific backend."""
    action = cmd_str.replace("vlc:", "")
    if PLATFORM in ("win32", "darwin"):
        execute_vlc_http(action)
    else:
        execute_vlc_linux(action)

def graceful_shutdown_linux(dry_run=False):
    import signal
    print("Initiating graceful shutdown (Linux)...")
    
    uid = os.getuid()
    my_pid = os.getpid()
    
    parents = set()
    current = my_pid
    while current > 0:
        try:
            with open(f"/proc/{current}/stat", "r") as f:
                stat = f.read().split()
                ppid = int(stat[3])
                if ppid > 0:
                    parents.add(ppid)
                    current = ppid
                else:
                    break
        except Exception:
            break
            
    exclude_substrings = [
        "systemd", "dbus", "ibus", "pipewire", "wireplumber", "gnome-shell", "mutter",
        "dconf", "ssh-agent", "gpg-agent", "at-spi", "gnome-keyring", "pulseaudio",
        "session-helper", "desktop-integration", "portal", "volume-monitor", "evolution",
        "goa-daemon", "ydotoold", "mpris-proxy", "rclone", "antigravity", "chrome-sandbox",
        "chrome_crashpad", "language_server", "python", "node", "npm", "mongod",
        "bash", "sh", "zsh", "fish", "tmux", "screen", "bwrap", "gjs", "update-notifier",
        "snapd-desktop-integration"
    ]

    target_pids = []
    for pid_str in os.listdir("/proc"):
        if not pid_str.isdigit():
            continue
        pid = int(pid_str)
        if pid == my_pid or pid in parents:
            continue
            
        try:
            stat_info = os.stat(f"/proc/{pid}")
            if stat_info.st_uid != uid:
                continue
                
            with open(f"/proc/{pid}/stat", "r") as f:
                stat_fields = f.read().split()
                if stat_fields[2] == "Z":  # Exclude defunct/zombie processes
                    continue
                    
            with open(f"/proc/{pid}/comm", "r") as f:
                comm = f.read().strip()
                
            try:
                exe = os.readlink(f"/proc/{pid}/exe")
            except Exception:
                exe = ""
                
            # Exclude background system libraries/services
            if any(exe.startswith(prefix) for prefix in ("/usr/lib/systemd/", "/lib/systemd/", "/usr/libexec/")):
                continue
                
            # Check for active display server sockets (X11 or Wayland)
            has_display = False
            try:
                for fd in os.listdir(f"/proc/{pid}/fd"):
                    try:
                        link = os.readlink(f"/proc/{pid}/fd/{fd}")
                        if "wayland" in link or "X11" in link or "X0" in link:
                            has_display = True
                            break
                    except Exception:
                        pass
            except Exception:
                pass
                
            is_target = has_display or comm in {"vlc", "brave", "chrome", "firefox", "signal-desktop", "slack", "discord", "pcmanfm"}
            
            if not is_target:
                continue
                
            # Filter via exclusion substrings
            should_exclude = False
            for pat in exclude_substrings:
                if pat in comm or pat in exe:
                    should_exclude = True
                    break
                    
            if not should_exclude:
                target_pids.append((pid, comm))
        except Exception:
            continue

    if dry_run:
        print(f"[DRY RUN] Would send SIGHUP to processes: {target_pids}")
        return target_pids

    print(f"Sending SIGHUP to processes: {target_pids}")
    for pid, comm in target_pids:
        try:
            os.kill(pid, signal.SIGHUP)
            print(f"Sent SIGHUP to {pid} ({comm})")
        except Exception as e:
            print(f"Failed to SIGHUP {pid} ({comm}): {e}")
            
    time.sleep(3)
    
    try:
        subprocess.run(["systemctl", "poweroff"], check=True)
    except Exception as e:
        print(f"systemctl poweroff failed: {e}. Trying shutdown -h now...")
        try:
            subprocess.run(["shutdown", "-h", "now"], check=True)
        except Exception as e2:
            print(f"shutdown failed: {e2}")

def graceful_shutdown_windows(dry_run=False):
    import ctypes
    from ctypes import wintypes
    
    print("Initiating graceful shutdown (Windows)...")
    WM_CLOSE = 0x0010
    
    # 64-bit safe aliases (Windows LLP64 model: pointers/handles are 64-bit, long is 32-bit)
    WPARAM = ctypes.c_size_t
    LPARAM = ctypes.c_ssize_t
    
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    # Set up argtypes and restype to prevent truncation on 64-bit Windows
    kernel32.GetCurrentProcessId.argtypes = []
    kernel32.GetCurrentProcessId.restype = wintypes.DWORD

    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL

    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int

    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int

    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int

    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, LPARAM)
    user32.EnumWindows.argtypes = [EnumWindowsProc, LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL

    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL

    my_pid = kernel32.GetCurrentProcessId()
    
    def is_user_gui_window(hwnd):
        if not user32.IsWindowVisible(hwnd):
            return False
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return False
        return True

    pids_to_close = set()
    hwnds_to_close = []
    
    def enum_windows_callback(hwnd, lParam):
        if is_user_gui_window(hwnd):
            lpdwProcessId = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(lpdwProcessId))
            pid = lpdwProcessId.value
            if pid != my_pid:
                buf_len = 512
                buf = ctypes.create_unicode_buffer(buf_len)
                user32.GetWindowTextW(hwnd, buf, buf_len)
                title = buf.value
                
                exclude_titles = ["Program Manager", "Start", "Windows Input Experience"]
                exclude_classes = ["Shell_TrayWnd", "Progman", "Button"]
                
                class_buf = ctypes.create_unicode_buffer(buf_len)
                user32.GetClassNameW(hwnd, class_buf, buf_len)
                class_name = class_buf.value
                
                if title not in exclude_titles and class_name not in exclude_classes:
                    pids_to_close.add(pid)
                    hwnds_to_close.append((hwnd, title))
        return True
        
    cb = EnumWindowsProc(enum_windows_callback)
    user32.EnumWindows(cb, 0)

    
    if dry_run:
        print(f"[DRY RUN] Would send WM_CLOSE to windows: {hwnds_to_close}")
        return hwnds_to_close

    print(f"Posting WM_CLOSE to {len(hwnds_to_close)} windows...")
    for hwnd, title in hwnds_to_close:
        try:
            print(f"Sending WM_CLOSE to window: '{title}'")
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        except Exception as e:
            print(f"Failed to post WM_CLOSE to window '{title}': {e}")
            
    time.sleep(3)
    
    try:
        subprocess.run(["shutdown", "/s", "/f", "/t", "7"], check=True)
    except Exception as e:
        print(f"Windows shutdown command failed: {e}")

def graceful_shutdown_mac(dry_run=False):
    print("Initiating graceful shutdown (macOS)...")
    if dry_run:
        print("[DRY RUN] osascript -e 'tell application \"System Events\" to shut down'")
        return
    try:
        subprocess.run(["osascript", "-e", 'tell application "System Events" to shut down'])
    except Exception as e:
        print(f"Error executing macOS shutdown: {e}")

def graceful_shutdown(dry_run=False):
    """Gently closes user apps and shuts down the system based on platform."""
    if PLATFORM == "win32":
        return graceful_shutdown_windows(dry_run)
    elif PLATFORM == "darwin":
        return graceful_shutdown_mac(dry_run)
    else:
        return graceful_shutdown_linux(dry_run)

def trigger_macro(event_name):
    """Executes the macro shell command mapped to the received event."""
    if PLATFORM == "win32":
        platform_key = "windows"
    elif PLATFORM == "darwin":
        platform_key = "darwin"
    else:
        platform_key = "linux"
    mappings = config_data.get(platform_key, {})
    
    cmd = mappings.get(event_name)
    if cmd:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Triggering macro for {event_name}: {cmd}")
        try:
            if cmd.startswith("vlc:"):
                # Execute VLC commands asynchronously in a background thread
                threading.Thread(target=execute_vlc_command, args=(cmd,), daemon=True).start()
            elif cmd == "system:graceful_shutdown":
                # Run graceful shutdown in a background thread
                threading.Thread(target=graceful_shutdown, daemon=True).start()
            else:
                # Run standard shell command
                subprocess.Popen(cmd, shell=True)
        except Exception as e:
            print(f"Failed to execute command: {e}")
    else:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Received event {event_name} (no mapping defined)")

# =====================================================================
# Linux Implementation
# =====================================================================

def discover_linux_devices():
    """Scans sysfs to find event nodes matching VID 1189 and PID 8890."""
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

def run_linux_listener():
    """Main listening loop for Linux platforms."""
    # 64-bit Linux input_event struct: 16 bytes for timeval, 2 bytes type, 2 bytes code, 4 bytes value.
    EVENT_FORMAT = "llHHi"
    EVENT_SIZE = struct.calcsize(EVENT_FORMAT)
    
    print("Starting Linux Mini-Keyboard listener...")
    load_config()
    currently_pressed_keys.clear()
    
    while True:
        devices = discover_linux_devices()
        if not devices:
            print("Mini-keyboard (1189:8890) not detected. Retrying in 5 seconds...")
            time.sleep(5)
            continue
        
        print(f"Found device event nodes: {devices}")
        fds = {}
        for dev in devices:
            try:
                # Open unbuffered
                fd = open(dev, 'rb', buffering=0)
                fds[fd.fileno()] = (fd, dev)
                print(f"Successfully opened {dev} for event listening.")
                
                # Grab device exclusively to prevent keys from propagating to active applications
                try:
                    import fcntl
                    # EVIOCGRAB = 0x40044590
                    fcntl.ioctl(fd.fileno(), 0x40044590, 1)
                    print(f"Successfully grabbed {dev} exclusively.")
                except Exception as grab_err:
                    print(f"Warning: Could not grab {dev} exclusively: {grab_err}")
            except PermissionError:
                print(f"Permission denied accessing {dev}!")
                print("To fix this, add your user to the 'input' group:")
                print("  sudo usermod -aG input $USER")
                print("Then reboot/logout and log back in, or run as root/sudo.")
                sys.exit(1)
            except Exception as e:
                print(f"Could not open device {dev}: {e}")
        
        if not fds:
            print("No event nodes could be opened. Retrying in 5 seconds...")
            time.sleep(5)
            continue
            
        print("Ready. Listening for mini-keyboard inputs...")
        
        try:
            while True:
                # Wait until data is available on any descriptor
                r, _, _ = select.select(fds.keys(), [], [])
                for fd_no in r:
                    fd, dev_path = fds[fd_no]
                    try:
                        data = os.read(fd_no, EVENT_SIZE)
                    except OSError:
                        # Raised when device is unplugged
                        print(f"Connection lost on {dev_path}.")
                        raise DeviceDisconnectedException()
                        
                    if len(data) < EVENT_SIZE:
                        continue
                    
                    sec, usec, ev_type, ev_code, ev_value = struct.unpack(EVENT_FORMAT, data)
                    
                    # Only process events that are not SYN (0)
                    if ev_type == 0:
                        continue
                        
                    # Check for config changes on every valid interaction
                    load_config()
                    
                    if ev_type == 1:  # EV_KEY
                        if ev_value == 1:  # Key Press (0 = release, 2 = hold/repeat)
                            currently_pressed_keys.add(ev_code)
                            trigger_macro(f"key_{ev_code}")
                        elif ev_value == 0:  # Key Release
                            currently_pressed_keys.discard(ev_code)
                    elif ev_type == 2:  # EV_REL (Relative scroll/knob movement)
                        if ev_code == 8 or ev_code == 6:  # REL_WHEEL (8) or REL_HWHEEL (6)
                            settings = config_data.get("settings", {})
                            knob_press_key = settings.get("knob_press_key_linux", "key_46")
                            modifier_pressed = False
                            try:
                                modifier_code = int(knob_press_key.replace("key_", ""))
                                if modifier_code in currently_pressed_keys:
                                    modifier_pressed = True
                            except ValueError:
                                pass
                            
                            if modifier_pressed:
                                if ev_value > 0:
                                    trigger_macro("knob_cw_pressed")
                                elif ev_value < 0:
                                    trigger_macro("knob_ccw_pressed")
                            else:
                                if ev_value > 0:
                                    trigger_macro("knob_cw")
                                elif ev_value < 0:
                                    trigger_macro("knob_ccw")
                                
        except DeviceDisconnectedException:
            currently_pressed_keys.clear()
        except KeyboardInterrupt:
            print("\nShutting down listener...")
            break
        except Exception as e:
            print(f"Error in polling loop: {e}")
        finally:
            # Clean up descriptors
            for fd, dev_path in fds.values():
                try:
                    try:
                        import fcntl
                        # Release grab: EVIOCGRAB = 0x40044590, arg = 0
                        fcntl.ioctl(fd.fileno(), 0x40044590, 0)
                    except Exception:
                        pass
                    fd.close()
                except Exception:
                    pass
            print("Resetting connections...")
            time.sleep(2)

# =====================================================================
# Windows Implementation
# =====================================================================

def run_windows_listener():
    """Main listening loop for Windows platforms using Win32 Raw Input."""
    import ctypes
    from ctypes import wintypes
    import time
    
    # 64-bit safe aliases (Windows LLP64 model: pointers/handles are 64-bit, long is 32-bit)
    LRESULT = ctypes.c_ssize_t
    WPARAM = ctypes.c_size_t
    LPARAM = ctypes.c_ssize_t

    # Win32 Constants
    WM_INPUT = 0x00FF
    WM_DESTROY = 0x0002
    RID_INPUT = 0x10000003
    RIDI_DEVICENAME = 0x20000007
    RIDEV_INPUTSINK = 0x00000100

    # Structs layout (explicity typed to work across 32-bit and 64-bit environments)
    class RAWINPUTHEADER(ctypes.Structure):
        _fields_ = [
            ("dwType", ctypes.c_uint32),
            ("dwSize", ctypes.c_uint32),
            ("hDevice", ctypes.c_void_p),
            ("wParam", WPARAM),
        ]

    class RAWMOUSE(ctypes.Structure):
        _fields_ = [
            ("usFlags", ctypes.c_uint16),
            ("ulButtons", ctypes.c_uint32),
            ("ulRawButtons", ctypes.c_uint32),
            ("lLastX", ctypes.c_int32),
            ("lLastY", ctypes.c_int32),
            ("ulExtraInformation", ctypes.c_uint32),
        ]

    class RAWKEYBOARD(ctypes.Structure):
        _fields_ = [
            ("MakeCode", ctypes.c_uint16),
            ("Flags", ctypes.c_uint16),
            ("Reserved", ctypes.c_uint16),
            ("VKey", ctypes.c_uint16),
            ("Message", ctypes.c_uint32),
            ("ExtraInformation", ctypes.c_uint32),
        ]

    class RAWINPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mouse", RAWMOUSE),
            ("keyboard", RAWKEYBOARD)
        ]

    class RAWINPUT(ctypes.Structure):
        _fields_ = [
            ("header", RAWINPUTHEADER),
            ("data", RAWINPUT_UNION)
        ]

    class RAWINPUTDEVICE(ctypes.Structure):
        _fields_ = [
            ("usUsagePage", ctypes.c_uint16),
            ("usUsage", ctypes.c_uint16),
            ("dwFlags", ctypes.c_uint32),
            ("hwndTarget", ctypes.c_void_p)
        ]

    class POINT(ctypes.Structure):
        _fields_ = [
            ("x", ctypes.c_int32),
            ("y", ctypes.c_int32)
        ]

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", ctypes.c_void_p),
            ("message", ctypes.c_uint32),
            ("wParam", WPARAM),
            ("lParam", LPARAM),
            ("time", ctypes.c_uint32),
            ("pt", POINT)
        ]

    class MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("pt", POINT),
            ("mouseData", ctypes.c_uint32),
            ("flags", ctypes.c_uint32),
            ("time", ctypes.c_uint32),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", ctypes.c_int32),
            ("dy", ctypes.c_int32),
            ("mouseData", ctypes.c_uint32),
            ("dwFlags", ctypes.c_uint32),
            ("time", ctypes.c_uint32),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_uint16),
            ("wScan", ctypes.c_uint16),
            ("dwFlags", ctypes.c_uint32),
            ("time", ctypes.c_uint32),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", ctypes.c_uint32),
            ("wParamL", ctypes.c_uint16),
            ("wParamH", ctypes.c_uint16),
        ]

    class INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_uint32),
            ("u", INPUT_UNION),
        ]

    # Windows CALLBACK signature
    WNDPROC = ctypes.WINFUNCTYPE(
        LRESULT, ctypes.c_void_p, ctypes.c_uint32, WPARAM, LPARAM
    )

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", ctypes.c_uint32),
            ("style", ctypes.c_uint32),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int32),
            ("cbWndExtra", ctypes.c_int32),
            ("hInstance", ctypes.c_void_p),
            ("hIcon", ctypes.c_void_p),
            ("hCursor", ctypes.c_void_p),
            ("hbrBackground", ctypes.c_void_p),
            ("lpszMenuName", ctypes.c_wchar_p),
            ("lpszClassName", ctypes.c_wchar_p),
            ("hIconSm", ctypes.c_void_p)
        ]

    print("Starting Windows Mini-Keyboard listener...")
    load_config()
    currently_pressed_keys.clear()

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    # Set up argtypes and restype to prevent truncation on 64-bit Windows
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM

    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
        wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID
    ]
    user32.CreateWindowExW.restype = wintypes.HWND

    user32.RegisterRawInputDevices.argtypes = [
        ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT
    ]
    user32.RegisterRawInputDevices.restype = wintypes.BOOL

    user32.GetRawInputDeviceInfoW.argtypes = [
        wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID, ctypes.POINTER(wintypes.UINT)
    ]
    user32.GetRawInputDeviceInfoW.restype = wintypes.UINT

    user32.GetRawInputData.argtypes = [
        wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID, ctypes.POINTER(wintypes.UINT), wintypes.UINT
    ]
    user32.GetRawInputData.restype = wintypes.UINT

    user32.DefWindowProcW.argtypes = [
        wintypes.HWND, wintypes.UINT, WPARAM, LPARAM
    ]
    user32.DefWindowProcW.restype = LRESULT

    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None

    user32.GetMessageW.argtypes = [
        ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT
    ]
    user32.GetMessageW.restype = wintypes.BOOL

    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL

    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT

    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT
    ]
    user32.PeekMessageW.restype = wintypes.BOOL

    HOOKPROC = ctypes.WINFUNCTYPE(
        LRESULT, ctypes.c_int, WPARAM, LPARAM
    )
    user32.SetWindowsHookExW.argtypes = [
        ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD
    ]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p

    user32.UnhookWindowsHookEx.argtypes = [
        ctypes.c_void_p
    ]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL

    user32.CallNextHookEx.argtypes = [
        ctypes.c_void_p, ctypes.c_int, WPARAM, LPARAM
    ]
    user32.CallNextHookEx.restype = LRESULT

    user32.SendInput.argtypes = [
        ctypes.c_uint,
        ctypes.POINTER(INPUT),
        ctypes.c_int
    ]
    user32.SendInput.restype = ctypes.c_uint


    def get_device_name(hDevice):
        """Helper to retrieve raw device path containing Vendor/Product IDs."""
        if not hDevice:
            return ""
        pcbSize = wintypes.UINT(0)
        user32.GetRawInputDeviceInfoW(
            hDevice, RIDI_DEVICENAME, None, ctypes.byref(pcbSize)
        )
        if pcbSize.value > 0:
            name_buf = ctypes.create_unicode_buffer(pcbSize.value)
            user32.GetRawInputDeviceInfoW(
                hDevice, RIDI_DEVICENAME, name_buf, ctypes.byref(pcbSize)
            )
            return name_buf.value
        return ""

    def simulate_scroll(delta, is_horizontal):
        """Simulate a mouse wheel scroll using SendInput with our signature."""
        extra_info = 0x12345678
        flags = 0x1000 if is_horizontal else 0x0800  # MOUSEEVENTF_HWHEEL / MOUSEEVENTF_WHEEL
        
        # Convert signed delta to unsigned 32-bit int
        mouse_data = ctypes.c_uint32(delta).value
        
        mi = MOUSEINPUT(
            dx=0,
            dy=0,
            mouseData=mouse_data,
            dwFlags=flags,
            time=0,
            dwExtraInfo=extra_info
        )
        union = INPUT_UNION(mi=mi)
        inp = INPUT(type=0, u=union)  # INPUT_MOUSE = 0
        
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def low_level_mouse_proc(nCode, wparam, lparam):
        """Low-level mouse hook callback to selectively swallow macro keyboard legacy scroll events."""
        if nCode >= 0:
            if wparam in (0x020A, 0x020E):  # WM_MOUSEWHEEL or WM_MOUSEHWHEEL
                # Cast lparam to MSLLHOOKSTRUCT to inspect dwExtraInfo
                struct_ptr = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT))
                event_data = struct_ptr.contents
                
                # If it's our own simulated event, let it pass
                if event_data.dwExtraInfo == 0x12345678:
                    return user32.CallNextHookEx(mouse_hook, nCode, wparam, lparam)
                
                # Swallow all other scroll events (they will be processed/re-injected in wnd_proc)
                return 1
                        
        return user32.CallNextHookEx(mouse_hook, nCode, wparam, lparam)

    mouse_hook_callback = HOOKPROC(low_level_mouse_proc)

    def wnd_proc(hwnd, msg, wparam, lparam):
        """Hidden window message processor."""
        if msg == WM_INPUT:
            dwSize = wintypes.DWORD(0)
            # Query buffer size
            user32.GetRawInputData(
                lparam, RID_INPUT, None, ctypes.byref(dwSize), ctypes.sizeof(RAWINPUTHEADER)
            )
            if dwSize.value > 0:
                # Ensure the buffer is at least the size of the RAWINPUT structure
                # to prevent ctypes.from_buffer from complaining about a small buffer.
                buf_size = max(dwSize.value, ctypes.sizeof(RAWINPUT))
                buffer = ctypes.create_string_buffer(buf_size)
                dwSize = wintypes.DWORD(buf_size)
                res = user32.GetRawInputData(
                    lparam, RID_INPUT, buffer, ctypes.byref(dwSize), ctypes.sizeof(RAWINPUTHEADER)
                )
                if res != 0xFFFFFFFF:
                    raw = RAWINPUT.from_buffer(buffer)
                    
                    if raw.header.dwType == 1:  # RIM_TYPEKEYBOARD
                        kbd = raw.data.keyboard
                        # Flags & 1 == 0 means KEY DOWN (press)
                        if (kbd.Flags & 1) == 0:
                            currently_pressed_keys.add(kbd.VKey)
                            trigger_macro(f"key_{kbd.VKey}")
                        else:
                            currently_pressed_keys.discard(kbd.VKey)
                                
                    elif raw.header.dwType == 0:  # RIM_TYPEMOUSE
                        mouse = raw.data.mouse
                        ulButtons = mouse.ulButtons
                        usButtonFlags = ulButtons & 0xFFFF
                        if usButtonFlags & (0x0400 | 0x0800):  # RI_MOUSE_WHEEL (0x0400) or RI_MOUSE_HWHEEL (0x0800)
                            # 1. Check if it's our own simulated scroll event to prevent recursion
                            if mouse.ulExtraInformation == 0x12345678:
                                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
                            
                            # 2. Extract signed scroll delta
                            usButtonData = (ulButtons >> 16) & 0xFFFF
                            if usButtonData >= 0x8000:
                                usButtonData -= 0x10000
                            
                            # 3. Get device name
                            dev_name = get_device_name(raw.header.hDevice)
                            
                            # 4. Handle macro keyboard vs standard scroll
                            if "VID_1189" in dev_name.upper() and "PID_8890" in dev_name.upper():
                                load_config()  # Hot reload if needed
                                settings = config_data.get("settings", {})
                                knob_press_key = settings.get("knob_press_key_windows", "key_67")
                                modifier_pressed = False
                                try:
                                    modifier_code = int(knob_press_key.replace("key_", ""))
                                    if modifier_code in currently_pressed_keys:
                                        modifier_pressed = True
                                except ValueError:
                                    pass
                                
                                if modifier_pressed:
                                    if usButtonData > 0:
                                        trigger_macro("knob_cw_pressed")
                                    elif usButtonData < 0:
                                        trigger_macro("knob_ccw_pressed")
                                else:
                                    if usButtonData > 0:
                                        trigger_macro("knob_cw")
                                    elif usButtonData < 0:
                                        trigger_macro("knob_ccw")
                            else:
                                # Regular mouse scroll or another program's simulated scroll.
                                # Re-inject with our custom signature to allow standard scrolling.
                                is_horizontal = bool(usButtonFlags & 0x0800)
                                simulate_scroll(usButtonData, is_horizontal)
                                        
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        elif msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # 1. Register Window Class
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wnd_proc_delegate = WNDPROC(wnd_proc)  # Store in local variable to keep reference alive
    wc.lpfnWndProc = wnd_proc_delegate
    wc.lpszClassName = "MiniKeyboardListenerClass"
    wc.hInstance = kernel32.GetModuleHandleW(None)
    
    if not user32.RegisterClassExW(ctypes.byref(wc)):
        raise RuntimeError("Failed to register window class.")

    # 2. Create message-only background window (HWND_MESSAGE = -3)
    # HWND_MESSAGE is properly cast using wintypes.HWND to avoid pointer conversion issues
    hwnd = user32.CreateWindowExW(
        0, wc.lpszClassName, "MiniKeyboardListenerWindow",
        0, 0, 0, 0, 0,
        wintypes.HWND(-3), None, wc.hInstance, None
    )
    if not hwnd:
        raise RuntimeError("Failed to create background message window.")

    # 3. Register Raw Input Devices for Background Capture (dwFlags = RIDEV_INPUTSINK)
    # Register page 1, usage 6 (Keyboard) and page 1, usage 2 (Mouse)
    devices = (RAWINPUTDEVICE * 2)()
    
    # Keyboard
    devices[0].usUsagePage = 1
    devices[0].usUsage = 6
    devices[0].dwFlags = RIDEV_INPUTSINK
    devices[0].hwndTarget = hwnd
    
    # Mouse
    devices[1].usUsagePage = 1
    devices[1].usUsage = 2
    devices[1].dwFlags = RIDEV_INPUTSINK
    devices[1].hwndTarget = hwnd

    if not user32.RegisterRawInputDevices(devices, 2, ctypes.sizeof(RAWINPUTDEVICE)):
        raise RuntimeError("Failed to register raw input devices.")

    WH_MOUSE_LL = 14
    mouse_hook = None

    # Register low-level mouse hook to swallow legacy scroll messages from macro keyboard
    mouse_hook = user32.SetWindowsHookExW(
        WH_MOUSE_LL,
        mouse_hook_callback,
        kernel32.GetModuleHandleW(None),
        0
    )
    if mouse_hook:
        print("Installed low-level mouse hook for legacy scroll suppression.")
    else:
        print("Warning: Failed to install low-level mouse hook. Scroll suppression will be inactive.")

    print("Background window ready. Listening for inputs...")
    
    # 4. Message Loop
    msg = MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        if mouse_hook:
            user32.UnhookWindowsHookEx(mouse_hook)
            print("Unhooked low-level mouse hook.")

# =====================================================================
# macOS Implementation
# =====================================================================

def load_frameworks():
    import ctypes
    import ctypes.util
    
    cf = None
    iokit = None
    
    # Try find_library first
    cf_lib = ctypes.util.find_library('CoreFoundation')
    if cf_lib:
        try:
            cf = ctypes.CDLL(cf_lib)
        except Exception:
            pass
            
    if not cf:
        for path in [
            '/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation',
            'CoreFoundation'
        ]:
            try:
                cf = ctypes.CDLL(path)
                break
            except Exception:
                pass
                
    iokit_lib = ctypes.util.find_library('IOKit')
    if iokit_lib:
        try:
            iokit = ctypes.CDLL(iokit_lib)
        except Exception:
            pass
            
    if not iokit:
        for path in [
            '/System/Library/Frameworks/IOKit.framework/IOKit',
            'IOKit'
        ]:
            try:
                iokit = ctypes.CDLL(path)
                break
            except Exception:
                pass
                
    if not cf:
        raise RuntimeError("Failed to load CoreFoundation library")
    if not iokit:
        raise RuntimeError("Failed to load IOKit library")
        
    return cf, iokit

def make_cf_string(cf, s):
    import ctypes
    # kCFStringEncodingUTF8 = 0x08000100
    cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    return cf.CFStringCreateWithCString(None, s.encode('utf-8'), 0x08000100)

def make_cf_number(cf, val):
    import ctypes
    val_c = ctypes.c_int32(val)
    # kCFNumberSInt32Type = 3
    cf.CFNumberCreate.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
    cf.CFNumberCreate.restype = ctypes.c_void_p
    return cf.CFNumberCreate(None, 3, ctypes.byref(val_c))

def run_mac_listener():
    import ctypes
    
    print("Starting macOS raw input listener...")
    
    try:
        cf, iokit = load_frameworks()
    except Exception as e:
        print(f"Error loading macOS frameworks: {e}")
        return
        
    # Load configuration initially
    load_config()
        
    # 1. Create a matching dictionary
    try:
        kCFTypeDictionaryKeyCallBacks = ctypes.c_void_p.in_dll(cf, 'kCFTypeDictionaryKeyCallBacks')
        kCFTypeDictionaryValueCallBacks = ctypes.c_void_p.in_dll(cf, 'kCFTypeDictionaryValueCallBacks')
        matching_dict = cf.CFDictionaryCreateMutable(None, 0, ctypes.byref(kCFTypeDictionaryKeyCallBacks), ctypes.byref(kCFTypeDictionaryValueCallBacks))
    except Exception:
        # Fallback if global symbols cannot be resolved directly
        matching_dict = cf.CFDictionaryCreateMutable(None, 0, None, None)
        
    # Define keys
    vendor_key = make_cf_string(cf, "VendorID")
    vendor_val = make_cf_number(cf, 1189)
    product_key = make_cf_string(cf, "ProductID")
    product_val = make_cf_number(cf, 8890)
    
    cf.CFDictionarySetValue(matching_dict, vendor_key, vendor_val)
    cf.CFDictionarySetValue(matching_dict, product_key, product_val)
    
    # 2. Create the HID Manager
    iokit.IOHIDManagerCreate.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    iokit.IOHIDManagerCreate.restype = ctypes.c_void_p
    
    manager = iokit.IOHIDManagerCreate(None, 0)
    if not manager:
        print("Error: Failed to create IOHIDManager")
        return
        
    # Set device matching
    iokit.IOHIDManagerSetDeviceMatching.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    iokit.IOHIDManagerSetDeviceMatching(manager, matching_dict)
    
    # 3. Register Callback
    CALLBACK_FUNC_TYPE = ctypes.CFUNCTYPE(
        None,
        ctypes.c_void_p, # context
        ctypes.c_int32,  # result (IOReturn)
        ctypes.c_void_p, # sender
        ctypes.c_void_p  # value
    )
    
    iokit.IOHIDManagerRegisterInputValueCallback.argtypes = [
        ctypes.c_void_p,
        CALLBACK_FUNC_TYPE,
        ctypes.c_void_p
    ]
    
    iokit.IOHIDValueGetElement.argtypes = [ctypes.c_void_p]
    iokit.IOHIDValueGetElement.restype = ctypes.c_void_p
    
    iokit.IOHIDElementGetUsagePage.argtypes = [ctypes.c_void_p]
    iokit.IOHIDElementGetUsagePage.restype = ctypes.c_uint32
    
    iokit.IOHIDElementGetUsage.argtypes = [ctypes.c_void_p]
    iokit.IOHIDElementGetUsage.restype = ctypes.c_uint32
    
    iokit.IOHIDValueGetIntegerValue.argtypes = [ctypes.c_void_p]
    iokit.IOHIDValueGetIntegerValue.restype = ctypes.c_long
    
    def mac_value_callback(context, result, sender, value_ref):
        try:
            element = iokit.IOHIDValueGetElement(value_ref)
            if not element:
                return
            usage_page = iokit.IOHIDElementGetUsagePage(element)
            usage = iokit.IOHIDElementGetUsage(element)
            int_val = iokit.IOHIDValueGetIntegerValue(value_ref)
            
            # Hot reload configuration dynamically
            load_config()
            
            if usage_page == 0x07:  # Keyboard Page
                if int_val == 1:
                    currently_pressed_keys.add(usage)
                    trigger_macro(f"key_{usage}")
                elif int_val == 0:
                    currently_pressed_keys.discard(usage)
            elif usage_page == 0x01:  # Generic Desktop
                if usage in (0x38, 0x39):  # Wheel or HWheel
                    if int_val != 0:
                        settings = config_data.get("settings", {})
                        knob_press_key = settings.get("knob_press_key_darwin", "key_110")
                        modifier_pressed = False
                        try:
                            modifier_code = int(knob_press_key.replace("key_", ""))
                            if modifier_code in currently_pressed_keys:
                                modifier_pressed = True
                        except ValueError:
                            pass
                        
                        if modifier_pressed:
                            if int_val > 0:
                                trigger_macro("knob_cw_pressed")
                            elif int_val < 0:
                                trigger_macro("knob_ccw_pressed")
                        else:
                            if int_val > 0:
                                trigger_macro("knob_cw")
                            elif int_val < 0:
                                trigger_macro("knob_ccw")
        except Exception as e:
            print(f"Error in macOS HID value callback: {e}")
            
    callback_ref = CALLBACK_FUNC_TYPE(mac_value_callback)
    iokit.IOHIDManagerRegisterInputValueCallback(manager, callback_ref, None)
    
    # 4. Open the manager
    kIOHIDOptionsTypeSeizeDevice = 1
    iokit.IOHIDManagerOpen.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    iokit.IOHIDManagerOpen.restype = ctypes.c_int32
    
    res = iokit.IOHIDManagerOpen(manager, kIOHIDOptionsTypeSeizeDevice)
    if res != 0:
        print(f"Failed to open IOHIDManager with exclusive seize (res={res}). Retrying without seize...")
        res = iokit.IOHIDManagerOpen(manager, 0)
        if res != 0:
            print(f"Error: Failed to open IOHIDManager (res={res})")
            return
            
    # 5. Schedule with run loop
    iokit.IOHIDManagerScheduleWithRunLoop.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    
    cf.CFRunLoopGetCurrent.restype = ctypes.c_void_p
    current_run_loop = cf.CFRunLoopGetCurrent()
    
    try:
        default_mode = ctypes.c_void_p.in_dll(cf, 'kCFRunLoopDefaultMode')
    except Exception:
        default_mode = make_cf_string(cf, "kCFRunLoopDefaultMode")
        
    iokit.IOHIDManagerScheduleWithRunLoop(manager, current_run_loop, default_mode)
    
    print("macOS listener scheduled with run loop. Listening for inputs...")
    
    # 6. Event loop
    cf.CFRunLoopRunInMode.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]
    cf.CFRunLoopRunInMode.restype = ctypes.c_int32
    
    try:
        while True:
            cf.CFRunLoopRunInMode(default_mode, 0.1, True)
    except KeyboardInterrupt:
        print("\nShutting down macOS listener...")
    finally:
        iokit.IOHIDManagerUnscheduleFromRunLoop.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        iokit.IOHIDManagerUnscheduleFromRunLoop(manager, current_run_loop, default_mode)
        iokit.IOHIDManagerClose.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        iokit.IOHIDManagerClose(manager, 0)
        print("macOS listener cleanup complete.")

# =====================================================================
# Main entrypoint
# =====================================================================

def main():
    if PLATFORM == "win32":
        run_windows_listener()
    elif PLATFORM == "darwin":
        run_mac_listener()
    else:
        run_linux_listener()

if __name__ == "__main__":
    main()
