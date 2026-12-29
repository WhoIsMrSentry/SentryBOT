#!/usr/bin/env bash
# SentryBOT'un Raspberry Pi 5'e kurulumu: tek komut, istenildiği kadar yeniden çalıştırılabilir.
#   bash scripts/install_all.sh [--skip-system] [--skip-models] [--insecure]
# Normal kullanıcıyla çalıştırılır; yönetici izni gereken yerde kendisi sorar (sudo).

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

USAGE="Kullanım: bash scripts/install_all.sh [--skip-system] [--skip-models] [--insecure]"
INSECURE=()
SKIP_SYSTEM=""
SKIP_MODELS=""
for option in "$@"; do
    case "$option" in
        --insecure) INSECURE=(--insecure) ;;
        --skip-system) SKIP_SYSTEM=1 ;;
        --skip-models) SKIP_MODELS=1 ;;
        -h|--help) echo "$USAGE"; exit 0 ;;
        *) echo "HATA: bilinmeyen seçenek '$option'" >&2; echo "$USAGE" >&2; exit 2 ;;
    esac
done
if [[ "$EUID" -eq 0 ]]; then
    echo "HATA: sudo olmadan çalıştır; yoksa dosyalar yönetici hesabının olur." >&2
    exit 2
fi

is_pi() { grep -qa "Raspberry Pi" /proc/device-tree/model 2>/dev/null; }

system_packages() {
    echo "[1/6] Sistem paketleri..."
    sudo apt-get update -y
    # Compiler and headers are for the few packages without a ready-made file for the Pi (webrtcvad, spidev)
    sudo apt-get install -y \
        python3 python3-venv python3-dev build-essential pkg-config \
        git curl wget unzip ca-certificates \
        alsa-utils pulseaudio-utils portaudio19-dev libportaudio2 libsndfile1 \
        v4l-utils i2c-tools
    # The camera stays with the system's own Python; modules/camera reaches it through capture_bridge.py
    if is_pi; then
        sudo apt-get install -y python3-picamera2 python3-opencv imx500-all rpicam-apps
    fi
}

connections() {
    echo "[2/6] Işık, ekran ve ses bağlantıları, izinler..."
    local group
    for group in audio video gpio i2c spi dialout; do
        if getent group "$group" >/dev/null; then sudo usermod -aG "$group" "$(id -un)"; fi
    done
    if ! is_pi; then echo "Raspberry Pi değil, bağlantılar atlandı."; return; fi
    sudo raspi-config nonint do_spi 0   # lights (NeoPixel, GPIO 10)
    sudo raspi-config nonint do_i2c 0   # face (OLED, GPIO 2 and 3)
    sudo python3 scripts/setup/pi_sound_card.py
}

python_311() {
    # openWakeWord needs tflite-runtime on Linux, and that exists for the Pi only up to Python 3.11
    export PATH="$HOME/.local/bin:$PATH"
    if [[ -d .venv ]] || command -v uv >/dev/null || python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))'; then
        return
    fi
    echo "Sistemde $(python3 --version) var, robot 3.11 ister; onu getiren uv kuruluyor..."
    python3 -m venv "$HOME/.local/share/sentrybot-uv"
    "$HOME/.local/share/sentrybot-uv/bin/pip" install --quiet uv
    mkdir -p "$HOME/.local/bin"
    ln -sf "$HOME/.local/share/sentrybot-uv/bin/uv" "$HOME/.local/bin/uv"
}

python_packages() {
    echo "[3/6] Python paketleri..."
    python_311
    # One list per module (modules/**/requirements.txt), the same one the PC and CI use. No torch:
    # nothing on the robot needs it, and it would fill the memory of a 4 GB Pi.
    bash scripts/install_all_requirements.sh --profile pi
}

model() {  # name, script, options: one that fails to download does not stop the rest
    local name="$1"; shift
    .venv/bin/python "$@" "${INSECURE[@]}" || echo "UYARI: $name indirilemedi, kurulumu sonra yeniden çalıştır."
}

models() {
    echo "[4/6] Sesler, konuşma tanıma ve cümle anlamı..."
    model "Türkçe ses" scripts/setup/install_piper_models.py --turkish
    model "İngilizce ses" scripts/setup/install_piper_models.py --glados
    model "EMA sesi" scripts/setup/install_ema_model.py
    model "Konuşma tanıma" scripts/setup/install_stt_model.py
    model "Cümle anlamı" scripts/setup/install_sentence_model.py
}

sound_default() {
    echo "[5/6] Varsayılan ses aygıtı..."
    if [[ -e ~/.asoundrc ]]; then echo "~/.asoundrc zaten var, değişmedi."; return; fi
    printf '%s\n' \
        'pcm.!default { type asym; playback.pcm "plughw:0,0"; capture.pcm "plughw:0,0" }' \
        'ctl.!default { type hw; card 0 }' > ~/.asoundrc
}

[[ -n "$SKIP_SYSTEM" ]] || { system_packages; connections; }
python_packages
[[ -n "$SKIP_MODELS" ]] || models
if is_pi; then sound_default; fi

echo "[6/6] Eksik var mı?"
.venv/bin/python tools/pi_runtime_readiness.py || true
cat <<'EOF'

Kurulum bitti. Sırayla:
  1. sudo reboot                               ışık, ekran, ses ve izinler o zaman açılır
  2. .venv/bin/python sentrybot.py             robotu dene
  3. sudo bash tools/pi_systemd_install.sh     Pi açılınca kendisi başlasın
EOF
