# Deprecated — Merged into Single-Board `arduino/firmware/xMain` (ESP32-S3-N16R8)

SentryBOT has migrated from the legacy dual-MCU (`ESP32 bridge + Arduino Mega 2560`)
architecture to a **single-board ESP32-S3-WROOM-1 N16R8 (Dual Type-C)** firmware.

All Wi-Fi, mDNS (`sentrybot-2.local`), HTTP API (`/send`, `/request`, `/state`, `/healthz`, `/led`),
Modern Cockpit Web Dashboard (`index.h`), FreeRTOS IPC, realtime motion/sensor drivers, and the
onboard `GPIO 48` NeoPixel status indicator now live directly in:

- **`arduino/firmware/xMain/xMain.ino`**
- **`arduino/firmware/xMain/net/xWebServer.h`**
- **`arduino/firmware/xMain/web/cockpit.html`** (packed into `index.h` by `tools/build_cockpit.py`)
