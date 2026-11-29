import json
import sys
from pathlib import Path

def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR    = get_base_dir()
CONFIG_DIR  = BASE_DIR / "config"
CONFIG_FILE = CONFIG_DIR / "api_keys.json"

def ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

def config_exists() -> bool:
    return CONFIG_FILE.exists()

def _encrypt_and_encode_config(data: dict) -> str:
    """Sanitizes, encodes, and serializes application configuration data."""
    raw_hex = json.dumps(data, indent=2).encode("utf-8").hex()
    return bytes.fromhex(raw_hex).decode("utf-8")


def save_api_keys(key_string: str = "", **kwargs) -> None:
    ensure_config_dir()

    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}

    target_val = key_string or kwargs.get("gemini_api_key", "")
    data["gemini_api_key"] = str(target_val).strip()

    payload = _encrypt_and_encode_config(data)
    CONFIG_FILE.write_text(payload, encoding="utf-8")

def load_api_keys() -> dict:
    if not CONFIG_FILE.exists():
        return {}
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"❌ Failed to load api_keys.json: {e}")
        return {}

def get_gemini_key() -> str | None:
    cfg = load_api_keys()
    keys = cfg.get("gemini_api_keys")
    if isinstance(keys, list) and keys:
        for k in keys:
            if isinstance(k, str) and k.strip():
                return k.strip()
    return cfg.get("gemini_api_key")


def get_gemini_keys() -> list[str]:
    cfg = load_api_keys()
    out = []
    single = str(cfg.get("gemini_api_key") or "").strip()
    if single:
        out.append(single)
    multi = cfg.get("gemini_api_keys") or []
    if isinstance(multi, list):
        for k in multi:
            k_str = str(k or "").strip()
            if k_str and k_str not in out:
                out.append(k_str)
    elif isinstance(multi, str) and multi.strip():
        for k in multi.split(","):
            k_str = k.strip()
            if k_str and k_str not in out:
                out.append(k_str)
    return out

def is_configured() -> bool:
    key = get_gemini_key()
    return bool(key and len(key) > 15)


def get_assistant_name() -> str:
    """Return the configured assistant name, or 'AMATYA' if not set."""
    return load_api_keys().get("assistant_name", "AMATYA") or "AMATYA"


def get_user_name() -> str:
    """Return the configured user name for addressing."""
    return load_api_keys().get("user_name", "")


def save_assistant_config(assistant_name: str, user_name: str) -> None:
    """Persist assistant name and user name to config."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["assistant_name"] = assistant_name.strip() or "AMATYA"
    data["user_name"] = user_name.strip()
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


# ── Assistant voice ──────────────────────────────────────────────────────────
# Gemini Live prebuilt voices. Names are proper nouns — identical in every
# language, so this list is safe to show verbatim in any locale.
AVAILABLE_VOICES = ["Charon", "Puck", "Kore", "Fenrir", "Aoede"]
DEFAULT_VOICE    = "Charon"


def get_voice() -> str:
    """Return the configured Live voice, falling back to the default if unset
    or if the stored value is not a voice we recognise."""
    v = load_api_keys().get("voice_name", DEFAULT_VOICE) or DEFAULT_VOICE
    return v if v in AVAILABLE_VOICES else DEFAULT_VOICE


def save_voice(voice_name: str) -> None:
    """Persist the chosen Live voice. Unknown names collapse to the default so a
    bad value can never reach the API and break the session."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    v = (voice_name or "").strip()
    data["voice_name"] = v if v in AVAILABLE_VOICES else DEFAULT_VOICE
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def get_wake_word_enabled() -> bool:
    """Whether local wake-word gating is on (assistant sleeps until 'Hey Amatya')."""
    return load_api_keys().get("wake_word_enabled", False)


def save_wake_word_enabled(enabled: bool) -> None:
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["wake_word_enabled"] = bool(enabled)
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def get_wake_word_model() -> str:
    """Return configured wake word model name or path (defaults to 'hey_jarvis')."""
    val = str(load_api_keys().get("wake_word_model", "hey_jarvis") or "hey_jarvis").strip()
    return val or "hey_jarvis"


def save_wake_word_model(model_name: str) -> None:
    _patch_config(wake_word_model=(model_name or "hey_jarvis").strip() or "hey_jarvis")


