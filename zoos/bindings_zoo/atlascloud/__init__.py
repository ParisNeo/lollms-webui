######
# Project       : lollms
# File          : binding.py
# Author        : ParisNeo with the help of the community
# Underlying 
# engine author : Atlas Cloud
# license       : Apache 2.0
# Description   : 
# This is an interface class for lollms bindings.

# This binding is a wrapper to Atlas Cloud's OpenAI-compatible api
######
from pathlib import Path
from typing import Callable, List, Optional
from lollms.config import BaseConfig, TypedConfig, ConfigTemplate, InstallOption
from lollms.paths import LollmsPaths
from lollms.binding import LLMBinding, LOLLMSConfig, BindingType
from lollms.helpers import ASCIIColors, trace_exception
from lollms.types import MSG_OPERATION_TYPE
from lollms.utilities import encode_image
from lollms.com import LoLLMsCom
import os
import pipmaster as pm
if not pm.is_installed("openai"):
    pm.install("openai")

import openai

__author__ = "parisneo"
__github__ = "https://github.com/ParisNeo/lollms_bindings_zoo"
__copyright__ = "Copyright 2026, "
__license__ = "Apache 2.0"

binding_name = "AtlasCloud"
binding_folder_name = ""

DEFAULT_BASE_URL = "https://api.atlascloud.ai/v1"
DEFAULT_CTX_SIZE = 32768

