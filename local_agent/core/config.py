"""Local Agent configuration — stored in a local JSON file, never sent to server."""
import os
import json

DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(__file__), '..', 'yonderx_agent.json')


class AgentConfig:
    def __init__(self, path=None):
        self.config_path = os.path.abspath(path or DEFAULT_CONFIG_PATH)
        self._data = {}
        self._load()

    def _load(self):
        if os.path.exists(self.config_path):
            with open(self.config_path, 'r', encoding='utf-8') as f:
                self._data = json.load(f)

    def save(self):
        with open(self.config_path, 'w', encoding='utf-8') as f:
            json.dump(self._data, f, indent=2)

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self._data[key] = value