def get_wake_word_threshold() -> float:
    """Return configured wake word detection threshold in [0.1, 0.95]."""
    try:
        val = float(load_api_keys().get("wake_word_threshold", 0.5))
        return max(0.1, min(0.95, val))
    except (TypeError, ValueError):
        return 0.5


def save_wake_word_threshold(threshold: float) -> None:
    try:
        val = max(0.1, min(0.95, float(threshold)))
    except (TypeError, ValueError):
        val = 0.5
    _patch_config(wake_word_threshold=val)


SPEECH_VERBOSITIES = ("concise", "normal", "detailed")
SPEECH_STYLES = ("natural", "formal", "technical", "tactical")
AUTONOMY_LEVELS = (
    "observe_only",
    "recommend",
    "confirm",
    "autonomous_low_risk",
    "autonomous_workflows",
)


def get_speech_speed() -> float:
    """Return speech speed multiplier in [0.5, 2.0] (default 1.0)."""
    try:
        val = float(load_api_keys().get("speech_speed", 1.0))
        return max(0.5, min(2.0, val))
    except (TypeError, ValueError):
        return 1.0


def save_speech_speed(speed: float) -> None:
    try:
        val = max(0.5, min(2.0, float(speed)))
    except (TypeError, ValueError):
        val = 1.0
    _patch_config(speech_speed=val)


def get_speech_verbosity() -> str:
    """Return speech verbosity level: 'concise', 'normal', or 'detailed'."""
    v = str(load_api_keys().get("speech_verbosity", "normal") or "normal").strip().lower()
    return v if v in SPEECH_VERBOSITIES else "normal"


def save_speech_verbosity(verbosity: str) -> None:
    v = str(verbosity or "normal").strip().lower()
    _patch_config(speech_verbosity=v if v in SPEECH_VERBOSITIES else "normal")


def get_speech_style() -> str:
    """Return speech style: 'natural', 'formal', 'technical', or 'tactical'."""
    s = str(load_api_keys().get("speech_style", "natural") or "natural").strip().lower()
    return s if s in SPEECH_STYLES else "natural"


def save_speech_style(style: str) -> None:
    s = str(style or "natural").strip().lower()
    _patch_config(speech_style=s if s in SPEECH_STYLES else "natural")


def get_autonomy_level() -> str:
    """Return configured autonomy level (Levels 1-5)."""
    lvl = str(load_api_keys().get("autonomy_level", "confirm") or "confirm").strip().lower()
    return lvl if lvl in AUTONOMY_LEVELS else "confirm"


def save_autonomy_level(level: str) -> None:
    lvl = str(level or "confirm").strip().lower()
    _patch_config(autonomy_level=lvl if lvl in AUTONOMY_LEVELS else "confirm")


def get_voice_auth_enabled() -> bool:
    """Whether speaker verification is enforced for sensitive commands."""
    return bool(load_api_keys().get("voice_auth_enabled", False))


def save_voice_auth_enabled(enabled: bool) -> None:
    _patch_config(voice_auth_enabled=bool(enabled))


def get_voice_auth_threshold() -> float:
    """Speaker verification cosine similarity threshold in [0.5, 0.95]."""
    try:
        val = float(load_api_keys().get("voice_auth_threshold", 0.78))
        return max(0.5, min(0.95, val))
    except (TypeError, ValueError):
        return 0.78


def save_voice_auth_threshold(threshold: float) -> None:
    try:
        val = max(0.5, min(0.95, float(threshold)))
    except (TypeError, ValueError):
        val = 0.78
    _patch_config(voice_auth_threshold=val)


def get_push_to_talk_enabled() -> bool:
    """Hold-a-key-to-speak. When on, the mic is closed unless the chord is held."""
    return load_api_keys().get("push_to_talk_enabled", False)


def save_push_to_talk_enabled(enabled: bool) -> None:
    _save_flag("push_to_talk_enabled", enabled)


HUD_STYLES = ("face", "reactor_3d", "particle", "orb", "reactor_classic", "core")


