"""Lazy skill exports.

Optional desktop integrations are imported only when requested.  This keeps the
core, agenda and memory usable on platforms that do not provide desktop packages.
"""

from importlib import import_module


_EXPORTS = {
    "battery_check": ("battery", "battery_check"),
    "get_battery": ("battery", "get_battery"),
    "has_battery": ("battery", "has_battery"),
    "speak": ("tts", "speak"),
    "audio_queue": ("tts", "audio_queue"),
    "listen": ("stt", "listen"),
    "listen_for_command": ("stt", "listen_for_command"),
    "MicrophoneError": ("stt", "MicrophoneError"),
    "WakeWordConfigurationError": ("stt", "WakeWordConfigurationError"),
    "open_program": ("program", "open_program"),
    "open_steam_game": ("program", "open_steam_game"),
    "search_web": ("web", "search_web"),
    "poweroff": ("poweroff", "poweroff"),
    "reboot": ("poweroff", "reboot"),
    "calcular": ("calculator", "calcular"),
    "ocr": ("tela", "ocr"),
    "analyze_screen": ("tela", "analyze_screen"),
    "facial_check": ("facial_check", "facial_check"),
    "has_camera": ("facial_check", "has_camera"),
    "set_facial_check_enabled": ("facial_check", "set_facial_check_enabled"),
    "get_temperature": ("temperature", "get_temperature"),
    "complete_reminder": ("agenda", "complete_reminder"),
    "create_reminder": ("agenda", "create_reminder"),
    "due_reminders": ("agenda", "due_reminders"),
    "list_pending_reminders": ("agenda", "list_pending_reminders"),
    "list_today_reminders": ("agenda", "list_today_reminders"),
    "mark_reminder_notified": ("agenda", "mark_reminder_notified"),
    "monitor_reminders": ("agenda", "monitor_reminders"),
    "volume_now": ("volume", "volume_now"),
    "volume_up": ("volume", "volume_up"),
    "volume_down": ("volume", "volume_down"),
    "mute": ("volume", "mute"),
    "pausar_temporario": ("media", "pausar_temporario"),
    "retomar_temporario": ("media", "retomar_temporario"),
    "proxima_media": ("media", "proxima_media"),
    "anterior_media": ("media", "anterior_media"),
    "media_status": ("media", "media_status"),
    "media_play": ("media", "media_play"),
    "media_pause": ("media", "media_pause"),
    "media_resume": ("media", "media_resume"),
    "media_next": ("media", "media_next"),
    "media_previous": ("media", "media_previous"),
    "WhatsAppError": ("whatsapp", "WhatsAppError"),
    "add_contact": ("whatsapp", "add_contact"),
    "remove_contact": ("whatsapp", "remove_contact"),
    "resolve_contact": ("whatsapp", "resolve_contact"),
    "prepare_whatsapp_message": ("whatsapp", "prepare_whatsapp_message"),
    "open_whatsapp_url": ("whatsapp", "open_whatsapp_url"),
    "send_whatsapp_prepared": ("whatsapp", "send_whatsapp_prepared"),
    "whatsapp_status": ("whatsapp", "whatsapp_status"),
    "check_attention": ("attention", "check_attention"),
    "check_night_attention": ("attention", "check_night_attention"),
    "check_uptime_attention": ("attention", "check_uptime_attention"),
    "get_attention_state": ("attention", "get_attention_state"),
    "monitor_attention": ("attention", "monitor_attention"),
    "register_interaction": ("attention", "register_interaction"),
    "monitor_mouse_activity": ("mouse_activity", "monitor_mouse_activity"),
    "mouse_active_within": ("mouse_activity", "mouse_active_within"),
    "monitor_spelling": ("spelling", "monitor_spelling"),
    "initialize_application_index": ("application_index", "initialize_application_index"),
    "stop_application_index": ("application_index", "stop_application_index"),
    "cpu_info": ("system", "cpu_info"),
    "cpu_check": ("system", "cpu_check"),
    "cpu_percent": ("system", "cpu_percent"),
    "get_uptime_seconds": ("system", "get_uptime_seconds"),
    "ram_info": ("system", "ram_info"),
    "disk_info": ("system", "disk_info"),
    "temperatures": ("system", "temperatures"),
    "uptime_info": ("system", "uptime_info"),
    "get_time": ("time", "get_time"),
}


def __getattr__(name):
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(name)
    module_name, attribute = target
    module = import_module(f"{__name__}.{module_name}")
    value = getattr(module, attribute)
    globals()[name] = value
    return value
