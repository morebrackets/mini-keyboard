# Mini-Keyboard Knob Device Notes

## Device Information
*   **AliExpress Link:** [Mini-Keyboard with Knob](https://www.aliexpress.us/item/3256809632264925.html)
*   **USB Vendor/Product ID:** `1189:8890` (Spoofs *Acer Communications & Multimedia*)
*   **Connected System:** Ubuntu Desktop

### Input Devices Map (detected via `/proc/bus/input/devices`)
*   **Keyboard Interface:** `HID 1189:8890 Keyboard` (typically `/dev/input/event4` or similar)
*   **Consumer Control / Extra keys:** `HID 1189:8890` (typically `/dev/input/event3`)
*   **Mouse Interface (Knob Scroll):** `HID 1189:8890` (typically `/dev/input/event6`)

---

## Project Goal
Write a lightweight utility to read keypresses and knob rotations from these input events.

### Implementation Strategy
Since python `evdev` is not installed by default on this system, we can write a pure Python utility that reads from `/dev/input/event*` devices directly using Python's built-in `struct` module. 

#### Raw Event Structure in Linux (`input_event`)
The `struct input_event` in 64-bit Linux is defined as:
*   `time`: `long` (seconds) + `long` (microseconds) -> `8s` / `8s` (or `QQ` / `qq`)
*   `type`: `unsigned short` (`H`) -> 2 bytes
*   `code`: `unsigned short` (`H`) -> 2 bytes
*   `value`: `signed int` (`i`) -> 4 bytes

Total size = 24 bytes (on 64-bit kernels due to structure alignment/padding, where `timeval` has two 8-byte integers, followed by two 2-byte unsigned shorts, and one 4-byte signed integer).

#### Key Requirements
1.  **Permissions:** Reading `/dev/input/event*` requires read permissions (usually owned by `root` or accessible by users in the `input` group).
2.  **Device Discovery:** Locate the correct event device automatically by scanning `/proc/bus/input/devices` or checking files in `/sys/class/input/event*`.