class AtlasCloud(LLMBinding):
    def __init__(self, 
                config: LOLLMSConfig, 
                lollms_paths: LollmsPaths = None, 
                installation_option:InstallOption=InstallOption.INSTALL_IF_NECESSARY,
                lollmsCom=None) -> None:
        """
        Initialize the Binding.

        Args:
            config (LOLLMSConfig): The configuration object for LOLLMS.
            lollms_paths (LollmsPaths, optional): The paths object for LOLLMS. Defaults to LollmsPaths().
            installation_option (InstallOption, optional): The installation option for LOLLMS. Defaults to InstallOption.INSTALL_IF_NECESSARY.
        """

        if lollms_paths is None:
            lollms_paths = LollmsPaths()
        # Initialization code goes here
        binding_config = TypedConfig(
            ConfigTemplate([
                {"name":"atlascloud_key","type":"str","value":"","help":"A valid Atlas Cloud API key. If empty, the ATLASCLOUD_API_KEY environment variable is used."},
                {"name":"base_url","type":"str","value":DEFAULT_BASE_URL,"help":"The Atlas Cloud OpenAI-compatible API base url"},
                {"name":"ctx_size","type":"int","value":DEFAULT_CTX_SIZE, "min":512, "help":"The current context size (it depends on the model you are using). Make sure the context size if correct or you may encounter bad outputs."},
                {"name":"max_n_predict","type":"int","value":4096, "min":1, "help":"The maximum amount of tokens to generate"},
                {"name":"temperature","type":"float","value":0.7, "min":0.0, "max":2.0, "help":"Temperature for sampling"},
                {"name":"top_p","type":"float","value":0.95, "min":0.0, "max":1.0, "help":"Top-p (nucleus) sampling threshold"},
                {"name":"max_image_width","type":"int","value":-1,"help":"resize the images if they have a width bigger than this (reduces cost). -1 for no change"},
            ]),
            BaseConfig(config={
                "atlascloud_key": "",
            })
        )
        super().__init__(
                            Path(__file__).parent, 
                            lollms_paths, 
                            config, 
                            binding_config, 
                            installation_option,
                            SAFE_STORE_SUPPORTED_FILE_EXTENSIONS=['.png', '.jpg', '.jpeg', '.webp', '.gif'],
                            lollmsCom=lollmsCom
                        )
        self.client = None
        self.models_data = []
        self.config.ctx_size=self.binding_config.config.ctx_size
        self.config.max_n_predict=self.binding_config.config.max_n_predict
        
    def _get_api_key(self) -> str:
        """The key from the binding settings, falling back to the ATLASCLOUD_API_KEY environment variable."""
        key = self.binding_config.config.get("atlascloud_key", "")
        if key and key.strip():
            return key.strip()
        return os.getenv("ATLASCLOUD_API_KEY", "").strip()

    def settings_updated(self):
        self.build_model()

    def build_model(self, model_name=None):
        super().build_model(model_name)
        api_key = self._get_api_key()
        if not api_key:
            self.error("No Atlas Cloud API key found. Set it in the binding settings or in the ATLASCLOUD_API_KEY environment variable.")
            self.client = None
            return self
        self.client = openai.OpenAI(
            api_key=api_key,
            base_url=self.binding_config.config.get("base_url", DEFAULT_BASE_URL) or DEFAULT_BASE_URL
        )
        self.config.ctx_size=self.binding_config.config.ctx_size
        self.config.max_n_predict=self.binding_config.config.max_n_predict
        # Use the context size and modalities of the selected model when the gateway reports them
        for model in self._fetch_models():
            if model.get("id") == self.config.model_name:
                ctx = self._context_length(model)
                if ctx:
                    self.config.ctx_size = ctx
                self.binding_type = BindingType.TEXT_IMAGE if self._supports_images(model) else BindingType.TEXT_ONLY
                break
        return self

    def install(self):
        super().install()
        ASCIIColors.success("Installed successfully")
        ASCIIColors.error("----------------------")
        ASCIIColors.error("Attention please")
        ASCIIColors.error("----------------------")
        ASCIIColors.error("The Atlas Cloud binding needs an Atlas Cloud API key. Put it in the binding settings or in the ATLASCLOUD_API_KEY environment variable.")

    def tokenize(self, prompt:str) -> list:
        """
        Tokenizes the given prompt. The tokenizer depends on the model, so this is only a rough word split.
        """
        return prompt.split(" ")

    def detokenize(self, tokens_list:list) -> str:
        """
        Detokenizes the given list of tokens (see tokenize).
        """
        return " ".join(tokens_list)

    def _fetch_models(self) -> List[dict]:
        """Fetches the model list (id + modalities) from the gateway. Returns [] on error."""
        if self.client is None:
            return []
        try:
            self.models_data = [m.model_dump() for m in self.client.models.list().data]
        except Exception as ex:
            trace_exception(ex)
            self.error(f"Couldn't list the Atlas Cloud models: {ex}")
        return self.models_data

    @staticmethod
    def _context_length(model: dict) -> int:
        for modality in model.get("input_modalities") or []:
            if modality.get("type") == "text":
                value = (modality.get("supported_inputs") or {}).get("max_context_length") or {}
                return int(value.get("value") or 0)
        return 0

    @staticmethod
    def _supports_images(model: dict) -> bool:
        return any(m.get("type") == "image" for m in model.get("input_modalities") or [])

    def _stream_chat(self, messages: list, n_predict: int, callback) -> str:
        output = ""
        if self.client is None:
            self.error("Atlas Cloud client is not initialized: please set a valid API key.")
            return output
        try:
            # Only plain OpenAI chat parameters are sent: the gateway rejects some extras (e.g. logprobs)
            stream = self.client.chat.completions.create(
                model=self.config.model_name,
                messages=messages,
                max_tokens=n_predict if n_predict and n_predict > 0 else self.config.max_n_predict,
                temperature=float(self.binding_config.config.temperature),
                top_p=float(self.binding_config.config.top_p),
                stream=True
            )
            for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                text = delta.content if delta else None
                if text:
                    output += text
                    if callback is not None:
                        if not callback(text, MSG_OPERATION_TYPE.MSG_OPERATION_TYPE_ADD_CHUNK):
                            break
        except Exception as ex:
            trace_exception(ex)
            self.error(ex)
        return output

    def generate(self, 
                prompt:str,                  
                n_predict: int = 128,
                callback: Callable[[str, int, dict], bool] = None,
                verbose: bool = False,
                **gpt_params ):
        """Generates text out of a prompt

        Args:
            prompt (str): The prompt to use for generation
            n_predict (int, optional): Number of tokens to predict. Defaults to 128.
            callback (Callable[[str], None], optional): A callback function that is called everytime a new text element is generated. Defaults to None.
            verbose (bool, optional): If true, the code will spit many informations about the generation process. Defaults to False.
        """
        return self._stream_chat([{"role": "user", "content": prompt}], n_predict, callback)

    def generate_with_images(self, 
                prompt:str,
                images:list=[],
                n_predict: int = 128,
                callback: Callable[[str, int, dict], bool] = None,
                verbose: bool = False,
                **gpt_params ):
        """Generates text out of a prompt and some images

        Args:
            prompt (str): The prompt to use for generation
            images (list): The paths of the images to send along with the prompt
            n_predict (int, optional): Number of tokens to predict. Defaults to 128.
            callback (Callable[[str], None], optional): A callback function that is called everytime a new text element is generated. Defaults to None.
            verbose (bool, optional): If true, the code will spit many informations about the generation process. Defaults to False.
        """
        content = [{"type": "text", "text": prompt}]
        for image_path in images:
            encoded_image = encode_image(image_path, self.binding_config.config.max_image_width)
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{encoded_image}"}
            })
        return self._stream_chat([{"role": "user", "content": content}], n_predict, callback)

    def list_models(self):
        """Lists the models for this binding
        """
        return sorted(model["id"] for model in self._fetch_models() if model.get("id"))

    def get_available_models(self, app:LoLLMsCom=None):
        """Gets the models list formatted for the LoLLMs UI"""
        model_list = []
        for model in self._fetch_models():
            model_id = model.get("id")
            if not model_id:
                continue
            ctx = self._context_length(model)
            model_list.append({
                "category": "multimodal" if self._supports_images(model) else "generic",
                "datasets": "unknown",
                "icon": "",
                "last_commit_time": model.get("created", 0),
                "license": "commercial",
                "model_creator": model_id.split("/")[0] if "/" in model_id else "unknown",
                "model_creator_link": "",
                "name": model_id,
                "provider": None,
                "rank": 1.0,
                "type": "api",
                "variants": [
                    {
                        "name": model_id,
                        "size": ctx if ctx else 999999999999
                    }
                ]
            })
        return model_list


if __name__=="__main__":
    from lollms.paths import LollmsPaths
    from lollms.main_config import LOLLMSConfig
    from lollms.app import LollmsApplication
    lollms_paths = LollmsPaths.find_paths(tool_prefix="",force_local=True, custom_default_cfg_path="configs/config.yaml")
    config = LOLLMSConfig.autoload(lollms_paths)
    lollms_app = LollmsApplication("",config, lollms_paths, False, False,False, False)

    oai = AtlasCloud(config, lollms_paths,lollmsCom=lollms_app)
    oai.install()
    oai.binding_config.atlascloud_key = input("Atlas Cloud Key:")
    oai.binding_config.save()
    config.binding_name= "atlascloud"
    config.model_name="deepseek-ai/deepseek-v4-flash"
    config.save_config()