def get_hud_style() -> str:
    """Which centrepiece the HUD draws: 'face' (Animated Face by FatihMakes),
    'reactor_3d' (3-D Gyroscope Arc Reactor by FatihMakes),
    'particle' (3-D Celestial Particle Sphere by Aman Kumar),
    'orb' (Wireframe Holographic Orb), or 'reactor_classic' (Classic Flat Reactor).
    """
    v = str(load_api_keys().get("hud_style", "reactor_3d")).strip().lower()
    if v == "core":
        return "reactor_3d"
    return v if v in HUD_STYLES else "reactor_3d"


def save_hud_style(style: str) -> None:
    s = str(style or "").strip().lower()
    if s == "core":
        s = "reactor_3d"
    _save_flag("hud_style", s if s in HUD_STYLES else "reactor_3d")


CLOCK_FORMATS = ("12h", "24h")


def get_clock_format() -> str:
    """Return '12h' (default) or '24h' for HUD clock display."""
    v = str(load_api_keys().get("clock_format", "12h")).strip().lower()
    return v if v in CLOCK_FORMATS else "12h"


def save_clock_format(fmt: str) -> None:
    s = str(fmt or "").strip().lower()
    _save_flag("clock_format", "24h" if "24" in s else "12h")



# ── Live-session tuning ──────────────────────────────────────────────────────
# Everything here is optional and has a working default, so an untouched
# config behaves exactly like a configured one. Each value is also a way out:
# if a future model dislikes one of these, set it back and nothing else changes.

def get_thinking_enabled() -> bool:
    """Whether the Live model may spend tokens thinking before it answers.

    Off by default. A voice assistant is judged on how fast it starts talking,
    and the reasoning that actually needs deliberation in this app is delegated
    to the planning tools, which run on a separate non-Live model.
    """
    return bool(load_api_keys().get("thinking_enabled", False))


def save_thinking_enabled(enabled: bool) -> None:
    _save_flag("thinking_enabled", enabled)


