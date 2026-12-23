"""
Settings service for secure storage and retrieval of LLM provider configuration.

Uses Fernet encryption for API keys and file-based JSON storage.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import secrets
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.config import get_settings

logger = logging.getLogger(__name__)

# A stored flag has to reach every running process, so a cached value is used
# only while the file it was read from looks unchanged. Some shared volumes
# report cached file attributes for a while; the age limit bounds how long such
# a mount can keep an old value alive.
_FEATURE_FLAGS_MAX_AGE_SECONDS = 5.0

_FEATURE_FLAGS_CACHE: dict[str, "_CachedFeatureFlags"] = {}


# Provider types
ProviderType = Literal["openai", "anthropic", "openrouter", "local"]


class LLMProviderConfig(BaseModel):
    """Configuration for an LLM provider."""

    provider: ProviderType
    api_key_encrypted: str | None = None
    base_url: str | None = None  # For local/custom endpoints
    model: str
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime | None = None


def _server_provider() -> ProviderType:
    """Provider from the server configuration."""
    provider = getattr(get_settings(), "magic_import_llm_provider", None)
    if provider not in {"openai", "anthropic", "openrouter", "local"}:
        provider = "openai"
    return provider


class LLMSettings(BaseModel):
    """
    Complete LLM settings including all providers.

    A value that nobody saved is the one from the server configuration. Only
    fields that were set are stored, so assign them: changing ``providers`` in
    place does not count as setting it.
    """

    active_provider: ProviderType = Field(default_factory=_server_provider)
    providers: dict[str, LLMProviderConfig] = Field(default_factory=dict)
    confidence_threshold: float = Field(
        default_factory=lambda: get_settings().magic_import_confidence_threshold
    )
    ocr_enabled: bool = Field(
        default_factory=lambda: get_settings().magic_import_ocr_enabled
    )


class FeatureFlags(BaseModel):
    """Runtime feature flag overrides."""

    dataspace_enabled: bool | None = None


@dataclass(frozen=True)
class _CachedFeatureFlags:
    """Feature flags as last read from one file."""

    flags: FeatureFlags
    signature: tuple[int, int, int] | None  # None while the file is absent
    read_at: float


def _get_encryption_key() -> bytes:
    """
    Get or generate the encryption key for API keys.

    Uses settings.settings_encryption_key if set, otherwise generates
    and stores a key in the settings directory.
    """
    settings = get_settings()

    # Use configured key if available
    if settings.settings_encryption_key:
        return settings.settings_encryption_key.encode()

    # Generate and store a key if not configured
    key_file = settings.settings_storage_dir / ".encryption_key"
    settings.settings_storage_dir.mkdir(parents=True, exist_ok=True)

    if key_file.exists():
        logger.warning(
            "SETTINGS_ENCRYPTION_KEY is not configured; using auto-generated key file at %s. "
            "This is not HA-safe. Configure SETTINGS_ENCRYPTION_KEY for shared deployments.",
            key_file,
        )
        return key_file.read_bytes()

    # Generate new key
    try:
        from cryptography.fernet import Fernet

        key = Fernet.generate_key()
        key_file.write_bytes(key)
        # Restrict permissions (owner only)
        os.chmod(key_file, 0o600)
        logger.warning(
            "Generated local settings encryption key at %s because SETTINGS_ENCRYPTION_KEY is unset. "
            "This is not HA-safe for multi-instance deployments.",
            key_file,
        )
        return key
    except ImportError:
        # If cryptography not installed, use a fallback (less secure)
        key = secrets.token_bytes(32)
        key_file.write_bytes(key)
        os.chmod(key_file, 0o600)
        logger.warning("cryptography package not installed, using fallback encryption")
        return key


def _encrypt_api_key(api_key: str) -> str:
    """Encrypt an API key for storage."""
    try:
        from cryptography.fernet import Fernet

        key = _get_encryption_key()
        f = Fernet(key)
        return f.encrypt(api_key.encode()).decode()
    except ImportError:
        # Fallback: base64 encoding (NOT SECURE - for development only)
        import base64

        logger.warning("Using base64 fallback for API key storage - install cryptography for security")
        return base64.b64encode(api_key.encode()).decode()


def _decrypt_api_key(encrypted: str) -> str:
    """Decrypt an API key from storage."""
    try:
        from cryptography.fernet import Fernet

        key = _get_encryption_key()
        f = Fernet(key)
        return f.decrypt(encrypted.encode()).decode()
    except ImportError:
        # Fallback: base64 decoding
        import base64

        return base64.b64decode(encrypted.encode()).decode()


def _mask_api_key(api_key: str) -> str:
    """
    Mask an API key for display.

    Shows first 3 and last 3 characters: "sk-...abc"
    """
    if not api_key or len(api_key) < 8:
        return "***"
    return f"{api_key[:3]}...{api_key[-3:]}"


def _get_settings_path() -> Path:
    """Get the path to the settings JSON file."""
    settings = get_settings()
    settings.settings_storage_dir.mkdir(parents=True, exist_ok=True)
    return settings.settings_storage_dir / "llm_settings.json"


def _get_feature_flags_path(
    settings: object | None = None, *, create_dir: bool = False
) -> Path:
    """Get the path to the feature flags JSON file."""
    resolved_settings = settings if settings is not None else get_settings()
    storage_dir = getattr(resolved_settings, "feature_flags_dir", None)
    if not isinstance(storage_dir, (str, Path)):
        storage_dir = getattr(resolved_settings, "settings_storage_dir", None)
    if not storage_dir:
        storage_dir = get_settings().settings_storage_dir
    path = Path(storage_dir)
    if create_dir:
        path.mkdir(parents=True, exist_ok=True)
    return path / "feature_flags.json"


def prepare_feature_flags(settings: object) -> None:
    """Expose just the runtime switch to a restricted worker on the same volume.

    Preserve the old settings file as an upgrade snapshot. The first atomic
    replacement breaks the link. Concurrent startups cannot overwrite a newer
    value. Fail startup if an existing override cannot be carried forward.
    """
    shared = getattr(settings, "feature_flags_dir", None)
    if not isinstance(shared, (str, Path)):
        return
    target = _get_feature_flags_path(settings, create_dir=True)
    source = Path(getattr(settings, "settings_storage_dir")) / "feature_flags.json"
    try:
        source.stat()
    except FileNotFoundError:
        return
    with contextlib.suppress(FileExistsError):
        os.link(source, target)


def _feature_flags_signature(stat: os.stat_result) -> tuple[int, int, int]:
    """Identify one stored version of the feature flags file."""
    return (stat.st_mtime_ns, stat.st_size, stat.st_ino)


def _read_feature_flags(
    path: Path,
) -> tuple[FeatureFlags, tuple[int, int, int] | None]:
    """Read the feature flags file and the signature of the version read."""
    try:
        with path.open("rb") as handle:
            signature = _feature_flags_signature(os.fstat(handle.fileno()))
            raw = handle.read()
    except FileNotFoundError:
        return FeatureFlags(), None
    except OSError as e:
        logger.warning("Failed to read feature flags: %s", e)
        return FeatureFlags(), None

    try:
        return FeatureFlags.model_validate(json.loads(raw)), signature
    except Exception as e:
        logger.warning("Failed to load feature flags: %s", e)
        return FeatureFlags(), signature


def has_llm_settings(settings: object | None = None) -> bool:
    """Return True if a settings file exists."""
    if settings is not None and hasattr(settings, "settings_storage_dir"):
        storage_dir = getattr(settings, "settings_storage_dir", None)
        if isinstance(storage_dir, (str, Path)) or hasattr(storage_dir, "__fspath__"):
            try:
                return (Path(storage_dir) / "llm_settings.json").exists()
            except Exception:
                return False
        return False
    return _get_settings_path().exists()


def load_llm_settings() -> LLMSettings:
    """Load LLM settings from storage."""
    path = _get_settings_path()

    if not path.exists():
        return LLMSettings()

    try:
        return _read_llm_settings(path)
    except Exception as e:
        logger.warning("Failed to load LLM settings: %s", e)
        return LLMSettings()


def _read_llm_settings(path: Path) -> LLMSettings:
    return LLMSettings.model_validate(json.loads(path.read_text()))


def _replace_file(path: Path, text: str) -> None:
    """
    Write a file that only its owner can read.

    Other processes read this file while it is replaced, so a reader must see
    either the old content or the new, never a partial write.
    """
    # mkstemp creates the file readable by its owner only.
    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def save_llm_settings(settings: LLMSettings) -> None:
    """Save LLM settings to storage."""
    path = _get_settings_path()

    try:
        if path.exists():
            try:
                _read_llm_settings(path)
            except Exception:
                # These settings do not contain what is in the file, and it may
                # hold API keys, so keep it. Another process may have moved it
                # already.
                copy = path.with_name(f"{path.name}.damaged-{time.time_ns()}")
                with contextlib.suppress(FileNotFoundError):
                    os.replace(path, copy)
                logger.warning("Kept unreadable LLM settings as %s", copy)
        _replace_file(path, settings.model_dump_json(indent=2, exclude_unset=True))
    except Exception as e:
        logger.error("Failed to save LLM settings: %s", e)
        raise


def load_feature_flags(settings: object | None = None) -> FeatureFlags:
    """
    Load runtime feature flags from storage.

    Another process may have stored a new value since the last call, so the
    file is checked on every call and read again when it has changed.
    """
    if settings is not None and not hasattr(settings, "settings_storage_dir"):
        return FeatureFlags()

    try:
        path = _get_feature_flags_path(settings, create_dir=False)
    except Exception as e:
        logger.warning("Failed to resolve feature flags path: %s", e)
        return FeatureFlags()

    cache_key = str(path)
    cached = _FEATURE_FLAGS_CACHE.get(cache_key)
    if cached is not None:
        try:
            current = _feature_flags_signature(path.stat())
        except OSError:
            current = None
        age = time.monotonic() - cached.read_at
        if current == cached.signature and age < _FEATURE_FLAGS_MAX_AGE_SECONDS:
            return cached.flags.model_copy(deep=True)

    flags, signature = _read_feature_flags(path)
    _FEATURE_FLAGS_CACHE[cache_key] = _CachedFeatureFlags(
        flags=flags,
        signature=signature,
        read_at=time.monotonic(),
    )
    return flags.model_copy(deep=True)


def save_feature_flags(flags: FeatureFlags, settings: object | None = None) -> None:
    """Save runtime feature flags to storage."""
    path = _get_feature_flags_path(settings, create_dir=True)

    try:
        _replace_file(path, flags.model_dump_json(indent=2))
        _FEATURE_FLAGS_CACHE.pop(str(path), None)
    except Exception as e:
        logger.error("Failed to save feature flags: %s", e)
        raise


def is_runtime_feature_flag(flag_name: str) -> bool:
    """Return True when the flag can be stored, and so can change while running."""
    return flag_name in FeatureFlags.model_fields


def update_feature_flags(
    dataspace_enabled: bool | None = None,
) -> FeatureFlags:
    """Update runtime feature flags and persist to storage."""
    flags = load_feature_flags()

    if dataspace_enabled is not None:
        flags.dataspace_enabled = dataspace_enabled

    save_feature_flags(flags)
    return flags


def get_effective_feature_flag(flag_name: str, settings: object | None = None) -> bool:
    """
    Resolve a feature flag using stored overrides with env fallback.

    If a stored value exists, it takes precedence. Otherwise, fall back
    to application settings or default to True.
    """
    flags = load_feature_flags(settings)
    if hasattr(flags, flag_name):
        value = getattr(flags, flag_name)
        if value is not None:
            return value

    resolved_settings = settings if settings is not None else get_settings()
    return getattr(resolved_settings, flag_name, True)


def get_provider_config(provider: ProviderType) -> LLMProviderConfig | None:
    """Get configuration for a specific provider."""
    settings = load_llm_settings()
    return settings.providers.get(provider)


def update_provider_config(
    provider: ProviderType,
    api_key: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    is_active: bool = True,
) -> LLMProviderConfig:
    """
    Update or create provider configuration.

    Args:
        provider: Provider type
        api_key: Plain text API key (will be encrypted)
        model: Model identifier
        base_url: Custom base URL (for local/custom endpoints)
        is_active: Whether this provider is active

    Returns:
        Updated provider config
    """
    settings = load_llm_settings()

    # Get existing config or create new one
    existing = settings.providers.get(provider)

    config = LLMProviderConfig(
        provider=provider,
        api_key_encrypted=_encrypt_api_key(api_key) if api_key else (existing.api_key_encrypted if existing else None),
        base_url=base_url if base_url is not None else (existing.base_url if existing else None),
        model=model or get_effective_model(provider),
        is_active=is_active,
        created_at=existing.created_at if existing else datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )

    settings.providers = {**settings.providers, provider: config}
    save_llm_settings(settings)

    return config


def set_active_provider(provider: ProviderType) -> None:
    """Set the active LLM provider."""
    settings = load_llm_settings()
    settings.active_provider = provider
    save_llm_settings(settings)


def get_active_provider() -> ProviderType:
    """Get the currently active provider."""
    settings = load_llm_settings()
    return settings.active_provider


def get_effective_provider() -> ProviderType:
    """
    Get the effective provider selection.

    Uses stored settings if present, otherwise falls back to environment defaults.
    """
    if has_llm_settings():
        return get_active_provider()
    return _server_provider()


def get_effective_confidence_threshold() -> float:
    """
    Get the confidence below which an extracted value needs a review.

    Uses stored settings if present, otherwise falls back to environment defaults.
    """
    if has_llm_settings():
        return load_llm_settings().confidence_threshold
    return get_settings().magic_import_confidence_threshold


def get_decrypted_api_key(provider: ProviderType) -> str | None:
    """
    Get the decrypted API key for a provider.

    Returns None if no key is configured.
    """
    config = get_provider_config(provider)
    if not config or not config.api_key_encrypted:
        return None

    try:
        return _decrypt_api_key(config.api_key_encrypted)
    except Exception as e:
        logger.warning("Failed to decrypt API key for %s: %s", provider, e)
        return None


def get_masked_api_key(provider: ProviderType) -> str | None:
    """
    Get a masked version of the API key for display.

    Returns None if no key is configured.
    """
    api_key = get_decrypted_api_key(provider)
    if not api_key:
        api_key = get_effective_api_key(provider)
    if not api_key:
        return None
    return _mask_api_key(api_key)


def is_provider_configured(provider: ProviderType) -> bool:
    """Check if a provider has an API key configured."""
    # Check stored settings first
    config = get_provider_config(provider)
    if config and config.api_key_encrypted:
        return True

    # Fall back to environment variables
    env_settings = get_settings()
    if provider == "openai":
        key = getattr(env_settings, "openai_api_key", None)
        return isinstance(key, str) and bool(key)
    if provider == "anthropic":
        key = getattr(env_settings, "anthropic_api_key", None)
        return isinstance(key, str) and bool(key)
    if provider == "openrouter":
        key = getattr(env_settings, "openrouter_api_key", None)
        return isinstance(key, str) and bool(key)
    if provider == "local":
        # Local is always "configured" as it uses Ollama
        return True

    return False


def get_effective_api_key(provider: ProviderType) -> str | None:
    """
    Get the effective API key for a provider.

    Checks stored settings first, then falls back to environment variables.
    """
    # Check stored settings first
    stored_key = get_decrypted_api_key(provider)
    if stored_key:
        return stored_key

    # Fall back to environment variables
    env_settings = get_settings()
    if provider == "openai":
        key = getattr(env_settings, "openai_api_key", None)
        return key if isinstance(key, str) and key else None
    if provider == "anthropic":
        key = getattr(env_settings, "anthropic_api_key", None)
        return key if isinstance(key, str) and key else None
    if provider == "openrouter":
        key = getattr(env_settings, "openrouter_api_key", None)
        return key if isinstance(key, str) and key else None

    return None


def get_server_model(provider: ProviderType, settings: object) -> str:
    """Get the model that the server configuration means for its provider."""
    model = getattr(settings, "magic_import_llm_model", None)
    # The variable is preset to the OpenAI model, so another provider with this
    # value means that only the provider was configured.
    preset = provider != "openai" and model == _get_default_model("openai")
    if isinstance(model, str) and model and not preset:
        return RETIRED_MODELS.get(model, model)
    return _get_default_model(provider)


def get_effective_model(provider: ProviderType) -> str:
    """
    Get the effective model for a provider.

    Checks stored settings first, then falls back to environment default.
    """
    config = get_provider_config(provider)
    if config and config.model:
        return RETIRED_MODELS.get(config.model, config.model)

    if provider == _server_provider():
        return get_server_model(provider, get_settings())

    return _get_default_model(provider)


def get_effective_base_url(provider: ProviderType) -> str | None:
    """
    Get effective base URL for a provider.

    Uses stored settings if present, otherwise falls back to environment defaults.
    """
    config = get_provider_config(provider)
    if config and config.base_url:
        return config.base_url

    env_settings = get_settings()
    if provider == "local":
        return getattr(env_settings, "ollama_base_url", None)

    return None


def _get_default_model(provider: ProviderType) -> str:
    """Get default model for a provider."""
    defaults = {
        "openai": "gpt-5.5",
        "anthropic": "claude-sonnet-5-6",
        "openrouter": "anthropic/claude-sonnet-5.6",
        "local": "llama3.1:8b",
    }
    return defaults.get(provider, "gpt-5.5")


# Models that this project offered or documented and that no longer answer,
# with the current model of the same kind. Settings may still contain them.
RETIRED_MODELS: dict[str, str] = {
    "claude-3-haiku": "claude-haiku-5-5",
    "claude-3-haiku-20240307": "claude-haiku-5-5",
    "claude-3-5-haiku-20241022": "claude-haiku-5-5",
    "claude-3-sonnet": "claude-sonnet-5-6",
    "claude-3-5-sonnet": "claude-sonnet-5-6",
    "claude-3-5-sonnet-20241022": "claude-sonnet-5-6",
    "claude-3-opus": "claude-opus-5-6",
    "claude-3-opus-20240229": "claude-opus-5-6",
    "anthropic/claude-3.5-sonnet": "anthropic/claude-sonnet-5.6",
    "anthropic/claude-3.5-haiku": "anthropic/claude-haiku-5.5",
    "google/gemini-pro-1.5": "google/gemini-3.8-flash",
}


# Model lists by provider
PROVIDER_MODELS: dict[str, list[str]] = {
    "openai": [
        "gpt-5.5",
        "gpt-5.5-pro",
        "gpt-5.4",
        "gpt-5.4-mini",
        "gpt-4o",
        "gpt-4o-mini",
    ],
    "anthropic": [
        "claude-sonnet-5-6",
        "claude-opus-5-6",
        "claude-haiku-5-5",
    ],
    "openrouter": [
        "anthropic/claude-sonnet-5.6",
        "anthropic/claude-haiku-5.5",
        "openai/gpt-4o",
        "openai/gpt-4o-mini",
        "google/gemini-3.8-flash",
        "meta-llama/llama-3.1-70b-instruct",
    ],
    "local": [
        "llama3.1:8b",
        "llama3.1:70b",
        "mistral:7b",
        "mixtral:8x7b",
        "codellama:7b",
    ],
}


def get_provider_models(provider: ProviderType) -> list[str]:
    """Get available models for a provider."""
    return PROVIDER_MODELS.get(provider, [])


def delete_provider_api_key(provider: ProviderType) -> bool:
    """
    Delete the stored API key for a provider.

    Returns True if a key was deleted, False if none existed.
    """
    settings = load_llm_settings()
    config = settings.providers.get(provider)

    if not config or not config.api_key_encrypted:
        return False

    config.api_key_encrypted = None
    config.updated_at = datetime.utcnow()
    save_llm_settings(settings)
    return True
