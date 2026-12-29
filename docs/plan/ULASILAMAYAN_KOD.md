# Ulaşılamayan kod (2026-12-26)

Yazılmış ama robotun hiçbir zaman çalıştırmadığı kod. Faz 4'ün son maddesi: "Ulaşılamayan kod listelenip onayla silinir."

## Silinenler (onaylandı)

- Kimsenin çağırmadığı, testi de olmayan 85 parça ve yalnız onlara hizmet eden 4 yardımcı: 694 satır.
- `modules/autonomy/config/config.yml` içinde hiçbir kodun okumadığı ayarlar: `behaviors.idle`, `behaviors.idle_tree` (dosyası `idle_behaviors.yml` ile birlikte), `curiosity.face_tracking`, `curiosity.sound_reaction`, `sleep.wake_up_action`, `mood.max_happiness`, `mood.max_energy`, `companion.voice_ai_tools`, `proactive.policy`, `pi_hardware_runtime.esp_health_timeout_s` ve hiç başlatılmayan `vision_greeting_owner` sahnesi.

- Faz 6B ile (2026-12-26): kamera modülünün yerini tek merkeze bırakan 7 dosyası; liste [planda](MODUL_TARAMASI_VE_PLAN.md#faz-6-ve-6b-sonucu-2026-12-26).
- Terminal konsolu yenilenince (2026-12-27) `modules/runtime_console` içinde kullanılmayan 20 dosya: `sentrybot.tcss`, `panels.py`, `renderer.py`; `widgets/` altında `tab_main`, `tab_logs`, `tab_telemetry`, `tab_controls`, `modal_theme`, `modal_sysinfo`; `services/` altında `input_handler`, `robot_process`, `models`, `screen_renderers`, `body_cards` ve `tab_renderers/`. Ardından onların ortak yardımcıları `console_types`, `console_formatting`, `console_helpers`, `console_constants` (981 satır). Yalnız bunları deneyen testler de gitti.

## Duranlar: robot çalıştırmıyor, karar bekliyor

77 parça, 1307 satır. Yarım kalmış özellikler ("Gözlüğüm nerede?" 2026-12-26'da bağlandı, planın 16. bölümü; eski `locate_object` silindi):

| Özellik | Kod |
|---|---|
| Uyurken hafızasını toparlama, önemsizi unutma, yedek alma | `SleepConsolidator` |
| Hafızayı buluta yedekleme | `CloudBackupSync` |
| Yüz, ses ve hareketten hangisine bakacağını seçme | `SaliencyMapEngine` |

Öteki satırların çoğu yalnız testlerin kullandığı küçük yardımcılar:

| Dosya | Satır | İşlevler |
|---|---|---|
| `modules/cognitive_memory/services/sleep_consolidator.py` | 149 | `SleepConsolidator` |
| `modules/autonomy/services/cloud_backup_sync.py` | 140 | `CloudBackupSync` |
| `modules/system_control/diagnostics/services/selftest.py` | 94 | `clear_heal_state`, `run_http_checks` |
| `modules/mcp_client/xMcpClientService.py` | 88 | `select_relevant_tools` |
| `modules/autonomy/services/saliency_map.py` | 85 | `SaliencyMapEngine` |
| `modules/voice/speech/services/stt_language.py` | 80 | `resolve_stt_text_and_language` |
| `modules/autonomy/services/system1_reflex.py` | 60 | `get_thinking_body_pose`, `should_emit_verbal_filler`, `get_verbal_filler` |
| `modules/autonomy/services/scene_register.py` | 50 | `update_motion_energy`, `is_region_clear`, `get_scene_state` |
| `modules/common/service_base.py` | 44 | `create_background_task`, `cancel_background_tasks` |
| `modules/autonomy/services/client_parts/client_lights.py` | 39 | `async_express_emotion`, `async_emote_neopixel`, `async_set_neopixel` |
| `modules/autonomy/services/client.py` | 37 | `submit_background`, `async_wake`, `async_sleep`, `async_set_operational_mode`, `async_queue_action`, `async_push_interaction_event`, `async_close` |
| `modules/autonomy/services/client_parts/client_vision.py` | 31 | `async_focus_person`, `async_remember_person`, `async_get_vision` |
| `modules/agent_core/services/speech_arbiter.py` | 30 | `enqueue_safety`, `clear_queue`, `_pop_next` |
| `modules/voice/speech/services/audio_capture.py` | 29 | `merge_config` |
| `modules/autonomy/services/client_parts/client_hardware.py` | 26 | `set_laser`, `drive_robot`, `async_look_around`, `async_animate` |
| `modules/cognitive_memory/repositories/world_memory.py` | 26 | `record_observation` |
| `modules/autonomy/services/client_parts/client_speech.py` | 25 | `async_speak`, `async_chat` |
| `modules/common/health.py` | 21 | `add_check`, `get_health_response` |
| `modules/arduino_serial/transports/firmware_helpers.py` | 20 | `liveliness_start`, `liveliness_stop` |
| `modules/vlm_bridge/services/visual_context.py` | 20 | `get_system1_context` |
| `modules/expression/animate/xAnimateService.py` | 17 | `step_idle` |
| `modules/expression/interactions/services/engine.py` | 17 | `trigger_effect` |
| `modules/cognitive_memory/services/chat_rag.py` | 14 | `day_summaries` |
| `modules/agent_core/services/runtime/runtime.py` | 13 | `create_simple_plan` |
| `modules/visual_output/neopixel/services/runner.py` | 13 | `emote_sequence` |
| `modules/gateway/services/bootstrap_config.py` | 12 | `invalidate_agent_cfg_cache` |
| `modules/agent_core/services/action_arbiter.py` | 11 | `cancel_by_source` |
| `modules/autonomy/services/vision_context_bridge.py` | 11 | `build_vision_context` |
| `modules/autonomy/services/mood.py` | 10 | `get_risk_and_safety` |
| `modules/common/event_bus.py` | 10 | `get_robot_event_bus`, `reset_robot_event_bus` |
| `modules/agent_core/services/tool_execution_arbiter.py` | 8 | `is_group_busy` |
| `modules/cognitive_memory/repositories/rituals.py` | 7 | `list_for_day` |
| `modules/arduino_serial/contract.py` | 6 | `build_menu_act_cmd`, `build_settings_set_cmd` |
| `modules/visual_output/oled_faces/services/eyes/engine.py` | 6 | `set_gaze` |
| `modules/arduino_serial/services/safety_watchdog.py` | 5 | `set_motion_state` |
| `modules/runtime_console/themes.py` | 5 | `get_theme_names`, `get_theme` |
| `modules/camera/device_manager.py` | 4 | `has_reference` |
| `modules/common/vision_availability.py` | 4 | `clear_vision_cache` |
| `modules/system_control/config_center/services/runtime_registry.py` | 4 | `get_value` |
| `modules/agent_core/services/world_state.py` | 3 | `set_action_feedback` |
| `modules/arduino_serial/transports/esp_transport.py` | 3 | `_esp_is_paused` |
| `modules/autonomy/services/brain.py` | 3 | `observe_manual_action` |
| `modules/autonomy/services/pet_companion_core.py` | 3 | `decide_pet_companion_behavior` |
| `modules/runtime_console/services/system_info_hardware.py` | 3 | `get_gpu_info` |
| `modules/vlm_bridge/services/processor_identity.py` | 3 | `_detect_face_boxes` |
| `modules/voice/speak/xSpeakService.py` | 3 | `set_stream_max_chunk_chars` |
| `modules/agent_core/services/progress.py` | 2 | `supported_progress_languages` |
| `modules/arduino_serial/services/driver.py` | 2 | `set_head` |
| `modules/autonomy/services/needs_engine.py` | 2 | `observe_interaction` |

## Ayarla kapalı olanlar (kalıyor)

- Beynin LLM'e "şimdi ne yapayım" diye sorması: `agentic.enabled: false`
- Duyulan sesi LLM'e yorumlatmak: `behaviors.curiosity.sound_llm_enabled: false`
- Kamera modülünün kendi selamı ve uyarısı: `vision.speaks_itself: false`
