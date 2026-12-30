"""
Offline tests for the Atlas Cloud binding (zoos/bindings_zoo/atlascloud).

The OpenAI client is replaced by a fake, so no network access and no real API
key are needed. They check that the binding loads, picks the key up from the
environment, builds the OpenAI client for the Atlas Cloud endpoint and sends a
plain chat completions request.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from lollms.config import InstallOption
from lollms.main_config import LOLLMSConfig
from lollms.paths import LollmsPaths

BINDING_FILE = Path(__file__).resolve().parents[2] / "zoos" / "bindings_zoo" / "atlascloud" / "__init__.py"
TEST_KEY = "test-key-not-real"


@pytest.fixture(scope="module")
def atlascloud_module():
    spec = importlib.util.spec_from_file_location("atlascloud_binding", BINDING_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeStream(list):
    pass


def _chunk(text, finish=None):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=finish)])


class FakeClient:
    def __init__(self, **kwargs):
        self.init_kwargs = kwargs
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self.models = SimpleNamespace(list=self._list)

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        return FakeStream([_chunk("Hel"), _chunk("lo"), _chunk(None, "stop")])

    def _list(self):
        def dump(model_id, modalities):
            return SimpleNamespace(model_dump=lambda: {
                "id": model_id,
                "created": 1,
                "input_modalities": modalities,
            })
        text = {"type": "text", "supported_inputs": {"max_context_length": {"value": 131072, "unit": "token"}}}
        return SimpleNamespace(data=[
            dump("deepseek-ai/deepseek-v4-flash", [text]),
            dump("vendor/vision-model", [text, {"type": "image"}]),
        ])


@pytest.fixture
def binding(atlascloud_module, tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASCLOUD_API_KEY", TEST_KEY)
    monkeypatch.setattr(atlascloud_module.openai, "OpenAI", FakeClient)
    root = Path(__file__).resolve().parents[2]
    lollms_paths = LollmsPaths(
        global_paths_cfg_path=tmp_path / "global_paths_cfg.yaml",
        lollms_path=root / "lollms",
        personal_path=tmp_path / "personal",
        custom_default_cfg_path=root / "configs" / "config.yaml",
    )
    config = LOLLMSConfig.autoload(lollms_paths)
    config.model_name = "deepseek-ai/deepseek-v4-flash"
    instance = atlascloud_module.AtlasCloud(config, lollms_paths, installation_option=InstallOption.NEVER_INSTALL)
    instance.build_model()
    return instance


def test_binding_metadata(atlascloud_module):
    assert atlascloud_module.binding_name == "AtlasCloud"
    assert atlascloud_module.DEFAULT_BASE_URL == "https://api.atlascloud.ai/v1"


def test_key_is_read_from_environment(binding):
    assert binding.client.init_kwargs["api_key"] == TEST_KEY
    assert binding.client.init_kwargs["base_url"] == "https://api.atlascloud.ai/v1"


def test_no_key_leaves_client_unset(atlascloud_module, binding, monkeypatch):
    monkeypatch.delenv("ATLASCLOUD_API_KEY")
    binding.build_model()
    assert binding.client is None
    assert binding.generate("hi") == ""


def test_generate_sends_plain_chat_request(binding):
    chunks = []
    output = binding.generate("Say hello", n_predict=16, callback=lambda text, msg_type: chunks.append(text) or True)
    assert output == "Hello"
    assert chunks == ["Hel", "lo"]
    request = binding.client.requests[-1]
    assert request["model"] == "deepseek-ai/deepseek-v4-flash"
    assert request["messages"] == [{"role": "user", "content": "Say hello"}]
    assert request["max_tokens"] == 16
    assert request["stream"] is True
    # the gateway rejects logprobs, and no router-specific fields are sent
    assert "logprobs" not in request
    assert "models" not in request


def test_models_listing_and_context_size(binding):
    assert binding.list_models() == ["deepseek-ai/deepseek-v4-flash", "vendor/vision-model"]
    infos = {m["name"]: m for m in binding.get_available_models()}
    assert infos["vendor/vision-model"]["category"] == "multimodal"
    assert infos["deepseek-ai/deepseek-v4-flash"]["variants"][0]["size"] == 131072
    assert binding.config.ctx_size == 131072