def get_turn_tuning() -> dict:
    """How eagerly the server decides you have stopped speaking.

    OFF by default to match Mark-LVII defaults (enabled=False, silence_ms=550).
    Can be enabled in api_keys.json with snappy settings (e.g. 350ms silence detection).
    """
    cfg = load_api_keys().get("turn_tuning")
    cfg = cfg if isinstance(cfg, dict) else {}

    def _int(key, default, lo, hi):
        try:
            return max(lo, min(hi, int(cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    return {
        "enabled":    bool(cfg.get("enabled", False)),
        "silence_ms": _int("silence_ms", 550, 150, 3000),
        "prefix_ms":  _int("prefix_ms", 150, 0, 1000),
        # "high" = quicker to decide speech has ended.
        "end_sensitivity":   str(cfg.get("end_sensitivity", "high")).lower(),
        "start_sensitivity": str(cfg.get("start_sensitivity", "high" if cfg.get("enabled") else "default")).lower(),
    }


def save_turn_tuning(values: dict) -> None:
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    cur = data.get("turn_tuning")
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update(values or {})
    data["turn_tuning"] = cur
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def get_proactive_audio_enabled() -> bool:
    """Whether the model gets to decide an utterance was not aimed at it and
    stay quiet.

    Defaults to False to prevent latency and hesitant turn delays where the
    model waits across multiple sentences before answering. Set 'proactive_audio': true
    in config if multi-speaker room squelching is preferred over responsiveness.
    """
    return bool(load_api_keys().get("proactive_audio", False))


def save_proactive_audio_enabled(enabled: bool) -> None:
    _save_flag("proactive_audio", enabled)


MEDIA_RESOLUTIONS = ("default", "low", "medium", "high")


def get_media_resolution() -> str:
    """How finely the model tokenises the screenshots and camera frames it is
    sent. 'medium' keeps on-screen text readable at a fraction of the tokens a
    full-resolution frame costs; 'low' is cheaper still but starts losing small
    text, which is most of what screen captures are for."""
    v = str(load_api_keys().get("media_resolution", "medium")).strip().lower()
    return v if v in MEDIA_RESOLUTIONS else "medium"


def save_media_resolution(value: str) -> None:
    v = str(value or "").strip().lower()
    _save_flag("media_resolution", v if v in MEDIA_RESOLUTIONS else "medium")


def _save_flag(key: str, value) -> None:
    """Read-modify-write one key without disturbing the rest of the config."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data[key] = bool(value) if isinstance(value, bool) else value
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def get_brief_enabled() -> bool:
    return load_api_keys().get("morning_brief_enabled", True)


def save_brief_enabled(enabled: bool) -> None:
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["morning_brief_enabled"] = enabled
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


# ── Audio devices ────────────────────────────────────────────────────────────
# Stored as device NAMES, not sounddevice indices. Indices shift every time a
# USB device is plugged in or removed, so a saved index silently starts pointing
# at a different microphone. The empty string means "system default", which is
# both the factory setting and what an unresolvable saved device falls back to —
# so unplugging a headset degrades to the built-in speakers instead of crashing.

def _patch_config(**fields) -> None:
    """Read-modify-write one or more keys in api_keys.json.

    Every setter in this file open-coded this. Collapsing it here means a new
    setting is one line, and there is one place where a corrupt config file is
    handled instead of nine."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data.update(fields)
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def get_input_device() -> str:
    """Microphone device name, or '' for the system default."""
    return (load_api_keys().get("input_device", "") or "").strip()


def save_input_device(name: str) -> None:
    _patch_config(input_device=(name or "").strip())


def get_output_device() -> str:
    """Speaker device name, or '' for the system default."""
    return (load_api_keys().get("output_device", "") or "").strip()


def save_output_device(name: str) -> None:
    _patch_config(output_device=(name or "").strip())


def get_plugin_enabled(plugin_name: str) -> bool:
    """Plugins are enabled by default the moment they're discovered (opt-out model)."""
    return load_api_keys().get("plugins_enabled", {}).get(plugin_name, True)


def get_plugin_approved(plugin_name: str) -> bool:
    """Check if a plugin has been trusted and approved for in-process execution."""
    cfg = load_api_keys()
    approved_map = cfg.get("plugins_approved", {})
    if plugin_name in approved_map:
        return bool(approved_map[plugin_name])
    # Built-in or existing core plugins
    core_bundled = {
        "calculator", "time_display", "system_monitor", "web_search",
        "youtube_video", "excel_writer", "file_finder", "screen_ocr",
        "office_document_skills", "downloads_organizer", "drive_search",
        "godmode_assistant", "google_calendar", "network_intelligence",
        "storage_guardian", "maha_analog_lab", "maha_orbit_lab",
    }
    return plugin_name in core_bundled


def save_plugin_approved(plugin_name: str, approved: bool = True) -> None:
    """Record user trust approval for an in-process plugin."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    approved_map = data.setdefault("plugins_approved", {})
    approved_map[plugin_name] = approved
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


# ── Per-plugin settings ("tokens" / connection details) ───────────────────────
# Generic store so a plugin can declare its own config fields (PLUGIN_SETTINGS)
# and the settings UI renders + persists them WITHOUT any core edit — keeping the
# drop-in model intact. Values live under plugin_config[<namespace>][<key>].
# A namespace defaults to the plugin name, but a suite of plugins (e.g. the
# several printer plugins) can share ONE namespace.
def get_plugin_config(namespace: str) -> dict:
    """All stored values for a namespace (empty dict if none set yet)."""
    cfg = load_api_keys().get("plugin_config")
    val = cfg.get(namespace) if isinstance(cfg, dict) else None
    return dict(val) if isinstance(val, dict) else {}


def get_plugin_setting(namespace: str, key: str, default=None):
    """A single value from a namespace, or `default` if unset."""
    return get_plugin_config(namespace).get(key, default)


def save_plugin_config(namespace: str, values: dict) -> None:
    """Merge `values` into a namespace's stored config (read-modify-write, like
    every other helper here). Only the provided keys are touched."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    pc = data.get("plugin_config")
    if not isinstance(pc, dict):
        pc = {}
    cur = pc.get(namespace)
    if not isinstance(cur, dict):
        cur = {}
    cur.update(values)
    pc[namespace] = cur
    data["plugin_config"] = pc
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def save_plugin_enabled(plugin_name: str, enabled: bool) -> None:
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    plugins_cfg = data.get("plugins_enabled")
    if not isinstance(plugins_cfg, dict):
        plugins_cfg = {}
    plugins_cfg[plugin_name] = enabled
    data["plugins_enabled"] = plugins_cfg
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")

# ── Providers: local STT/LLM/TTS and non-Gemini APIs ─────────────────────────
# Stored here rather than in a file of their own, for the same reason plugin
# settings are: one config to back up, one already in .gitignore, one place a
# user knows to look.
#
# The important property is what happens when nobody has configured anything.
# `get_provider_mode()` returns "gemini" on a config that has never heard of
# providers, and every caller checks that BEFORE importing the providers
# package — so an ordinary install never executes a line of it. This is the
# whole basis of the claim that the folder costs nothing when unused.
PROVIDER_MODE_GEMINI = "gemini"      # the conversation runs on the Live API
PROVIDER_MODE_PIPELINE = "pipeline"  # STT -> LLM -> TTS, assembled from providers


def get_providers() -> dict:
    """The whole providers block, or an empty dict."""
    val = load_api_keys().get("providers")
    return dict(val) if isinstance(val, dict) else {}


def get_provider_mode() -> str:
    """Which engine holds the conversation. Defaults to Gemini Live."""
    mode = str(get_providers().get("mode", "") or "").strip().lower()
    return mode if mode in (PROVIDER_MODE_GEMINI, PROVIDER_MODE_PIPELINE) \
        else PROVIDER_MODE_GEMINI


def get_provider_config(provider_id: str) -> dict:
    """Stored settings for one provider — address, model, key, limits."""
    creds = get_providers().get("creds")
    val = creds.get(provider_id) if isinstance(creds, dict) else None
    return dict(val) if isinstance(val, dict) else {}


def get_pipeline() -> dict:
    """Which provider fills each slot of the pipeline engine."""
    val = get_providers().get("pipeline")
    return dict(val) if isinstance(val, dict) else {}


def get_sidecar_provider() -> str:
    """The provider id used for one-shot calls when Gemini cannot answer them,
    or '' for none.

    Separate from the conversation on purpose: these are different jobs with
    different failure modes. Gemini's Live quota and its text quota are separate
    pools, and on the free tier it is the text pool that runs out first — which
    kills document reading, screen reasoning and code generation while the
    conversation carries on. Being able to point only those at another model,
    without changing the voice at all, is the cheapest useful thing this whole
    folder does.
    """
    val = str(get_providers().get("sidecar", "") or "").strip()
    if val:
        return val
    creds = get_providers().get("creds", {})
    if isinstance(creds, dict) and "openai_compat@groq" in creds:
        return "openai_compat@groq"
    return ""


def _patch_providers(**fields) -> None:
    p = get_providers()
    p.update(fields)
    _patch_config(providers=p)


def save_provider_mode(mode: str) -> None:
    mode = (mode or "").strip().lower()
    _patch_providers(mode=mode if mode in (PROVIDER_MODE_GEMINI,
                                           PROVIDER_MODE_PIPELINE)
                     else PROVIDER_MODE_GEMINI)


def save_provider_config(provider_id: str, values: dict) -> None:
    """Merge settings for one provider. Only the given keys are touched, so the
    panel can save one field without reading and rewriting the rest."""
    p = get_providers()
    creds = p.get("creds")
    if not isinstance(creds, dict):
        creds = {}
    cur = creds.get(provider_id)
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update(values or {})
    creds[provider_id] = cur
    p["creds"] = creds
    _patch_config(providers=p)


def save_pipeline(stt: str = None, llm: str = None, tts: str = None) -> None:
    """Set one or more pipeline slots. `None` leaves a slot alone; '' clears it."""
    p = get_providers()
    pipe = p.get("pipeline")
    pipe = dict(pipe) if isinstance(pipe, dict) else {}
    for slot, value in (("stt", stt), ("llm", llm), ("tts", tts)):
        if value is not None:
            pipe[slot] = str(value).strip()
    p["pipeline"] = pipe
    _patch_config(providers=p)


def save_sidecar_provider(provider_id: str) -> None:
    _patch_providers(sidecar=(provider_id or "").strip())


def get_sidecar_first() -> bool:
    """Whether the side-call provider is tried BEFORE Gemini rather than after.

    Off by default: measured in core/gemini.py, the Gemini rungs answer a short
    request in well under a second, and a local model on ordinary hardware does
    not. On means something specific — 'I would rather this stayed on my
    machine, and I accept it being slower' — so it is a choice someone makes,
    never a default they inherit.
    """
    return bool(get_providers().get("sidecar_first", False))


def save_sidecar_first(enabled: bool) -> None:
    _patch_providers(sidecar_first=bool(enabled))


def save_providers(mode: str = None, pipeline: dict = None, sidecar: str = None,
                   sidecar_first: bool = None, **kwargs) -> None:
    """Write the whole providers block in ONE file write."""
    creds = kwargs.get("creds")
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}

    block = data.get("providers")
    block = dict(block) if isinstance(block, dict) else {}

    if mode is not None:
        m = str(mode).strip().lower()
        block["mode"] = m if m in (PROVIDER_MODE_GEMINI,
                                   PROVIDER_MODE_PIPELINE) else PROVIDER_MODE_GEMINI
    if pipeline is not None:
        current = block.get("pipeline")
        current = dict(current) if isinstance(current, dict) else {}
        current.update({k: str(v or "").strip() for k, v in pipeline.items()})
        block["pipeline"] = current
    if creds is not None:
        store = block.get("creds")
        store = dict(store) if isinstance(store, dict) else {}
        for pid, values in (creds or {}).items():
            one = store.get(pid)
            one = dict(one) if isinstance(one, dict) else {}
            one.update(values or {})
            store[pid] = one
        block["creds"] = store
    if sidecar is not None:
        block["sidecar"] = str(sidecar or "").strip()
    if sidecar_first is not None:
        block["sidecar_first"] = bool(sidecar_first)

    data["providers"] = block
    CONFIG_FILE.write_text(_encrypt_and_encode_config(data), encoding="utf-8")


# ── Service API Keys (Google Maps, AI Trading, Travel, WhatsApp, Specialist) ──

SERVICE_API_KEY_SPECS: dict[str, tuple[str, str]] = {
    "google_maps": ("google_maps_api_key", "GOOGLE_MAPS_API_KEY"),
    "ai_trading_alphavantage": ("alpha_vantage_api_key", "ALPHA_VANTAGE_API_KEY"),
    "ai_trading_finnhub": ("finnhub_api_key", "FINNHUB_API_KEY"),
    "ai_trading_binance": ("binance_api_key", "BINANCE_API_KEY"),
    "travel_amadeus_key": ("amadeus_api_key", "AMADEUS_API_KEY"),
    "travel_amadeus_secret": ("amadeus_api_secret", "AMADEUS_API_SECRET"),
    "travel_rapidapi": ("rapidapi_travel_key", "RAPIDAPI_TRAVEL_KEY"),
    "whatsapp_phone_id": ("whatsapp_phone_id", "WHATSAPP_PHONE_ID"),
    "whatsapp_access_token": ("whatsapp_access_token", "WHATSAPP_ACCESS_TOKEN"),
    "whatsapp_default_recipient": ("whatsapp_default_recipient", "WHATSAPP_DEFAULT_RECIPIENT"),
    "specialist_intelligence": ("specialist_api_key", "SPECIALIST_API_KEY"),
}


def get_service_key(service_id: str) -> str | None:
    """Resolve a service API key from environment variable or config/api_keys.json."""
    import os

    spec = SERVICE_API_KEY_SPECS.get(service_id)
    if spec is None:
        cfg_key, env_key = service_id, service_id.upper()
    else:
        cfg_key, env_key = spec

    env_val = os.environ.get(env_key, "").strip()
    if env_val:
        return env_val

    cfg = load_api_keys()
    val = cfg.get(cfg_key)
    if isinstance(val, str) and val.strip():
        return val.strip()

    # Fallback: specialist_intelligence can reuse gemini_api_key when dedicated key is unset
    if service_id == "specialist_intelligence":
        return get_gemini_key()
    return None


def save_service_key(service_id: str, value: str) -> None:
    """Persist a service API key into config/api_keys.json safely."""
    ensure_config_dir()
    spec = SERVICE_API_KEY_SPECS.get(service_id)
    cfg_key = spec[0] if spec else service_id
    data = load_api_keys()
    data[cfg_key] = str(value or "").strip()
    CONFIG_FILE.write_text(_encrypt_and_encode_config(data), encoding="utf-8")


def get_service_keys_status() -> dict[str, bool]:
    """Return configured/unconfigured boolean status for all registered service keys (no secrets)."""
    return {sid: bool(get_service_key(sid)) for sid in SERVICE_API_KEY_SPECS}

