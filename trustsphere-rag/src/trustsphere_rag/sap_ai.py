from __future__ import annotations

from dataclasses import dataclass

from .config import AICoreSettings
from .models import EvidenceBundle, canonical_json
from .prompt import SYSTEM_PROMPT


@dataclass(frozen=True)
class EmbeddingResult:
    vector: list[float]
    model_name: str
    request_id: str


@dataclass(frozen=True)
class TextGenerationResult:
    text: str
    model_name: str
    request_id: str


class SapOrchestrationClient:
    """Thin adapter over SAP Cloud SDK for AI, Orchestration V2 only."""

    def __init__(self, settings: AICoreSettings, *, timeout_seconds: int = 90):
        try:
            from gen_ai_hub.orchestration_v2 import OrchestrationService
            from gen_ai_hub.proxy import GenAIHubProxyClient
        except ImportError as exc:
            raise RuntimeError(
                "Install sap-ai-sdk-gen before using SAP AI Core"
            ) from exc
        proxy_client = GenAIHubProxyClient(
            base_url=settings.base_url,
            auth_url=settings.auth_url,
            client_id=settings.client_id,
            client_secret=settings.client_secret,
            resource_group=settings.resource_group,
        )
        self._service = OrchestrationService(
            deployment_id=settings.orchestration_deployment_id,
            proxy_client=proxy_client,
            timeout=timeout_seconds,
        )

    def embed(
        self,
        text: str,
        *,
        model_name: str,
        model_version: str,
        input_type: str,
    ) -> EmbeddingResult:
        from gen_ai_hub.orchestration_v2 import (
            EmbeddingsInput,
            EmbeddingsInputType,
            EmbeddingsModelConfig,
            EmbeddingsModelDetails,
            EmbeddingsModuleConfigs,
            EmbeddingsOrchestrationConfig,
        )

        input_types = {
            "document": EmbeddingsInputType.DOCUMENT,
            "query": EmbeddingsInputType.QUERY,
            "text": EmbeddingsInputType.TEXT,
        }
        if input_type not in input_types:
            raise ValueError("input_type must be document, query, or text")
        config = EmbeddingsOrchestrationConfig(
            modules=EmbeddingsModuleConfigs(
                embeddings=EmbeddingsModelConfig(
                    model=EmbeddingsModelDetails(
                        name=model_name,
                        version=model_version,
                    )
                )
            )
        )
        response = self._service.embed(
            config=config,
            input=EmbeddingsInput(text=text, type=input_types[input_type]),
        )
        if len(response.final_result.data) != 1:
            raise RuntimeError("Expected exactly one embedding from SAP AI Core")
        vector = [float(value) for value in response.final_result.data[0].embedding]
        if not vector:
            raise RuntimeError("SAP AI Core returned an empty embedding")
        return EmbeddingResult(
            vector=vector,
            model_name=response.final_result.model,
            request_id=response.request_id,
        )

    def generate(
        self,
        bundle: EvidenceBundle,
        *,
        model_name: str,
        model_version: str,
    ) -> TextGenerationResult:
        from gen_ai_hub.orchestration_v2 import (
            LLMModelDetails,
            ModuleConfig,
            OrchestrationConfig,
            PromptTemplatingModuleConfig,
            ResponseFormatJsonObject,
            SystemMessage,
            Template,
            UserMessage,
        )

        template = Template(
            template=[
                SystemMessage(content=SYSTEM_PROMPT),
                UserMessage(
                    content=(
                        "QUESTION:\n{{?question}}\n\n"
                        "CASE_EVIDENCE:\n{{?case_evidence}}"
                    )
                ),
            ],
            response_format=ResponseFormatJsonObject(),
        )
        llm = LLMModelDetails(
            name=model_name,
            version=model_version,
            params={
                "temperature": 0.0,
                "max_tokens": 1800,
            },
        )
        config = OrchestrationConfig(
            modules=ModuleConfig(
                prompt_templating=PromptTemplatingModuleConfig(
                    prompt=template,
                    model=llm,
                )
            )
        )
        response = self._service.run(
            config=config,
            placeholder_values={
                "question": bundle.question,
                "case_evidence": canonical_json(bundle.prompt_dict()),
            },
        )
        if not response.final_result.choices:
            raise RuntimeError("SAP AI Core returned no completion choices")
        content = response.final_result.choices[0].message.content
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("SAP AI Core returned an empty explanation")
        return TextGenerationResult(
            text=content,
            model_name=response.final_result.model,
            request_id=response.request_id,
        )
