import base64
import io
import json

import httpx
import pytest
from PIL import Image

from utils import image_gen_utils, llm_utils, web_extract
from utils.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(
        llm_base_url="https://llm.example/v1/chat/completions",
        llm_api_key="secret",
        llm_model_name="model",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )


def use_transport(monkeypatch, module, handler):
    original = httpx.AsyncClient
    monkeypatch.setattr(
        module.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )


@pytest.mark.asyncio
async def test_chat_completion_normalizes_endpoint_and_parses_content(monkeypatch, settings):
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        return httpx.Response(200, json={"choices": [{"message": {"content": "回答"}}]})

    use_transport(monkeypatch, llm_utils, handler)
    assert await llm_utils.chat_completion(settings, [{"role": "user", "content": "问题"}]) == "回答"
    assert seen["url"] == "https://llm.example/v1/chat/completions"
    assert seen["auth"] == "Bearer secret"


@pytest.mark.asyncio
async def test_chat_completion_falls_back_on_primary_failure(monkeypatch, tmp_path):
    fallback_settings = Settings(
        llm_base_url="https://primary.example/v1",
        llm_api_key="primary-secret",
        llm_model_name="primary-model",
        llm_fallback_base_url="https://fallback.example/v1",
        llm_fallback_api_key="fallback-secret",
        llm_fallback_model_name="fallback-model",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )
    seen_hosts = []

    def handler(request):
        seen_hosts.append(request.url.host)
        if request.url.host == "primary.example":
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "备用回答"}}]}
        )

    use_transport(monkeypatch, llm_utils, handler)
    result = await llm_utils.chat_completion(
        fallback_settings, [{"role": "user", "content": "问题"}]
    )
    assert result == "备用回答"
    assert seen_hosts == ["primary.example", "fallback.example"]


@pytest.mark.asyncio
async def test_chat_completion_prefers_fallback_for_retry(monkeypatch, tmp_path):
    fallback_settings = Settings(
        llm_base_url="https://primary.example/v1",
        llm_api_key="primary-secret",
        llm_model_name="primary-model",
        llm_fallback_base_url="https://fallback.example/v1",
        llm_fallback_api_key="fallback-secret",
        llm_fallback_model_name="fallback-model",
        db_path=str(tmp_path / "business.sqlite"),
        checkpoint_db_path=str(tmp_path / "checkpoint.sqlite"),
        output_dir=str(tmp_path / "output"),
    )
    seen_hosts = []

    def handler(request):
        seen_hosts.append(request.url.host)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "回答"}}]}
        )

    use_transport(monkeypatch, llm_utils, handler)
    await llm_utils.chat_completion(
        fallback_settings, [{"role": "user", "content": "问题"}], prefer_fallback=True
    )
    assert seen_hosts == ["fallback.example"]


@pytest.mark.asyncio
async def test_cover_generation_saves_valid_png(monkeypatch, tmp_path):
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "blue").save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode()

    def handler(request):
        payload = json.loads(request.content)
        assert payload["model"] == "image-model"
        assert payload["prompt"] == "科技封面"
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    use_transport(monkeypatch, image_gen_utils, handler)
    path = await image_gen_utils.generate_cover_image(
        "科技封面", "cover-test", tmp_path, "https://image.example/v1", "secret", "image-model", "32x32"
    )
    with Image.open(path) as image:
        assert image.size == (32, 32)
        assert image.format == "PNG"


@pytest.mark.asyncio
async def test_cover_generation_downscales_to_512(monkeypatch, tmp_path):
    buffer = io.BytesIO()
    Image.new("RGB", (1024, 1024), "blue").save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode()

    def handler(request):
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    use_transport(monkeypatch, image_gen_utils, handler)
    path = await image_gen_utils.generate_cover_image(
        "科技封面", "cover-512", tmp_path, "https://image.example/v1", "secret", "image-model", "1024x1024"
    )
    with Image.open(path) as image:
        assert image.size == (512, 512)


@pytest.mark.asyncio
async def test_siliconflow_cover_uses_images_response(monkeypatch, tmp_path):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 40), "green").save(buffer, format="PNG")
    encoded = buffer.getvalue()

    def handler(request):
        if request.method == "POST":
            payload = json.loads(request.content)
            assert payload["model"] == "Kwai-Kolors/Kolors"
            assert payload["image_size"] == "40x40"
            assert "size" not in payload
            return httpx.Response(
                200, json={"images": [{"url": "https://cdn.example/cover.png"}]}
            )
        assert request.url.host == "cdn.example"
        return httpx.Response(200, content=encoded, headers={"Content-Type": "image/png"})

    use_transport(monkeypatch, image_gen_utils, handler)
    path = await image_gen_utils.generate_cover_image(
        "科技封面",
        "siliconflow-cover",
        tmp_path,
        "https://api.siliconflow.cn/v1/images/generations",
        "secret",
        "Kwai-Kolors/Kolors",
        "40x40",
        "siliconflow",
    )
    with Image.open(path) as image:
        assert image.size == (40, 40)


@pytest.mark.asyncio
async def test_extract_article_media_returns_text_and_jpeg_data_uri(monkeypatch):
    buffer = io.BytesIO()
    Image.new("RGB", (240, 240), "green").save(buffer, format="PNG")
    image_bytes = buffer.getvalue()
    html = """
    <html><body><article>
      <p>这是一段足够长的中文正文内容，用于验证图片提取不会破坏文章文本。</p>
      <img src="https://93.184.216.34/pic.png" alt="示意图" />
      <p>第二段正文内容，继续补充说明，确保 trafilatura 能识别为文章。</p>
    </article></body></html>
    """

    def handler(request):
        if request.url.host == "example.com":
            return httpx.Response(200, text=html)
        assert request.url.host == "93.184.216.34"
        return httpx.Response(200, content=image_bytes, headers={"Content-Type": "image/png"})

    use_transport(monkeypatch, web_extract, handler)
    text, images = await web_extract.extract_article_media("https://example.com/article")
    assert "![" not in text
    assert "这是一段足够长的中文正文内容" in text
    assert len(images) == 1
    assert images[0].startswith("data:image/jpeg;base64,")


@pytest.mark.asyncio
async def test_article_redirect_is_validated_and_extracted(monkeypatch):
    def handler(request):
        if str(request.url) == "https://example.com/start":
            return httpx.Response(302, headers={"Location": "https://example.com/article"})
        html = "<html><body><article><h1>标题</h1><p>这是用于测试的正文内容，包含足够详细的句子。</p></article></body></html>"
        return httpx.Response(200, text=html, headers={"Content-Type": "text/html; charset=utf-8"})

    use_transport(monkeypatch, web_extract, handler)
    text = await web_extract.extract_article("https://example.com/start")
    assert "标题" in text
    assert "正文内容" in text


@pytest.mark.asyncio
async def test_article_rejects_private_host():
    with pytest.raises(ValueError, match="public|allowed"):
        await web_extract.extract_article("http://127.0.0.1/admin")
