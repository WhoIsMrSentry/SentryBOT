# SentryBOT Raspberry Pi deployment

## Order

```bash
bash scripts/install_all.sh                  # everything: packages, voices, SPI, I2C, sound card, rights
sudo reboot
.venv/bin/python tools/pi_runtime_readiness.py
.venv/bin/python sentrybot.py                # try the robot, Ctrl+C ends it
sudo bash tools/pi_systemd_install.sh        # from now on it starts with the Pi
sudo systemctl start sentrybot.service
journalctl -u sentrybot.service -f
```

Run the installer as the normal user; it asks for the administrator password itself and can be run again at any
time. `--skip-system` leaves out apt and the connections, `--skip-models` the voices and models.

| Step | What it does |
| --- | --- |
| System packages | apt; the camera (`picamera2`, `imx500-all`) and OpenCV for the system's own Python |
| Connections | SPI (lights, GPIO 10), I2C (face, GPIO 2/3), sound (`scripts/setup/pi_sound_card.py`), groups |
| Python packages | `.venv` with Python 3.11, brought by `uv` when the system has another version; one list per module |
| Models | Piper (tr, glados), EMA (tr), local speech recognition, the sentence model for memory and fast decisions; all but Piper are checked by SHA256 |
| Check | `tools/pi_runtime_readiness.py`; the list is `config/model_assets.json` |

**Sound.** The head board has two microphones and two amplifiers on one I2S line. The step adds
`dtoverlay=googlevoicehat-soundcard` to `/boot/firmware/config.txt`, switches the HDMI sound off so that the board is
card 0 (`plughw:0,0` in `config/agent.yaml`), and keeps the old file as `config.txt.sentrybot-yedek`. When a
microphone or another sound driver is already there it changes nothing. The driver also holds GPIO 16, a spare pin.

**Voices.** The active Turkish voice is EMA; the installer brings it, and without its files the voice `tr` speaks.
Rick is private and is not downloaded: copy `rick_tr_medium_v1.onnx` and `.onnx.json` to `data/piper_models/`, then
choose it in the terminal console (Ayarlar, Konuşma sesi) or set `speak.tts.piper.language_voices.tr: rick`.

**Before the service starts** the same check runs with `--before-start`. It stops the start only when a package is
missing without which nothing works. A missing camera or voice is shown, and the rest of the robot starts.

**What is really there.** Twelve seconds after the start the log lists every part of the body: `çalışıyor` (works),
`SAHTE` (only simulated: a driver is missing), `YOK` (does not answer), `kapalı` (switched off), each with the reason.
`/healthz` has the same list under `body`, and `/diagnostics/run` no longer counts a simulated part as healthy.

**Camera.** `picamera2` lives in the Pi's own Python. `modules/camera/services/bridge_worker.py` runs there and sends
pictures and the finds of the AI camera to the robot. When it dies or sends nothing for 10 s it is started again
(`bridge` in `modules/camera/config/config.yml`); a picture older than 3 s is never handed out as current.
`backend: auto` tries the Pi camera first and never asks for a webcam while there is one. On a PC it opens the webcam: directly, or
in WSL (which has no `/dev/video*`) through `ffmpeg.exe` in Windows (`modules/camera/services/windows_webcam.py`). Such a webcam does
not turn with the robot's head, so the head does not chase what it shows. `webcam.name` picks another one than the first; while
another program uses it, the console says so and the robot tries again.

**Lights and ears.** `pi5neo` (SPI, GPIO 10) and `lgpio` (GPIO 12/13). `pigpio` does not know the Pi 5 and is not used.

**Power.** Fed through the head board the Pi limits its USB sockets to 600 mA; see `circuit/Kafa Kartı/README.md`
(`PSU_MAX_CURRENT=5000`).

## Network bind

Camera, autonomy, VLM bridge, and the Ollama/ai_provider HTTP servers listen on `127.0.0.1` by default. The gateway process is unchanged and still follows `server.host` plus `SENTRYBOT_HOST` in the systemd unit.

To reach one of those four services from another machine on the LAN, set its existing `server.host` key to `0.0.0.0` (module `config/config.yml`, or the matching section in `config/agent.yaml`). An environment variable overrides that key when it is set:

| Service | Config section | Environment override |
| --- | --- | --- |
| Camera | `server.host` | `CAM_HOST` |
| Autonomy | `server.host` | `AUTONOMY_HOST` |
| VLM bridge | `vlm_bridge.server.host` | `VLM_HOST` |
| Ollama / ai_provider | `ollama_service.server.host` | `OLLAMA_SERVICE_HOST` |

`OLLAMA_HOST` is the Ollama daemon URL, not this bind address.

## Motion safety

Base movement remains disabled until `/autonomy/pi-runtime/status`, `/autonomy/assets/status`, camera, ESP bridge, and clearance sensors are all valid.
Enable physical base motion only after manual bench testing.

```bash
sudoedit /etc/sentrybot/sentrybot.env
# SENTRYBOT_SAFE_BASE_MOTION=1
sudo systemctl restart sentrybot.service
```
