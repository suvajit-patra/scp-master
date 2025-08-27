from dataclasses import dataclass, asdict
from typing import List
import json
from constants import *

@dataclass
class ServerConfig:
    name: str
    host: str
    port: int = 22
    username: str = ""
    password: str = ""  # Insecure storage; demo purposes only

@dataclass
class SettingsConfig:
    theme: str = DEFAULT_THEME


def load_server_configs() -> List[ServerConfig]:
    if SERVERS_CONFIG_FILE.exists():
        try:
            data = json.loads(SERVERS_CONFIG_FILE.read_text(encoding="utf-8"))
            return [ServerConfig(**item) for item in data]
        except Exception:
            return []
    return []


def save_server_configs(configs: List[ServerConfig]) -> None:
    SERVERS_CONFIG_FILE.write_text(json.dumps([asdict(c) for c in configs], indent=2), encoding="utf-8")


def load_settings_config() -> SettingsConfig:
    if SETTINGS_CONFIG_FILE.exists():
        try:
            data = json.loads(SETTINGS_CONFIG_FILE.read_text(encoding="utf-8"))
            return SettingsConfig(**data)
        except Exception:
            return SettingsConfig()
    return SettingsConfig()


def save_settings_config(configs: SettingsConfig) -> None:
    SETTINGS_CONFIG_FILE.write_text(json.dumps(asdict(configs), indent=2), encoding="utf-8")